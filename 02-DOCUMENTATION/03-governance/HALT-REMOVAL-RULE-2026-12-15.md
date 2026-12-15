# HALT-removal rule (2026-12-15)

> ADOPTED - 2026-12-15 by the Council under the owner's delegation (COUNCIL-fix1215-w7). Owner may overrule. Second-person check: pending (the second-person reviewer).

This rule was ruled by COUNCIL-fix1215-w5 item 14 and adopted by COUNCIL-fix1215-w7 item 1 (family Codex/GPT; findings JV-GOV-2160, JV-GOV-2161, JV-GOV-2351). All four conditions apply together to the disposable-clone exception. The adoption grants no per-run authorization: without the owner's direct per-run confirmation for a named disposable clone, agents never remove, move or edit a HALT file.

## Rule text (as ruled)

**HALT-removal rule (2026-12-15).** No agent removes, moves, renames, truncates or replaces a HALT file (the configured `JARVIS_HALT_FILE`, default `/etc/jarvis/HALT`) on any host, VM or clone, by any script, kit, checklist driver or manual command, unless every condition holds:

1. **A per-run HP-AUTH.** The owner types, in the owner's own interactive session, a confirmation naming the run ID, the target clone and the commit, and the operating agent records it verbatim with its time. A record file written by an agent is never by itself an HP-AUTH, and standing, conditional or pattern-based pre-approvals do not count.
2. **A named disposable clone.** The target is a disposable clone named in that HP-AUTH, never a real host.
3. **Recorded restoration.** The step restores HALT and records that it is byte-equal to the original.
4. **Independent review of the path and the check.** Any new HALT-removing code path, and any change to an HP-AUTH check or its ID pattern, is reviewed by a different model family or a human before it is used.

On a real host, removing HALT is the owner's own act only. Until a signing key held only by the owner exists (finding JV-GOV-2280), "bound to the owner" means condition 1.

## Outside this rule

Physical retirement of existing HALT-removing files outside this repository, and every HALT operation, stay with the owner. This file authorizes no HALT operation.

Prepared by: a Claude agent (fix1215 wave W5). Ruled by: the Council under the owner's delegation (COUNCIL-fix1215-w5, family Codex/GPT). Second-person check: pending (the second-person reviewer).
