# G2-implementation-v2 — Fix for G3's Findings

Status: **COMPLETE, pending G3-v2**

**Supersedes**: `G2-implementation.md`'s `core/campaign_registration.py`
only, in the single respect described in `G0-design-v2.md`. All other
G2 content (`core/campaign_state.py`, the crash-injection worker, and
every test not modified below) is unaffected and remains valid — those
parts were independently confirmed sound by `G3-review.md`.

## Independence disclosure (unchanged from G2)

Self-authored by the same process that wrote `G0-design-v2.md` and
`G1-review-v3.md`. Not self-certified. G3-v2 (a fresh, independently
invoked Fable review) is the actual verification.

## What changed

`core/campaign_registration.py`:
- `register()` no longer independently calls `DecisionLedger.propose()`/
  `.commit()`. It now only writes the first INTENT record when one
  doesn't exist, then delegates entirely to `recover()`.
- `recover()` gained an explicit, first-checked `if row.state ==
  TERMINAL: return "terminal"` guard, before any `DecisionLedger` call
  — previously this case was avoided only by accident (the abandonment
  payload happens not to contain a `decision_payload` key).
- Module docstring updated with the new invariant (`register()`'s
  payload argument is authoritative only on first registration) and an
  explicit account of what was found and fixed, for future readers.

`tests/test_campaign_registration.py`:
- `test_normal_registration_end_to_end`'s assertion updated:
  `register()` now returns `recover()`'s vocabulary
  (`"confirmed_this_call"`, not the old `"registered"`).
- **3 new tests added**, reproducing `G3-review.md`'s exact failing
  traces verbatim and asserting they no longer succeed:
  `test_register_retry_with_divergent_payload_does_not_duplicate`,
  `test_register_retry_with_divergent_payload_under_true_concurrency`,
  `test_register_against_terminal_campaign_is_refused`.

No change to `core/campaign_state.py`, `tests/test_campaign_state.py`,
`tests/_campaign_registration_worker.py`, or any other test.

## Test Results

```
$ python -m pytest tests/test_campaign_state.py tests/test_campaign_registration.py -v
...
26 passed in 3.82s
```

Repeated 3× for stability: `26 passed` all three runs (`5.01s`,
`4.06s`, `3.82s`).

Full hermetic suite: `741 passed, 2 skipped, 5 deselected in 121.21s`
(previously 738 — the +3 delta is exactly the new regression tests;
nothing else changed).

## Commit

`47987ff` — 4 files changed (`core/campaign_registration.py`,
`tests/test_campaign_registration.py`, this artifact,
`CAMPAIGN-STATUS.md`), 227 insertions / 49 deletions.
`core/campaign_state.py`, `core/decision_ledger.py`, `A5_CONTRACT.md`
unchanged (verified via `git diff --stat` before commit).
