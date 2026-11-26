# G0-design-v3 — Adjudication of the `recover()`/Abandon TOCTOU

Status: **DESIGN DECISION RECORDED** (pending G1-v4 attack, then G2-v3, then G3-v3)

**Supersedes**: nothing in `G0-design.md`/`G0-design-v2.md` is
retracted. This adds an explicit resolution for a boundary condition
`G3-review-v2.md` found that no prior round specified: a concurrent
`abandon_stuck_registration()` call racing an in-flight `recover()`/
`register()` call.

## The two questions, adjudicated

### Question 1 — is the `DecisionLedger` commit itself wrong?

**Decision: No. This is accepted as a legitimate historical fact, not
a defect to eliminate.**

`recover()`'s terminal check, at the instant it runs, correctly
observes the campaign as `registering` — a genuinely valid,
non-terminal state at that moment. Proceeding to commit is not acting
on stale or incorrect information; it is acting on the true state as
it existed when the decision was made. That the campaign was *also*
being abandoned concurrently does not retroactively make the earlier,
correctly-observed decision false.

This reading has direct precedent already established earlier in this
same campaign, not invented for this adjudication:
- The original architectural investigation's Attack 7 (cross-store
  consistency) explicitly found "lifecycle TERMINAL, registration
  remains COMMITTED... this is actually correct, expected behavior...
  registration is a permanent historical fact... it's supposed to
  remain COMMITTED forever even after the campaign's lifecycle reaches
  TERMINAL — no inconsistency here."
- That finding was about the ordering *register-then-abandon*; this
  finding is about the ordering *concurrent-register-and-abandon*. The
  underlying principle is the same: `DecisionLedger` records a fact
  about a point in time, not a live-updating claim about the present.
  `A5_CONTRACT.md` §8's own distinction (an OBSERVED FACT about the
  past does not change because an INFERRED STATE about the present
  does) is the general form of this same principle, and this campaign
  has consistently deferred to it.

**What would be required to actually prevent the commit** (eliminate
the race, not just document it): `recover()` would need to hold
exclusive ownership of the resource for the full duration of its
`DecisionLedger` interaction, such that a concurrent
`abandon_stuck_registration()` could not proceed until `recover()`
released it. This is precisely the "lease vs. generation semantics"
question the *original* design campaign (before this campaign
directory existed) explicitly left as **UNRESOLVED** — inventing a
lease/mutex mechanism now, inside a narrow bugfix revision, would be
exactly the kind of unauthorized architectural expansion this campaign
has repeatedly declined to do without its own dedicated design work.
**Not attempted here.**

### Question 2 — is the return value wrong?

**Decision: Yes, unconditionally, regardless of how Question 1 is
resolved.** `"confirmed_lost_race"` asserts "the campaign is still
correctly confirmed" (per its own docstring). When the row's actual
final state is `terminal`, that assertion is false, full stop — this
is a real defect, not a disclosure question.

## The fix

After the final `cs.transition(..., REGISTERING, REGISTERED, ...)`
call in `recover()` fails (returns `None`), the current code
unconditionally returns `"confirmed_lost_race"`. It must instead
re-read the row and report the *actual* reason:

```
result = cs.transition(resource_key, latest.generation, REGISTERING, REGISTERED, {...})
if result is not None:
    return "confirmed_this_call"

final_row = cs.read(resource_key)
if final_row.state == TERMINAL:
    return "registered_but_campaign_terminated"   # NEW outcome:
    # DecisionLedger IS committed (this is accepted, per Question 1)
    # but the campaign itself ended up terminal -- concurrent with
    # this recovery attempt. Callers must not treat this as success.
if final_row.payload.get("phase") == "confirmed":
    return "confirmed_lost_race"   # the pre-existing, correct case:
    # someone else's CONFIRMED write won -- campaign IS confirmed.
raise RuntimeError(
    f"unexpected final state after failed CONFIRMED transition: {final_row!r}"
)
```

The `raise RuntimeError` branch is deliberate, not an oversight: per
`core/campaign_state.py`'s own CAS guarantees, a failed transition from
`REGISTERING` with a fresh generation can only mean the row is no
longer `REGISTERING` — i.e., it is either `REGISTERED` (someone else's
CONFIRMED write) or `TERMINAL` (an abandon). If it is neither, that is
a genuine integrity failure requiring investigation, not a state this
function should paper over with an invented default — consistent with
this module's existing fail-closed discipline for malformed state.

**New outcome added to `recover()`'s (and `register()`'s, via
delegation) documented vocabulary**: `"registered_but_campaign
_terminated"`. Any future consumer wiring beyond `is_authorized()`
(which is unaffected — it correctly reads `terminal` and returns
`False` regardless of this outcome string) must treat this outcome as
**not a success**, distinctly from `"confirmed_this_call"`/
`"confirmed_lost_race"`/`"already_confirmed"`.

## Disclosure to carry forward (module docstring, not just this artifact)

`core/campaign_registration.py`'s docstring must state plainly: a
`DecisionLedger` `COMMITTED` row **can** exist for a campaign whose
`resource_state` shows `terminal`, if `abandon_stuck_registration()`
raced an in-flight recovery. This is an accepted, disclosed design
choice (Question 1), not an oversight. `is_authorized()` remains
correct in this case; nothing that trusts only `is_authorized()` is
affected. A caller needing a stronger guarantee (no `DecisionLedger`
commit ever survives a concurrent abandon) is not served by this
module as designed — that would require the deferred lease/mutex work
noted above, out of scope here.

## What this does NOT change

`core/campaign_state.py` — untouched, unaffected. The
divergent-payload and terminal-*before*-recovery-starts fixes from
`G0-design-v2.md` — untouched, unaffected; `G3-review-v2.md`
independently re-confirmed both still hold.

## Required for G1-v4 (next step)

Direct reproduction of `G3-review-v2.md`'s exact race, confirming: (a)
the return value is now accurate (`"registered_but_campaign
_terminated"` when the row ends up terminal, never a false
`"confirmed_lost_race"`), (b) `is_authorized()` still never leaks, (c)
no regression in anything `G1-review-v2.md`/`G1-review-v3.md`/
`G3-review.md`/`G3-review-v2.md` already verified.
