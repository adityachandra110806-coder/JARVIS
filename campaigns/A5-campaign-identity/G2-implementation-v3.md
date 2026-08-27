# G2-implementation-v3 — Fix for G3-v2's TOCTOU Finding

Status: **COMPLETE, pending G3-v3**

**Supersedes**: `G2-implementation-v2.md`'s `recover()` return-value
logic only, per `G0-design-v3.md`. `register()`'s delegation shape,
`core/campaign_state.py`, and everything else from G2/G2-v2 are
unaffected and remain valid (`G3-review-v2.md` independently
re-confirmed all of it).

## Independence disclosure (unchanged)

Self-authored. Not self-certified. G3-v3 (a fresh Fable invocation) is
the actual verification.

## What changed

`core/campaign_registration.py`:
- `recover()`'s final-CAS-failure branch no longer unconditionally
  returns `"confirmed_lost_race"`. It re-reads the row and reports the
  true outcome: `"confirmed_lost_race"` only when the row is actually
  `registered`/confirmed; `"registered_but_campaign_terminated"` when
  the row is `terminal` (the TOCTOU case); a `RuntimeError` for any
  other, genuinely unexpected final state (fail-closed, matching this
  module's existing discipline for malformed state).
- `recover()`'s docstring updated with the new outcome.
- Module docstring gained an explicit "Disclosed limitation" section
  per `G0-design-v3.md`'s requirement: the `DecisionLedger` commit
  itself is accepted as a legitimate historical fact (Question 1), only
  the return-value dishonesty is treated as a defect (Question 2).

`tests/test_campaign_registration.py`:
- 2 new tests, both deterministic (via a monkeypatched
  `DecisionLedger.commit()` that fires a real, independent
  `abandon_stuck_registration()` call at the exact instant needed,
  removing any dependence on thread-scheduling luck):
  `test_abandon_racing_in_flight_recovery_reports_honestly` (via
  `recover()` directly) and
  `test_abandon_racing_in_flight_recovery_via_register_delegation` (via
  `register()`, confirming the delegation carries the fix).

No change to `core/campaign_state.py` or any other test file.

## Test Results

```
$ python -m pytest tests/test_campaign_state.py tests/test_campaign_registration.py -v
...
28 passed in 5.66s
```

Repeated 3× for stability: `28 passed` all three runs (`3.99s`,
`3.97s`, `4.30s`).

Full hermetic suite: first run showed
`1 failed, 742 passed, 2 skipped, 5 deselected` —
`tests/test_a3_bounded_execution.py::test_randomized_temp_name_polling
_race_has_no_destructive_or_torn_result`, a test with no relationship
to this campaign (`git diff --stat` against `core/executor.py` and
that test file: empty — neither was touched by any commit in this
campaign). **Classified as a pre-existing environmental/timing
flake, not a product defect**: passed 3/3 in isolation, and passed
cleanly (`743 passed, 2 skipped, 5 deselected`, zero failures) on an
immediate full-suite re-run with no code change in between. Recorded
here per this campaign's own test-harness-vs-product-failure
classification requirement, not silently omitted.

## Commit

`f35494c` — 4 files changed, 218 insertions / 4 deletions.
`core/campaign_state.py`, `core/decision_ledger.py`, `A5_CONTRACT.md`
unchanged.
