"""DORMANT A0-A5 (JV-MNT-611): reviewed, merged, not activated; not reachable from any live entry point.

A5 authorization/eligibility gate -- the narrow, mandatory boundary through
which one operational cycle for one objective_id must pass before any
consequential (execution) behavior may occur.

This module implements exactly the authorization-boundary architecture
accepted by this repository's A5 independent acceptance-gate campaign: A1's
permanent objective claim (`a1-claim:{objective_id}` COMMITTED in
`DecisionLedger`) is the sole A5 authorization boundary. This module
verifies that boundary. It never creates, renews, releases, revokes,
supersedes, or replaces it, and it introduces no second authorization
identity of any kind.

Scope -- what this module is and is not
-----------------------------------------
This module implements exactly the two things `A5_CONTRACT.md` Section 11
stage 3 groups under "ELIGIBILITY": (1) verifying the A1 authorization
boundary is currently satisfied for the given objective_id, and (2)
re-evaluating that objective's CURRENT eligibility every cycle, updating
the existing, unmodified `core.eligibility_streak` durable state, and
applying Section 11's own "persists" rule (three consecutive UNKNOWN
results is an unrecoverable-dependency-failure stop condition under
Section 26, identical in severity to Ineligible).

It does NOT implement: AUTHORITY (A2 planning/validation integration --
Section 11's other stage-3 half, reached only when ELIGIBILITY resolves to
Eligible), PLANNER OUTCOME, the outcome-to-response mapping table, EXECUTE
VIA MISSIONRUNNER, OBSERVE RESULT, or any continuous-cycle daemon/loop.
None of those exist anywhere in this repository yet, and building them was
never part of the authorization-identity architecture the acceptance-gate
campaign reviewed and accepted -- that architecture is specifically about
which identity is authoritative and how objective-scoped bounded state is
kept, not about the rest of A5's behavioral pipeline. `core.coordinator`
(the M7-ratified coordinator) is the one operational entry point in this
repository that calls this module today, via `evaluate_cycle()`, as the
first step of its bounded coordination cycle -- it does not, on its own,
build any of the AUTHORITY/PLANNER-OUTCOME/EXECUTE pipeline stages listed
above, which remain unimplemented.

Central invariant this module exists to make possible for any future
caller:

    No operational side effect may occur without a currently verified
    committed A1 claim for the relevant objective_id, while all
    applicable A0-A4 safety gates remain satisfied.

This module supplies the first half of that sentence (the A1 claim
verification and the eligibility/streak evaluation feeding into a
terminal-or-proceed verdict). The second half (A0-A4 gates) is already
enforced, unmodified, by `core.mission_runner`'s own gate sequence at
actual dispatch time -- this module does not re-implement, duplicate, call,
or weaken any of it.

No authorization cache
------------------------
Every call to `evaluate_cycle()` re-derives the claim verdict from a fresh
`ledger.reconstruct()` call and the eligibility streak from a fresh durable
read (via `record_eligibility_result()`'s own internal CAS read-modify-
write). Nothing here stores a boolean "authorized" flag across calls; a
stale in-memory belief about a prior cycle's outcome cannot substitute for
this call's own fresh verification. `evaluate_cycle()` never calls
`current_streak()` -- see `resume_after_restart()`'s docstring for the one,
Section-11-permitted exception, and why it is a separate function never
invoked from inside `evaluate_cycle()` itself.

No epoch, no second authorization
------------------------------------
This module introduces no epoch identifier, no generation/version field on
the authorization boundary itself, no supersession mechanism, and no
content-hash-as-authorization. It never calls `DecisionLedger.propose()` or
`.commit()` -- it only ever reads via the existing public `reconstruct()`
method. `CampaignStateStore.generation`, used internally by the reused
`record_eligibility_result()`, remains exactly what it already was before
this module existed: an optimistic-concurrency version counter for the
eligibility-streak resource row, not an authorization identifier -- this
module never reads or writes that value directly.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional

from core.campaign_state import CampaignStateStore
from core.decision_ledger import DecisionLedger, DecisionState
from core.eligibility_streak import (
    ELIGIBLE,
    INELIGIBLE,
    UNKNOWN,
    current_streak,
    record_eligibility_result,
)
from core.objective_selector import load_objectives

#: Section 11's own defined threshold: only on the THIRD consecutive
#: UNKNOWN cycle does the condition "persist" into a Section 26 stop
#: condition. This is the contract's own stated number, not a policy
#: invented here.
PERSISTS_THRESHOLD = 3

#: Must match core.objective_selector.run_cycle()'s own claim-key prefix
#: exactly -- this module reads the identical durable fact A1 itself
#: reads, never a private or parallel encoding of it.
CLAIM_PREFIX = "a1-claim:"


class A5GateVerdict(str, Enum):
    #: No committed A1 claim exists for this objective_id. The cycle
    #: terminates before any eligibility evaluation or state write --
    #: there is nothing to be eligible/ineligible/unknown FOR, and
    #: writing eligibility-streak state for an unauthorized objective_id
    #: would itself be an unauthorized side effect.
    UNAUTHORIZED = "unauthorized"
    #: A committed A1 claim exists and this cycle's eligibility check
    #: resolved to Eligible. The caller MAY proceed to AUTHORITY/
    #: execution, subject to every A0-A4 gate MissionRunner itself still
    #: applies at dispatch time -- this verdict is not itself permission
    #: to dispatch.
    PROCEED = "proceed"
    #: A committed A1 claim exists, but this cycle's eligibility check
    #: resolved to UNKNOWN and the streak has not yet reached
    #: PERSISTS_THRESHOLD. Consequential action is withheld for THIS
    #: cycle only (Section 11: "A5 refrains from consequential action on
    #: every one of them"). This is explicitly NOT a Section 26 stop
    #: condition -- a future cycle resolving Eligible may PROCEED
    #: normally, and the A1 claim is untouched.
    WITHHELD = "withheld"
    #: A committed A1 claim exists, but this cycle's check resolved to
    #: Ineligible, or to UNKNOWN with the streak at PERSISTS_THRESHOLD.
    #: This is a Section 26 stop condition ("authority revocation" /
    #: "unrecoverable dependency failure"). Terminal for this objective's
    #: current cycle: no replacement authority is created, no other
    #: objective is silently selected, and the A1 claim row itself is
    #: never mutated by this outcome (Section 11).
    STOPPED = "stopped"


@dataclass(frozen=True)
class A5GateResult:
    verdict: A5GateVerdict
    objective_id: str
    claim_verified: bool
    eligibility_result: Optional[str]  # ELIGIBLE / INELIGIBLE / UNKNOWN / None
    streak: Optional[int]              # the authoritative streak this cycle, if evaluated
    reason: str


def is_objective_claimed(ledger: DecisionLedger, objective_id: str) -> bool:
    """Read-only verification of the sole A5 authorization boundary: does a
    COMMITTED `a1-claim:{objective_id}` row exist in `DecisionLedger`?

    Mirrors exactly the filter `core.objective_selector.run_cycle()` itself
    uses to build `already_claimed` -- same prefix, same COMMITTED check --
    scoped to one objective_id. Uses only `DecisionLedger`'s existing
    public `reconstruct()` method (a fresh query every call, per its own
    docstring); no raw SQL, no private database access, no second ledger
    abstraction, and no `propose()`/`commit()` call of any kind -- this
    function cannot create, or be mistaken for creating, a claim.
    """
    target = f"{CLAIM_PREFIX}{objective_id}"
    return any(
        record.decision_id == target
        for record in ledger.reconstruct()
        if record.state is DecisionState.COMMITTED
    )


def _resolve_eligibility(objectives_path: str, objective_id: str) -> str:
    """Section 11's three-way ELIGIBILITY resolution, using A1's own
    unmodified, side-effect-free `load_objectives()`. Returns one of
    ELIGIBLE / INELIGIBLE / UNKNOWN.

    - `load_objectives()` raising anything -> UNKNOWN ("cannot be reliably
      established").
    - objective_id present and eligible=True -> ELIGIBLE.
    - objective_id present and eligible=False, or absent entirely ->
      INELIGIBLE (Section 11 groups "present and ineligible" and "absent"
      identically).
    """
    try:
        objectives = load_objectives(objectives_path)
    except Exception:
        return UNKNOWN
    for objective in objectives:
        if objective.objective_id == objective_id:
            return ELIGIBLE if objective.eligible else INELIGIBLE
    return INELIGIBLE


def peek_eligibility(objectives_path: str, objective_id: str) -> str:
    """Resolve CURRENT eligibility for objective_id from objectives_path, without
    recording into the durable UNKNOWN-streak and without re-checking claim status.

    Read-only. Calls the exact same load_objectives()-based resolution
    evaluate_cycle() uses internally via its existing private helper,
    _resolve_eligibility() (no reimplementation, no duplicated logic --
    the two functions share this one call), but does NOT call
    record_eligibility_result() and does NOT re-verify the A1 claim (claim
    status is permanent once established, per A5_CONTRACT.md Sec15 -- only
    the FIRST eligibility check in a given outer cycle needs to reconfirm
    it, which evaluate_cycle() already does).

    Returns exactly one of the existing plain string constants already
    defined in core/eligibility_streak.py: ELIGIBLE, INELIGIBLE, UNKNOWN.
    **Correction (Fablefy review round 1):** the first draft of this
    design invented a fictional EligibilityResult enum type that does not
    exist anywhere in this codebase. _resolve_eligibility() already
    returns one of these three plain strings directly; peek_eligibility()
    returns that value unchanged -- no new type is introduced.

    Never returns STOPPED, WITHHELD, or PROCEED -- those are
    evaluate_cycle()'s own outer-cycle vocabulary (A5GateVerdict),
    deliberately not reused here so a caller cannot confuse a per-step
    peek's result with an outer-cycle verdict.
    """
    return _resolve_eligibility(objectives_path, objective_id)


def evaluate_cycle(
    ledger: DecisionLedger,
    cs: CampaignStateStore,
    objective_id: str,
    objectives_path: str,
) -> A5GateResult:
    """The A5 gate: one call per operational cycle for one objective_id.

    Structurally satisfies "no automatic continuation": this function
    contains no loop and never calls anything that dispatches, executes,
    or recovers. A WITHHELD or STOPPED verdict is simply returned to the
    caller; nothing in this function grants, schedules, or performs
    continuation -- there is no side-effecting call here for a stale
    caller to accidentally trigger.

    Structurally satisfies "no authorization cache": `is_objective_claimed`
    re-reads `ledger.reconstruct()` fresh on every call; the streak is
    re-derived fresh via `record_eligibility_result()`'s own internal CAS
    read-modify-write loop every time it is invoked. This function never
    calls `current_streak()` -- see `resume_after_restart()`.
    """
    if not is_objective_claimed(ledger, objective_id):
        return A5GateResult(
            A5GateVerdict.UNAUTHORIZED, objective_id,
            claim_verified=False, eligibility_result=None, streak=None,
            reason=f"no committed a1-claim exists for objective_id={objective_id!r}; "
                   f"A5 cannot proceed and cannot create authorization",
        )

    result = _resolve_eligibility(objectives_path, objective_id)
    streak = record_eligibility_result(cs, objective_id, result)

    if result == ELIGIBLE:
        return A5GateResult(
            A5GateVerdict.PROCEED, objective_id,
            claim_verified=True, eligibility_result=result, streak=streak,
            reason="committed A1 claim verified; objective currently eligible",
        )

    if result == INELIGIBLE:
        return A5GateResult(
            A5GateVerdict.STOPPED, objective_id,
            claim_verified=True, eligibility_result=result, streak=streak,
            reason="Section 26 authority revocation: active objective is ineligible "
                   "or absent from the current objectives source",
        )

    # result == UNKNOWN. Section 11's evaluation-ordering requirement:
    # the persists determination uses THIS call's own record_eligibility_
    # result() return value, never a separately-timed read.
    if streak >= PERSISTS_THRESHOLD:
        return A5GateResult(
            A5GateVerdict.STOPPED, objective_id,
            claim_verified=True, eligibility_result=result, streak=streak,
            reason=f"Section 26 unrecoverable dependency failure: eligibility "
                   f"UNKNOWN for {streak} consecutive cycles (persists threshold "
                   f"{PERSISTS_THRESHOLD} reached)",
        )
    return A5GateResult(
        A5GateVerdict.WITHHELD, objective_id,
        claim_verified=True, eligibility_result=result, streak=streak,
        reason=f"eligibility UNKNOWN this cycle (streak={streak}); consequential "
               f"action withheld for this cycle only, not yet a Section 26 stop",
    )


def resume_after_restart(cs: CampaignStateStore, objective_id: str) -> int:
    """Return the recorded streak via `current_streak()` after a restart.

    Implemented but unwired: no production caller currently invokes this
    function. It performs no state restoration and does not independently
    authorize any action. `evaluate_cycle()`'s per-cycle fresh
    re-verification and re-evaluation are the actual, sufficient mechanism
    after a restart.

    Section 11 permits A5 to reconstruct the prior streak after restart;
    it does not require it. Immediately after restart, A5 may read
    `current_streak()` once, before this process's first new cycle records
    a result, to evaluate the persists condition for the last durably
    committed cycle.

    Deliberately a separate function, never called from inside
    `evaluate_cycle()`: once this process's own cycle records a result,
    that cycle's `record_eligibility_result()` return value is the sole
    authoritative streak for its persists determination. A separately-timed
    `current_streak()` read could observe another writer's intervening
    update and must not be used inside the cycle.
    """
    return current_streak(cs, objective_id)
