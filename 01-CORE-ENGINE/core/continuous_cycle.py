"""DORMANT A0-A5 (JV-MNT-611): reviewed, merged, not activated; not reachable from any live entry point.

A5 §6 continuous-cycle driver.

Authorization
-------------
A5 §6 Continuous-Cycle Driver: IMPLEMENTATION AUTHORIZED.
A5 overall: PARTIALLY AUTHORIZED -- §6 ONLY.
A5 implementation: AUTHORIZED FOR §6 ONLY.

This module does not authorize, and must never be read as authorizing,
AUTHORITY-stage redesign, PLANNER-OUTCOME mapping, the event-class
taxonomy, recovery-admission persistence, F2 resolution beyond this
module's own implementation obligations, M8, or full A5 activation. See
HANDOVER.md and campaigns/A5-continuous-cycle/ for the full governance
record this module implements, in particular
campaigns/A5-continuous-cycle/G0-execution-ownership.md (the reviewed
architecture) and G1-review-execution-ownership.md (its independent
adversarial review: PASS WITH DISCLOSED GAPS, 130 real threaded trials,
zero failures across the five named attack classes).

Architecture -- no new execution-ownership primitive
------------------------------------------------------
Three prior designs (campaigns/A5-continuous-cycle/G0-design.md through
G0-design-v3.md) tried to synchronize two independently-minted mission
identities by placing a `core.campaign_state.CampaignStateStore
.transition()` self-transition immediately before AUTHORITY or EXECUTE.
Both were empirically disqualified: a point-in-time CAS check cannot
protect the duration of an occupancy-uncoupled call that follows it
(G1-review.md through G1-review-v3.md). That pattern is PERMANENTLY
DISQUALIFIED and is not revived here under any name.

This module introduces NO new ownership table, mutex, lease, heartbeat,
or timeout-based ownership system. It is a repeated caller of two
already-frozen, already-independently-reviewed functions:

  1. `core.coordinator.run_coordinator_cycle()` -- AUTHORITY (A2 planning)
     and atomic occupancy-acquisition + mission-identity publication in a
     SINGLE SQL write (M7-ratified, unmodified by this module). A losing
     concurrent caller's `DecisionLedger` commit is orphaned-but-honest
     history, exactly matching `core.campaign_registration.py`'s own
     already-reviewed precedent for that class of outcome -- never
     discarded, never treated as executable authority.
  2. `core.route_entrypoint.run_one_step()` -- the identical single
     `MissionRunner`-construction/execution call `/route` itself uses
     (unmodified by this module). Cross-runner EXECUTE-level collision
     (this driver vs. a concurrent human-driven `/route` session
     consuming the same published handoff) is arbitrated by the existing,
     frozen `core.idempotency.IdempotencyLedger.claim()` -- not by
     anything in this module.

What this module explicitly does NOT do
------------------------------------------
  - does not own or create any `CampaignStateStore` resource key of its
    own -- occupancy remains exactly `core.coordinator`'s resource
  - does not release occupancy automatically, ever, on any schedule, on
    any timeout, or on mission completion -- release remains strictly
    operator-initiated, per `core.coordinator.release_occupancy()`'s own
    docstring (unchanged; not called anywhere in this module)
  - does not modify `core.coordinator`, `core.route_entrypoint`,
    `core.mission_runner`, `core.idempotency`'s `claim()`/`complete()`/
    `fail()` semantics, `core.a5_gate`, `core.autonomy`, or
    `core.plan_safety`
  - does not supply an approver -- Tier-3 steps fail closed exactly as
    `core.mission_runner.MissionRunner`'s GATE 4 already enforces
    ("no approver configured; absence is not consent"). Coordinator-
    originated steps are Tier-3 by `core.mission_runner._risk_tier()`'s
    own documented default (`core.coordinator.translate_plan_to_steps()`
    never sets `risk_tier`), so this driver cannot and does not attempt
    truly unattended Tier-3 execution. This is an intentional safety
    invariant (canonical Part 5.6, cited in `core/autonomy.py`), not a
    defect this module works around.
  - does not engage `infrastructure/guards.py`'s `RecoveryGuard` --
    `core.coordinator.translate_plan_to_steps()` never sets `service`, so
    coordinator-originated steps never reach `RecoveryExecutor` (verified,
    not assumed -- see IMPLEMENTATION-RECORD.md)

Stop conditions
----------------
Only the conditions already named in this campaign's own design record
(campaigns/A5-continuous-cycle/G0-design-v2.md §2, corrected
`stop_condition_reached()` list) are treated as terminal for the loop:
kill switch / preflight refusal, an `core.a5_gate.A5GateVerdict.STOPPED`
verdict (Section 26), a malformed handoff, and `max_cycles` exhaustion
(operator-configured; this module invents no default number). Also
terminal (F-041, `campaigns/A5-advancement/G0-design-F041.md` §4.2): a
per-step `core.a5_gate.peek_eligibility()` call inside the step-dispatch
loop returning `INELIGIBLE`, which produces `CycleOutcome.STOPPED` even
though neither of the two `evaluate_cycle()`-based checks above returned
`A5GateVerdict.STOPPED` for that cycle.
Also terminal since JV-REL-2243 / JV-REL-2263 (COUNCIL-fix1215-w3 item 15,
w6a item 34; record `campaigns/A5-continuous-cycle/CHANGE-RECORD-fix1215-REL-2243.md`):
`CycleOutcome.HALTED` (a fresh kill-switch read after an uncertain, legacy
or non-dispatched worker result found it tripped or unreadable) and
`CycleOutcome.WITHHELD_AT_EXECUTE_RECHECK` (unresolved at the execute
recheck or under F-108 supervision; no successor cycle starts).
At AUTHORITY time (`run_coordinator_cycle()`, i.e. `CycleOutcome.NOT_PROCEED`),
`A5GateVerdict.UNAUTHORIZED` and `WITHHELD` are NOT treated as terminal --
per `core.a5_gate`'s own docstrings, both mean only "nothing this cycle,"
not Section 26 revocation -- so the loop simply produces nothing that
cycle and tries again next cycle, bounded by `max_cycles` like any other
non-terminal cycle. `A5_CONTRACT.md` §26's "undefined event" and
"campaign completion" stop conditions remain unmapped to any existing
signal (named, not resolved, by G0-design-v2.md §2 and carried forward
unchanged here) -- this module does not invent a mapping for either.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, Iterable, Mapping, Optional, Tuple

from core.a5_gate import A5GateVerdict, evaluate_cycle, peek_eligibility
from core.campaign_state import CampaignStateStore
from core.coordinator import (
    CoordinatorOutcome,
    CoordinatorResult,
    MalformedHandoff,
    read_handoff,
    run_coordinator_cycle,
)
from core.decision_ledger import DecisionLedger
from core.eligibility_streak import ELIGIBLE, INELIGIBLE
from core.planner import AuthorityEnvelope
from core.plan_safety import PlanBudget, PlanRejected, validate_plan_graph
from core.f108_supervision import supervise
from core.route_entrypoint import run_one_step  # legacy test injection seam


class CycleOutcome(str, Enum):
    #: Kill switch / other blocker: `Runtime.preflight()` returned
    #: `go=False`, checked before any AUTHORITY work is attempted this
    #: cycle -- mirrors `/route` SKILL.md §0.3's own "early preflight,
    #: before any planning effort is spent" discipline. Also used when a
    #: mid-mission `run_one_step()` call's OWN internal top-of-function
    #: preflight check (re-evaluated fresh on every call) refuses --
    #: `result["dispatched"] is False`. Either way, TERMINAL for the
    #: whole loop.
    #:
    #: A DIFFERENT, narrower case -- the kill switch tripping in the
    #: instant between a passed preflight check and
    #: `MissionRunner.run_step()`'s own GATE 1 (`kill_switch
    #: .assert_running()`). Dispatch now runs through `supervise()` in the
    #: F-108 worker, so that `SystemHalted` is raised in the WORKER, not
    #: here: the worker converts it into a legacy result carrying
    #: `"halted": True`, and the supervisor may report it to this module
    #: only as `uncertain` (no containment verifier) or as that legacy
    #: result. No caller read `halted` (JV-REL-2243). This module therefore
    #: re-reads the kill switch itself after every uncertain, legacy or
    #: otherwise non-dispatched worker result and returns HALTED (below)
    #: when it is tripped or unreadable. A `SystemHalted` raised in THIS
    #: process (e.g. via the legacy `run_one_step` test seam) is still not
    #: caught and propagates out of both public functions. Full
    #: worker-to-CLI HALTED propagation is tracked under F-093 O2 v3.
    PREFLIGHT_REFUSED = "preflight_refused"
    #: JV-REL-2243 (COUNCIL-fix1215-w3 item 15, option a): after an
    #: uncertain, legacy or otherwise non-dispatched worker result, a fresh
    #: kill-switch read reported HALTED, or the switch could not be read
    #: (fail closed). TERMINAL for the whole loop.
    HALTED = "halted"
    #: `run_coordinator_cycle()` returned NOT_PROCEED with a non-STOPPED
    #: A5 verdict (UNAUTHORIZED or WITHHELD) -- nothing this cycle, not
    #: terminal.
    NOT_PROCEED = "not_proceed"
    #: A Section 26 stop condition: either `run_coordinator_cycle()`'s own
    #: A5 check, or the mandatory fresh pre-dispatch recheck, returned
    #: `A5GateVerdict.STOPPED`, or a per-step `peek_eligibility()` returned
    #: `INELIGIBLE`. TERMINAL for the whole loop.
    STOPPED = "stopped"
    #: `run_coordinator_cycle()` returned NO_PLAN -- A5 PROCEEDed but A2
    #: produced no valid plan this cycle. Nothing this cycle, not
    #: terminal.
    NO_PLAN = "no_plan"
    #: PUBLISHED or OCCUPIED was returned, but occupancy had already been
    #: released again (by an operator, or by this same objective's mission
    #: finishing) by the time this cycle read the handoff. Benign,
    #: nothing to consume, not terminal.
    OCCUPANCY_RELEASED_BEFORE_READ = "occupancy_released_before_read"
    #: The occupancy row was ACTIVE but its payload was not a well-formed
    #: handoff (`core.coordinator.MalformedHandoff`). Fail closed: never
    #: guessed at or partially trusted. TERMINAL -- this indicates
    #: anomalous durable state, not a condition this loop should paper
    #: over by continuing.
    MALFORMED_HANDOFF = "malformed_handoff"
    #: The mandatory fresh `evaluate_cycle()` recheck performed
    #: immediately before dispatch (SKILL.md §2A step 3, applied
    #: identically here) did not return PROCEED, and was not itself
    #: STOPPED either (i.e. WITHHELD, or UNAUTHORIZED in the vanishingly
    #: unlikely event the A1 claim itself disappeared between cycles).
    #: In that pre-loop case, nothing is dispatched. Also used when a
    #: per-step `peek_eligibility()` returns UNKNOWN, possibly after partial
    #: dispatch; `step_results` retains the steps already dispatched.
    #: Occupancy is left untouched -- release
    #: remains the operator's decision, exactly as SKILL.md §2A specifies.
    #: Also used when F-108 supervision of a dispatched step stays
    #: unresolved (`uncertain`, or `escalated` with an attempt id) while the
    #: kill switch reads clear.
    #: TERMINAL for the outer loop (JV-REL-2243 / JV-REL-2263,
    #: COUNCIL-fix1215-w3 item 15 and w6a item 34): an unresolved state is
    #: never retried by starting a successor cycle; resuming is an
    #: operator decision.
    WITHHELD_AT_EXECUTE_RECHECK = "withheld_at_execute_recheck"
    #: The active handoff's steps failed
    #: `core.plan_safety.validate_plan_graph()`. Nothing is dispatched.
    #: Not terminal -- the next cycle will observe the same still-active,
    #: still-invalid handoff and reject it again, spinning harmlessly
    #: (no execution) until an operator releases occupancy. Named, not
    #: solved: this module does not invent a backoff or a rejection-memo
    #: mechanism for this case.
    PLAN_REJECTED = "plan_rejected"
    #: One or more steps of the active handoff were walked through
    #: `core.route_entrypoint.run_one_step()` to the end of their
    #: `next_index()` chain (successfully, or via a real gate refusal --
    #: DENIED/BLOCKED/ESCALATED are legitimate step outcomes, not process
    #: failures, exactly as `route_entrypoint.py` itself documents). Not
    #: terminal for the loop; the next cycle proceeds normally.
    CONSUMED = "consumed"


@dataclass(frozen=True)
class CycleResult:
    outcome: CycleOutcome
    objective_id: str
    mission_id: Optional[str]
    reason: str
    coordinator_result: Optional[CoordinatorResult] = None
    #: Each entry is one `core.route_entrypoint.run_one_step()` return
    #: value, in dispatch order, when `outcome` is CONSUMED or a
    #: mid-mission PREFLIGHT_REFUSED, STOPPED, or WITHHELD_AT_EXECUTE_RECHECK.
    #: An entry is appended for every `run_one_step()` call made, including
    #: one whose own return has `dispatched=False` (PREFLIGHT_REFUSED can
    #: therefore carry a single non-empty entry for the refused call
    #: itself) -- empty only when no `run_one_step()` call was made at all
    #: (e.g. eligibility revoked/unresolved before the loop's first
    #: iteration, or before the loop is ever reached).
    step_results: Tuple[Dict[str, Any], ...] = ()


#: Terminal outcomes -- see each CycleOutcome member's own docstring for
#: why each one is (or is not) in this set.
_TERMINAL_OUTCOMES = frozenset({
    CycleOutcome.PREFLIGHT_REFUSED,
    CycleOutcome.HALTED,
    CycleOutcome.STOPPED,
    CycleOutcome.MALFORMED_HANDOFF,
    CycleOutcome.WITHHELD_AT_EXECUTE_RECHECK,
})


def _kill_switch_halted(rt: Any) -> Tuple[bool, str]:
    """Fresh kill-switch read, fail closed: any error reading it counts as
    halted (JV-REL-2243)."""
    try:
        status = rt.kill_switch.status()
        halted = status.halted
        detail = getattr(status, "detail", "")
    except Exception as exc:  # unreadable switch == halted
        return True, f"kill switch unreadable: {type(exc).__name__}: {exc}"
    if halted is not False:
        return True, f"kill switch halted: {detail}"
    return False, "kill switch clear"


@dataclass(frozen=True)
class ContinuousCycleReport:
    objective_id: str
    cycles: Tuple[CycleResult, ...]
    #: True iff the loop ended because a cycle's own outcome was terminal
    #: (see `_TERMINAL_OUTCOMES`) -- False if it ended only because
    #: `max_cycles` was reached with no terminal cycle among them.
    stopped: bool
    stop_reason: str


def run_one_continuous_cycle(
    rt: Any,
    ledger: DecisionLedger,
    cs: CampaignStateStore,
    objective_id: str,
    objectives_path: str,
    envelope: AuthorityEnvelope,
    observed_state: Mapping[str, Any],
    *,
    dispatcher_config: Optional[Dict[str, Any]] = None,
    recovery_config: Optional[Dict[str, Any]] = None,
    plan_budget: Optional[PlanBudget] = None,
    high_risk_actions: Iterable[str],
) -> CycleResult:
    """One bounded continuous-cycle iteration for one objective_id.

    Synchronous, one-shot per call -- exactly like `run_coordinator_cycle()`
    itself, which this function calls at most once. Never loops, never
    waits, never retries internally; `run_continuous_cycle()` below is the
    only thing in this module that repeats this call.

    Sequence:
      1. `rt.preflight()` -- checked before any AUTHORITY work, mirroring
         `/route` SKILL.md §0.3.
      2. `run_coordinator_cycle()` -- AUTHORITY + atomic occupancy/
         mission-identity publication (unmodified, M7-ratified).
      3. On PUBLISHED or OCCUPIED (an active handoff exists for this
         objective_id, whether just published by this call or already
         held by any other caller -- this function does not, and cannot,
         distinguish "my own earlier cycle" from "a concurrent external
         producer": occupancy answers only "is X currently occupied",
         never "by what", per `core.coordinator`'s own module docstring):
         read the handoff, mandatorily fresh-recheck eligibility
         immediately before dispatch (SKILL.md §2A step 3), validate the
         plan graph (SKILL.md §3), then walk it via
         `core.route_entrypoint.run_one_step()` + `next_index()` exactly
         as `/route` §4 does -- minus interactive Tier-3 approval, which
         no background process can obtain; a Tier-3 step fails closed
         exactly as `MissionRunner` already enforces.
    """
    preflight = rt.preflight()
    if not preflight.get("go"):
        return CycleResult(
            CycleOutcome.PREFLIGHT_REFUSED, objective_id, None,
            reason=f"preflight refused before AUTHORITY: {preflight.get('blockers')}",
        )

    coordinator_result = run_coordinator_cycle(
        ledger, cs, objective_id, objectives_path, envelope, observed_state,
    )

    if coordinator_result.outcome is CoordinatorOutcome.NOT_PROCEED:
        a5_result = coordinator_result.a5_result
        if a5_result is not None and a5_result.verdict is A5GateVerdict.STOPPED:
            return CycleResult(
                CycleOutcome.STOPPED, objective_id, None,
                reason=coordinator_result.reason, coordinator_result=coordinator_result,
            )
        return CycleResult(
            CycleOutcome.NOT_PROCEED, objective_id, None,
            reason=coordinator_result.reason, coordinator_result=coordinator_result,
        )

    if coordinator_result.outcome is CoordinatorOutcome.NO_PLAN:
        return CycleResult(
            CycleOutcome.NO_PLAN, objective_id, None,
            reason=coordinator_result.reason, coordinator_result=coordinator_result,
        )

    # PUBLISHED or OCCUPIED -- consume whatever is currently active.
    return _consume_active_handoff(
        rt, ledger, cs, objective_id, objectives_path,
        dispatcher_config, recovery_config, plan_budget, high_risk_actions,
        coordinator_result,
    )


def _consume_active_handoff(
    rt: Any,
    ledger: DecisionLedger,
    cs: CampaignStateStore,
    objective_id: str,
    objectives_path: str,
    dispatcher_config: Optional[Dict[str, Any]],
    recovery_config: Optional[Dict[str, Any]],
    plan_budget: Optional[PlanBudget],
    high_risk_actions: Iterable[str],
    coordinator_result: CoordinatorResult,
) -> CycleResult:
    try:
        snapshot = read_handoff(cs, objective_id)
    except MalformedHandoff as exc:
        return CycleResult(
            CycleOutcome.MALFORMED_HANDOFF, objective_id, None,
            reason=str(exc), coordinator_result=coordinator_result,
        )

    if snapshot is None:
        # Occupancy was released between the coordinator call above and
        # this read -- benign (e.g. an operator released it in that exact
        # window); nothing to consume this cycle.
        return CycleResult(
            CycleOutcome.OCCUPANCY_RELEASED_BEFORE_READ, objective_id, None,
            reason="occupancy was released before this cycle could read the handoff",
            coordinator_result=coordinator_result,
        )

    # Mandatory fresh eligibility recheck immediately before dispatch --
    # SKILL.md §2A step 3, applied identically here for the identical
    # reason: coordinator_result.a5_result (when this cycle is the one
    # that just published) is a frozen snapshot from AUTHORITY time and
    # must never be reused as dispatch-time authorization. Arbitrary time
    # may have passed since ANY handoff currently active for this
    # objective_id was published -- this cycle's own, an earlier cycle's,
    # or an external producer's.
    a5_result = evaluate_cycle(ledger, cs, objective_id, objectives_path)
    if a5_result.verdict is not A5GateVerdict.PROCEED:
        if a5_result.verdict is A5GateVerdict.STOPPED:
            return CycleResult(
                CycleOutcome.STOPPED, objective_id, snapshot.mission_id,
                reason=a5_result.reason, coordinator_result=coordinator_result,
            )
        return CycleResult(
            CycleOutcome.WITHHELD_AT_EXECUTE_RECHECK, objective_id, snapshot.mission_id,
            reason=(
                f"fresh eligibility recheck before dispatch did not return PROCEED: "
                f"{a5_result.verdict.value} -- {a5_result.reason}; occupancy left "
                f"untouched, release remains the operator's decision"
            ),
            coordinator_result=coordinator_result,
        )

    steps_list = [dict(step) for step in snapshot.steps]
    try:
        validate_plan_graph(steps_list, plan_budget, high_risk_actions)
    except PlanRejected as exc:
        return CycleResult(
            CycleOutcome.PLAN_REJECTED, objective_id, snapshot.mission_id,
            reason=str(exc), coordinator_result=coordinator_result,
        )

    step_results = []
    total_steps = len(steps_list)
    index: Optional[int] = 0
    while index is not None:
        # Unconditional, every iteration including index 0 -- see correction
        # above. Never touches the durable streak (that stays exclusively
        # evaluate_cycle()'s job). NOTE (round 6, Independent Reviewer round
        # 2): by the time this loop is reached at all, both of today's
        # existing evaluate_cycle() calls for THIS specific cycle have
        # already happened (coordinator.py's AUTHORITY-time call resolved
        # PROCEED, and continuous_cycle.py's dispatch-time call resolved
        # PROCEED again, immediately above this loop) -- so within this
        # reached loop specifically, the baseline is the two-call figure;
        # this is a locally-true statement about a cycle that got this far,
        # not the unconditional, every-cycle claim Sec3 explicitly warns
        # against. This peek adds zero further streak touches on top of
        # whichever baseline applied, for any mission length.
        peek = peek_eligibility(objectives_path, objective_id)  # matches
        # _resolve_eligibility()'s own parameter order (objectives_path
        # first) -- an earlier draft of this signature had them reversed,
        # a foot-gun this correction removes rather than merely documents.
        if peek != ELIGIBLE:
            if peek == INELIGIBLE:
                return CycleResult(
                    CycleOutcome.STOPPED, objective_id, snapshot.mission_id,
                    reason=(
                        f"eligibility revoked before step {index}; "
                        f"{len(step_results)} step(s) already dispatched this cycle "
                        f"(in-process only -- see Sec4.3's preservation correction)"
                    ),
                    coordinator_result=coordinator_result,
                    step_results=tuple(step_results),
                )
            # UNKNOWN: withhold further dispatch this cycle, without
            # asserting revocation.
            return CycleResult(
                CycleOutcome.WITHHELD_AT_EXECUTE_RECHECK, objective_id, snapshot.mission_id,
                reason=(
                    f"eligibility could not be reliably determined before step {index}; "
                    f"{len(step_results)} step(s) already dispatched this cycle "
                    f"(in-process only); occupancy left untouched"
                ),
                coordinator_result=coordinator_result,
                step_results=tuple(step_results),
            )
        step = steps_list[index]
        payload = {
            "mission_id": snapshot.mission_id,
            "index": index,
            "total_steps": total_steps,
            "step": step,
            # No human is available to this background driver -- never
            # pre-guessed, never fabricated. A Tier-3 step fails closed
            # exactly as MissionRunner's own GATE 4 already enforces.
            "approval": None,
            "dispatcher": dispatcher_config,
            "recovery": recovery_config,
        }
        result = supervise(payload, rt)
        step_results.append(result)
        unresolved = (result.get("status") == "uncertain" or
                      (result.get("status") == "escalated" and result.get("attempt_id")))
        if unresolved or not result.get("dispatched"):
            # JV-REL-2243: the worker may have been halted (its `halted`
            # flag does not reliably reach this process); re-read the kill
            # switch before classifying the result.
            halted, detail = _kill_switch_halted(rt)
            if halted:
                return CycleResult(
                    CycleOutcome.HALTED, objective_id, snapshot.mission_id,
                    reason=(f"{detail} (re-read after a {result.get('status', 'non-dispatched')} "
                            f"worker result at step {index})"),
                    coordinator_result=coordinator_result,
                    step_results=tuple(step_results),
                )
        if unresolved:
            return CycleResult(
                CycleOutcome.WITHHELD_AT_EXECUTE_RECHECK, objective_id,
                snapshot.mission_id,
                reason=f"F-108 attempt requires independent reconciliation: {result.get('attempt_id')}",
                coordinator_result=coordinator_result,
                step_results=tuple(step_results),
            )
        if not result.get("dispatched"):
            # preflight refused inside run_one_step itself -- e.g. the
            # kill switch tripped mid-mission. Terminal for the loop,
            # exactly like SKILL.md §4 sub-step 4's "exit 2" handling.
            return CycleResult(
                CycleOutcome.PREFLIGHT_REFUSED, objective_id, snapshot.mission_id,
                reason="preflight refused inside run_one_step mid-mission",
                coordinator_result=coordinator_result,
                step_results=tuple(step_results),
            )
        index = result.get("next_index")

    return CycleResult(
        CycleOutcome.CONSUMED, objective_id, snapshot.mission_id,
        reason=f"consumed {len(step_results)} step(s) of mission {snapshot.mission_id}",
        coordinator_result=coordinator_result,
        step_results=tuple(step_results),
    )


def run_continuous_cycle(
    rt: Any,
    ledger: DecisionLedger,
    cs: CampaignStateStore,
    objective_id: str,
    objectives_path: str,
    envelope: AuthorityEnvelope,
    observed_state: Mapping[str, Any],
    *,
    dispatcher_config: Optional[Dict[str, Any]] = None,
    recovery_config: Optional[Dict[str, Any]] = None,
    plan_budget: Optional[PlanBudget] = None,
    high_risk_actions: Iterable[str],
    max_cycles: Optional[int] = None,
) -> ContinuousCycleReport:
    """Repeatedly call `run_one_continuous_cycle()` for one objective_id
    until a terminal `CycleOutcome` (see `_TERMINAL_OUTCOMES`) or
    `max_cycles` (operator-configured; `None` means unbounded) is reached.

    This is the entire novel content of the §6 driver: everything a single
    cycle does is delegated to already-frozen, already-reviewed functions
    (see module docstring). No sleep/backoff between cycles is performed
    here -- pacing a real deployment's cycle cadence is an operational
    concern for this function's caller, not a policy this module invents.
    """
    cycles = []
    count = 0
    stop_reason = f"max_cycles={max_cycles} exhausted"
    stopped = False
    while max_cycles is None or count < max_cycles:
        count += 1
        cycle = run_one_continuous_cycle(
            rt, ledger, cs, objective_id, objectives_path, envelope, observed_state,
            dispatcher_config=dispatcher_config, recovery_config=recovery_config,
            plan_budget=plan_budget, high_risk_actions=high_risk_actions,
        )
        cycles.append(cycle)
        if cycle.outcome in _TERMINAL_OUTCOMES:
            stopped = True
            stop_reason = cycle.reason
            break
    return ContinuousCycleReport(objective_id, tuple(cycles), stopped, stop_reason)
