# ENTRY_POINTS

> **SUPERSEDED as a statement of current status (banner added 2026-12-15, JV-MNT-614 stale-document rule).** This document is a historical record of its own date. What it says exists, is open, is verified or is not built may no longer be true. For current status read [`CURRENT-STATUS-2026-12-15.md`](../CURRENT-STATUS-2026-12-15.md). The scope of this banner is current-status claims only; the text below is unchanged and stays the record of what was written at the time.

**Scope and method.** Baseline HEAD `3433984`. All evidence is static: `__main__` guards, `python -m` references, subprocess worker paths, systemd units in `HARDWARE_RUNBOOK.md`, and shell scripts. Nothing was executed.

**Checked and absent.** None of `pyproject.toml`, `setup.py`, `setup.cfg`, Dockerfiles, Compose files or CI workflow files exist in the tracked tree. There are no console-script entry points.

## Production / operational

**ENTRY-001 -- `jarvis.service` (systemd) → `python -m main`**
- **Path:** `HARDWARE_RUNBOOK.md:278-294`, stage 9.
- **Mechanism:** systemd unit. `ExecStartPre=! test -f /etc/jarvis/HALT`, then `ExecStart=/srv/jarvis/venv/bin/python -m main`.
- **Calls/loads:** a `main` module. **No `main.py` or `main/` package exists in this repository.**
- **Downstream:** unknown from this repo. Presumably the Phase 4 build this kernel is meant to plug into (CLAUDE.md: "not yet integrated into the Phase 4 build").
- **Evidence:** `git ls-files` contains no `main*`.
- **Confidence:** HIGH that the target is absent here. UNKNOWN what the external target is.
- See DRIFT-003 and UNC-001.

**ENTRY-002 -- `jarvis-reconciliation-sweep.service` + `.timer` → `python -m core.reconciliation_sweep`**
- **Path:** `HARDWARE_RUNBOOK.md:344-411`, stage 9b.
- **Mechanism:** a systemd timer (`OnCalendar=`, `Persistent=`) plus the service. Same HALT `ExecStartPre` check as ENTRY-001.
- **Calls:** `core/reconciliation_sweep.py` (main guard), which reaches `core/campaign_state.py` and the guards.
- **Evidence:** the runbook, `core/route_entrypoint.py` (which names it as the required heartbeat), and HANDOVER.
- **Confidence:** HIGH.

**ENTRY-003 -- `/route` subprocess → `python -m core.route_entrypoint`**
- **Mechanism:** the `/route` skill pipes a JSON payload on stdin (the Claude Code skill `route`; see the module docstring).
- **Calls:** `MissionRunner.run_step()` with `CodexCliDispatcher`, plus `RecoveryExecutor` as `recovery_dispatcher` (since `4fae60e`), `PersistentRecoveryGuard` and `PersistentRecoveryAuthorizer`.
- **Downstream:** the full H0 gate chain. This is the production gate-enforcement chokepoint.
- **Evidence:** the module docstring, `infrastructure/persistent_guards.py`, and campaign A4 reviews.
- **Confidence:** HIGH.

**ENTRY-004 -- operator CLI → `python -m core.bootstrap {preflight,status}`**
- **Mechanism:** the `main()` argv dispatch in `core/bootstrap.py`.
- **Downstream:** constructs `Runtime` and all five gates, then reports ENFORCED / ADVISORY.
- **Evidence:** CLAUDE.md commands, the runbook, `tests/test_bootstrap.py`.
- **Confidence:** HIGH.

**ENTRY-005 -- developer tool → `python -m tools.interpreter_trace .`**
- **Mechanism:** main guard. It does static AST taint tracing.
- **Evidence:** CLAUDE.md, the runbook, `VERIFICATION_2.md`, T2 campaign docs.
- **Confidence:** HIGH.

**ENTRY-006 -- repo audit harness → `audit.sh`**
- **Mechanism:** bash script, self-described "READ-ONLY BY DESIGN".
- **Evidence:** the script header. Not invoked by any tracked file other than the docs (`docref` count in FILE_INVENTORY).
- **Confidence:** MEDIUM on current use.

## Governed, not activated (A0-A5)

**ENTRY-007 -- `python -m core.coordinator`**
- The main guard is referenced only by its own docstring.
- Per CLAUDE.md this is A5 "PARTIALLY AUTHORIZED — §6 ONLY", so it has no operational use today.
- **Confidence:** HIGH that no production path runs it.

**ENTRY-008 -- `python -m core.event_taxonomy_checker`**
- A checker CLI (main guard).
- **Evidence:** `campaigns/A5-event-class-taxonomy/G0-design-checker-contract.md`.
- Its use is governed by the A5 taxonomy authorship, which is still pending: memory records that campaign as quiesced, awaiting human-only taxonomy authorship.

## Demo / capability harnesses

| ID | Command | Evidence | Notes |
|---|---|---|---|
| ENTRY-009 | `python -m capabilities.demo_harness` | C2/C3 spec docs, session reports, HANDOVER | `LocalDispatcher` through the real `MissionRunner` gate chain |
| ENTRY-010 | `python -m capabilities.memory_documents_integration_harness` | own docstring only | integration demo |
| ENTRY-011 | `python -m capabilities.scheduling_demo` | HANDOVER | scheduling demo |
| ENTRY-012 | `python -m capabilities.cross_device_sync_server` | `capabilities/cross_device_sync.py` | local sync server; runs a network listener when invoked |

## Test-driven subprocess entry points

These are invoked by path from tests, via `subprocess` with `WORKER = REPO_ROOT / "tests" / "<name>.py"`:

- `tests/_a0_decision_worker.py`
- `tests/_a1_cycle_worker.py`
- `tests/_a2_plan_worker.py` (updated in `4fae60e` for `commit_exclusive`)
- `tests/_a3_execute_worker.py`
- `tests/_a5_gate_restart_worker.py`
- `tests/_campaign_registration_worker.py`
- `tests/_eligibility_streak_worker.py`
- `tests/_killswitch_restart_worker.py`
- `tests/_recovery_guard_worker.py`

They are **not** imported, so an import-only analysis would wrongly call them dead. See the DEAD-CODE SAFETY RULE in `dead-code.md`.

## Historical, by hand

`campaigns/T2-remediation/repro_*.py` (4 scripts) and `campaigns/A5-decision4-evidence-closure/committed_at_collision_probe.py`. Each is main-guarded, cited in its campaign's own docs, and was run once as evidence. Status: HISTORICAL.

## Offline policy test

`campaigns/H0-recovery-privilege/policy/policy.test.cjs` is a Node test for the F-046 polkit rule `50-jarvis-recovery.rules`. Its self-description is "Offline only". It sits inside a campaign folder; see `reorganization.md` §A.
