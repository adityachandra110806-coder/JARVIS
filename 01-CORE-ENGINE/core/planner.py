"""DORMANT A0-A5 (JV-MNT-611): reviewed, merged, not activated; not reachable from any live entry point.

A2 -- bounded deterministic planning within an operator-owned authority envelope.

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
from core.plan_safety import PlanBudget, PlanRejected, validate_plan_graph
from core.tool_registry import TOOL_REGISTRY


@dataclass(frozen=True)
class AuthorityEnvelope:
    """Operator-supplied authority in a frozen dataclass. Construction
    snapshots `allowed_means` and `high_risk_means` as `frozenset`.
    `allowed_scope` and `resource_limits` retain the supplied objects.
    """
    objective_id: str
    allowed_means: FrozenSet[str]
    allowed_scope: FrozenSet[str]
    resource_limits: Tuple[Tuple[str, float], ...] = ()
    max_steps: int = 10
    # Operator-declared additions to A2_HIGH_RISK_MEANS. Can only widen the
    # high-risk set that plan_safety's max_high_risk_steps counts, never
    # narrow it (CR-2/F-069).
    high_risk_means: FrozenSet[str] = frozenset()

    def __post_init__(self) -> None:
        # F-019: snapshot caller-owned collections when authority is created.
        object.__setattr__(self, "allowed_means", frozenset(self.allowed_means))
        object.__setattr__(self, "high_risk_means", frozenset(self.high_risk_means))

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


# ------------------------------------------------------ plan_safety policy
#
# CR-2/F-069: every A2 plan must satisfy core.plan_safety's global caps
# before it can be committed or reach a downstream consumer, through ONE
# shared check used by propose_plan(), validate_plan() and (via both)
# run_planning_cycle(). Council's ruling required the high-risk set to be an
# authoritative policy rather than plan_safety's empty default, so it is
# derived here from independently recorded tiers only -- no tier is invented.
# Tier 3 is the only tier this repository treats as never-unattended.
A2_PLAN_BUDGET = PlanBudget()
A2_HIGH_RISK_TIER = 3
A2_HIGH_RISK_MEANS: FrozenSet[str] = frozenset(
    action for action, entry in TOOL_REGISTRY.items()
    if entry.risk_tier is not None and entry.risk_tier >= A2_HIGH_RISK_TIER
)


def _step_cap(envelope: AuthorityEnvelope) -> int:
    """The envelope's step bound, further capped by plan_safety's global
    step and depth caps (a linear plan of n steps has depth n)."""
    return min(envelope.max_steps, A2_PLAN_BUDGET.max_steps, A2_PLAN_BUDGET.max_depth)


def plan_safety_steps(plan: Plan) -> List[Dict[str, Any]]:
    """The graph shape plan_safety checks: each step's `means` as its
    `action`, in plan order, no branch keys -- the same means-as-action,
    linear representation core.coordinator dispatches."""
    return [{"step_id": s.step_id, "action": s.means} for s in plan.steps]


def plan_safety_violation(plan: Plan, envelope: AuthorityEnvelope) -> Optional[str]:
    """None if `plan` satisfies plan_safety's caps under A2's policy, else
    the rejection reason."""
    try:
        validate_plan_graph(
            plan_safety_steps(plan),
            A2_PLAN_BUDGET,
            A2_HIGH_RISK_MEANS | envelope.high_risk_means,
        )
    except PlanRejected as exc:
        return str(exc)
    return None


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

    The step count is also capped by plan_safety's global step and depth
    caps, and a plan that would still violate plan_safety (e.g. too many
    high-risk means) yields None rather than a plan (CR-2/F-069).
    """
    if envelope.objective_id != objective_id:
        return None

    available_scope = sorted(
        target for target in envelope.allowed_scope if observed_state.get(target) is True
    )
    ordered_means = sorted(envelope.allowed_means)

    step_cap = _step_cap(envelope)
    steps: List[PlanStep] = []
    for means in ordered_means:
        for target in available_scope:
            if len(steps) >= step_cap:
                break
            steps.append(
                PlanStep(step_id=f"step-{len(steps)}", means=means, scope_target=target)
            )
        if len(steps) >= step_cap:
            break

    if not steps:
        return None

    fingerprint = _fingerprint(objective_id, envelope, observed_state)
    plan = Plan(plan_id=f"plan:{objective_id}:{fingerprint}", objective_id=objective_id, steps=tuple(steps))
    if plan_safety_violation(plan, envelope) is not None:
        return None
    return plan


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

    violation = plan_safety_violation(plan, envelope)
    if violation is not None:
        return ValidationResult(ValidationOutcome.REJECT, f"plan_safety: {violation}")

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
    # Only when declared, so fingerprints (and so plan_ids already committed
    # under a2-plan:{planning_id}) are unchanged for every existing envelope.
    if envelope.high_risk_means:
        payload["high_risk_means"] = sorted(envelope.high_risk_means)
    # Include plan_safety_step_cap whenever _step_cap(envelope) is below
    # envelope.max_steps, even if available targets yield fewer steps: a plan
    # built under a tighter effective cap must never reuse a plan_id minted
    # under the envelope's own bound (CR-2).
    step_cap = _step_cap(envelope)
    if step_cap < envelope.max_steps:
        payload["plan_safety_step_cap"] = step_cap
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
    candidate_payload = plan_to_payload(candidate)
    # At most one authoritative plan per planning_id. Identical inputs yield a
    # byte-identical payload, so a replay re-finds its own row; but a plan
    # committed under different rules (e.g. before CR-2's plan_safety caps),
    # or by a concurrent caller with different inputs, can differ. Never commit
    # a competing second plan -- escalate instead.
    #
    # commit_exclusive() makes the conflict check and the commit one atomic,
    # durable statement (set-1 independent review, SS208): a separate check
    # then commit let two concurrent callers both commit. propose() and the
    # commit each stay individually durable, as the A2 crash tests require.
    record = ledger.propose(plan_decision_id, candidate_payload)
    won = ledger.commit_exclusive(record.decision_key)
    if not won:
        current = ledger.lookup_by_key(record.decision_key)
        if current is None or current.state is not DecisionState.COMMITTED:
            winner = next(
                (r.decision_key for r in ledger.reconstruct()
                 if r.decision_id == plan_decision_id
                 and r.state is DecisionState.COMMITTED),
                "unknown",
            )
            return _audit(
                ValidationResult(
                    ValidationOutcome.ESCALATE,
                    f"a different plan is already committed under {plan_decision_id!r} "
                    f"({winner}); refusing to commit a second "
                    f"authoritative plan -- operator must resolve",
                )
            )
    return PlanningCycleResult(candidate, result, won)
