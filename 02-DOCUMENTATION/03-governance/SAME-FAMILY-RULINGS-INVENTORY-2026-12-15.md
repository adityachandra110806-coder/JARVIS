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

## Use

Before a kernel change relies on a listed ruling or review, it is re-reviewed by an independent reviewer (a human, or a different model family, with no role in authoring or directing the work).

Prepared by: a Claude agent (fix1215 wave W5). Ruled by: the Council under the owner's delegation (COUNCIL-fix1215-w5 and COUNCIL-fix1215-w7, family Codex/GPT). Second-person check: pending (the second-person reviewer).
