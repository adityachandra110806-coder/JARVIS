"""
Campaign registration -- the INTENT -> DecisionLedger -> CONFIRMED
recovery protocol built on `core/campaign_state.py`. G2 implementation
of the protocol specified in
`campaigns/A5-campaign-identity/G0-design.md` section 8.

Non-negotiable invariant (do not weaken)
-----------------------------------------
`DecisionLedger COMMITTED` is the SOLE authoritative fact that a
campaign's registration/authorization actually occurred.
`resource_state`'s own `registering`/`registered` values, and the
`intent`/`confirmed` phase markers inside its payload, are RECOVERY
BOOKKEEPING ONLY -- never an independent authorization claim.
`CONFIRMED` (`phase == "confirmed"`) is written ONLY after directly,
freshly re-reading `DecisionLedger` and confirming `COMMITTED` --
never inferred, never assumed from a prior write's return value alone.

This module does not modify `core/decision_ledger.py`. It only calls
its existing public `propose()`/`commit()`/`lookup()`/`lookup_by_key()`
methods, unmodified.

Mandatory payload-fidelity rule
--------------------------------
`recover()` MUST read `decision_payload` from the durable INTENT
record verbatim and pass it unmodified to `DecisionLedger.propose()`/
`.lookup()`. It must NEVER reconstruct, regenerate, or recompute this
value from any other source. `decision_key = decision_id + ":" +
payload_hash(payload)` in `core/decision_ledger.py` -- any divergence
in a reconstructed payload silently produces a SECOND, orphaned
decision row rather than an error. This was empirically demonstrated
in `campaigns/A5-campaign-identity/G1-review.md`.
"""

from __future__ import annotations

from typing import Any, Optional

from core.campaign_state import CampaignStateStore
from core.decision_ledger import DecisionLedger, DecisionState

REGISTERING = "registering"
REGISTERED = "registered"
TERMINAL = "terminal"


def resource_key_for(campaign_id: str) -> str:
    return f"campaign:{campaign_id}"


def decision_id_for(campaign_id: str) -> str:
    return f"a5-campaign-registration:{campaign_id}"


def register(
    cs: CampaignStateStore,
    ledger: DecisionLedger,
    campaign_id: str,
    decision_payload: Any,
) -> str:
    """The 'original' campaign-start caller's sequence: write INTENT,
    then DecisionLedger propose()+commit(), then CONFIRMED. Safe to
    call concurrently with `recover()` at any point -- see
    `campaigns/A5-campaign-identity/G1-review-v2.md` for the empirical
    race coverage.

    Returns "registered" if this call itself wrote CONFIRMED, or
    "registered_by_other" if a concurrent recovery/registration attempt
    won first (both are success outcomes for the caller -- the campaign
    IS registered either way; only the identity of the winning writer
    differs).
    """
    resource_key = resource_key_for(campaign_id)
    decision_id = decision_id_for(campaign_id)

    existing = cs.read(resource_key)
    if existing is None:
        cs.create(
            resource_key, REGISTERING,
            {"phase": "intent", "decision_id": decision_id, "decision_payload": decision_payload},
        )

    record = ledger.propose(decision_id, decision_payload)
    ledger.commit(record.decision_key)

    row = cs.read(resource_key)
    if row.payload.get("phase") == "confirmed":
        return "registered_by_other"
    result = cs.transition(
        resource_key, row.generation, REGISTERING, REGISTERED,
        {"phase": "confirmed", "decision_id": decision_id, "decision_payload": decision_payload},
    )
    return "registered" if result is not None else "registered_by_other"


def recover(cs: CampaignStateStore, ledger: DecisionLedger, campaign_id: str) -> str:
    """Idempotent, crash-safe recovery: never trusts the campaign-state
    row's own INTENT/CONFIRMED marker as truth about whether
    `DecisionLedger` committed -- always re-derives that fact by
    directly querying `DecisionLedger`, because `propose()`/`commit()`
    are both idempotent and safely re-callable from any prior state.
    Safe to call any number of times, from any point, by any number of
    concurrent callers.

    Returns one of: "no_row", "intent_incomplete", "already_confirmed",
    "confirmed_this_call", "confirmed_lost_race" (a concurrent writer
    won first -- the campaign is still correctly confirmed; this call
    just wasn't the one that did it).
    """
    resource_key = resource_key_for(campaign_id)
    decision_id = decision_id_for(campaign_id)

    row = cs.read(resource_key)
    if row is None:
        return "no_row"
    if row.state == REGISTERED and row.payload.get("phase") == "confirmed":
        return "already_confirmed"

    decision_payload = row.payload.get("decision_payload")
    if decision_payload is None:
        return "intent_incomplete"

    existing = ledger.lookup(decision_id, decision_payload)
    if existing is None:
        existing = ledger.propose(decision_id, decision_payload)
    if existing.state is not DecisionState.COMMITTED:
        ledger.commit(existing.decision_key)

    final = ledger.lookup_by_key(existing.decision_key)
    if final is None or final.state is not DecisionState.COMMITTED:
        raise RuntimeError(
            f"recovery failed to establish COMMITTED state for {existing.decision_key!r}"
        )

    latest = cs.read(resource_key)
    if latest.payload.get("phase") == "confirmed":
        return "already_confirmed_by_someone_else"
    result = cs.transition(
        resource_key, latest.generation, REGISTERING, REGISTERED,
        {"phase": "confirmed", "decision_id": decision_id, "decision_payload": decision_payload},
    )
    return "confirmed_this_call" if result is not None else "confirmed_lost_race"


def is_authorized(cs: CampaignStateStore, campaign_id: str) -> bool:
    """What an external consumer (e.g. future A5 lifecycle/objective-
    selection logic) must call to ask 'may this campaign proceed'.
    Strict: only True when state=='registered' AND phase=='confirmed'
    -- nothing looser. Must return False for every intermediate
    recovery state (absent, PENDING-only, COMMITTED-but-not-yet-
    CONFIRMED) and for a malformed/incomplete row."""
    resource_key = resource_key_for(campaign_id)
    row = cs.read(resource_key)
    if row is None:
        return False
    return row.state == REGISTERED and row.payload.get("phase") == "confirmed"


def abandon_stuck_registration(cs: CampaignStateStore, campaign_id: str) -> Optional[int]:
    """The ONLY sanctioned way to give up on a campaign permanently
    stuck at 'registering' (e.g. a crashed original process whose
    recovery is never re-attempted). Explicit, operator-driven,
    never automatic and never timeout-triggered by this module --
    see G0-design.md section 9.5. Transitions registering -> terminal
    directly; returns None if the row isn't in a state this applies to
    (already registered, already terminal, or generation stale)."""
    resource_key = resource_key_for(campaign_id)
    row = cs.read(resource_key)
    if row is None or row.state != REGISTERING:
        return None
    return cs.transition(
        resource_key, row.generation, REGISTERING, TERMINAL,
        {"phase": "abandoned", "reason": "operator-initiated"},
    )
