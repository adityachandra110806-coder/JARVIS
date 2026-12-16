"""DORMANT A0-A5 (JV-MNT-611): reviewed, merged, not activated; not reachable from any live entry point.

Deterministic selection within an operator-owned objective boundary.

The selector may choose only among objectives made eligible by the authority
source. Ambiguity parks the cycle rather than silently manufacturing policy,
and durable claim markers keep a restarted loop from forgetting prior work.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from enum import Enum
from typing import List, Optional, Set, Tuple

from core.decision_ledger import DecisionLedger, DecisionState


@dataclass(frozen=True)
class Objective:
    objective_id: str
    eligible: bool
    priority: Optional[int] = None

    def __post_init__(self) -> None:
        if not isinstance(self.objective_id, str) or not self.objective_id.strip():
            raise ValueError("objective_id must be a non-empty string")
        if type(self.eligible) is not bool:
            raise ValueError("eligible must be a JSON boolean")
        if self.priority is not None and type(self.priority) is not int:
            raise ValueError("priority must be an integer or null")


class SelectionOutcome(str, Enum):
    SELECT = "select"
    PARK = "park"
    NO_DECISION = "no_decision"


@dataclass(frozen=True)
class Selection:
    outcome: SelectionOutcome
    objective_id: Optional[str]
    reason: str


def load_objectives(path: str) -> List[Objective]:
    """Read the Director-owned authority source without treating it as mutable state."""
    with open(path, encoding="utf-8") as stream:
        document = json.load(stream)
    if not isinstance(document, dict) or not isinstance(document.get("objectives"), list):
        raise ValueError("objectives must be a list")
    objectives = [Objective(**entry) for entry in document["objectives"]]
    if len({obj.objective_id for obj in objectives}) != len(objectives):
        raise ValueError("duplicate objective_id in authority source")
    return objectives


def select_candidate(objectives: List[Objective], already_claimed: Set[str]) -> Selection:
    """Choose deterministically, parking whenever authority does not define an order."""
    candidates = [
        objective
        for objective in objectives
        if objective.eligible and objective.objective_id not in already_claimed
    ]
    if not candidates:
        return Selection(
            SelectionOutcome.NO_DECISION,
            None,
            "nothing eligible remains unclaimed",
        )
    if len(candidates) == 1:
        return Selection(
            SelectionOutcome.SELECT,
            candidates[0].objective_id,
            "single eligible unclaimed candidate",
        )
    if any(objective.priority is None for objective in candidates):
        return Selection(
            SelectionOutcome.PARK,
            None,
            "multiple eligible candidates without a complete priority ordering",
        )

    highest_priority = max(objective.priority for objective in candidates)
    winners = [
        objective for objective in candidates if objective.priority == highest_priority
    ]
    if len(winners) > 1:
        return Selection(
            SelectionOutcome.PARK,
            None,
            "multiple eligible candidates tied at the highest priority",
        )
    return Selection(
        SelectionOutcome.SELECT,
        winners[0].objective_id,
        f"unique eligible candidate at winning priority {highest_priority}",
    )


def _encode_component(value: str) -> str:
    """Length-prefixed encoding: `f"{len(value)}:{value}"`.

    Used wherever a compound decision_id/prefix embeds an external string
    (a `cycle_id` or `objective_id`) alongside a fixed separator (`:`).
    Naive `f"{a}:{b}"` concatenation is ambiguous when `a`/`b` may
    themselves contain `:` -- e.g. `(objective="a", cycle="b:c")` and
    `(objective="a:b", cycle="c")` both naively produce the identical
    string `"a:b:c"`, letting a completely unrelated (objective, cycle_id)
    pair be misattributed to this cycle purely by string-parsing collision
    (independent adversarial review, 2026-09-24 -- found in both this
    function's Layer 1 cycle-decision replay and its Layer 2 owner
    attribution). A length prefix makes the encoding unambiguous
    regardless of what characters `value` contains: the exact substring
    boundary is recoverable by construction, never by scanning for a
    delimiter that might also occur inside the value itself.
    """
    return f"{len(value)}:{value}"


def _owner_decision_id(objective_id: str, cycle_id: str) -> str:
    """The one canonical attribution decision_id for a given
    (objective_id, cycle_id) pair -- see `_encode_component()`'s docstring
    for why naive concatenation is unsafe here."""
    return (
        f"a1-claim-owner:{_encode_component(objective_id)}:"
        f"{_encode_component(cycle_id)}"
    )


def _scan_claims_and_ownership(
    all_records: List, cycle_id: str,
) -> Tuple[Set[str], Optional[str]]:
    """From one `reconstruct()` snapshot, return (already_claimed,
    recovered_objective_id): every objective with a COMMITTED `a1-claim:`
    row, and -- if any of them is durably attributed to this cycle_id via
    `_owner_decision_id()` -- which one.

    Callable against either the snapshot taken at the top of `run_cycle()`
    or a FRESH `reconstruct()` taken later in the same call, because a
    stale snapshot is not always sufficient: a concurrent call sharing the
    identical cycle_id can win a DIFFERENT objective than the one THIS
    call attempted, in the window between this call's own snapshot and its
    own `commit_and_own()` attempt (independent adversarial review round 2,
    2026-09-24 -- the first fix for this class of race only re-checked the
    ONE candidate this call itself tried, missing a sibling's win of any
    other objective)."""
    claim_prefix = "a1-claim:"
    already_claimed = {
        record.decision_id[len(claim_prefix):]
        for record in all_records
        if record.state is DecisionState.COMMITTED
        and record.decision_id.startswith(claim_prefix)
    }
    committed_ids = {
        record.decision_id
        for record in all_records
        if record.state is DecisionState.COMMITTED
    }
    recovered_objective_id: Optional[str] = None
    for candidate in already_claimed:
        if _owner_decision_id(candidate, cycle_id) in committed_ids:
            recovered_objective_id = candidate
            break
    return already_claimed, recovered_objective_id


def run_cycle(
    ledger: DecisionLedger,
    objectives_path: str,
    cycle_id: str,
) -> Tuple[Selection, bool]:
    """Persist one bounded selection so process death cannot erase the decision.

    Idempotent by cycle_id in two layers, because recomputing selection from
    scratch on every call is not itself idempotent: an objective this exact
    cycle_id already selected reads back as "already claimed" once its claim
    is committed, so a naive retry (or a replay after a crash) would treat it
    as unavailable and pick something else -- silently double-claiming on a
    plain retry, or writing a permanently misleading `no_decision`/`park`
    record for a cycle that in fact already succeeded.

    Layer 1: if this cycle_id already reached a COMMITTED cycle-level
    decision, replay it verbatim rather than recomputing (handles a plain
    retry with no crash involved at all). The cycle_id component of that
    decision_id is length-prefix encoded (`_encode_component()`) before
    matching, not matched via plain prefix-stripping -- a cycle_id
    containing `:select:`/`:park`/`:no_decision`-shaped text could
    otherwise cause a completely different, fabricated objective_id to be
    parsed out of another cycle's own decision (independent adversarial
    review, 2026-09-24; pre-existing in this function before this
    session's other changes, fixed here as the same bug class). The
    decision_id prefix itself is `a1-cycle2:`, not the original `a1-cycle:`
    -- a second independent adversarial review round (2026-09-24) noted
    that reusing the exact same prefix while changing only the internal
    encoding creates a theoretical collision between an old-format record
    (naive concatenation) and a new-format one for a differently-shaped
    (but coincidentally identically-stringified) cycle_id, if the two
    encodings' records were ever allowed to coexist in the same database.
    This pipeline has never been deployed (see CLAUDE.md: "not an active
    autonomous system"), so no real old-format row exists anywhere today
    -- but bumping the namespace closes the concern structurally rather
    than resting on that absence, and costs nothing since nothing has ever
    read or written the old prefix in a real deployment.

    Layer 2: if a COMMITTED attribution row exists naming this exact
    (objective_id, cycle_id) pair (`_owner_decision_id()`), recover that
    objective as this cycle_id's own decision rather than treating it as
    unavailable. This covers a crash between the claim commit and the
    cycle-level decision commit. Checked by directly constructing and
    testing membership of the exact expected decision_id per already-
    claimed candidate, never by stripping a prefix/suffix off an
    observed decision_id -- construction-then-exact-match cannot
    misattribute a differently-shaped (objective_id, cycle_id) pair the
    way substring slicing can.

    The attribution row is written by `DecisionLedger.commit_and_own()` in
    the SAME transaction as the claim's own commit (see that method's
    docstring) -- earlier revisions of this function instead wrote a
    separate `a1-cycle-intent:` breadcrumb BEFORE attempting the claim and
    counted how many cycle_ids had proposed intent for the same objective,
    treating a count of exactly one as proof of ownership. That heuristic
    breaks under real concurrency: two cycles can both durably propose
    intent for the same objective before either attempts the claim (both
    see it as unclaimed), so a winner that crashes before its cycle-level
    decision would see two rival intents on retry -- not one -- and
    wrongly fall through to fresh selection, permanently misrecording
    `no_decision` for an objective it had, in fact, already won. Atomic
    claim+attribution removes the ambiguity structurally: ownership is
    never split from the claim by a crash window in the first place, so
    there is nothing to disambiguate by counting.

    A further, narrower race (independent adversarial review, 2026-09-24):
    two genuinely CONCURRENT calls with the identical cycle_id can each
    take their own `reconstruct()` snapshot before either commits, so
    neither sees the other as "recovered" via Layer 2's stale view. The
    loser of `commit_and_own()` below re-scans with a FRESH `reconstruct()`
    (via `_scan_claims_and_ownership()`, the same helper Layer 2 itself
    uses) for ANY objective now attributed to this cycle_id -- not only
    the one candidate this specific call attempted -- before concluding a
    genuinely different cycle_id won. A round-2 independent review found
    the first version of this re-check too narrow (it only re-tested the
    single candidate this call itself tried), missing the case where a
    sibling call sharing this cycle_id won a DIFFERENT objective in the
    interleaving window.

    DISCLOSED RESIDUAL (round-3 independent review, 2026-09-24, NOT yet
    closed): the fresh re-scan is itself just another snapshot, taken at
    one moment -- a sibling call sharing this cycle_id can still commit
    STRICTLY AFTER this call's own fresh re-scan completes, producing a
    transient (never durably recorded -- this specific return reaches the
    caller before the CYCLE-LEVEL `no_decision` result is ever proposed or
    committed; the CLAIM's own `ledger.propose()` has already run earlier
    in this same call, that part is unaffected) contradictory `no_decision`
    for THIS ONE call. A subsequent retry self-heals: Layer 2
    above finds the sibling's by-then-committed claim on the very next
    call. This is deliberately NOT the original safety-critical defect
    this whole mechanism exists to prevent (a PERMANENT, DURABLE
    misrecording of no_decision for a cycle that actually won something) --
    no finite number of re-scans can fully close a same-instant race like
    this without a materially larger change (effectively a per-cycle_id
    serialization/lock across potentially-separate OS processes), which
    round 3 characterized as "authoritative cycle-level arbitration" and
    which has not been authorized or implemented. Two calls sharing one
    cycle_id agree on whatever that caller actually and DURABLY won, but a
    single call's own transient in-memory return value is not guaranteed
    to reflect a sibling's commit that lands after this call's own final
    read.

    If neither layer applies, this is genuinely fresh work.
    """
    objectives = load_objectives(objectives_path)
    all_records = ledger.reconstruct()

    cycle_marker = f"a1-cycle2:{_encode_component(cycle_id)}:"
    for record in all_records:
        if record.state is not DecisionState.COMMITTED:
            continue
        if not record.decision_id.startswith(cycle_marker):
            continue
        suffix = record.decision_id[len(cycle_marker):]
        reason = "replay of this cycle_id's already-committed decision"
        if suffix.startswith("select:"):
            return Selection(SelectionOutcome.SELECT, suffix[len("select:"):], reason), False
        if suffix == "park":
            return Selection(SelectionOutcome.PARK, None, reason), False
        if suffix == "no_decision":
            return Selection(SelectionOutcome.NO_DECISION, None, reason), False

    claim_prefix = "a1-claim:"
    already_claimed, recovered_objective_id = _scan_claims_and_ownership(
        all_records, cycle_id
    )

    if recovered_objective_id is not None:
        selection = Selection(
            SelectionOutcome.SELECT, recovered_objective_id,
            "recovered this cycle_id's own claim from a prior attempt that "
            "crashed before the cycle-level decision could be committed",
        )
    else:
        selection = select_candidate(objectives, already_claimed)

    if selection.outcome is SelectionOutcome.SELECT:
        claim = ledger.propose(
            f"{claim_prefix}{selection.objective_id}",
            {"objective_id": selection.objective_id},
        )
        owner_decision_id = _owner_decision_id(selection.objective_id, cycle_id)
        won = ledger.commit_and_own(claim.decision_key, owner_decision_id)
        if not won and recovered_objective_id is None:
            # Either a genuinely different cycle_id won this claim, or a
            # CONCURRENT call sharing this exact cycle_id already won a
            # claim -- possibly a DIFFERENT objective than the one this
            # call attempted (both calls took their own `reconstruct()`
            # snapshot before either committed, so neither saw the other
            # via Layer 2 above). Re-scan with a FRESH reconstruct() --
            # not the stale snapshot, and not limited to the one candidate
            # this call tried -- before concluding it was someone else.
            # DISCLOSED RESIDUAL (see this function's own docstring): a
            # sibling's commit landing strictly AFTER this fresh re-scan
            # is still possible and produces a transient, non-durable
            # no_decision for this one call -- narrows but does not fully
            # close the original race window.
            fresh_records = ledger.reconstruct()
            _, fresh_recovered = _scan_claims_and_ownership(fresh_records, cycle_id)
            if fresh_recovered is None:
                return (
                    Selection(
                        SelectionOutcome.NO_DECISION,
                        None,
                        "candidate was already durably claimed by another call",
                    ),
                    False,
                )
            selection = Selection(
                SelectionOutcome.SELECT, fresh_recovered,
                "recovered this cycle_id's own claim, won concurrently by "
                "a sibling call sharing this cycle_id",
            )
        cycle_decision_id = f"{cycle_marker}select:{selection.objective_id}"
    elif selection.outcome is SelectionOutcome.PARK:
        cycle_decision_id = f"{cycle_marker}park"
    else:
        cycle_decision_id = f"{cycle_marker}no_decision"

    objectives_snapshot = sorted(
        (asdict(objective) for objective in objectives),
        key=lambda objective: objective["objective_id"],
    )
    payload = {
        "cycle_id": cycle_id,
        "outcome": selection.outcome.value,
        "objective_id": selection.objective_id,
        "objectives_snapshot": objectives_snapshot,
    }
    record = ledger.propose(cycle_decision_id, payload)
    if selection.outcome is SelectionOutcome.SELECT:
        if record.state is not DecisionState.COMMITTED:
            ledger.commit(record.decision_key)
        return selection, won

    if record.state is DecisionState.COMMITTED:
        return selection, False

    newly_committed = ledger.commit(record.decision_key)
    return selection, newly_committed
