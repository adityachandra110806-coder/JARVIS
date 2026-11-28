# JARVIS — RESUME HERE (written 2026-11-28, session fcc4cb2d; supersedes JARVIS-RESUME-2026-11-27-B.md)

The goal (steps 1–5, G-1/G-2) is **complete: everything approved is drafted.** Nothing has merged. Every Decision section is empty for Aditya.
GitHub master = **87aaf21** (unchanged; checked after every push). A local pre-push hook (`.git\hooks\pre-push`) refuses pushes to master/main.
Progress log: `C:\Users\DELL\Downloads\JARVIS-PROGRESS-LOG-2026-11-28.md`. The 5-minute auto logger is stopped; to restart it, delete `D:\jarvis-work\scripts\STOP-PROGRESS-LOG` and run `D:\jarvis-work\scripts\Log-Progress-5min.ps1`.
Codex workspace: `C:\Users\DELL\Downloads\jarvis-audit-2026-09-25\followups\codex-2026-11\` (`QUEUE\`, `<KEY>\RESULT.md`, `JOBS-REGISTRY.tsv`, `PR-BODY-*.md`). Never reuse a key.
Helpers: `D:\jarvis-work\scripts\Invoke-LinuxVerify.ps1` (git archive → WSL pytest), `count_open_findings.py`.

## Open draft PRs (github.com/adityachandra110806-coder/JARVIS)
| PR | Branch @ head | Content | Review |
|---|---|---|---|
| #1 | wip/f092-and-runbook-hardening @ 370f8c5 | F-092 drain + runbook hardening | Codex r8 PASS; merge needs a real Linux Gate B PASS + Javed (G-1(b)) |
| #2 | docs/team-rules @ 09420cd | team rules (earlier session, not a draft) | — |
| #3 | docs/register-candidates @ c9c8c42 | F-131, F-133–F-137 register rows | r2b PASS |
| #4 | docs/record-corrections @ e075e07 | A3/A10 governance text, F-100/F-112/F-116 notes | r7 PASS; F-116 owner-record provenance for a human to check |
| #5 | test/f114-late-spawn-clock @ 4d976b7 | F-114 test clock | Win + Linux green |
| #6 | fix/f015-objection-contract @ e80e777 | F-015 sub-claims 1 and 3 | r2 PASS; sub-claim 2 (crash window) needs a design decision |
| #7 | fix/f008-run-python-gate @ 2192b01 | F-008 option (b) | r2 PASS; **Aditya picks a/b/c** |
| #8 | docs/f130-scheduling-doc @ d6d89b3 | F-130 docs + dated notes | r3 PASS |
| #9 | docs/g2-handover-continuity @ 3c7cb82 | HANDOVER SS390 (append-only) | r2 PASS |
| #10 | test/fable-periph-tests @ 776866f | five Fable test files | r3 PASS |
| #11 | fix/f010-sync-request-timeout @ 9410ac7 | F-010 5 s inactivity timeout, **base = PR #1 branch** | r1 PASS; merge PR #1 first |

Every pushed branch: full suite green on Windows and Linux (0 failed). Known pre-existing flake: `test_sync_requires_authentication_for_reads_and_writes` (about 1 in 5 on master; F-092 territory).

## Skipped (needs an owner decision)
F-016 (`core/campaign_state.py` frozen by A4 G1-review-v6), F-017 and CAND-03/F-134 (protected files). F-015's worker made an in-place HANDOVER edit; it was dropped (HANDOVER already records 39 vs 30 at ~line 10435).

## Preparation files (no decisions in them)
- `Downloads\JARVIS-DECISION-PACKS-2026-11-27.md` — 20 packs (B1, B3, B4, B6–B10, B12, B13, C1, F8–F10, G1–G4, H2, H4). Codex-drafted, Claude-reviewed.
- `followups\DRAFT-DECISION-SS183-F132-SCOPE-r7-2026-11-28.md` — B2 refreshed to r7 (DRAFT).
- `Downloads\JARVIS-G6-ROUTE-SKILL-PROPOSED-TEXT-2026-11-28.md` — /route skill fixes (skill unchanged; two OWNER CHOICE points).
- `Downloads\JARVIS-H0-LETTER-TO-REVIEWER-REDRAFT-2026-11-28.md` — I2 (original kept).
- `Downloads\JARVIS-I8-MOOT-CHECK-2026-11-28.md`, `JARVIS-F6-DOCS-CHAIN-ASSESSMENT-2026-11-28.md`, `JARVIS-HOW-TO-NOTES-2026-11-28.md` (A5, A8, A9, B3, I5, I6, I7).
- A2: `codex-2026-11\R-a2-ratification-prep-r1\CLAUDE-ADDENDUM-F108-FRESH-RUN-2026-11-28.md` (F-108 tests pass Win + Linux at 87aaf21).
- Triage: `codex-2026-11\R-open-findings-triage-r1\CLAUDE-COUNT-CHECK-2026-11-28.md` (counts match: 75 open, 2 P0, 19 High).
- DEC-48 recorded DROPPED in `JARVIS-OPEN-DECISIONS-2026-11-27.md` (F6 row).

## Housekeeping
- Done: pre-push guard (tested); bundle `D:\jarvis-bundles\jarvis-h0-all-2026-11-28.bundle` (verified, 68 refs, sha256 3601c941…1881); 11-27 and 11-28 Claude WSL folders deleted.
- **Done 2026-11-28 (after Aditya's "ok"):** `DELETE-SCRATCH-CLONES.ps1` ran and deleted the 11 Claude scratch clones and `D:\javed`. Bundles of the clones are kept in `D:\jarvis-bundles\scratch-2026-11-28\` (f114/f116b uncommitted work saved too). D:\javed can be rebuilt from the two zips in Downloads. `D:\jarvis-scratch` and the top-level reports/logs are kept on purpose. E: wasn't attached, so there's no E: bundle copy.

## Next (needs Aditya)
Fill the Decision sections (PRs #1, #3–#11). Pick the F-008 option. Decide F-015 sub-claim 2, F-016/F-017/CAND-03 reopen, and the decision packs. Real Linux Gate B for PR #1 needs a target host (B4).

## Owner decisions recorded 2026-11-28 (Aditya accepted Claude's recommendations in chat; recorded by Claude under A3; second-person check: pending, Javed)
- PR decisions: #3, #4, #5, #6, #8, #9, #10 APPROVE; #7 APPROVE with F-008 option (b); #11 APPROVE, merge only after #1; #1 DEFER until a real Linux Gate B PASS (needs host, B4). Recorded in each PR's Decision section. Javed merges; Claude merges nothing.
- F-015 sub-claim 2: DEFER, with a condition: must be fixed before ObjectionLog is wired into the production Runtime.
- F-016: REOPEN for verification only (reproduce the bootstrap crash gap in a test-only branch, no code change). Unfreezing core/campaign_state.py is a separate, later decision.
- F-017: REOPEN as a Linux-host verification task (not a code fix), run together with PR #1's Gate B (B4).
- CAND-03: REGISTER as a finding (Medium, reproduced, incl. existing ledger rows) and handle together with F-132.
