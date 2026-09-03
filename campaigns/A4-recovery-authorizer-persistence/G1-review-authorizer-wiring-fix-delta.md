# G1 Review — Delta review of fix commit `093c8c9` (per Council `CR-010-DEC-1`)

**Verdict: PASS.**

Independent, delta-focused review of exactly the `917e3c6..093c8c9`
delta — fresh instance, no recommendation supplied, commissioned per
Council decision `JARVIS-A5-CAMPAIGN-CR-010-DEC-1`'s five explicit
conditions. Narrower in scope than the full implementation review by
design (Council did not require re-litigating the whole
`_close_recovery()` priority ordering, only whether this specific fix
is correct and doesn't disturb it), but no less rigorous.

Reproduced in full below, exactly as returned by the reviewer.

---

# Independent Delta Review — Fix Commit `093c8c9` (per Council `CR-010-DEC-1`)

## Verdict: **PASS**

The fix in `093c8c9` genuinely and narrowly closes the observability gap found in `917e3c6`, does not disturb any other branch of `_close_recovery()`'s priority logic, remains protected by the existing best-effort logging guard, and is backed by a regression test I independently confirmed is falsifiable (fails on the pre-fix code, passes on the fix). Full suite is green. Scope is exactly the two files Council's conditions named. One cosmetic (non-blocking) wording nit is disclosed below.

---

## 1. Scope of the delta (Condition 5)

```
git diff --stat 917e3c6..093c8c9
 core/mission_runner.py       | 11 +++++++++++
 tests/test_mission_runner.py | 18 ++++++++++++++++--
 2 files changed, 27 insertions(+), 2 deletions(-)
```

Exactly two files, both named by Council's condition. No production scope drift. (Confirmed further that `093c8c9..HEAD` — two later report/handover commits, `12a0469` and `123dd6f` — touch neither file: `git diff --stat 093c8c9..HEAD -- core/mission_runner.py tests/test_mission_runner.py` is empty, so the current tree's `_close_recovery` is byte-identical to what `093c8c9` produced.)

## 2. The fix itself, hand-traced (Conditions 2, 3, 7)

Current code, `core/mission_runner.py:1458-1472`:

```python
if guard_exc is not None:
    if record_exc is not None:
        self._log_close_recovery_secondary_failure(guard_exc, None, record_exc)
    raise guard_exc
if record_exc is not None:
    raise record_exc
```

- **`guard_exc` still wins**: `raise guard_exc` is unconditional inside the outer `if guard_exc is not None:` block — it executes whether or not the nested log call ran. Traced and empirically confirmed: `test_guard_and_record_recovery_both_raise_guard_wins` asserts `pytest.raises(ClaimReconciled)` around `runner.run(...)` and this still passes (see §4).
- **`record_exc` is now observably logged**: the log call fires only when both `guard_exc` and `record_exc` are set — exactly the previously-silent combination. Argument mapping into `_log_close_recovery_secondary_failure(self, primary, guard_exc, record_exc)` is `primary=guard_exc` (correctly identifies the exception that is about to win/propagate), `guard_exc=None` (correctly suppresses the "guard.end_attempt() raised..." print block, since guard_exc isn't a pre-empted secondary here — it's the winner), `record_exc=record_exc` (correctly triggers the "record_recovery() raised..." print block). This is exactly right: it logs the one exception being dropped, not the one being raised.
- **Still routes through the same blanket protection**: `_log_close_recovery_secondary_failure` (`:1474-1505`) is unmodified by this diff. Its entire body remains wrapped in `try: ... except BaseException: pass` (`:1489-1505`). The fix adds a *call site*, not a new code path inside the helper — so a logging failure (e.g. closed stderr) still cannot raise back into `_close_recovery` and cannot pre-empt `guard_exc`. Confirmed by re-running the pre-existing `test_close_recovery_logging_failure_does_not_mask_primary` as part of the full suite below (still passing, unmodified by this diff).
- **No other branch touched**: I enumerated all four `(already_propagating, guard_exc, record_exc)` combinations reachable at this point in the method:
  - `already_propagating is not None` — branch above this diff, byte-identical, not touched.
  - `guard_exc` set, `record_exc` None — new `if record_exc is not None:` is false, falls straight to `raise guard_exc`, identical to pre-fix behavior.
  - `guard_exc` None, `record_exc` set — untouched `if record_exc is not None: raise record_exc` at `:1471-1472`, identical to pre-fix, still unlogged (correct: nothing was pre-empted in this case, so no log is owed).
  - both None — falls through, implicit `None` return, unchanged.

  Only the fourth listed combination — `already_propagating is None`, both `guard_exc` and `record_exc` set — changed, exactly matching the one gap the prior review identified.

## 3. Minor wording nit (disclosed, non-blocking)

The reused print template in the helper says `"pre-empted by already-propagating {primary}"` (`:1500-1502`). In this new call site, `guard_exc` (passed as `primary`) is not actually "already propagating" at the moment of the call — it starts propagating one line later via `raise guard_exc`. This is a cosmetic imprecision inherited from reusing the helper's existing message template across two semantically-distinct call sites (one where the primary genuinely was already propagating via `sys.exc_info()`, one where it's merely the higher-priority local result). It could mildly mislead someone reading raw stderr during an incident, but it does not affect correctness, does not affect the test assertions (which only check type-name substrings), and does not create any masking risk. Not blocking.

## 4. Regression test validity (Condition 4, task item 4)

Read the full current test (`tests/test_mission_runner.py:2034-2079`). It exercises exactly the target combination: `ReconciledGuard.end_attempt()` raises `ClaimReconciled`, `RecordRecoveryExplodingAuthorizer.record_recovery()` raises `RecordRecoveryRetryExhausted`, and nothing else is propagating (no `prior_failure`, dispatch already succeeded). New assertions:

```python
captured = capsys.readouterr()
assert "record_recovery()" in captured.err
assert "RecordRecoveryRetryExhausted" in captured.err
assert "ClaimReconciled" in captured.err
```

I did not take on faith that this is a genuine regression test — I built a throwaway worktree at `917e3c6` (pre-fix production code), copied in the *current* (post-fix) test file, and ran the targeted test against it:

```
FAILED tests/test_mission_runner.py::test_guard_and_record_recovery_both_raise_guard_wins
AssertionError: assert 'record_recovery()' in ''
 +  where '' = CaptureResult(out='', err='').err
```

`captured.err` was empty against the pre-fix code — confirming this is a real, falsifiable regression test, not one that passes for an unrelated reason. The worktree was removed afterward (`git worktree remove --force`); `git status`/`git diff --stat` on the main repo confirm no tracked-file residue from this check.

## 5. Test runs (Condition 4) — actually executed

Targeted test, current tree:
```
python -m pytest -q tests/test_mission_runner.py::test_guard_and_record_recovery_both_raise_guard_wins -v
1 passed in 0.78s
```

Full suite, current tree (HEAD `123dd6f`, two commits past `093c8c9`, neither touching either reviewed file):
```
python -m pytest -q
868 passed, 2 skipped, 5 deselected, 2 warnings in 148.92s
```
Zero failures. The 2 skips and 5 deselections match the pattern from the prior `917e3c6` review (pre-existing Windows-symlink skips and live-marker deselections, unrelated to this fix). The 2 warnings are pre-existing Pillow deprecation warnings in an unrelated capability module, not new.

## Summary against Council's five conditions

| # | Condition | Result |
|---|---|---|
| 1 | Inspect `917e3c6..093c8c9` delta | Done — full diff read, both files |
| 2 | `guard_exc` still wins, `record_exc` observably logged | Confirmed by hand-trace and by test run |
| 3 | Logging helper still incapable of masking primary | Confirmed — helper's blanket `try/except BaseException: pass` unmodified, fix only adds a call site |
| 4 | Run targeted test + full green suite, real output | Both run; targeted 1 passed, full suite 868 passed/2 skipped/0 failed; pre-fix regression-validity independently verified via throwaway worktree |
| 5 | No unrelated production scope changed | Confirmed — exactly `core/mission_runner.py` and `tests/test_mission_runner.py`, nothing else, including no drift in the two commits since |

No blocking issues found. This delta genuinely satisfies all five Council conditions and, in my independent judgment, is ready to return to Council for the production-commitment decision — with the one cosmetic message-wording nit in §3 disclosed for awareness, not as a blocker.

---

## Disposition

Pending Council decision `JARVIS-A5-CAMPAIGN-CR-011`.
