# Inventory of past same-family rulings and reviews (IDs only, 2026-12-15)

This inventory belongs to `COUNCIL-FAMILY-AND-SIGNOFF-RULE-2026-12-15.md` (rule 5). It lists IDs only. It contains no re-review; the re-reviews are later work. Ruled by COUNCIL-fix1215-w5 item 7 and adopted by COUNCIL-fix1215-w7 (Family: Codex/GPT).

## A. In-repository records (tag: same-family)

| ID | Where | Why it is listed |
|---|---|---|
| T1 freeze adjudication | `HANDOVER.md` section 14 pipeline ("CLAUDE ADJUDICATION"); `MASTER_PROMPT.md` T1 freeze line | The adjudication step was an AI step of the same family as the work; no human sign-off is recorded. |
| CR-004-DEC-1 | `HANDOVER.md` (the passage on `G1-review-v6.md`) | The decision cited a review file that was never committed. It is not a reviewed decision. |

## B. Records-branch rulings and reviews, 2026-12-04 to 2026-12-10 (tag: same-family, candidate)

Method: a mechanical scan of the records branch at `90e7df9`. A record is listed when the first 12 lines of its result file name Claude. 39 of 105 ruling and review folders matched. The tag is a candidate tag: the family of each record is confirmed from its own header at re-review. The other 66 folders do not name a family in those lines and are not classified here. Records that are not kept in a `COUNCIL-*` or `R-*` folder (for example the 2026-12-11 and 2026-12-12 sets) were not scanned.

- `COUNCIL-b6-harness-scope-1205-r1`
- `COUNCIL-f092-a5-diagnosis-1204-r1b`
- `R-b6-impl-1205-r2-claude`
- `R-f096-design-1204-r8c`
- `R-f102-f118-design-1204-r1`
- `R-f107-evidence-verify-1204-r2`
- `R-f107-evidence-verify-1204-r7`
- `R-f107-evidence-verify-1204-r8c`
- `COUNCIL-b6-manual-checklist-1206-r1`
- `COUNCIL-f093-notoolimage-review-1206-r1`
- `COUNCIL-f093-notoolimage-review-1206-r2`
- `COUNCIL-b6-checklist-r2-delta-1208-r1`
- `COUNCIL-b6-checklist-r3-delta-1208-r1`
- `COUNCIL-b6-sandbox-fix-scope-1208-r1`
- `COUNCIL-candidates-1208-r1`
- `COUNCIL-env-sibling-1208-r1`
- `COUNCIL-f002-f006-scope-1209-r1`
- `COUNCIL-f002-f006-scope-1210-r1a-amend`
- `COUNCIL-f102-design-review-1207-r1`
- `COUNCIL-f102-impl-scope-1209-r1`
- `COUNCIL-f109-addendum-review-1208-r1`
- `COUNCIL-f115-clock-design-review-1208-r1`
- `COUNCIL-f115-impl-scope-1209-r1`
- `COUNCIL-f144-halt-fix-scope-1208-r1`
- `COUNCIL-fix10-followup-scope-1208-r1`
- `COUNCIL-halt-parent-fix-scope-1209-r1`
- `COUNCIL-halt-path-1208-r1`
- `COUNCIL-notdoneyet-reconciliation-review-1208-r1`
- `COUNCIL-protected-scope-f109-f103-f096-1207-r1`
- `COUNCIL-register-reconciliation-1207-r1`
- `COUNCIL-scope-four-fixes-1208-r1`
- `R-f015-reviewA-1210-r1`
- `R-f015-reviewB-1210-r1`
- `R-f102-s1-reviewA-1210-r1`
- `R-f115-reviewA-1210-r1`
- `R-f115-reviewB-1210-r1`
- `R-f146-reviewA-1209-r1`
- `R-f146-reviewB-1209-r1`
- `R-trace-high-retriage-1207-r1`

## C. Audit finding IDs that name further same-family rulings and reviews

JV-GOV-1502, JV-GOV-2200, JV-GOV-2220, JV-GOV-2222, JV-GOV-2241, JV-GOV-2260, JV-GOV-2281, JV-GOV-2300, JV-GOV-2340. The records behind these IDs are added to section B when they are identified.

## D. The 2026-12-11 and 2026-12-12 sets (added 2026-12-16, COUNCIL-fix1215-w10 item 5)

**Default.** Until a past ruling or review on a protected file is classified, it is treated as same-family for rule 5. This covers every record that this inventory does not list, including the 66 folders that section B leaves unclassified.

Scope: the records-branch folders `council-2026-12-11/` (30 `COUNCIL-*-RULING` files) and `b6r1-results-2026-12-12/` (20 `REVIEW-*` files), read at records commit `e3929fc`. Section B did not scan them. The question sheets and the `RESULT-*` and `DIAG*` files in those folders are not rulings or reviews and are not listed. No record is left out on the ground that it does not touch a protected file: all 50 stay in the scope of rule 5 until re-review settles that.

Method: each record's own text was read for the family of its issuer. A review is tagged from its header when the header names Claude, or the Claude model Opus, as the reviewer. Where a record does not state its issuer's family, the evidence is inconclusive and the default is kept. None of the 30 rulings states the family of its issuer. Process records on the records branch describe the Council as a separate Codex session (the G-3 note in `records/JARVIS-RESUME-2026-11-28-B.md`; the 2026-12-11 12:20 entry in `m1-2026-12-11/LOGBOOK-M1.md`, which names `COUNCIL-nproc-linux-r1`). No committed session record ties any single ruling to a model, so the default is kept for all 30. A different-family tag needs a family line in the record itself or a committed session record, and is settled at re-review.

Totals: 19 stated in the record's own header, 31 by default, 0 different-family (50 records: 30 rulings and 20 reviews).

The reviews of the PR #94 kernel changes in these sets remain AWAITING-INDEPENDENT-REVIEW under Decision 82. No kernel merge relies on either set before the re-review that rule 5 requires.

| Record | Tag |
|---|---|
| `council-2026-12-11/COUNCIL-b6-enroll-design-r1-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-b6r1-a14-apparmor-r1-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-b6r1-a14-apparmor-r2-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-b6r1-a7-pycache-r1-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-b6r1-contract-r1-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-b6r1-contract-r2-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-b6r1-d1-sidecar-r1-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-b6r1-diag-custody-r1-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-b6r1-interlock-v2-r1-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-b6r1-interlock-v2-r2-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-b6r1-interlock-v2-r3-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-b6r1-interlock-v2-r4-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-b6r1-interlock-v2-r5-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-b6r1-interlock-v2-r6-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-b6r1-interlock-v2-r7-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-b6r1-interlock-v2-r8-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-b6r1-interlock-v2-r9-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-b6r1-trip-sweeprole-r1-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-b6r1-verify-a27-r1-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-claudemd-b6r1-r1-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-claudemd-b6r1-r2-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-claudemd-m1fix-r1-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-claudemd-pin-line-r1-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-f093-remedy-design-r1-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-m1-hostfix-r1-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-m1-safety-r1-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-nproc-linux-r1-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-open-items-pr-decisions-r1-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-pr84-linux-r1-RULING` | same-family (default: the record does not state its issuer's family) |
| `council-2026-12-11/COUNCIL-pr89-conflict-r1-RULING` | same-family (default: the record does not state its issuer's family) |
| `b6r1-results-2026-12-12/REVIEW-A` | same-family (stated in the record's own header) |
| `b6r1-results-2026-12-12/REVIEW-B` | same-family (stated in the record's own header) |
| `b6r1-results-2026-12-12/REVIEW-B2` | same-family (stated in the record's own header) |
| `b6r1-results-2026-12-12/REVIEW-C1` | same-family (stated in the record's own header) |
| `b6r1-results-2026-12-12/REVIEW-C2` | same-family (stated in the record's own header) |
| `b6r1-results-2026-12-12/REVIEW-CLONEA-CANDIDATE` | same-family (stated in the record's own header) |
| `b6r1-results-2026-12-12/REVIEW-D` | same-family (stated in the record's own header) |
| `b6r1-results-2026-12-12/REVIEW-D2` | same-family (stated in the record's own header) |
| `b6r1-results-2026-12-12/REVIEW-E` | same-family (stated in the record's own header) |
| `b6r1-results-2026-12-12/REVIEW-INTEGRATED` | same-family (stated in the record's own header) |
| `b6r1-results-2026-12-12/REVIEW-interlock-code` | same-family (stated in the record's own header) |
| `b6r1-results-2026-12-12/REVIEW-interlock-harness-r15c` | same-family (stated in the record's own header) |
| `b6r1-results-2026-12-12/REVIEW-interlock-kit` | same-family (stated in the record's own header) |
| `b6r1-results-2026-12-12/REVIEW-r10-v9` | same-family (stated in the record's own header) |
| `b6r1-results-2026-12-12/REVIEW-r16e` | same-family (stated in the record's own header) |
| `b6r1-results-2026-12-12/REVIEW-r2-code` | same-family (stated in the record's own header) |
| `b6r1-results-2026-12-12/REVIEW-r2-kit` | same-family (stated in the record's own header) |
| `b6r1-results-2026-12-12/REVIEW-r6-code` | same-family (stated in the record's own header) |
| `b6r1-results-2026-12-12/REVIEW-r7-kit` | same-family (default: the record does not state its issuer's family) |
| `b6r1-results-2026-12-12/REVIEW-r8-v9` | same-family (stated in the record's own header) |

Section D prepared by: a Claude agent (fix1215 wave W5, round 3). Ruled by: the Council under the owner's delegation (COUNCIL-fix1215-w10 item 5, family Codex/GPT). Second-person check: pending (the second-person reviewer).

## Use

Before a kernel change relies on a listed ruling or review, it is re-reviewed by an independent reviewer (a human, or a different model family, with no role in authoring or directing the work).

Prepared by: a Claude agent (fix1215 wave W5). Ruled by: the Council under the owner's delegation (COUNCIL-fix1215-w5 and COUNCIL-fix1215-w7, family Codex/GPT). Second-person check: pending (the second-person reviewer).
