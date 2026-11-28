# G6 /route skill draft review, round 2 (independent, read-only, Claude in place of Codex)

Date: 2026-11-28
Brief: `followups\codex-2026-11\QUEUE\R-g6-skill-draft-r1.BRIEF.md`
Ruling: `COUNCIL-batchE-g1-g6-r1\RESULT.md` section G6, conditions 2-4
Round 1: `followups\wave1-2026-11-28\G6-SKILL-DRAFT-REVIEW-claude.md` (FAIL: C-1, C-2, S-1, S-2, S-3)
Code checked at: `C:\Users\DELL\Downloads\jarvis-h0` master `87aaf21`

## Inputs and hashes

| File | SHA-256 |
|---|---|
| `D:\jarvis-work\wave1-research\_drafts\SKILL.route.NEW.md` (reviewed) | `043C0F38171A407923C4AFD28646F1CD9C7EAD68C94C7C447DA82911EC89E08F` |
| `D:\jarvis-work\wave1-research\_drafts\SKILL.route.ORIGINAL.md` | `484E779863FEADE227659244E0A165DAD56E9755FC688D2130F8BD30532D8A5B` (matches ruling) |
| Live `C:\Users\DELL\.claude\skills\route\SKILL.md` (hashed only, not touched) | `484E779863FEADE227659244E0A165DAD56E9755FC688D2130F8BD30532D8A5B` (unchanged) |

NEW starts with bytes 45,45,45 (no BOM). Method: `git diff --no-index` ORIGINAL vs NEW, each hunk checked against the cited code. Line refs are to NEW.

## Round-1 findings: status

| Finding | Status | Evidence |
|---|---|---|
| C-1 `legacy_exception` | FIXED in prose (236-238): `cli_exit` "carries the original exit 4-8 meaning across the F-108 worker handoff: apply the matching table row (4 = halt, stop immediately; 6/7 = do not retry)". Matches f108_worker.py:25-42 (4-8 mapping), f108_launcher.py:81 (cli_exit restricted to 4-8), route_entrypoint.py:656-657 (returned unchanged). But the table edit broke row 251; see R2-C-1. |
| C-2 Tier-3 no-model rule | FIXED. 196: "No model (not Fable, not any Codex model, not the orchestrating Claude instance itself) may satisfy this approval." Consistent with route_entrypoint.py:209-220 ("It is not a signature: the caller remains responsible for real consent"). |
| S-1 exit 2 `escalated` | FIXED. 243 now says an F-108 `escalated` result needs a human decision. Matches f108_supervision.py:223-225; other exit-2 refusals (200-201 timeout, 244-245 fenced release) covered by "any other refusal ... report and stop". |
| S-2 danger-full-access / dispatcher source | FIXED. 344: "Never request `sandbox_mode=\"danger-full-access\"`, and never edit the dispatcher's source to route around its refusal." The code refuses that mode (codex_cli_dispatcher.py:108, 192). Also still at 82. |
| S-3 pre-guess tier | FIXED. 211: "Do not pre-guess a step's tier yourself to skip asking." |

## G6 checklist (re-run)

| Check | Result |
|---|---|
| Recovery prohibited, stop before invocation if any step has `service`; planner prohibition kept | PASS (41-47, 92-93, 111-112, 172-174, 191-192, 226, 301-302, 348-349) |
| Engine recovery wiring / Codex OS-permission boundary accurate | PASS (41-53, 319-322); unchanged from round 1 |
| Tier-3 approval object (approved, note, principal, canonical step_id, content_digest computed before asking over exact step) | PASS (194-211); `approval_digest` at route_entrypoint.py:209-220 is SHA-256 of canonical JSON {mission_id, index, step} as described |
| mission_id top level; re-ask if step changes | PASS (208, 215, 224) |
| recovery omitted/null; codex_bin/systemctl_bin forbidden | PASS (221, 224-225, 244) |
| No stale model reference | PASS. Grep for `gpt-`, `astra`, `Sol`, sonnet/opus/haiku: only `gpt-6.2-sol` (3, 29, 32, 84, 238, 259, 288, 298); Fable is the Claude planner/reviewer, not stale |
| Stop on rejection, no fallback | PASS (29-34, 238, 259, 288-289) |
| BOM-free payload + `cmd.exe /d /c "python -X utf8 -m core.route_entrypoint < payload.json"` from 01-CORE-ENGINE; capture stdout/stderr/exit | PASS (226-231) |
| `blocked` result and absolute prohibition updated | PASS (261-263, 340-342) |
| Exit table matches route_entrypoint.py:602-660 | FAIL. Codes 0, 2-9 correct; legacy_exception prose correct; the condition-4 catch-all ("Stop on any other nonzero exit and report the exit code and diagnostic output") is no longer rendered. See R2-C-1. |
| Table renders | FAIL. Rows 240-250 have 2 cells; row 251 has 3. See R2-C-1. |
| YAML front matter valid | PASS. Lines 1-4: `---`, `name: route`, `description:` plain scalar with no `": "` or `" #"`, `---`. |
| Nothing important dropped vs ORIGINAL | PASS apart from R2-C-1 and the round-1 NITs (explanatory sentences only). |

## CONFIRMED

**R2-C-1 (medium): table row 251 is malformed, and the ruling's "any other nonzero exit" catch-all has been lost.** Line 251:

```
| `legacy_exception` | Use the row for its `cli_exit` (4-8). | the actual exit code and diagnostic output, including captured stdout and stderr. |
```

The table header (240-241) has 2 columns; this row has 3 cells. In GitHub-flavoured / CommonMark-table renderers, cells beyond the header count are discarded, so "the actual exit code and diagnostic output, including captured stdout and stderr." is silently not shown. That fragment is the tail of the previous catch-all row (round-1 NEW: "Stop and report the actual exit code ..."), which the C-1 edit overwrote. The result is that no line of the skill now tells the orchestrator what to do for an unlisted nonzero exit. Ruling G6 condition 4 requires it explicitly: "Stop on any other nonzero exit and report the exit code and diagnostic output." Such exits are reachable: `main()` (route_entrypoint.py:588-649) catches only PayloadExecutableConfigError, SystemHalted, InvalidId, ClaimReconciled, RecordRecoveryRetryExhausted and RecoveryAuthorizerUnavailable from `supervise()`, and `supervise()` only converts OSError/sqlite3.Error/ValueError/KeyError (f108_supervision.py:252-254). Any other exception gives a Python traceback and exit 1, which has no row.

Fix: split into two 2-cell rows, e.g.
```
| `legacy_exception` | Exit equals its `cli_exit` (4-8). Apply that row. |
| Any other nonzero | Stop and report the actual exit code and diagnostic output, including captured stdout and stderr. Do not retry. |
```

## SUSPECTED

None.

## NIT

- N-1: Lines 196, 210-211, 226 and 238 are over-long, because sentences were joined onto existing wrapped lines. Cosmetic only; they render correctly inside the list items (continuations keep the 3-space indent).
- N-2: The round-1 N-2 explanatory losses still stand (exit 3 "do not hand-simulate", exit 4 "do not catch or discard", `failed` "retry policy belongs to IdempotencyLedger/MissionRunner", `denied` examples, "regardless of who asks for one", "a fix is not exempt from any gate"). Substance is kept elsewhere. Harmless.
- N-3: Round-1 N-4 (no mechanism given for computing `approval_digest`) still stands. Low impact, because a mismatch fails closed.
- N-4: The `legacy_exception` label sits in the "Exit" column although it is a stdout `status`, not an exit code. The process exit already equals `cli_exit` (route_entrypoint.py:656-657), so an orchestrator going by exit code reaches rows 4-8 anyway. Clearer wording is in the R2-C-1 fix.

## Summary

All five round-1 findings are fixed correctly against the code. The C-1 edit corrupted the exit table: row 251 has an extra cell, and the condition-4 catch-all for unlisted nonzero exits is no longer rendered or stated anywhere. This is a one-line fix. Re-check the table after it is applied.

VERDICT: FAIL
