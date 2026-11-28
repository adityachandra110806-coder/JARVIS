# G6 /route skill draft review, round 3 (independent, read-only, Claude in place of Codex)

Date: 2026-11-28
Ruling: `followups\codex-2026-11\COUNCIL-batchE-g1-g6-r1\RESULT.md` section G6, condition 4
Round 2: `followups\wave1-2026-11-28\G6-SKILL-DRAFT-REVIEW-r2-claude.md` (FAIL on R2-C-1 only)
Code checked at: `C:\Users\DELL\Downloads\jarvis-h0` master `87aaf210d8147754fe2a121dc50ddfecc4f6c7c1`
Live `C:\Users\DELL\.claude\skills\route\SKILL.md`: not opened or touched.

## 1. File hash

| File | SHA-256 | Result |
|---|---|---|
| `D:\jarvis-work\wave1-research\_drafts\SKILL.route.NEW.md` | `09C32E55E8CFB4DAF687E0B2C17075182BD01698C42DB63ED54B078F2A3054E8` | PASS (matches expected) |

355 lines, 25915 bytes, first bytes 45,45,45 (no BOM).

## 2. Exit-code table (lines 240-252)

Every table line (240-252) has exactly 2 cells, matching the 2-column header `| Exit | Meaning and action |`. Pipe-count check run on all 13 lines.

| Row | Content | Code / ruling check |
|---|---|---|
| 0 | step outcome, read `status` | route_entrypoint.py:660 (dispatched -> 0). PASS |
| 2 | no dispatch; preflight blockers verbatim; `escalated`/other refusal report and stop | :660 (not dispatched -> 2). PASS (unchanged from r2) |
| 3 | invalid payload incl. forbidden `dispatcher.codex_bin`/`recovery.systemctl_bin` | :651-654; condition 4 "exit 3's forbidden executable keys". PASS |
| 4 | `SystemHalted`, stop immediately | PASS |
| 5 | invalid `mission_id` | PASS |
| 6 | `ClaimReconciled`, may already have run, no retry | :602-618; condition 4. PASS |
| 7 | `RecordRecoveryRetryExhausted`, may already have run, no retry | :619-637; condition 4. PASS |
| 8 | `RecoveryAuthorizerUnavailable`, pre-dispatch refusal | :638-649 ("A clean pre-dispatch refusal"); condition 4. PASS |
| 9 | `uncertain`, human review before retry | :658-659; condition 4. PASS |
| `legacy_exception` (251) | "Exit equals its `cli_exit` (4-8). Apply that row." | :656-657 returns `cli_exit` unchanged; condition 4 "A `legacy_exception` can supply its own exit code". PASS |
| Any other nonzero (252) | "Stop and report the actual exit code and diagnostic output, including captured stdout and stderr. Do not retry." | Condition 4 "Stop on any other nonzero exit and report the exit code and diagnostic output". Covers the unhandled-traceback exit 1 path noted in r2. PASS |

Prose at 236-238 (legacy_exception meaning, 4 = halt, 6/7 = no retry) is unchanged and consistent with the new row. R2-C-1 is FIXED, and the fix is the one proposed in round 2 verbatim.

## 3. Nothing else changed vs round-2 state

No copy of the round-2 file (`043C0F38...`) exists on disk (only NEW and ORIGINAL in `_drafts`), so a byte diff was not possible. Checked instead by anchor positions cited in the round-2 report:

- Lines at or before 251 are at the same line numbers with the same content: 82 (danger-full-access), 196 (no-model Tier-3 rule), 208 (re-ask on change), 211 (no pre-guessed tier), 221 (`"recovery": null`), 226-231 (cmd.exe invocation), 236-238 (legacy prose), 243 (exit 2 escalated).
- Everything after the table is shifted by exactly +1 line, as expected from one row becoming two: r2 model refs 259/288/298 are now 260/289/299 (238 unchanged); r2 `blocked` 261-263 now 262-264; r2 344 (sandbox/dispatcher source rule) now 345; r2 348-349 recovery prohibition now 349-350.
- Model grep: only `gpt-6.2-sol`, at 3, 29, 32, 84, 238, 260, 289, 299. Same set as r2, shifted.
- Line count 355 = r2 + 1, consistent.

No evidence of any change other than the R2-C-1 row split. (Limit: an unrelated edit that kept line counts would not be caught by this method. Nothing in the spot-checked regions suggests one.)

## 4. YAML front matter

Lines 1-4: `---`, `name: route`, `description:` plain scalar (no `": "` or `" #"` sequence; the `<mission>` and backticks are valid in a plain scalar), `---`. Valid. PASS

## Findings

CONFIRMED: none.
SUSPECTED: none.
NIT: round-2 N-1 to N-3 still stand (cosmetic/explanatory only). N-4 is resolved by the new row wording.

## Summary

Hash matches. The exit table now has 13 well-formed 2-cell rows covering 0, 2-9, `legacy_exception` (apply the `cli_exit` 4-8 row) and any other nonzero exit (stop, report exit code and stdout/stderr, no retry), consistent with route_entrypoint.py:602-660 and G6 condition 4. Anchor checks show no other change beyond the expected +1 line shift. Front matter is valid.

VERDICT: PASS
