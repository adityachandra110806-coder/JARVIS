# G2-implementation-v4 — Close G3-v3's Two Findings

Status: **COMPLETE, pending G3-v4**

**Supersedes**: nothing behaviorally — this closes documentation and
test-coverage gaps only. `register()`/`recover()`'s actual logic,
`core/campaign_state.py`, and every previously-passing test are
unaffected; `G3-review-v3.md` items 1/2/3/5 already independently
re-confirmed all of it sound.

## What changed

`core/campaign_registration.py`:
- Module docstring's "Disclosed limitation" section rewritten per
  `G0-design-v4.md`: no longer cites the Attack-7 precedent found not
  to apply; states the narrower, directly-checkable justification
  instead (`is_authorized()` verified never to leak across ~250
  cumulative trials across three review rounds; no current consumer of
  `DecisionLedger` could be misled).
- `recover()`'s docstring rewritten to list and explain all 8 string
  outcomes (previously omitted `"already_confirmed_by_someone_else"`)
  plus the `RuntimeError` fallback, and explicitly distinguishes
  `"confirmed_lost_race"` from `"already_confirmed_by_someone_else"` —
  same ultimate meaning (campaign ends up confirmed), different point
  in `recover()`'s own logic where the race was detected.

`tests/test_campaign_registration.py`:
- 2 new deterministic tests, both exercising the target outcome by
  exact value through the real `recover()` function (not by bypassing
  it with a direct `cs.transition()` call, which is what
  `G3-review-v3.md` specifically flagged as the gap):
  `test_recover_returns_already_confirmed_by_someone_else_by_exact_value`
  (forces a concurrent `recover()` to win between this call's commit
  and its pre-transition re-read) and
  `test_recover_returns_confirmed_lost_race_by_exact_value` (forces a
  concurrent `recover()` to win in the narrower window between the
  pre-transition re-read and the transition call itself).

No change to `core/campaign_state.py` or any other test.

## Test Results

```
$ python -m pytest tests/test_campaign_state.py tests/test_campaign_registration.py -v
...
30 passed in 4.04s
```

Repeated 3× for stability: `30 passed` all three runs (`4.17s`,
`4.11s`, `4.13s`).

Full hermetic suite: `745 passed, 2 skipped, 5 deselected` (745 = 743 +
the 2 new tests) — **zero failures this run**, including
`tests/test_a3_bounded_execution.py`'s previously-flagged flaky test,
consistent with `G2-implementation-v3.md`'s classification of that as
environmental, not a product defect.

## Commit

`ed3ff96` — 4 files changed, 204 insertions / 23 deletions.
`core/campaign_state.py`, `core/decision_ledger.py`, `A5_CONTRACT.md`
unchanged.
