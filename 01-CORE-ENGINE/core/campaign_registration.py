"""DORMANT A0-A5 (JV-MNT-611): reviewed, merged, not activated; not reachable from any live entry point.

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
BOOKKEEPING ONLY at write time -- never an independent authorization
claim used to DECIDE that a campaign is authorized. `CONFIRMED`
(`phase == "confirmed"`) is written ONLY after directly, freshly
re-reading `DecisionLedger` and confirming `COMMITTED` -- never
inferred, never assumed from a prior write's return value alone.
`is_authorized()` below, once that marker exists, reads it directly
rather than re-touching `DecisionLedger` on every call -- this is sound
specifically because `DecisionLedger` COMMITTED rows are permanent and
immutable (see `core/decision_ledger.py`), so a marker written only
after a genuine COMMITTED confirmation can never go stale. F-062
(`campaigns/defect-remediation-2026-09-20/RECONCILIATION.md`, 2026-09-25)
flagged the original phrasing here as reading more absolute than that in
isolation -- this paragraph makes the read-path reliance explicit.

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

`register()` delegates to `recover()` -- G3 finding, closed in G0-v2
------------------------------------------------------------------------
An earlier version of this module gave `register()` its own,
independent DecisionLedger-calling sequence, separate from
`recover()`'s. An independent adversarial review
(`campaigns/A5-campaign-identity/G3-review.md`) found this let a
second `register()` call -- ordinary retry behavior, no misuse
required -- propose a *different* payload than the one already stored
in INTENT, producing two independently-COMMITTED `DecisionLedger` rows
for one logical campaign; and let `register()` silently commit a new
row for an already-`terminal` (abandoned) campaign.

Fixed per `campaigns/A5-campaign-identity/G0-design-v2.md`:
`register()`'s only job beyond `recover()` is writing the *first*
INTENT record when none exists. Everything after that -- payload
replay, DecisionLedger interaction, terminal/state checking, CONFIRMED
writing -- is `recover()`'s logic, called directly, never
reimplemented in parallel. **INVARIANT: `register()`'s
`decision_payload` argument is authoritative only for a campaign's
first registration attempt.** On any later call for an existing
`resource_state` row, the durably-stored INTENT payload is
authoritative and the caller's freshly-supplied payload is never
consulted -- a caller needing to register a genuinely different
campaign must use a different `campaign_id`.

Disclosed limitation: `abandon_stuck_registration()` racing an
in-flight `recover()`/`register()` call
-----------------------------------------------------------------------
A second independent adversarial review
(`campaigns/A5-campaign-identity/G3-review-v2.md`) found that
`recover()`'s terminal check runs once, at entry -- a concurrent
`abandon_stuck_registration()` call can still land after that check
passes but before `recover()`'s own `DecisionLedger` commit, producing
a `DecisionLedger` COMMITTED row for a campaign that ends up
`terminal`. This is an ACCEPTED, DISCLOSED design decision
(`campaigns/A5-campaign-identity/G0-design-v3.md`, justification
corrected in `campaigns/A5-campaign-identity/G0-design-v4.md`), not an
oversight. The justification is narrower than "this is philosophically
correct by analogy": a third independent review
(`campaigns/A5-campaign-identity/G3-review-v3.md`) found the
originally-cited precedent doesn't actually apply to this module's own
state machine, so the decision rests instead on what has been directly
and repeatedly verified about *this system*: `is_authorized()` -- the
one sanctioned consumer boundary -- has never been observed to return
a false positive under this race, across roughly 250 cumulative trials
spanning three independent review rounds, and no code in this
repository currently reads `DecisionLedger` in a way an orphaned commit
could mislead (verified by repository-wide search). What IS guaranteed
is an honest return value: `recover()`/`register()` report
`"registered_but_campaign_terminated"` for this case, never the
misleading `"confirmed_lost_race"` an earlier version returned.
Eliminating the underlying race (rather than accepting and honestly
reporting it) would require a lease/mutex mechanism this primitive
does not provide -- the same "lease vs. generation semantics" question
the original design campaign left explicitly unresolved.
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


def recover(cs: CampaignStateStore, ledger: DecisionLedger, campaign_id: str) -> str:
    """Idempotent, crash-safe recovery: never trusts the campaign-state
    row's own INTENT/CONFIRMED marker as truth about whether
    `DecisionLedger` committed -- always re-derives that fact by
    directly querying `DecisionLedger`, because `propose()`/`commit()`
    are both idempotent and safely re-callable from any prior state.
    Safe to call any number of times, from any point, by any number of
    concurrent callers -- including as the sole logic `register()`
    delegates to below.

    Returns one of (8 outcomes; the exact-value distinction between
    "confirmed_lost_race" and "already_confirmed_by_someone_else"
    matters and is tested by name -- see
    tests/test_campaign_registration.py -- do not conflate them when
    extending this function):

    - "no_row" -- nothing durable exists yet for this campaign_id.
    - "terminal" -- a permanently abandoned campaign (see
      `abandon_stuck_registration()`); checked FIRST, before any
      DecisionLedger call is attempted.
    - "intent_incomplete" -- an INTENT row exists but carries no
      decision_payload; nothing to recover.
    - "already_confirmed" -- this row was already confirmed before
      this call started (read at entry).
    - "already_confirmed_by_someone_else" -- a concurrent writer
      confirmed the row between this call's own DecisionLedger commit
      and its re-read just before attempting the CONFIRMED transition
      -- this call never attempted that transition at all.
    - "confirmed_this_call" -- this call itself won the CONFIRMED
      transition.
    - "confirmed_lost_race" -- this call's own CONFIRMED transition
      attempt failed because a concurrent writer's CONFIRMED write won
      first (the row IS `registered`/confirmed on re-read) -- the
      campaign IS correctly confirmed; this call just wasn't the one
      that did it. Distinct from "already_confirmed_by_someone_else"
      only in *when* the race was detected (before vs. at the
      transition attempt); both mean the campaign ended up confirmed.
    - "registered_but_campaign_terminated" -- this call's own CONFIRMED
      transition attempt failed because a concurrent
      `abandon_stuck_registration()` call landed AFTER this call's
      DecisionLedger commit but before its own CONFIRMED transition --
      see the module docstring's "Disclosed limitation" section. NOT a
      success: the campaign ends up `terminal`, `is_authorized()` is
      `False`, but the DecisionLedger COMMITTED row is retained as an
      accepted fact (`campaigns/A5-campaign-identity/G0-design-v4.md`).

    Raises `RuntimeError` if the final CONFIRMED transition fails for
    any reason other than the two cases above -- per
    `core/campaign_state.py`'s own CAS guarantees, a failed transition
    from `REGISTERING` with a freshly-read generation can only mean
    the row became `REGISTERED` or `TERMINAL`; any other observed state
    is a genuine integrity failure, never papered over with an
    invented default.
    """
    resource_key = resource_key_for(campaign_id)
    decision_id = decision_id_for(campaign_id)

    row = cs.read(resource_key)
    if row is None:
        return "no_row"
    if row.state == TERMINAL:
        return "terminal"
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
    if result is not None:
        return "confirmed_this_call"

    # The CAS failed. Per campaign_state.py's own guarantees, a failed
    # transition from REGISTERING with a freshly-read generation can
    # only mean the row is no longer REGISTERING -- it is either
    # REGISTERED (someone else's CONFIRMED write won) or TERMINAL (a
    # concurrent abandon_stuck_registration() landed between our
    # DecisionLedger commit above and this transition attempt -- see
    # module docstring's "register() delegates to recover()" section
    # and campaigns/A5-campaign-identity/G0-design-v3.md). Re-read to
    # report which, honestly -- never assume the pre-fix default.
    final_row = cs.read(resource_key)
    if final_row.state == TERMINAL:
        return "registered_but_campaign_terminated"
    if final_row.payload.get("phase") == "confirmed":
        return "confirmed_lost_race"
    raise RuntimeError(
        f"unexpected final state after failed CONFIRMED transition: {final_row!r}"
    )


def register(
    cs: CampaignStateStore,
    ledger: DecisionLedger,
    campaign_id: str,
    decision_payload: Any,
) -> str:
    """The 'original' campaign-start caller's entry point. Writes the
    FIRST INTENT record if none exists yet, then delegates entirely to
    `recover()` -- never reimplements DecisionLedger interaction in
    parallel (see module docstring: this delegation is what closes the
    G3-review.md findings). `decision_payload` is used only for that
    first INTENT write; on any later call for an existing campaign it
    is ignored in favor of the durably-stored payload `recover()`
    reads.

    Returns whatever `recover()` returns (see its docstring) -- most
    commonly "confirmed_this_call" (this call wrote CONFIRMED),
    "confirmed_lost_race"/"already_confirmed"/"already_confirmed_by
    _someone_else" (the campaign is registered either way; a
    concurrent caller or an earlier call did it), or "terminal" (the
    campaign was already abandoned -- this call did NOT register it,
    regardless of the payload supplied).
    """
    resource_key = resource_key_for(campaign_id)
    decision_id = decision_id_for(campaign_id)

    existing = cs.read(resource_key)
    if existing is None:
        cs.create(
            resource_key, REGISTERING,
            {"phase": "intent", "decision_id": decision_id, "decision_payload": decision_payload},
        )

    return recover(cs, ledger, campaign_id)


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
    (never registered at all -- no row exists yet; already registered;
    already terminal; or generation stale)."""
    resource_key = resource_key_for(campaign_id)
    row = cs.read(resource_key)
    if row is None or row.state != REGISTERING:
        return None
    return cs.transition(
        resource_key, row.generation, REGISTERING, TERMINAL,
        {"phase": "abandoned", "reason": "operator-initiated"},
    )
