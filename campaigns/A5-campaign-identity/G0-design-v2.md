# G0-design-v2 — Narrow Revision: `register()` Entry-Point Discipline

Status: **DESIGN REVISION** (pending fresh G1 attack on this specific change, then G2/G3)

**Supersedes**: `G0-design.md` section 8 only, in the single respect
described below. Every other section of `G0-design.md` remains
authoritative and unchanged — this is not a re-derivation of the
primitive (`core/campaign_state.py`'s generation-CAS mechanism is
untouched and unquestioned by this revision), only a correction to
one under-specified corner of the registration protocol.

## Why this revision was required

`G3-review.md` (commit `bc98d98`) found, via independent blind
adversarial review of the real implementation, that `register()` (the
"original campaign-start caller" entry point) does not replay the
durably-stored INTENT payload the way `recover()` correctly does, and
does not check for an already-`terminal` row before touching
`DecisionLedger`. Both gaps let a second call to `register()` — under
ordinary retry behavior, no raw-SQL misuse required — produce a
second, independently-COMMITTED `DecisionLedger` row for one logical
campaign, violating the module's own documented "DecisionLedger
COMMITTED is the sole authoritative fact" invariant.

**Root cause, traced precisely**: `G0-design.md` §8 specified the
payload-fidelity and state-checking discipline explicitly for the
*recovery* path ("recovery MUST read `decision_payload` from the
durable INTENT record verbatim... never reconstruct... from any other
source") but described `register()`'s own sequence only as a linear,
single-execution walkthrough ("1. create() an INTENT row... 2.
propose()+commit()... 3. re-check... 4. transition to registered"),
never addressing what `register()` itself must do if called again
against an *existing* row. The implementation faithfully built exactly
what was specified for each entry point — the gap was in the
specification, not a departure from it.

## What evidence changed

`G3-review.md`'s two findings, both reproduced against the real code
(not hypothetical): a sequential-retry case and a true-concurrency case
(two threads racing `register()` with divergent payloads), both
producing 2 COMMITTED `DecisionLedger` rows for one `campaign_id`. Also
a related case: `register()` called against an already-`terminal` row
silently commits a new `DecisionLedger` fact and returns a value that
falsely claims success.

## The correction

**`register()` and `recover()` must not be two independently-specified
code paths that can drift apart.** `register()`'s only job that
`recover()` does not already do is durably writing the *first* INTENT
record when none exists yet. Everything after that — payload replay,
`DecisionLedger` interaction, state/terminal checking, CONFIRMED
writing — is identical in both cases and must be **the same logic,
not a parallel reimplementation of it**.

Corrected specification:

```
register(campaign_id, decision_payload):
    if no resource_state row exists for this campaign_id:
        create() the INTENT row, storing decision_payload verbatim
    # from here on, delegate entirely to recover()'s logic --
    # do NOT re-propose using the caller's freshly-passed payload;
    # recover() always uses the row's OWN stored decision_payload.
    return recover(campaign_id)
```

This closes both findings structurally, not by adding a parallel check
that could itself drift out of sync later:
- **Finding 1 (payload divergence)**: a second `register()` call for an
  existing campaign now takes the exact same path `recover()` already
  takes — it reads the *stored* `decision_payload`, never the second
  call's freshly-passed (possibly divergent) one. The caller's second
  payload argument is simply never used once a row already exists —
  this must be documented plainly as intentional, not silently
  discarded without explanation.
- **Finding 2 (terminal bypass)**: `recover()` must gain an **explicit**
  terminal-state check (it currently avoids this failure only by
  accident, because `abandon_stuck_registration()`'s payload happens
  not to contain a `decision_payload` key, causing `recover()` to
  return `"intent_incomplete"` without ever calling `DecisionLedger` —
  this is fragile, not designed, and must not be relied upon). Add,
  as the *first* check after reading the row: `if row.state ==
  TERMINAL: return "terminal"` — before any `DecisionLedger` call is
  attempted, for either entry point, since `register()` now delegates
  to `recover()`.

## Additional invariant this revision adds (not previously stated)

**INVARIANT (new)**: `register()`'s payload argument is authoritative
**only** for a campaign_id's *first* registration attempt. On any
subsequent call for an already-existing `resource_state` row —
whether via `register()` or `recover()` — the durably-stored INTENT
payload is authoritative and the caller's freshly-supplied payload
(if any) is never consulted. A caller that needs to register a
genuinely different campaign must use a different `campaign_id`
(consistent with `G0-design.md`'s existing "no reuse after terminal"
invariant for `resource_key`) — it may not "update" an existing
campaign's registration payload through either entry point. If this
is ever insufficient for a real caller's needs, that is a new,
separately-authorized design question, not something either entry
point may resolve silently.

## What this revision does NOT change

- `core/campaign_state.py` — untouched. The generation-CAS mechanism,
  the delete-forbidding trigger, and the unconditional terminal guard
  are unaffected and were independently re-verified sound by
  `G3-review.md`.
- `core/decision_ledger.py` — untouched, as always.
- `is_authorized()` — untouched; `G3-review.md` confirmed it never
  produced a false positive under either finding, and this revision
  doesn't change why.
- `abandon_stuck_registration()` — untouched in behavior; it remains
  the sole sanctioned way to reach `terminal` from `registering`.

## Required for G1 (next step)

A fresh, narrow adversarial pass specifically attacking: (a) that
`register()` calling `recover()` internally doesn't reintroduce any of
the races `G1-review-v2.md` already closed (it shouldn't — `recover()`
was always meant to be safe to call from arbitrary concurrent
contexts, including implicitly from a co-located `register()` call, and
this is now just one more caller of an already-proven-idempotent
function), and (b) that Finding 1/Finding 2's exact reproductions from
`G3-review.md` no longer succeed against the corrected specification.
