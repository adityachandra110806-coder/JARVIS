# Legacy and superseded register

Baseline: HEAD `3433984`. Nothing has been modified. Every item is advisory only.

## LEGACY-001 -- Pre-kernel "Phase 4" architecture references

- **Path:** `VERIFICATION.md` and `VERIFICATION_2.md`. Several campaign documents also reference files that do not exist in this tree.
- **What it appears to represent:** reviews of an earlier remediation plan written against the Phase 4 application layout. The files they name are `tools/terminal.py`, `tools/infrastructure.py`, `infrastructure/monitor.py`, `memory/lessons.py`, `agents/system_monitor.py`, `core/planner_provider(s).py` and `core/event_bus.py`.
- **Current replacement:** the H0 kernel modules in this repo. The Event Bus was superseded by the Dispatcher/Coordinator/DecisionLedger design (CLAUDE.md, "Status and Known Gaps").
- **Evidence:**
  - `evidence.json` `missing_refs` lists these paths, with `VERIFICATION.md` as the top referrer.
  - The `VERIFICATION.md` header reads: "VERIFICATION OF THE REMEDIATION PLAN ... do not execute Blocks 3 and 4 as written".
- **Known consumers:** none (documentation only).
- **Governance relationship:** historical review record.
- **Confidence:** HIGH.
- **Recommended future action:** move to `docs/history/` with an explicit header that says "describes the Phase 4 layout, not this repo". INVESTIGATE FIRST.

## LEGACY-002 -- `NOT_DONE_YET.md` (30-item audit, 2026-08-13)

- **What it represents:** the pre-H0 gap audit.
- **Current replacement:** CLAUDE.md "Status and Known Gaps" says its verdicts are "superseded wherever this section says otherwise". About 20 items are still unreconciled.
- **Evidence:** CLAUDE.md's own text.
- **Confidence:** HIGH.
- **Recommended future action:** keep, marked as historical. Reconcile the remaining ~20 items, or archive them explicitly (a Council or Human Principal decision).

## LEGACY-003 -- `MASTER_PROMPT.md` (H0 certification directive)

- **What it represents:** the historical entry-point directive for H0 certification.
- **Evidence:** memory records H0 certification as "CLOSED as of 0aec86f ... MASTER_PROMPT.md directive (historical)".
- **Confidence:** MEDIUM. The claim comes from memory; this audit did not verify it against the file's content.
- **Recommended future action:** move to `docs/history/`. INVESTIGATE FIRST.

## LEGACY-004 -- Stale `FORBIDDEN_RELATIVE` entries for files that do not exist

- **Path:** `security/scope_guard.py`, entries `configs/permissions.yaml`, `configs/risk_tiers.yaml`, `configs/services.yaml`, `security/trust_engine.py`, `security/permissions.py` and `agents/registry.py`.
- **What it represents:** protection kept in place for files that could be reintroduced later.
- **Evidence:** `security/protected_state_registry.py` states each was "retained rather than silently dropped ... not this tranche's call to make". CLAUDE.md says "no such file exists" for `configs/services.yaml`.
- **Governance relationship:** GOVERNED (F-001 / Council 2026-09-10).
- **Confidence:** HIGH that this is intentional.
- **Recommended future action:** none without Council. The entries are harmless and deliberately retained. Do not treat them as cleanup targets.

## LEGACY-005 -- `tools/registry.py` in the runbook's root-ownership loop

- **Path:** `HARDWARE_RUNBOOK.md:145`.
- **What it represents:** the old name of the tool registry.
- **Current replacement:** `core/tool_registry.py`. `security/scope_guard.py:60-88` records the rename (F-001). The runbook was not updated, and it also omits the new file. See DRIFT-004.
- **Confidence:** HIGH.
- **Recommended future action:** correct the runbook through the Council workflow.

## LEGACY-006 -- `RecoveryAwareDispatcher` (removed in `4fae60e`, CR-3)

- **Path:** comments and docstrings in `tests/test_a4_recovery_integration.py:97`, `tests/test_continuous_cycle.py:853,1069` and `tests/test_route_entrypoint.py:352`. Historical mentions also appear in `P6_INTEGRATED_ACCEPTANCE_REPORT.md`, `council-requests/CR-3.md` and campaign G0/G1 documents.
- **Current replacement:** `MissionRunner(recovery_dispatcher=...)`, with routing in `_dispatch()`.
- **Evidence:** grep. The class no longer exists anywhere in the code.
- **Confidence:** HIGH.
- **Recommended future action:** update the four test comments (a prose-only Worker task). Leave the historical documents as they are.

## LEGACY-007 -- `.campaign/` directory alongside `campaigns/`

- **What it represents:** an earlier evidence and decision store (`.campaign/audit`, `.campaign/decisions`, `.campaign/evidence`, including `*.jsonl` evidence from 2026-09-04/05). `campaigns/` holds 14 named campaign folders, some with G0/G1 records.
- **Evidence:** the directory listing. `HANDOVER.md` references `.campaign/evidence/concurrency-recovery-evidence.json`, but the file is `.jsonl`, which is a small drift.
- **Governance relationship:** GOVERNED, because it is evidence.
- **Confidence:** MEDIUM on "legacy". It may still be the active evidence sink for some campaigns.
- **Recommended future action:** INVESTIGATE FIRST. It might be unified under `campaigns/_evidence/` or `docs/history/evidence/`.

## LEGACY-008 -- Dated root-level session and campaign reports (2026-08-21 to 2026-09-12)

- **Paths:** `CAMPAIGN_*`, `CERTIFICATION_*`, `CLAUDE_ARCHITECTURAL_JUDGMENT_2026-08-21.md`, `COUNCIL_REVIEW_2026-08-22.md`, `FABLE_*`, `SESSION_HANDOFF_*`, `TRANCHE_1_REPORT.md`, `TRUTH_FIRST_CAMPAIGN_REPORT_2026-08-23.md`, `REVIEW_REMEDIATION_2026-09-12.md`, and the capability specs `C*-*.md`.
- **What they represent:** point-in-time records, 25+ files that make up most of the repo root.
- **Confidence:** HIGH that they are historical, MEDIUM on whether any is still normative. The capability specs `C2`, `C3`, ... may still be the spec of record for `capabilities/`.
- **Recommended future action:** see `reorganization.md`. Move to `docs/history/` and `docs/specs/`. INVESTIGATE FIRST.
