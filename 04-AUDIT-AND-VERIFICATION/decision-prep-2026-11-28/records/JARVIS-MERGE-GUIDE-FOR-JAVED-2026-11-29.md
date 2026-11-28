# JARVIS H0: merge guide for Javed (prepared by Claude, 2026-11-29)

Repo: github.com/adityachandra110806-coder/JARVIS. **You are the only person who merges.** Claude and Codex never merge.
Master is now **0e4e50a**: you merged PR #1 and PR #11 on 2026-11-29 00:07 IST.

> **Please note:** PR #1 had a recorded owner decision of **DEFER until a real Linux Gate B PASS** (G-1(b), Aditya, 2026-11-28). Gate B has not run (the target host, B4, is deferred). Aditya has been told. Please confirm with him whether to keep the merge or revert it through a PR.

## How this was checked
A scratch copy of master 0e4e50a merged all 27 open PRs in the order below (read-only; nothing pushed).
- **25 merged cleanly. 2 conflict:** #14 and #17, both only in `02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md`.
- The full test suite on the combined result (Windows): **2023 passed, 2 failed**. Both failures are PR #10's strict-xfail tests for F-122, which PR #22 fixes (details below).

## Merge order (top to bottom)
| Step | PR | What | Approval | Notes |
|---|---|---|---|---|
| 1 | #2 | Team rules (CONTRIBUTING + hooks) | discuss wording with Aditya | Sets the review rules; do it first |
| 2 | #3 | Register F-131, F-133–F-137 candidates (FINDINGS) | Aditya APPROVE | |
| 3 | #12 | F-134 owner ruling (base = #3's branch) | Aditya APPROVE | Merge right after #3 |
| 4 | #4 | Record corrections (A3/A10 text, F-100/F-112/F-116 notes) | Aditya APPROVE | Check the F-116 owner-record source |
| 5 | #14 | F9 / F10 / Fable records | Council APPROVE | **Conflict** in FINDINGS change log: keep both entries (append its line after #3/#12/#4's lines) |
| 6 | #15 | A5_CONTRACT §10/§11 reconcile (CAND-06) | Council APPROVE | |
| 7 | #16 | F8 retrospective corrections | Council APPROVE | |
| 8 | #17 | Stale-row correction notes (FINDINGS) | Council APPROVE | **Conflict** with #4 on the F-100/F-112/F-116 rows and the change log: keep both notes in each row. Or ask Claude to rebase #17 after #4 merges (then a quick re-review) |
| 9 | #19 | G1–G5 product scope / safety classes / lifecycle records | Council APPROVE (EDIT applied) | Check the locator delta from d1511e9 |
| 10 | #9 | HANDOVER SS390 continuity (append-only) | Aditya APPROVE | |
| 11 | #8 | F-130 scheduling docs + dated notes | Aditya APPROVE | Closes F-130 after merge (Council) |
| 12 | #25 | executor.py docstrings: D1D2 + v6 + F-112 passages | Council APPROVE | Docstring-only (token-checked) |
| 13 | #5 | F-114 test clock | Aditya APPROVE | |
| 14 | #13 | F-016 reproduction test | Aditya APPROVE | Must merge before #18 |
| 15 | #10 | Fable peripheral tests | Aditya APPROVE | See the strict-xfail note below |
| 16 | #6 | F-015 objection contract (sub-claims 1+3) | Aditya APPROVE | |
| 17 | #7 | F-008 option (b): run_python/schedule_task default-off | Aditya APPROVE | |
| 18 | #21 | F-119 full-string ID validation (**PROTECTED** core/identity.py) | Council APPROVE (batch J authorized the protected edit) | |
| 19 | #22 | F-122 dispatcher error wrapping | Council APPROVE | Triggers the strict-xfail note below |
| 20 | #23 | F-125 graph validation, raised budgets | Council APPROVE | |
| 21 | #24 | F-129 image size guard | Council APPROVE | Known limit: memory near the pixel ceiling |
| 22 | #26 | F-019 frozen authority collections + wording fix | Council APPROVE | Check mutation isolation of both fields |
| 23 | #27 | F-025 rendered-lesson validation | Council APPROVE | |
| 24 | #28 | F-027 capability docstring disclosures | Council APPROVE | Docstrings only |
| 25 | #29 | F-124 case-exact claim scan | Council APPROVE | |
| 26 | #30 | F-028 simulated scheduling demo | Council APPROVE | |
| 27 | #18 | F-016 fix: one-transaction schema (base = #13's branch) | Council APPROVE | Merge after #13; check the #13 evidence |

Already merged: #1, #11. PR #20 does not exist.

## Strict-xfail follow-up (required after #10 and #22 are both merged)
`01-CORE-ENGINE/tests/test_fable_periph_capabilities_validation.py::test_write_file_wraps_every_os_error[AUX:]` and `[sub/AUX:]` are marked `xfail(strict=True)` for F-122. Once #22 fixes F-122 they pass, and strict mode reports them as failures. **Fix:** remove that `xfail` decorator (keep the test and its parametrization) in a one-line follow-up PR. Claude can prepare it on request after both are merged.
Later, F-127 (not yet a PR) will need the same clean-up for `tests/test_fable_periph_interpreter_trace.py:471–478`.

## Not yet PRs (pushed branches, unfinished)
- `fix/f127-scanner-coverage-closure` (66abbca): the last review found a real regression. Not ready.
- `fix/f110-bom-and-incomplete-scan-exit` (84c6c93): waits for F-127.

## Your other review work (Aditya's B3 amendment: Javed does all review work)
- **F-107 AuditLog review:** bundle `D:\jarvis-work\f107-evidence\JAVED-F107-BUNDLE-87aaf21\` (31 files, SHA256SUMS d2baf845…ce1e; start with COVER-BRIEF.md).
- **B1 Trusted Controller review:** `followups\wave1-2026-11-28\B1-TRUSTED-CONTROLLER-REVIEW-BRIEF-FOR-JAVED-87aaf21.md` (Annex D: Aditya records your commissioning first).
- **F-132 questions:** `followups\wave1-2026-11-28\F132-QUESTIONS-FOR-JAVED.md` (11 questions).
- **Second-person checks:** every decision and ruling in `JARVIS-OPEN-DECISIONS-2026-11-27.md` is marked "pending (Javed)".

## Added 2026-11-29 (after the guide was written)
| Step | PR | What | Approval | Notes |
|---|---|---|---|---|
| 28 | #31 | F-127 interpreter_trace coverage/pruning/closure | Council APPROVE | Nested-definition item deferred (reverted after a real regression). PR #10 strict xfail at test_fable_periph_interpreter_trace.py:471-474 must be removed. |
| 29 | #32 | Runbook Stage 7: stop on any non-zero trace exit | companion to #33 | Merge with or before #33 |
| 30 | #33 | F-110 BOM + incomplete-scan exit (base = #31's branch) | Council APPROVE | Merge after #31, together with #32. PR #10 BOM strict xfail (:480-487) must be removed. |

