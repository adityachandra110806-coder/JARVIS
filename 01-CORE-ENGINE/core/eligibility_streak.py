"""DORMANT A0-A5 (JV-MNT-611): reviewed, merged, not activated; not reachable from any live entry point.

A5 UNKNOWN-eligibility-streak -- narrow durable-state consumer, built on
the existing, unmodified `core/campaign_state.py` primitive. Implements
the mechanism approved by the A5 UNKNOWN-streak design gate
(Classification A -- existing primitives are sufficient; no new
persistence primitive, schema, or independent counter/identity concept).

This module is NOT A5. It does not observe events, plan, execute,
recover, or decide whether the autonomous loop continues. It answers
exactly one narrow question, durably: "what is the trailing count of
consecutive UNKNOWN eligibility results for this objective, ending at
the most recently recorded result?" -- and nothing else.

Central invariant
------------------
For each objective, the persisted `streak` represents the number of
consecutive UNKNOWN eligibility results ending at the most recently
committed eligibility result for that objective. `A5_CONTRACT.md`
Section 11's own text is the authority for the reset rule this module
implements verbatim, not by invention:

    "The count applies only to consecutive UNKNOWN results for that
    objective; it resets to zero the moment a cycle's check instead
    resolves to Eligible or to Ineligible ..."

`Ineligible` is therefore handled identically to `Eligible` for streak
purposes (reset to zero) -- this is the contract's own text, not a
policy choice made here. This module does not decide, and must not be
read as deciding, whether the A5 loop continues after an Ineligible
result (Section 26's stop/revocation semantics) or after the streak
reaches 3 (Section 11's "persists" -> Section 26 stop condition) --
that belongs entirely to A5 orchestration, not implemented here.

Durable-state mechanism
------------------------
One `resource_state` row per objective, keyed by
`resource_key_for(objective_id)` -- a new, consumer-level naming
convention, not an existing repository mechanism. The entire
reconstructed fact (the streak integer, and the last result that
produced it) lives in the row's `state_payload`; there is no append log
and nothing to replay. `CampaignStateStore.generation` is the durable
optimistic-concurrency/version authority for this row -- it is NOT an
A5 cycle identifier, and no claim of "generation N == A5 cycle N" is
made or relied upon anywhere in this module. A caller whose CAS
transition fails (stale generation) discards its computed streak
entirely and re-reads durable state from scratch before recomputing --
see `record_eligibility_result()`.

Multi-loop limitation (explicitly not solved here)
-----------------------------------------------------
This module proves atomic durable state transition for a generation --
exactly one writer wins a given `(resource_key, generation)` transition,
per `core/campaign_state.py`'s own existing, tested guarantee. It does
NOT, and cannot, prove exactly-once logical-cycle ownership across
genuinely concurrent, independent active loops: nothing in this
repository establishes that only one such loop drives a given objective
at a time, and this module introduces no cycle ID, request ID, loop ID,
synthetic idempotency key, or deduplication mechanism to manufacture
that guarantee. If two independent callers both submit an eligibility
result for the same objective concurrently, each submission is counted
-- whether that represents two genuine, distinct A5 cycles or one
logical cycle observed twice is an ownership question this module
cannot answer and does not attempt to.
"""

from __future__ import annotations

from typing import Optional

from core.campaign_state import CampaignStateStore

ACTIVE = "active"

UNKNOWN = "unknown"
ELIGIBLE = "eligible"
INELIGIBLE = "ineligible"

_VALID_RESULTS = (UNKNOWN, ELIGIBLE, INELIGIBLE)


def resource_key_for(objective_id: str) -> str:
    return f"a5-eligibility-streak:{objective_id}"


def _next_streak(prior_last_result: Optional[str], prior_streak: int, result: str) -> int:
    """Pure function of freshly-read durable state plus one new result.
    No process-local input. See module docstring for the Section-11
    reset rule this implements for ELIGIBLE and INELIGIBLE alike."""
    if result == UNKNOWN:
        return prior_streak + 1 if prior_last_result == UNKNOWN else 1
    return 0


def record_eligibility_result(cs: CampaignStateStore, objective_id: str, result: str) -> int:
    """Atomically record one eligibility result for `objective_id` and
    return the resulting durable trailing-UNKNOWN-streak value.

    Mandatory CAS retry discipline: every retry re-reads durable state
    via `cs.read()`/`cs.create()`'s own return value and recomputes the
    next streak from that fresh read. A failed transition (stale
    generation, or a lost `create()` race) never falls through to reuse
    a value computed from an earlier, now-stale read.
    """
    if result not in _VALID_RESULTS:
        raise ValueError(f"unknown eligibility result: {result!r}")
    resource_key = resource_key_for(objective_id)

    while True:
        row = cs.read(resource_key)

        if row is None:
            new_streak = _next_streak(None, 0, result)
            created_generation = cs.create(
                resource_key, ACTIVE, {"streak": new_streak, "last_result": result},
            )
            if created_generation is not None:
                return new_streak
            # Lost the create race to a concurrent writer -- discard
            # this computation, loop back to a fresh read.
            continue

        new_streak = _next_streak(
            row.payload.get("last_result"), row.payload.get("streak", 0), result,
        )
        outcome = cs.transition(
            resource_key, row.generation, ACTIVE, ACTIVE,
            {"streak": new_streak, "last_result": result},
        )
        if outcome is not None:
            return new_streak
        # Stale generation -- this computation is discarded; loop back
        # to a fresh read rather than retrying with the same values.


def current_streak(cs: CampaignStateStore, objective_id: str) -> int:
    """Restart reconstruction: reads exclusively from durable state.
    Holds no process-local cache of any kind -- safe to call from a
    freshly constructed `CampaignStateStore` with no prior history."""
    row = cs.read(resource_key_for(objective_id))
    if row is None:
        return 0
    return row.payload.get("streak", 0)
