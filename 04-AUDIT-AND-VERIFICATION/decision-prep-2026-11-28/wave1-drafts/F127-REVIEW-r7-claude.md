# F-127 review, round 7 (independent Claude reviewer, read-only)

- Branch: fix/f127-scanner-coverage-closure, worktree D:\jarvis-work\f127-fix
- HEAD cd637bd (fix(f127): restore base nested-scope tracing; anchor temp pattern; layout-based workspace prune); base 87aaf21
- Files: 01-CORE-ENGINE/tools/interpreter_trace.py (+57/-5), 01-CORE-ENGINE/tests/test_steps_2_5.py (+79)
- Inputs read: R-f127-fix-r1..r6 RESULT.md
- Date: 2026-11-29

## CONFIRMED

- **CONFIRMED: the tracer region is byte-equivalent to base apart from the file closure.** `git diff 87aaf21..HEAD` touches only `import re` (:56), the `with open` closure in `scan_file` (:500-501), and the new pruning code in `scan_repo` (:530-592). `FunctionTracer` (incl. `visit_FunctionDef`, `calls_with_taint`) and the `ast.walk` loop in `scan_file` have no hunks. A line-by-line comparison of lines 1-527 against `git show 87aaf21:...` showed only those lines. (The only other mismatch was an em-dash in the module docstring, which comes from PowerShell decoding; git reports no change there.) I also ran an exec probe that loads both base and HEAD scanners on three nested fixtures: forward(path)->outer(path)->inner() (the r6 regression), nested async with captured taint, and class+lambda inside a function. Findings matched exactly in all three. **The r6 indirect-HIGH regression is fixed.**
- **CONFIRMED: every earlier pruning finding (r1-r6) stays fixed.** Probe tree, using HEAD `scan_repo`:
  - Kept: `.claude/hooks/guard.py`, `.github/s.py`, `UsersAppDataLocalTemplates/`, `users_appdata_local_templates/`, `01-CORE-ENGINE/core/workspace/`, `src/workspace/`, `01-CORE-ENGINE/app_workspace/`, and `attest_signing.py`, `latest_test_helper.py`, `contest.py`.
  - Pruned: `.claude/worktrees/`, `.f041_after_tmp`, `.review_fix_full_01`, `.review_20260911_baseline`, both `UsersDELLAppDataLocalTempjarvis_f040_{after,baseline}_<hex>` trees, `workspace/` at the repo root, `01-CORE-ENGINE/workspace/`, `tests/`, `test_x.py`, `x_test.py`.
  - Alternate roots: `.claude` + trailing separator, `.CLAUDE`, `.` from inside `.claude`, and `.` from inside `.CLAUDE` each give only the hook. An explicitly selected worktree, workspace, or flattened temp tree is still scanned.
  - Deployed layout: `scan_repo(app)`, `.` from inside `app/`, and the deploy root all keep `app/workspace/x.py`, so the r6 scan-root issue is fixed.
  - Scanning from `01-CORE-ENGINE` or `.` inside it prunes nothing in production.
  - Regex anchoring (:538) is correct. `Templates` without a `_<16+ hex>` suffix is kept.
- **CONFIRMED: the test-filename filter and file closure are correct.** :589 skips only names that start with `test_` or end with `_test.py`. :584 drops any walk under a `tests` path component. :500-501 closes the handle on success and on read error (`test_scan_file_closes_source`, :312). Decode and parse errors raise after the `with` block exits, so they are covered too.
- **CONFIRMED: the tests pass.** `python -m pytest -q -p no:cacheprovider tests/test_steps_2_5.py --basetemp D:\jarvis-work\pytest-tmp\f127-r7-claude\a`, run from the worktree's 01-CORE-ENGINE, gave **35 passed**.
- **CONFIRMED: the live-checkout counts match.** With `PYTHONPATH=D:\jarvis-work\f127-fix\01-CORE-ENGINE`, `python -m tools.interpreter_trace .` from C:\Users\DELL\Downloads\jarvis-h0 reported **CRITICAL 0 / HIGH 10 / total 15 (5 MEDIUM)**. All findings are under `.\01-CORE-ENGINE\`. The `interpreter_trace.py:499` MEDIUM is the live checkout's own base copy of the file, which is expected.
- **CONFIRMED: PR #10 needs one decorator removed.** I ran origin/test/fable-periph-tests `tests/test_fable_periph_interpreter_trace.py` against the HEAD scanner. All three `test_production_file_with_test_substring_is_scanned[...]` cases fail as **XPASS(strict)**. When F-127 and PR #10 are combined, remove the `@pytest.mark.xfail(strict=True, ...)` decorator at lines 471-474. Keep the parametrize at :470 and the assertion. The F-110 BOM xfail (:477-480) still xfails and stays until F-110 lands; F-110 then needs rebasing onto this tip.

## SUSPECTED

- **SUSPECTED (scope and record, not a code defect): the "nested-definition check" part of F-127 is no longer delivered.** The Council-approved F-127 scope names four items. The nested-definition item has been reverted to base behaviour on purpose, so the base duplicate-reporting behaviour r1 reproduced for nested functions is back. The record (FINDINGS / PR Decision) should say F-127 closes three of the four items and that the nested-definition item is deferred or needs separate disposition. It should not be recorded as fully closed.

## NIT

- `interpreter_trace.py:584`: a small behaviour change from base for a relative `tests` root. `scan_repo("tests")` with the default `skip_tests=True` returns 1 finding on base and 0 on HEAD, because base's `os.sep+"tests"+os.sep` substring check missed a leading relative `tests`. `--include-tests` still works. This is consistent with intent; it just isn't documented.
- `interpreter_trace.py:574-577`: any directory named `01-CORE-ENGINE` makes its `workspace/` child pruned, e.g. `plugins/01-CORE-ENGINE/workspace/`. This is by design (layout-keyed) and has no instance in the repo.
- `interpreter_trace.py:567`: root-level hidden pruning depends on the scan root. `01-CORE-ENGINE/.hidden/x.py` is kept when scanning from the repo root but pruned when scanning from `01-CORE-ENGINE`. `01-CORE-ENGINE/.campaign` has no .py files today.
- `interpreter_trace.py:535`: the dated-scratch regex is still redundant with the hidden-directory rule (carried over from r3).
- `test_steps_2_5.py:431`: one blank line instead of two before the new test (PEP 8 only).

VERDICT: PASS
