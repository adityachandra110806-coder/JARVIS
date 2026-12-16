"""DORMANT A0-A5 (JV-MNT-611): reviewed, merged, not activated; not reachable from any live entry point.

Coordinator -- the bounded, one-shot runtime component that sequences
A1 -> A5 -> A2 -> occupancy CAS -> handoff publication, accepted by this
repository's M5/M6/M6.5/M6.6 architecture-design campaign. This module
implements exactly the frozen scope those gates authorized:

    Trigger -> A1 read (via A5) -> A5 PROCEED -> A2 Plan -> translate to
    dispatchable steps -> atomic occupancy CAS (available -> active) +
    handoff snapshot publication -> EXIT.

Central invariants this module exists to preserve
-----------------------------------------------------
  * A1 (core.objective_selector) remains the sole authorization
    authority. This module never writes to DecisionLedger's a1-claim
    row, never calls DecisionLedger.propose()/commit() on that key --
    it only ever reads A1's claim indirectly, through A5's existing,
    unmodified `evaluate_cycle()`.
  * A5 (core.a5_gate) remains a gate, never an authority. Its result is
    used once, to decide whether this cycle may proceed -- it is never
    cached as durable "this objective is authorized" state, and a
    PROCEED verdict at coordinator time does NOT authorize dispatch at
    some later, independently-invoked `/route` consumption time,
    because arbitrary time may pass between publication and
    consumption. `read_handoff()` below performs NO authorization
    check of any kind -- the `/route` consumer MUST call
    `core.a5_gate.evaluate_cycle()` fresh, again, immediately before
    dispatch. This module cannot enforce that on its caller; it only
    avoids ever implying the opposite (see `read_handoff()`'s
    docstring and `~/.claude/skills/route/SKILL.md`'s "External
    coordinator handoff" section).
  * Occupancy (this module's own resource, on the existing, unmodified
    `core.campaign_state.CampaignStateStore`) answers exactly one
    question -- "is objective_id X currently occupied by a
    coordinator-published mission?" -- and NEVER "is X authorized?".
    Durable states are exactly `AVAILABLE` and `ACTIVE`; the literal
    string "terminal" is never used as a state value, because
    `CampaignStateStore.transition()`'s own WHERE clause hardcodes
    `state != 'terminal'` as a permanent, unreversible guard (verified
    directly in `core/campaign_state.py`) -- using it here would
    permanently brick that objective's occupancy forever. Release
    (`release_occupancy()`) is an ACT (a transition back to
    `AVAILABLE`), never a third durable state.
  * mission_id remains operational-correlation-only. It is generated
    via `core.identity.new_id(EntityType.MISSION)` -- the exact scheme
    `core/route_entrypoint.py` already validates against
    (`IdMode.STRICT`) -- no new identity scheme is introduced, and
    nothing here or downstream treats its value as an authorization
    input.
  * The coordinator NEVER calls `core.route_entrypoint`, never
    constructs a `core.mission_runner.MissionRunner`, never performs
    interactive approval, and does not loop, poll, or wait after
    publishing its handoff -- `run_coordinator_cycle()` returns once,
    synchronously. That is the entire lifecycle.

What this module does NOT do
-------------------------------
It does not walk Plan steps, dispatch to `route_entrypoint.py`, perform
Tier-3 interactive approval, or monitor execution -- all of that
remains exactly where it already is: `/route` (the skill) ->
`core/route_entrypoint.py` -> `core/mission_runner.py`. This module's
job ends at publishing a handoff snapshot. `read_handoff()` and
`release_occupancy()` exist only because something must read and later
release the same durable resource this module writes -- neither
dispatches, neither validates plan-graph safety, and neither performs
the A5 revalidation the consuming `/route` workflow is separately
required to do.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import Any, Dict, List, Mapping, Optional, Tuple

from core.a5_gate import A5GateResult, A5GateVerdict, evaluate_cycle
from core.campaign_state import CampaignStateStore
from core.decision_ledger import DecisionLedger
from core.identity import EntityType, new_id
from core.planner import AuthorityEnvelope, Plan, ValidationOutcome, run_planning_cycle

#: Occupancy's only two durable states. Never "terminal" -- see module
#: docstring. Never a third "released" value -- release is a transition
#: back to AVAILABLE, not a state of its own.
AVAILABLE = "available"
ACTIVE = "active"


def resource_key_for(objective_id: str) -> str:
    """Same per-consumer key-namespace convention already established by
    `core.eligibility_streak.resource_key_for()` and
    `core.campaign_registration.resource_key_for()` on this identical,
    shared `CampaignStateStore` -- a distinct prefix, not a new store."""
    return f"a5-coordinator-occupancy:{objective_id}"


class CoordinatorOutcome(str, Enum):
    #: A5 did not PROCEED this cycle (UNAUTHORIZED, WITHHELD, or
    #: STOPPED). No plan was attempted, no occupancy was touched.
    NOT_PROCEED = "not_proceed"
    #: A5 PROCEEDed, but A2 could not produce a validated Plan this
    #: cycle. No occupancy was touched.
    NO_PLAN = "no_plan"
    #: A5 PROCEEDed and A2 produced a Plan, but another mission is
    #: already occupying this objective_id -- this mission was NOT
    #: published. This is an operational outcome, not an authorization
    #: denial: the A5 PROCEED verdict above was genuine and correct: it
    #: simply lost a race for the occupancy resource.
    OCCUPIED = "occupied"
    #: Success: a handoff snapshot was durably published under an
    #: atomically-won occupancy transition.
    PUBLISHED = "published"


@dataclass(frozen=True)
class CoordinatorResult:
    outcome: CoordinatorOutcome
    objective_id: str
    mission_id: Optional[str]
    reason: str
    a5_result: Optional[A5GateResult] = None


@dataclass(frozen=True)
class HandoffSnapshot:
    """Deeply immutable. `frozen=True` alone only blocks attribute
    *reassignment* (`snapshot.steps = x`) -- it says nothing about the
    *contents* of a mutable field. `steps` is therefore a `tuple` (no
    `.append()`/`.pop()`, unlike a `list`) of `MappingProxyType` views
    (no `__setitem__`, unlike a `dict`) over each step's data, so
    `snapshot.steps[0]["action"] = "x"` and `snapshot.steps.append(...)`
    both raise `TypeError` rather than silently succeeding. This closes
    a real gap: even though no code path in this module currently reads
    a `HandoffSnapshot` and writes a mutated copy back via
    `transition()`, nothing about a plain `List[Dict]` field would have
    stopped a future caller from doing so and mistaking the mutation for
    a persisted update -- `CampaignStateStore.read()` returns fresh,
    independently-parsed objects on every call (verified: no shared
    reference exists between two `read()` calls), so mutating one
    caller's copy was already harmless to *other readers*, but nothing
    previously prevented the mutation itself.

    A consumer needing a plain, mutable, JSON-serializable dict for one
    step (e.g. to build a `route_entrypoint.py` payload) should call
    `dict(step)` -- `MappingProxyType` supports this trivially and the
    result is a normal, independent `dict` with no further restriction.
    """
    objective_id: str
    mission_id: str
    plan_id: Optional[str]
    steps: Tuple[Mapping[str, Any], ...]


class MalformedHandoff(ValueError):
    """Raised by `read_handoff()` when an occupancy row is ACTIVE but its
    payload is not a well-formed handoff snapshot. Fail closed: never
    guess at, repair, or partially trust a malformed handoff."""


# --------------------------------------------------------------- translate


def translate_plan_to_steps(plan: Plan) -> List[Dict[str, Any]]:
    """The Plan -> dispatchable-step-list translation this campaign's
    M6/M6.6 design gates left explicitly open pending implementation.
    Grounded entirely in `core/planner.py`'s and `core/mission_runner.py`'s
    own documented field semantics -- no field is invented here.

    Populated, and why:

      step_id      <- PlanStep.step_id, unchanged -- both modules already
                       use this as a step identity.
      action       <- PlanStep.means, unchanged. `AuthorityEnvelope` is
                       operator-supplied (core/planner.py's own module
                       docstring); an operator who wants
                       coordinator-originated missions to dispatch real
                       actions populates `allowed_means` with real
                       `action` values. That correspondence is an
                       operator convention this module relies on, not a
                       lookup table it must invent or maintain.
      write_paths  <- [PlanStep.scope_target], so `ScopeGuard` actually
                       sees and can refuse the target this step names.
                       `core/mission_runner.py`'s own docstring: this
                       field is "orchestrator-level: paths the step
                       will write, each passed through
                       ScopeGuard.check_path()".
      args         <- {"scope_target", "resource", "resource_amount"},
                       carried through as dispatcher-usable context
                       only (`core/codex_cli_dispatcher.py` builds its
                       prompt from `action` + `args`) -- not a safety
                       gate field.
      description  <- synthesized, human-readable only; `Step`'s own
                       docstring: "NOT checked; any JSON-serializable
                       shape flows through".

    Deliberately omitted, and why each omission is a safe default
    rather than an oversight -- every one is `core/mission_runner.py`'s
    own documented fail-closed behavior for an absent field, not a
    policy invented here:

      risk_tier              -- PlanStep carries no risk classification.
                                 Absent means `UNDECLARED_RISK_TIER == 3`,
                                 the highest band -- every
                                 coordinator-originated step is Tier-3
                                 (human-approval-gated) unless a future,
                                 separately-designed mechanism supplies a
                                 lower, evidenced tier.
      side_effect_free         -- absent means False: NOT treated as
                                 safe-to-repeat. Correct default: this
                                 module has no evidence a step is
                                 idempotent-safe.
      service                  -- absent means the step is routed to
                                 `CodexCliDispatcher`, never
                                 `RecoveryExecutor`. `PlanStep` has no
                                 recovery-service concept, so
                                 coordinator-originated steps correctly
                                 never enter the separate recovery
                                 authorization/blast-radius subsystem
                                 this campaign never touched.
      on_success/on_failure/   -- `Plan.steps` is a flat, non-branching
      next                        tuple. Omitting all three branch keys
                                 makes every step fall through to the
                                 next index by default
                                 (`core/plan_safety.py`'s own reachability
                                 logic), producing a trivially acyclic,
                                 fully-reachable, linear graph --
                                 `validate_plan_graph()` accepts this by
                                 construction; no branch-graph invention
                                 is required.
      verifier, dependencies_  -- read-only-probe / recovery-step-only
      healthy                     concepts `PlanStep` has no analogue
                                 for; both fail closed to
                                 absent/unhealthy per `Step`'s own
                                 docstring.

    `resource`/`resource_amount` are NOT translated into any dispatch
    field beyond `args` (diagnostic only) -- their entire safety
    purpose (aggregate resource-budget enforcement) is already fully
    discharged by `core.planner.validate_plan()` before A2 ever commits
    the plan. Re-encoding them as a dispatch-time gate would duplicate,
    not strengthen, an existing check.
    """
    steps: List[Dict[str, Any]] = []
    for s in plan.steps:
        steps.append({
            "step_id": s.step_id,
            "action": s.means,
            "description": f"means={s.means} scope_target={s.scope_target}",
            "write_paths": [s.scope_target],
            "args": {
                "scope_target": s.scope_target,
                "resource": s.resource,
                "resource_amount": s.resource_amount,
            },
        })
    return steps


# ------------------------------------------------------------- coordinator


def run_coordinator_cycle(
    ledger: DecisionLedger,
    cs: CampaignStateStore,
    objective_id: str,
    objectives_path: str,
    envelope: AuthorityEnvelope,
    observed_state: Mapping[str, Any],
) -> CoordinatorResult:
    """One bounded coordinator cycle for one objective_id. Synchronous
    and one-shot: performs no loop, no wait, no dispatch, and returns
    exactly once. Structurally cannot call `route_entrypoint` or
    construct a `MissionRunner` -- neither is imported by this module.

    Every A1/A5/A2 interaction is fresh: `evaluate_cycle()` re-derives
    A1's claim and A5's eligibility from durable state on every call
    (no caching, per `core/a5_gate.py`), and `run_planning_cycle()` is
    a pure function of its inputs (no caching, per
    `core/planner.py`).
    """
    a5_result = evaluate_cycle(ledger, cs, objective_id, objectives_path)
    if a5_result.verdict is not A5GateVerdict.PROCEED:
        return CoordinatorResult(
            CoordinatorOutcome.NOT_PROCEED, objective_id, None,
            reason=f"A5 did not PROCEED: {a5_result.verdict.value} -- {a5_result.reason}",
            a5_result=a5_result,
        )

    mission_id = new_id(EntityType.MISSION)
    # planning_id is operational-correlation only, exactly like
    # mission_id -- no separate identity scheme is needed, so the same
    # freshly generated id is reused for both.
    planning_id = mission_id

    cycle_result = run_planning_cycle(ledger, planning_id, objective_id, envelope, observed_state)
    if cycle_result.plan is None or cycle_result.validation.outcome is not ValidationOutcome.VALID:
        return CoordinatorResult(
            CoordinatorOutcome.NO_PLAN, objective_id, None,
            reason=(
                f"A2 did not produce a valid plan: "
                f"{cycle_result.validation.outcome.value} -- {cycle_result.validation.reason}"
            ),
            a5_result=a5_result,
        )

    steps = translate_plan_to_steps(cycle_result.plan)
    handoff_payload = {
        "mission_id": mission_id,
        "plan_id": cycle_result.plan.plan_id,
        "steps": steps,
    }

    resource_key = resource_key_for(objective_id)

    # Atomic occupancy acquisition + handoff publication: mission
    # creation and occupancy CAS are the SAME write (Section 6's
    # split-write-hazard requirement) -- only the transition() call
    # below ever writes state=ACTIVE, and it always writes the handoff
    # payload in that identical statement. create() below only ever
    # bootstraps a not-yet-existing resource to AVAILABLE with an
    # empty payload -- it never writes ACTIVE and never carries a
    # handoff, so there is no window in which occupancy is ACTIVE
    # without a valid, matching handoff.
    while True:
        row = cs.read(resource_key)
        if row is None:
            created_generation = cs.create(resource_key, AVAILABLE, {})
            if created_generation is None:
                # Lost the create race to a concurrent writer -- re-read.
                continue
            expected_generation = created_generation
        else:
            if row.state != AVAILABLE:
                return CoordinatorResult(
                    CoordinatorOutcome.OCCUPIED, objective_id, mission_id,
                    reason=(
                        f"objective_id={objective_id!r} already has an active "
                        f"occupancy; this mission was not published"
                    ),
                    a5_result=a5_result,
                )
            expected_generation = row.generation

        won = cs.transition(resource_key, expected_generation, AVAILABLE, ACTIVE, handoff_payload)
        if won is not None:
            return CoordinatorResult(
                CoordinatorOutcome.PUBLISHED, objective_id, mission_id,
                reason="handoff durably published; coordinator exits",
                a5_result=a5_result,
            )

        # CAS lost -- re-read to diagnose (per CampaignStateStore.transition()'s
        # own contract: a None return is indistinguishable between stale
        # generation and a concurrent winner without a fresh read).
        latest = cs.read(resource_key)
        if latest is not None and latest.state == ACTIVE:
            return CoordinatorResult(
                CoordinatorOutcome.OCCUPIED, objective_id, mission_id,
                reason=(
                    f"objective_id={objective_id!r} already has an active "
                    f"occupancy (lost concurrent race); this mission was not published"
                ),
                a5_result=a5_result,
            )
        # Otherwise (stale generation from a benign concurrent no-op read):
        # loop back and retry from a fresh read.


# ------------------------------------------------------------- handoff API


def read_handoff(cs: CampaignStateStore, objective_id: str) -> Optional[HandoffSnapshot]:
    """Read-only, for `/route`'s external-handoff branch. Returns None if
    objective_id is not currently occupied (no mission to consume).
    Raises `MalformedHandoff` if occupied but the payload is not
    well-formed -- fail closed, never guess at a malformed handoff.

    This function performs NO authorization check and NO plan-safety
    check, and must never be treated as performing either. It answers
    only "what mission, if any, is currently published for this
    objective_id". The caller MUST separately call
    `core.a5_gate.evaluate_cycle()` fresh and
    `core.plan_safety.validate_plan_graph()` before any dispatch -- see
    `~/.claude/skills/route/SKILL.md`'s "External coordinator handoff"
    section, which documents this as mandatory.
    """
    row = cs.read(resource_key_for(objective_id))
    if row is None or row.state != ACTIVE:
        return None
    payload = row.payload
    mission_id = payload.get("mission_id")
    steps = payload.get("steps")
    if not isinstance(mission_id, str) or not mission_id:
        raise MalformedHandoff(
            f"objective_id={objective_id!r}: missing or invalid mission_id in occupancy payload"
        )
    if not isinstance(steps, list) or not steps:
        raise MalformedHandoff(
            f"objective_id={objective_id!r}: missing or empty steps in occupancy payload"
        )
    for i, step in enumerate(steps):
        if not isinstance(step, dict):
            raise MalformedHandoff(f"objective_id={objective_id!r}: step {i} is not an object")
    return HandoffSnapshot(
        objective_id=objective_id,
        mission_id=mission_id,
        plan_id=payload.get("plan_id"),
        # Immutable by construction -- see HandoffSnapshot's own docstring.
        # `payload` (and therefore `steps`) is already a fresh, independently
        # -parsed object from this call's own `cs.read()` (see
        # `core/campaign_state.py`'s `read()`), so wrapping it here adds no
        # new copy, only the read-only view.
        steps=tuple(MappingProxyType(step) for step in steps),
    )


def release_occupancy(cs: CampaignStateStore, objective_id: str) -> bool:
    """The ONLY sanctioned way to return an objective_id's occupancy to
    AVAILABLE. Always operator-initiated -- there is no automatic,
    timeout-driven, or heartbeat-driven release anywhere in this
    module, by design (see module docstring; this is a deliberate,
    permanent exercise of A5_CONTRACT.md Section 27's "name the gap,
    don't invent a fix" allowance, not an oversight).

    Returns True iff this call performed the release; False if the
    resource was already AVAILABLE, or does not exist yet. Never writes
    a third state. Single-attempt: on a lost CAS race the caller may
    simply retry the same operator action.
    """
    resource_key = resource_key_for(objective_id)
    row = cs.read(resource_key)
    if row is None or row.state != ACTIVE:
        return False
    won = cs.transition(resource_key, row.generation, ACTIVE, AVAILABLE, {})
    return won is not None


def _main(argv: Optional[List[str]] = None) -> int:
    """Smallest necessary operator interface for `release_occupancy()`,
    following this repository's established `python -m core.<module>`
    CLI convention (see `core/bootstrap.py`). Not a service: one
    invocation, one release attempt, one exit.

        python -m core.coordinator release <objective_id> <campaign_state_db_path>
    """
    import sys

    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 3 or argv[0] != "release":
        print("usage: python -m core.coordinator release <objective_id> <campaign_state_db_path>")
        return 2
    _, objective_id, db_path = argv
    cs = CampaignStateStore(db_path)
    try:
        released = release_occupancy(cs, objective_id)
    finally:
        cs.close()
    print(f"released={released} objective_id={objective_id!r}")
    return 0 if released else 1


if __name__ == "__main__":
    raise SystemExit(_main())
