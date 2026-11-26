# Governance cross-reference

Every dead-code, legacy, duplicate and do-not-touch candidate was checked against `FINDINGS.md`, `HANDOVER.md`, `campaigns/`, `.campaign/`, `council-requests/`, CLAUDE.md and the project memory records.

Per-file mention counts (FINDINGS/HANDOVER) are in `FILE_INVENTORY.md` (`Governance` column) and `evidence.json` (`gov_counts`).

**Rule applied:** anything linked to an active, held, reviewed or governance-controlled item is tagged GOVERNED, and its maximum recommendation is INVESTIGATE FIRST.

## Candidate ↔ governance mapping

| Candidate | Governance linkage | Tag | Max recommendation |
|---|---|---|---|
| DEAD-001 `DeploymentError` | Product Tier-1 campaign module (Capability #7 MMI); the symbol itself is not referenced | not governed at symbol level | future cleanup, low priority |
| DEAD-002 `AuditLog._tip` | `core/audit_log.py` is in `FORBIDDEN_RELATIVE` (gate 4) | GOVERNED | INVESTIGATE FIRST |
| DEAD-003 `ProductMemory.all_for` | Product memory layer (CLAUDE.md "one additional product-layer memory type") | not governed | review with product API |
| DEAD-004 orphan evidence files | `.campaign/` evidence; a dated handoff | GOVERNED (evidence) | index or archive only, never delete |
| DEAD-005 six MMI capability modules | Product Tier-1 campaign; `reflection.py`: FINDINGS 2, HANDOVER 16 | GOVERNED | INVESTIGATE FIRST |
| DEAD-T01..T12 test imports | none | not governed | cosmetic Worker pass |
| DUP-001 `payload_hash` ×2 | A0 (decision_ledger) and production idempotency | GOVERNED | INVESTIGATE FIRST |
| DUP-002 SQLite open/retry ×7 | Several files in `FORBIDDEN_RELATIVE`; A0/A4 | GOVERNED | INVESTIGATE FIRST (a future CR) |
| DUP-003 `_is_ancestor` ×2 | F-089 / F-075 (closed, `4fae60e` / `e8b24df`) | GOVERNED | INVESTIGATE FIRST |
| DUP-004 `resource_key_for` ×3 | A5 campaign modules | GOVERNED | INVESTIGATE FIRST |
| DUP-008 overlapping status docs | governance records | GOVERNED | INVESTIGATE FIRST |
| LEGACY-004 retained missing-file entries | F-001 / Council 2026-09-10: "retained rather than silently dropped" | GOVERNED | no change without Council |
| LEGACY-005 / DRIFT-004 runbook ownership list | CLAUDE.md Layer 1; F-001 rename | GOVERNED | Council |
| LEGACY-006 / DRIFT-001 `RecoveryAwareDispatcher` comments | CR-3 / F-074 (closed) | low | prose-only Worker task |
| DRIFT-002 CLAUDE.md "stdlib only" | CLAUDE.md is project instructions | GOVERNED | Council / Human Principal |

## GX-001: live governance records are untracked by git (HIGH)

- **Evidence:** `git ls-files` returns 0 entries for these, yet they exist on disk:
  - `council-requests/`: 4 files, the CR-1..CR-4 packages that Council ruled on in SS202 and SS210.
  - `campaigns/F020-F049-authentication/`: 16 files. This is the **held** F-020/F-049 authentication campaign.
  - `campaigns/defect-remediation-2026-09-20/`: 7 files, including `RECONCILIATION.md` (the governing record of the F-054..F-087 campaign) and `pending-review-SS205/` (the review evidence for this session's commits).
- **Also:** `HANDOVER.md` carries **4,864 uncommitted added lines (0 removed)**. That is **64 SS sections, SS148 through SS211**, which exist only in the working tree, per the established practice of excluding HANDOVER from commits. Measured with `git diff --numstat`.
- **Consequence:** none of this is recoverable from git history. The repo has zero remotes, so there is no off-machine copy either.
- **Not an audit action.** Nothing was staged or tracked. This is recorded for the Human Principal and Council to decide.
- **Confidence:** HIGH.

## GX-002: the held F-020/F-049 disposition

- **What is held:** the `campaigns/F020-F049-authentication/` campaign.
- **Council SS210:** "not ... any change to F-020/F-049's held disposition".
- **This audit:** did not read that campaign in depth, and makes no recommendation about it beyond GX-001's tracking question.

## GX-003: activation boundary

- **Status:** the A0-A5 modules are reachable only from tests and their own CLIs (`reach.json`). That is consistent with CLAUDE.md's "not an active autonomous system" and `continuous_cycle.py`'s "PARTIALLY AUTHORIZED — §6 ONLY".
- **Crossing:** one cross-boundary dependency exists. `capabilities/reflection.py` depends on `core/evidence.py` (B-3). Any activation or deprecation decision about `core/evidence.py` also reaches the product layer.

## Findings status after this session (for completeness)

- **Closed:** F-069, F-074, F-075, F-088 and F-089 are FIXED (`4fae60e`, `e8b24df`, recorded in `9dc9370`).
- **Still open:** CR-1 (F-060) has a ruling (Option B, docstring-only) but is not implemented. It is outside SS204's authorization and must go through the Council workflow.
