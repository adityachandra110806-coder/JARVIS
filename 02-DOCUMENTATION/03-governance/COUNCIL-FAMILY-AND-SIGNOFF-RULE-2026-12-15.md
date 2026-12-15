# Council family and sign-off rule (2026-12-15)

> ADOPTED - 2026-12-15 by the Council under the owner's delegation (COUNCIL-fix1215-w7). Owner may overrule. Second-person check: pending (the second-person reviewer).

Ruled by COUNCIL-fix1215-w5 item 7 (Family: Codex/GPT) and adopted by COUNCIL-fix1215-w7 item 1 (Family: Codex/GPT). Findings: JV-GOV-1502, JV-GOV-2200, JV-GOV-2220, JV-GOV-2222, JV-GOV-2241, JV-GOV-2260, JV-GOV-2281, JV-GOV-2300, JV-GOV-2340. This rule binds Council rulings and review records from 2026-12-15 onward. It rewrites no historical ruling.

## Rule

1. **Family line.** Every Council ruling and every review record states its family near its first line: `Family: Claude | Codex/GPT | Gemini | human`.
2. **Independence.** A ruling or review is "independent" only if both hold: (a) the reviewer had no role in authoring or directing the work; and (b) the reviewer is a human, or is from a different model family than the author of the work. A check by a separate agent of the same family is a same-family check and is labelled so.
3. **Review artifact.** A review is a committed file. `HANDOVER.md` prose, a chat summary or a commit message is never a review artifact.
4. **Human sign-off on protected files.** A ruling that approves a change to, accepts a risk on, or closes a finding in a protected file needs the owner's direct written sign-off. Protected files are: kernel files (`core/`, `security/`, `infrastructure/`, `deploy/`), every `FORBIDDEN_RELATIVE` file, and every separately frozen file. The owner's approval is recorded verbatim in the private decision record. Public text uses roles and the decision ID only, in this form: `Human sign-off (protected file): APPROVE | REJECT by the owner on <date>, decision <ID>`. Without that line the ruling is advisory and no fix is merged on it. A freeze or reopening is cleared only by the owner, explicitly.
5. **Re-review of past same-family rulings.** Past rulings and reviews on protected files that were issued by the same model family as the work are tagged "same-family" in `SAME-FAMILY-RULINGS-INVENTORY-2026-12-15.md`. Each is re-reviewed by an independent reviewer (rule 2) before any kernel change relies on it. The re-reviews are later work.
6. **Recording a completed second-person check.** Use: `Second-person check: DONE by the second-person reviewer on <date>, PR #<n>, GitHub review <review ID>`. Use the review ID, not a URL, when the URL would expose account details.

**Addition (2026-12-16, COUNCIL-fix1215-w10 item 5, Family: Codex/GPT): default for rule 5.** Until a past ruling or review on a protected file is classified, it is treated as same-family for rule 5. The classified records, and the ones kept under this default, are in the inventory. Ruled by: the Council under the owner's delegation (COUNCIL-fix1215-w10 item 5). Second-person check: pending (the second-person reviewer).

## Limits

This rule grants no authority. Overrule, irreversible decisions, force-pushes and the owner-only items stay with the owner.

Prepared by: a Claude agent (fix1215 wave W5). Ruled by: the Council under the owner's delegation (COUNCIL-fix1215-w5 and COUNCIL-fix1215-w7, family Codex/GPT). Second-person check: pending (the second-person reviewer).
