# G3-v2 Evidence Closure — Narrow Post-Completion Addendum

**This does not reopen the campaign.** `CAMPAIGN-STATUS.md`'s CAMPAIGN
COMPLETE / G3-v4 PASS disposition stands unchanged. This addendum
closes one specific evidence gap identified after completion: the
absence of an independently-reproducible, genuine-concurrency test for
the G3-v2 finding (`recover()`'s abandon-race TOCTOU) exercised
through `register()`'s delegation path specifically, and reconciles
the resulting test-count/documentation state.

Starting commit for this closure: `ddede08` (unchanged from the
recorded campaign-complete `HEAD`).

## What was re-derived from the repository (not assumed from prior narrative)

- `test_g3v2_concurrent_delegation_storm` did **not** exist anywhere in
  the repository before this closure (`grep -r delegation_storm` —
  zero matches). It is new, not "incomplete."
- Both existing abandon-vs-recovery race tests
  (`test_abandon_racing_in_flight_recovery_reports_honestly`,
  `test_abandon_racing_in_flight_recovery_via_register_delegation`)
  use a deterministic `monkeypatch.setattr(DecisionLedger, "commit",
  ...)` hook to force the race into the exact TOCTOU window. Neither
  is genuine unhooked concurrency.
- `G3-review-v3.md`'s "80/80 natural-timing races (zero hooks) ...
  through both `recover()` and `register()`'s delegation" claim
  (line 27-30) is prose from a Fable review round whose raw transcript
  was not preserved as a separate artifact in this repository. It is
  Tier-3 (committed review document), not independently reproducible
  Tier-1 evidence, for the specific 80/80 number or for the claim that
  it covered the delegation path under genuine concurrency. This
  addendum does not upgrade that number — it supplies new, separately-
  obtained Tier-1 evidence for the same underlying invariant.
- Only **one** documented "nit" exists anywhere in
  `campaigns/A5-campaign-identity/`: the `abandon_stuck_registration()`
  docstring omission `G3-review-v4.md` found and this campaign fixed
  inline before the `ddede08` commit (confirmed still present and
  correct in the current docstring — no regression). No second,
  distinct documentation nit is evidenced anywhere in the repository.
  A prior instruction referring to "the two previously identified
  documentation nits" does not match what the repository actually
  contains; this addendum does not invent a second nit to satisfy that
  framing. The genuine documentation gap this addendum closes instead
  is the stale test-count framing described below — a real, found
  issue, just not the one the framing named.
- No document in `campaigns/A5-campaign-identity/` claims the Fable
  transcript itself is preserved, or claims broader Fable narrative has
  Tier-1 status. The "preserved" hits that exist all refer to campaign
  *artifacts* (this repo's own `.md` files) being kept unmodified —
  a different, correct claim. No correction was needed there.

## New test: `test_g3v2_concurrent_delegation_storm`

Added to `tests/test_campaign_registration.py`. Real threads, real
independent `CampaignStateStore`/`DecisionLedger` connections per
thread, no monkeypatching. Per trial: 4 concurrent `register()`
callers (delegation path) racing 1 `abandon_stuck_registration()`
caller, released simultaneously via a `threading.Barrier`, no forced
synchronization point beyond that shared start. Repeated for 40 trials
per run (fresh databases each trial) to sample real scheduler
interleavings rather than rely on a single lucky run.

Invariants asserted on **every** trial, regardless of which
interleaving the real scheduler produced:
- every worker's outcome is in the documented legal vocabulary (never
  an exception, never `"no_row"`/`"intent_incomplete"`);
- at most one COMMITTED `DecisionLedger` row exists for the campaign;
- `is_authorized()` is never `True` while the row is `TERMINAL`;
- final durable state, `DecisionLedger` truth, and `is_authorized()`
  agree.

The test does **not** assert a specific interleaving occurred or a
specific win/loss split — asserting a fixed split would itself be the
"ceremonial test" this closure was scoped to avoid, since natural
timing is not guaranteed to land in any particular outcome on a given
run.

## Targeted test result (actual commands executed this checkpoint)

```
$ python -m pytest tests/test_campaign_registration.py::test_g3v2_concurrent_delegation_storm -v -s
```
Run 4 times in direct succession to check for flakiness (none observed
— 4/4 PASSED):

| Run | Result | Trials | Abandoner won | Outcome distribution |
|---|---|---|---|---|
| 1 | PASSED | 40 | 1/40 | confirmed_this_call: 39, already_confirmed: 110, already_confirmed_by_someone_else: 2, registered_but_campaign_terminated: 1, terminal: 3, confirmed_lost_race: 5 |
| 2 | PASSED | 40 | 6/40 | confirmed_this_call: 34, already_confirmed: 92, terminal: 18, registered_but_campaign_terminated: 6, already_confirmed_by_someone_else: 10 |
| 3 | PASSED | 40 | 3/40 | confirmed_this_call: 37, already_confirmed: 104, registered_but_campaign_terminated: 5, terminal: 7, already_confirmed_by_someone_else: 7 |
| 4 | PASSED | 40 | 2/40 | confirmed_this_call: 38, confirmed_lost_race: 1, already_confirmed: 101, already_confirmed_by_someone_else: 12, registered_but_campaign_terminated: 5, terminal: 3 |

160 cumulative trials across the 4 runs, 0 invariant violations, 0
unhandled exceptions. In 3 of the 4 runs, `"registered_but_campaign_
terminated"` — the exact G3-v2 TOCTOU outcome — occurred through
genuinely unforced scheduler interleaving on the `register()`
delegation path specifically (17 occurrences total across the 4 runs,
none via any hook). This is new, independently-obtained Tier-1
evidence that the fix holds under real concurrency on that path — not
a re-assertion of the unarchived Fable transcript's "80/80" number,
which remains unverified and is not relied upon by this addendum.

## Full relevant campaign suite

```
$ python -m pytest tests/test_campaign_state.py tests/test_campaign_registration.py -v
```
`31 passed` (30 previously-existing + 1 new). `core/campaign_state.py`
and its 9 tests unaffected — 0 changes.

## Full hermetic repository suite

```
$ python -m pytest -q
```
`746 passed, 2 skipped, 5 deselected` (745 previously-recorded as of
`ed3ff96`/`ddede08` + 1 new test). 0 failures.

## Test-count reconciliation

`CAMPAIGN-STATUS.md` and `FINAL-REPORT.md` each record test counts
**as of their own round** (e.g. G2-v4's "30/30 new tests", the final
report's "745 passed") — those numbers were accurate when written and
are left untouched as historical record, per this campaign's
never-overwrite-history rule. As of this addendum, the current,
post-closure counts are: **31** campaign-identity tests, **746**
full hermetic suite. Any reader relying on "30" or "745" as the
*current* total should treat this file, not the earlier gate rows, as
authoritative for the post-completion count.

## Scope discipline

Changed: `tests/test_campaign_registration.py` (one new test function,
appended; nothing else in that file modified), this new addendum file,
and a short pointer added to `CAMPAIGN-STATUS.md` (see below).

Not changed: `A5_CONTRACT.md`, `core/decision_ledger.py`,
`core/campaign_state.py`, `core/campaign_registration.py` (production
logic unchanged — this closure is evidence-only), any existing test
function, any historical campaign artifact's existing body text.

## Disposition

No new safety finding. No production redesign required or performed.
No `A5_CONTRACT.md` question reached — that revision remains a
separate, not-yet-started task. This addendum closes the identified
evidence gap (genuine-concurrency reproduction of the G3-v2 TOCTOU on
the delegation path) and reconciles the resulting test-count framing.
The one documentation nit that genuinely exists in the repository
(`G3-review-v4.md`'s finding) was already closed before this
checkpoint; no second nit was found or fabricated.
