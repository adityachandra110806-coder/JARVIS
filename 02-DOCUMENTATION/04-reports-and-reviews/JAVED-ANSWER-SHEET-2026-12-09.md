> **SUPERSEDED 2026-12-15** by `SECOND-PERSON-ANSWER-SHEET-2026-12-15.md` (same folder). The merge directions below for #60, #65, #68, #49 and #50 are withdrawn: do not merge or reopen them from this sheet; their commits are already inside PR #94. Everything below is kept as history only (finding JV-GOV-1751).

# Answer sheet for Javed: open PRs, 2026-12-09

Claude merges nothing. One line per open PR: what it changes, what you check, merge-order position. Order refreshes the merge-day guide (`JARVIS-MERGE-GUIDE-FOR-JAVED-2026-12-21.md`, steps 1-24) with #60-#69 added as steps 25-34. Master is `aec1c87`. "Retarget" means: change the PR base to `master` after its parent merges. Protected-file PRs carry a written owner Decision in the body; confirm it is filled in. Checks below are from file lists (`gh pr view N --json files`) and prior reviews; none re-run today.

## Merge order

| Step | PR | Title (short) | Changes | You check |
|---|---|---|---|---|
| 1 | #37 | test(f122) Windows xfail to regression | `tests/test_fable_periph_capabilities_validation.py` | tests pass on Windows |
| 2 | #38 | test(f122) POSIX xfail to regression | same file as #37 | merge after #37 |
| 3 | #45 | test(f138) fstat scope, register F-138..F-140 | 2 test files + FINDINGS.md | register rows read correctly |
| 4 | #46 | test(f139) SSRF IPv6 zone | `capabilities/tests/test_research.py` | runs on Ubuntu |
| 5 | #47 | runbook: pin pytest 9.2.0 | `HARDWARE_RUNBOOK.md` | owner decision present; after #45 |
| 6 | #52 | test(path_containment) cross-drive | `tests/test_path_containment.py` | passes on both OS |
| 7 | #31 | f127 scanner coverage | `tools/interpreter_trace.py` + 2 tests | none beyond review |
| 8 | #33 | f110 BOM and incomplete-scan exit | scanner, security_assistant, tests | retarget to master; merge with #32 |
| 9 | #32 | runbook Stage 7 trace exit gate | runbook, VERIFICATION_2, CLAUDE.md | right after #33 |
| 10 | #59 | trace: 21 blind spots (supersedes #55) | scanner + test | retarget; then close #55 |
| 11 | #36 | f126 close guard-store connections | `infrastructure/guards.py` + test | no connection leak |
| 12 | #34 | F-134 ruling to master | FINDINGS.md | wording |
| 13 | #39 | register update after #13-#28 | FINDINGS.md | conflict A in the guide |
| 14 | #48 | Gate B credit on F-092 | FINDINGS.md | retarget |
| 15 | #53 | register dedupe, F-131/F-132 order | FINDINGS.md | retarget |
| 16 | #58 | register reconciliation of 19 rows | FINDINGS.md | retarget; batch Decision present |
| 17-21 | #40 #41 #42 #43 #44 | docs: F-032, F-080, F-021, F-086, F-033 | runbook x2, `local_dispatcher.py` docstring, 2 new records | docs only; any order |
| 22 | #54 | CLAUDE.md state | CLAUDE.md | accuracy |
| 23 | #56 | hermetic-test CI workflow | `.github/workflows/hermetic-tests.yml` | runs on both runners |
| 24 | #57 | CI-env test preconditions | `test_f108_proposal.py`, `test_h0.py` | retarget; master turns green |
| 25 | #61 | NOT_DONE_YET reconciliation docs | NOT_DONE_YET.md, CLAUDE.md | retarget after #54; B-6 now deferred (see REGISTER-ADDITIONS) |
| 26 | #62 | register F-141..F-143, merge CAND-A into F-109 | FINDINGS.md | retarget after #58; apply F-144..F-146 rows next |
| 27 | #64 (draft) | f141 lock contention in recovery reservation | `infrastructure/guards.py`, 2 tests | retarget after #36; high-risk store, read the retry bounds |
| 28 | #69 (draft) | f141 typed release/active errors | `guards.py`, `persistent_guards.py`, 2 tests | retarget after #64; open residual: release() untyped is fixed here |
| 29 | #66 (draft) | trace: fewer false positives | scanner + test | retarget after #59 |
| 30 | #67 (draft) | trace: read-back taint | scanner + test | retarget after #66 |
| 31 | #63 (draft) | extract runbook units/env into files, sync test | `deploy/*`, runbook, sync test | runbook text and files agree; after #40/#42/#47 |
| 32 | #60 (draft) | F-109 refuse blank audit DB | `bootstrap.py`, `f108_supervision.py`, `reconciliation_sweep.py`, test | protected-file Decision present; two reviews were PASS WITH EDITS |
| 33 | #65 (draft) | F-109 absolute audit DB path | `bootstrap.py`, test | retarget after #60 |
| 34 | #68 (draft) | F-144/F-145 absolute state and HALT paths | `bootstrap.py`, new test | retarget after #65; Decision present |
| hold | #49 (draft) | B6 KillSwitch CP-07/08 | `safety.py` rewrite, `safety_binding.py`, `bootstrap.py`, `deploy/cp0708/*`, scope guard, registry | NOT FOR MERGE: B6 proofs FAILED 2026-12-08 (66/74); option B + ACL fix in progress |
| hold | #50 (draft) | B6 follow-up harness refusal | `mission_runner.py`, demo harness files | stacked on #49; not for merge |
| close | #55 | trace blind spots (old) | superseded by #59 | close without merging |

Also expected soon: the F-146 fix branch `fix/halt-parent-fail-closed` (`core/safety.py`, new test file) and the register PR with F-144..F-146; both from master, not yet PRs.

## Conflicts seen from file overlaps

- `FINDINGS.md`: #34, #39, #45, #48, #53, #58, #62 (and the F-144..F-146 rows). Known Conflict A (#34 vs #39) is in the guide; #45 also edits it. Merge in the stated order and retarget.
- `bootstrap.py`: #60, #65, #68 are a stack (no conflict among them); #49 also edits it, so #49 vs #60 conflicts (expected, already noted). #49 also conflicts with the F-146 fix in `safety.py`.
- `tools/interpreter_trace.py` and its test: #31, #33, #59, #66, #67 (chain; #59 already rebased on #33).
- `infrastructure/guards.py`: #36, #64, #69 (chain).
- `HARDWARE_RUNBOOK.md`: #32, #40, #42, #47, #63; different sections likely, but check the merge diff.
- `CLAUDE.md`: #32, #54, #61.
- `demo_harness.py`: #49 and #50 (stacked).
- `test_h0.py`: only #57. `mission_runner.py`: only #50.
