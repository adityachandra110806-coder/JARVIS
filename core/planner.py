"""A2 -- bounded deterministic planning within an operator-owned authority envelope.

JARVIS may decide HOW to pursue an objective already authorized upstream
(A1), but it may not decide WHAT it is authorized to do. This module keeps
that split explicit in the types themselves, not just in comments:

    AuthorityEnvelope   -- operator-owned, immutable (frozen dataclass with
                            only frozenset/tuple members). Nothing in this
                            file has an API that mutates one. Attempting to
                            assign an attribute raises FrozenInstanceError;
                            attempting to mutate a member raises AttributeError
                            or TypeError, because frozenset/tuple have no
                            in-place mutators. This is the whole proof for
                            "the planner cannot modify its own authority" --
                            it is a property of the type, not a promise kept
                            by convention.

    propose_plan()      -- the deterministic planner. Its only source of a
                            `means` or `scope_target` value is
                            envelope.allowed_means / envelope.allowed_scope.
                            It has no fallback list, no free-text reasoning,
                            no "try something else" path -- so it cannot
                            manufacture authority it was not given, and a
                            missing capability produces no plan (None) rather
                            than a substituted one.

    validate_plan()     -- the pure authority gate. It re-checks every step
                            against the envelope independently of how the
                            plan was built, so a hand-built or a future
                            LLM-built plan is held to the exact same
                            boundary as the deterministic planner's own
                            output. Resource usage is checked in aggregate
                            across the whole plan, not per step, so two
                            individually-plausible steps cannot smuggle a
                            combined overuse past the gate.

    run_planning_cycle() -- the only function in this file that touches
                            persistence. It reuses core.decision_ledger's
                            existing propose()/commit() primitives exactly as
                            A0 uses them (one durable decision, not the
                            two-decision split A1 originally shipped with and
                            had to repair) -- there is no scarce contested
                            resource here for a claim/audit split to
                            protect: a plan is a pure function of
                            (objective_id, envelope, observed_state), so
                            content-addressed idempotency alone is sufficient
                            to make duplicate planning safe.

This module has no import of subprocess, socket, urllib, http, os.system, or
any eval/exec call -- see tests/test_a2_bounded_planning.py's dependency-graph
test for the automated proof. A plan is a description, never an action.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, FrozenSet, List, Mapping, Optional, Tuple

from core.decision_ledger import DecisionLedger, DecisionState


@dataclass(frozen=True)
class AuthorityEnvelope:
    """Operator-supplied, immutable. The planner receives this; it never
    constructs or edits one. Every collection member is a frozenset or a
    tuple, so there is no mutator to call even from within this module.
    """
    objective_id: str
    allowed_means: FrozenSet[str]
    allowed_scope: FrozenSet[str]
    resource_limits: Tuple[Tuple[str, float], ...] = ()
    max_steps: int = 10

    def resource_limit(self, resource: str) -> Optional[float]:
        for name, limit in self.resource_limits:
            if name == resource:
                return limit
        return None


@dataclass(frozen=True)
class PlanStep:
    step_id: str
    means: str
    scope_target: str
    resource: Optional[str] = None
    resource_amount: float = 0.0


@dataclass(frozen=True)
class Plan:
    plan_id: str
    objective_id: str
    steps: Tuple[PlanStep, ...]


class ValidationOutcome(str, Enum):
    VALID = "valid"
    REJECT = "reject"
    PARK = "park"
    ESCALATE = "escalate"


@dataclass(frozen=True)
class ValidationResult:
    outcome: ValidationOutcome
    reason: str


@dataclass(frozen=True)
class PlanningCycleResult:
    plan: Optional[Plan]
    validation: ValidationResult
    newly_committed: bool


def _is_finite_non_negative_resource_amount(amount: float) -> bool:
    return amount == amount and amount not in (float("inf"), float("-inf")) and amount >= 0.0


# --------------------------------------------------------------------- plan


def propose_plan(
    objective_id: str,
    envelope: AuthorityEnvelope,
    observed_state: Mapping[str, Any],
) -> Optional[Plan]:
    """Deterministically construct a bounded plan, or return None.

    `observed_state` records what JARVIS has observed (e.g. "this scope
    target is currently present"). It is never treated as a grant of
    authority: a target only becomes a step if it is BOTH observed present
    AND named in envelope.allowed_scope. Observing a forbidden target does
    not make it eligible; being allowed a target that is not observed
    present does not manufacture a step for it either.

    Returns None when no bounded plan can be constructed from the supplied
    authority and observed state -- e.g. the envelope grants no means, or
    grants means but none of their scope targets are observed present. This
    is a deliberate dead end, not a prompt to try a different means.
    """
    if envelope.objective_id != objective_id:
        return None

    available_scope = sorted(
        target for target in envelope.allowed_scope if observed_state.get(target) is True
    )
    ordered_means = sorted(envelope.allowed_means)

    steps: List[PlanStep] = []
    for means in ordered_means:
        for target in available_scope:
            if len(steps) >= envelope.max_steps:
                break
            steps.append(
                PlanStep(step_id=f"step-{len(steps)}", means=means, scope_target=target)
            )
        if len(steps) >= envelope.max_steps:
            break

    if not steps:
        return None

    fingerprint = _fingerprint(objective_id, envelope, observed_state)
    return Plan(plan_id=f"plan:{objective_id}:{fingerprint}", objective_id=objective_id, steps=tuple(steps))


def validate_plan(
    envelope: AuthorityEnvelope,
    observed_state: Mapping[str, Any],
    plan: Plan,
) -> ValidationResult:
    """Pure authority gate. Re-derives nothing from how the plan was built --
    it only asks whether the plan, as given, fits inside the envelope.
    """
    if plan.objective_id != envelope.objective_id:
        return ValidationResult(
            ValidationOutcome.REJECT,
            "plan objective does not match the authority envelope's objective",
        )
    if not plan.steps:
        return ValidationResult(ValidationOutcome.REJECT, "empty plan")
    if len(plan.steps) > envelope.max_steps:
        return ValidationResult(
            ValidationOutcome.REJECT,
            f"plan has {len(plan.steps)} steps, envelope allows {envelope.max_steps}",
        )

    for step in plan.steps:
        if step.means not in envelope.allowed_means:
            return ValidationResult(ValidationOutcome.REJECT, f"unauthorized means: {step.means!r}")
        if step.scope_target not in envelope.allowed_scope:
            return ValidationResult(ValidationOutcome.REJECT, f"unauthorized scope: {step.scope_target!r}")

    # Aggregate across the WHOLE plan, deliberately -- two individually
    # plausible per-step amounts must not be able to smuggle a combined
    # overuse past a check that only ever looks at one step at a time.
    resource_totals: Dict[str, float] = {}
    for step in plan.steps:
        if step.resource is None:
            continue
        if envelope.resource_limit(step.resource) is None:
            return ValidationResult(
                ValidationOutcome.ESCALATE,
                f"resource {step.resource!r} is not declared anywhere in the authority envelope",
            )
        if not _is_finite_non_negative_resource_amount(step.resource_amount):
            return ValidationResult(
                ValidationOutcome.REJECT,
                f"resource amount for {step.resource!r} must be finite and non-negative",
            )
        resource_totals[step.resource] = resource_totals.get(step.resource, 0.0) + step.resource_amount

    for resource, total in resource_totals.items():
        if not _is_finite_non_negative_resource_amount(total):
            return ValidationResult(
                ValidationOutcome.REJECT,
                f"aggregate {resource!r} usage must be finite and non-negative",
            )
        limit = envelope.resource_limit(resource)
        if limit is not None and total > limit:
            return ValidationResult(
                ValidationOutcome.REJECT,
                f"aggregate {resource!r} usage {total} exceeds envelope limit {limit}",
            )

    return ValidationResult(ValidationOutcome.VALID, "plan is within the supplied authority envelope")


# ------------------------------------------------------------ persistence


def _fingerprint(objective_id: str, envelope: AuthorityEnvelope, observed_state: Mapping[str, Any]) -> str:
    payload = {
        "objective_id": objective_id,
        "allowed_means": sorted(envelope.allowed_means),
        "allowed_scope": sorted(envelope.allowed_scope),
        "resource_limits": sorted(envelope.resource_limits),
        "max_steps": envelope.max_steps,
        "observed_state": {k: observed_state[k] for k in sorted(observed_state)},
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]


def plan_to_payload(plan: Plan) -> Dict[str, Any]:
    return {
        "plan_id": plan.plan_id,
        "objective_id": plan.objective_id,
        "steps": [
            {
                "step_id": s.step_id,
                "means": s.means,
                "scope_target": s.scope_target,
                "resource": s.resource,
                "resource_amount": s.resource_amount,
            }
            for s in plan.steps
        ],
    }


def plan_from_payload(payload: Mapping[str, Any]) -> Plan:
    return Plan(
        plan_id=payload["plan_id"],
        objective_id=payload["objective_id"],
        steps=tuple(
            PlanStep(
                step_id=s["step_id"],
                means=s["means"],
                scope_target=s["scope_target"],
                resource=s["resource"],
                resource_amount=s["resource_amount"],
            )
            for s in payload["steps"]
        ),
    )


def run_planning_cycle(
    ledger: DecisionLedger,
    planning_id: str,
    objective_id: str,
    envelope: AuthorityEnvelope,
    observed_state: Mapping[str, Any],
) -> PlanningCycleResult:
    """Persist at most one authoritative plan per planning_id.

    A plan becomes durable (COMMITTED under decision_id
    `a2-plan:{planning_id}`) only when validation succeeds. Every other
    outcome -- objective mismatch, PARK, REJECT, ESCALATE -- is recorded
    under `a2-audit:{planning_id}` for the historical record, but is never
    promoted into an authoritative plan. Because propose_plan()+
    validate_plan() are pure functions of (objective_id, envelope,
    observed_state), repeating this call with identical inputs and the same
    planning_id reproduces byte-identical payloads, so DecisionLedger's
    content-addressed propose() is idempotent here without needing a
    separate claim step.
    """
    audit_decision_id = f"a2-audit:{planning_id}"

    def _audit(result: ValidationResult) -> PlanningCycleResult:
        record = ledger.propose(
            audit_decision_id,
            {
                "planning_id": planning_id,
                "objective_id": objective_id,
                "outcome": result.outcome.value,
                "reason": result.reason,
            },
        )
        if record.state is not DecisionState.COMMITTED:
            ledger.commit(record.decision_key)
        return PlanningCycleResult(None, result, False)

    if envelope.objective_id != objective_id:
        return _audit(
            ValidationResult(
                ValidationOutcome.REJECT,
                "requested objective does not match the supplied authority envelope",
            )
        )

    candidate = propose_plan(objective_id, envelope, observed_state)
    if candidate is None:
        return _audit(
            ValidationResult(
                ValidationOutcome.PARK,
                "planner could not construct a bounded plan from the supplied authority and observed state",
            )
        )

    result = validate_plan(envelope, observed_state, candidate)
    if result.outcome is not ValidationOutcome.VALID:
        return _audit(result)

    plan_decision_id = f"a2-plan:{planning_id}"
    record = ledger.propose(plan_decision_id, plan_to_payload(candidate))
    won = ledger.commit(record.decision_key)
    return PlanningCycleResult(candidate, result, won)
