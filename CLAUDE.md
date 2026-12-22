# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

JARVIS H0 (Hardening Phase 0) is a **safety kernel** for an autonomous infrastructure-recovery daemon. It is not a standalone application — it is the remediation layer for a Phase 4 build, delivering OS-enforced safety gates that prevent autonomous systems from causing uncontrolled harm.

This repo uses **Python 3.12**. The H0 kernel (`core/`, `security/`, `infrastructure/`) uses the **standard library only** (with pytest for testing); `capabilities/requirements.txt` lists Pillow, opencv-python-headless, numpy, and playwright, scoped to the capabilities layer.

## Repository Layout (five sections, since 2026-11-26)

| Folder | Contents |
|---|---|
| `01-CORE-ENGINE/` | All code and its governance records: `core/`, `security/`, `infrastructure/`, `capabilities/`, `tests/`, `tools/`, `configs/`, `campaigns/`, `.campaign/`, the governed `pytest.ini`, `audit.sh`. This folder's contents are what gets deployed as `JARVIS_APP` (`/srv/jarvis/app`). |
| `02-DOCUMENTATION/` | The former root `.md` files: `01-contracts/` (A5_CONTRACT, ORCHESTRATION_BOUNDARY), `02-capabilities/` (C*-1.0 specs), `03-governance/` (GOVERNANCE_MAP, HARDWARE_RUNBOOK, MASTER_PROMPT, NOT_DONE_YET, VERIFICATION*), `04-reports-and-reviews/` (FINDINGS, HANDOVER, REVIEW_INDEX, campaign/certification/session reports), `05-council-requests/` |
| `03-WORKSPACE-AND-SCRATCH/` | Local only (git-ignored except README) |
| `04-AUDIT-AND-VERIFICATION/` | 2026-09-25/26 repository-audit products (historical, pre-layout paths) |
| `05-BACKUP-ARCHIVES/` | Local only (git-ignored except README) |

**All code paths in this file (`core/...`, `security/...`, `tests/...`, `configs/...`, `campaigns/...`) are relative to `01-CORE-ENGINE/`.** A bare document name (`HANDOVER.md`, `FINDINGS.md`, `HARDWARE_RUNBOOK.md`, ...) in this file or in code comments means that document's file in `02-DOCUMENTATION/`; citations were not rewritten when the files moved. `CLAUDE.md` and a root `pytest.ini` stay at the repository root.

## Commands

```bash
# Run hermetic tests (default — excludes live/network tests). From the repo
# root, plain `pytest -q` works (root pytest.ini sets pythonpath). From inside
# 01-CORE-ENGINE/ use `python -m pytest -q` (the governed pytest.ini sets no
# pythonpath, same as before the layout change). To run specific test files,
# do it from 01-CORE-ENGINE/ (`python -m pytest -q tests/test_h0.py`): naming
# 01-CORE-ENGINE/... paths from the root makes pytest pick the governed ini.
pytest -q

# Run live tests only (requires external services)
pytest -q -m live

# Run full suite (overrides addopts)
pytest -m ""

# The python -m commands below run from 01-CORE-ENGINE/
cd 01-CORE-ENGINE

# Run with coverage (needs: pip install pytest-cov)
python -m pytest --cov=core

# Preflight check (go/no-go gate before daemon start)
python -m core.bootstrap preflight

# Check halt + autonomy state
python -m core.bootstrap status

# Scan for shell injection paths (AST taint trace)
# exit 0 clean, 1 CRITICAL (wins even if incomplete), 2 usage/invalid root,
# 3 incomplete scan without CRITICAL; any non-zero exit is a stop (HARDWARE_RUNBOOK.md Stage 7)
python -m tools.interpreter_trace .
```

## Architecture

### The Five Safety Gates

The H0 modules implement five cooperating subsystems. All are **fail-closed**: any read error, missing file, or permission failure causes the gate to report HALT/DENIED, never to continue.

1. **KillSwitch** (`core/safety.py`) — Three independent halt sources OR-ed together: halt file, safety DB, process latch. No `arm()` API — only `trip()`. Requires root-owned `/etc/jarvis/HALT` for real OS enforcement.

2. **AutonomyDial** (`core/autonomy.py`) — Four levels: `OBSERVE → PROPOSE → APPROVE_TO_ACT → ACT_AND_REPORT`. Daemon can **lower** autonomy freely; raising requires `operator=True`. Tier 3 actions (deploy, delete, critical) never run unattended regardless of level.

3. **ScopeGuard** (`security/scope_guard.py`) — Three-layer write protection:
   - Layer 1 (real): OS file ownership — governance files owned by root
   - Layer 2 (strong): `realpath()` validation catches symlink escape and traversal via the shared, protected `security/path_containment.py` primitive (component-aware and extended-length-prefix aware); each call site retains its own containment-vs-exclusion policy.
   - Layer 3 (advisory): command-line pattern scanning
   - `check_path()` has no override parameter — blocks are unconditional.

4. **AuditLog** (`core/audit_log.py`) — SHA-256 hash-chained rows with a watermark table that detects row deletion. Four phases per action: `INTENT → AUTHORIZATION → APPROVAL → OUTCOME`. Statuses: `NOT_ATTEMPTED`, `UNKNOWN` (intent without outcome, indicates crash mid-action), `SUCCEEDED`, `FAILED`, `DENIED`.

5. **RecoveryAuthorizer + BlastRadius** (`core/recovery_authorization.py`, `infrastructure/guards.py`) — Services pre-authorized via the `JARVIS_AUTORECOVER_SERVICES` environment variable, read once at bootstrap (root-controlled, since only root sets the daemon's environment). `RecoveryAuthorizer.from_config()` supports loading from a `configs/services.yaml`-style dict but has no production caller today — no such file exists in this repo; do not assume one does. Permanent deny list in code (audit, auth, database, vault, JARVIS itself). Four blast-radius axes: WIDTH, DEPTH, TIME, CLASS. Circuit-breaker transitions: `CLOSED → OPEN → HALF_OPEN`.

`core/mission_runner.py`'s `MissionRunner` is the real production gate-enforcement chokepoint: it calls the five safety gates in sequence for each dispatched step. `core/route_entrypoint.py` is the production subprocess entrypoint used by `/route`; it constructs `MissionRunner` and invokes `run_step()`, enforcing dispatch through the existing gate implementations. Every `service`-bearing step is routed unconditionally to an injected `recovery_dispatcher(action, service)`, never to the ordinary `dispatcher`; recovery steps are refused if none is injected (CR-3, commit `4fae60e`).

### Supporting Modules

- **Identity** (`core/identity.py`): Crockford base32 IDs (0–9, A–Z minus I/L/O/U, uppercase). Three validation modes: `STRICT` (write path), `LEGACY` (read path during migration), `SEALED` (post-migration). Use `audit_ids()` to census legacy IDs without modifying them.

- **PlanSafety** (`core/plan_safety.py`): Validates LLM-generated plans before execution. Proves DAG acyclicity, bounded depth (max 15), max 25 steps, max 3 high-risk steps. Lessons injected from an allowlisted strategy enum — never free text — to prevent prompt injection via learned observations.

- **Bootstrap** (`core/bootstrap.py`): Initializes all five gates from environment variables. Reports enforcement status as `ENFORCED` (OS enforced) vs. `ADVISORY` (Python-only, bypassed by a sophisticated attacker).

- **InterpreterTrace** (`tools/interpreter_trace.py`): AST-based taint tracing — detects if model-chosen values can reach `subprocess`, `eval`, `exec`, SQL, filesystem, or deserialization. Reports `CRITICAL` and `HIGH` findings.

### A0–A5 Mission-Authorization Pipeline (built and reviewed, not activated)

Beyond the five H0 gates, this repository also contains a separately-governed mission-authorization pipeline (`core/decision_ledger.py` [A0] → `core/objective_selector.py` [A1] → `core/a5_gate.py` [A5 eligibility] → `core/planner.py` [A2] → `core/executor.py` [A3] → `core/coordinator.py` [sequencing]), plus supporting durable-state modules (`core/campaign_state.py`, `core/campaign_registration.py`, `core/reconciliation_sweep.py`, `core/eligibility_streak.py`, `core/persistent_recovery_authorizer.py`). Each was implemented and independently adversarially reviewed under a distinct governance record in `campaigns/` (design docs as `G0-design*.md`, independent reviews as `G1-review*.md`, e.g. `campaigns/A5-continuous-cycle/`).

A2 (`core/planner.py`) enforces `core.plan_safety` caps through one shared check; the high-risk cap counts only policy-classified means (recorded tier >= 3 in `core/tool_registry.py`, a set the envelope may widen but not narrow), and undeclared tiers are not thereby classified safe or authorized. A2 uses `DecisionLedger.commit_exclusive()` for at most one authoritative plan per `planning_id`; exclusivity binds only cooperating `commit_exclusive()` callers, not the ledger's ordinary `commit()`.

**This pipeline exists as reviewed, tested, merged code — it is not an active autonomous system.** `core/continuous_cycle.py`'s own docstring states this explicitly: *"A5 §6 Continuous-Cycle Driver: IMPLEMENTATION AUTHORIZED. A5 overall: PARTIALLY AUTHORIZED — §6 ONLY."* Full A5 activation, AUTHORITY-stage redesign, planner-outcome mapping, and the event-class taxonomy's connection to this pipeline all remain separately, not-yet-authorized decisions — implementation existence is not operational authorization. See `HANDOVER.md` and the relevant `campaigns/*/` subdirectory for the full governance record of any specific module before modifying it.

### Product Capabilities Layer (`capabilities/`)

A separate "Product Tier-1" campaign (dated 2026-08-21) added ~16 numbered capability modules under `capabilities/` (documents, image/video understanding, voice, scheduling, smart-home, security-assistant, messaging, cross-device sync, deployment, reflection, research, product memory, and a `LocalDispatcher`/`demo_harness` pair reaching real execution through the H0 gate sequence without depending on the Codex CLI dispatcher). Each module follows the same honest-disclosure convention as the rest of this repository: unavailable hardware/credentials (no microphone, no vision-model API key, no smart-home hub, no authenticated WhatsApp session, etc.) are recorded as real, named gaps rather than simulated or assumed away.

### Key Design Principles

- **Asymmetric permissions**: Daemon can only lower autonomy and trip the kill switch. Raising autonomy or arming requires an operator.
- **OS-enforced, not Python-enforced**: Governance files are root-owned; Python checks are defense-in-depth, not the primary boundary.
- **Staged autonomy**: Capability growth (which tools are available) is separate from autonomy growth (how autonomous the daemon is).
- **Pre-authorized, write-protected service list**: JARVIS cannot add itself to the recovery list.

## Environment

Runtime configuration via `/etc/jarvis/jarvis.env` (set by root):

```
JARVIS_HOME, JARVIS_APP, JARVIS_WORKSPACE, JARVIS_DATA
JARVIS_HALT_FILE, JARVIS_SAFETY_DB, JARVIS_AUTONOMY_DB, JARVIS_AUDIT_DB
JARVIS_AUTORECOVER_SERVICES, JARVIS_BLAST_WIDTH, JARVIS_BLAST_TOTAL
JARVIS_PLANNER_PROVIDER
```

`JARVIS_PLANNER_PROVIDER` is documented here but not yet read anywhere in the codebase (confirmed
by repo-wide grep, F-050-F-087 bug-hunt finding F-057) — listed for forward compatibility, not
live configuration today.

Databases are SQLite3 at `/srv/jarvis/data/jarvis_*.db`. Target OS is Ubuntu 24.04 LTS; daemon runs as an unprivileged systemd service.

## Testing

- `tests/test_h0.py` — unit tests for `KillSwitch`/`AutonomyDial`/`ScopeGuard`/`AuditLog`; the
  fifth gate (`RecoveryAuthorizer`/`BlastRadius`) is tested elsewhere (`tests/test_a4_recovery_integration.py`,
  `tests/test_mission_runner.py`, `tests/test_persistent_recovery_authorizer.py`, and others)
- `tests/test_patch.py` — integration tests
- Tests marked `@pytest.mark.live` require network/external services and are excluded from the default run
- The hermetic baseline **must** pass before the daemon starts. Run it yourself (`pytest -q`); `python -m core.bootstrap preflight` is a separate go/no-go check of the safety gates and environment and does **not** run the test suite

## Status and Known Gaps

These modules are delivered but **not yet integrated** into the Phase 4 build. `NOT_DONE_YET.md` is a 30-item audit dated 2026-08-13, written without repository access and citing a canonical document that is not in this repo. It has been reconciled twice against code: 2026-09-08 (9 items, commit `d1088ba`) and 2026-12-08 (the remaining 21 items, against `aec1c87`; off-repo governance record W-notdoneyet-reconciliation-1208-r1, Council-reviewed). Council ruling G4 (2026-11-28, `PRODUCT-SCOPE-AND-LIFECYCLE-2026-11-28.md`; ruled under the G-3 delegation, Aditya may overrule, second-person check pending) formally deferred several items with reopen triggers.

- **Resolved by code inspection (5):**
  - C-1 kill switch (`core/safety.py`; real OS enforcement needs a root-owned HALT on the host; see F-006)
  - C-2 autonomy dial (`core/autonomy.py`)
  - C-3 recovery vs Tier 3 (root-controlled pre-authorized environment list, permanent deny list, blast radius; designed, not activated)
  - B-3 audit immutability (SHA-256 hash chain plus watermark; tamper-*evident*, not tamper-*proof*; see F-107)
  - C-5 self-scope expansion, largely: `ScopeGuard` governance-file write/symlink/hardlink blocking, frozen `core/tool_registry.py`, construction-time `frozenset` snapshots in `core/planner.py`'s `AuthorityEnvelope`. `core/plan_safety.py`'s `ALLOWED_STRATEGIES` is still a mutable set, and there is no rule-priority-ceiling test.
- **Revised, not fully resolved (4):**
  - H-1: one additional, product-layer memory type (`capabilities/product_memory.py`); still short of all six
  - I-1: no multi-provider scoring harness; `capabilities/reflection.py` is an adjacent self-improvement loop
  - B-1: no Event Bus; superseded in practice by the Dispatcher/Coordinator/DecisionLedger design; the spec is deferred by G4
  - B-2: `core/tool_registry.py` is a shared, frozen action-to-risk-tier lookup (undeclared tiers left explicit; `validate_step()` rejects conflicts), with no per-tool permission scopes and no agent registry
- **Resolved or superseded since (5):** D-1 (counts now come from real runs), D-2 (full-suite results are reported per pin; the latest recorded `aec1c87` Linux full run had 4 timing-sensitive failures, so a green master baseline must be re-established), E-3 (`live` marker and `addopts` in both `pytest.ini` files), D-3 and D-4 (moot).
- **Partially resolved (8):**
  - A-1: H0 naming in use and the collision disclosed, but no recorded phase mapping
  - A-5: retrospective evidence record merged; the original decisions, approvers and rationales remain unknown
  - B-4: identity modes exist, but no "IDs never change" test
  - C-4: `core/objection.py` is built and reviewed, but nothing outside tests constructs it; not wired into the production `Runtime` (F-002; activation decision B10 pending)
  - D-5: coverage measured, but no enforced floor
  - E-1: patch defects 1-6 addressed; defect 7, `PlannerBreaker`, has no production caller
  - E-2: `tools/interpreter_trace.py` exists; its 10 HIGH sinks were triaged off-repo (2026-10-20, and independently 2026-12-07): two are real by design but gated (Tier 3, human approval, opt-in), the rest constrained or false positives, none on the production `/route` path; the tracer itself has known false negatives (F-011)
  - G-1: SQLite recorded as the current single-host variance by G4 (original rationale unknown); no migration path, only a reopen trigger
- **Still open (8):**
  - Deferred by G4 (5): A-2, A-3, A-4 (Volume I specifications and Part 9 decisions), B-5 (permission-model spec), G-2 (monitoring build vs reuse)
  - Not deferred (3): B-6 (World Model; absent, no deferral recorded), F-1 (Phase 0 infrastructure and backups; no production host selected), F-2 (local inference; `JARVIS_PLANNER_PROVIDER` is read nowhere, F-057)

**No daemon entry point exists.** The `jarvis.service` unit text in `HARDWARE_RUNBOOK.md` (Stage 9) runs `python -m main`, but there is no `main` module in this repository: it is a placeholder for an unwritten Phase 4 entry point, and the runbook forbids substituting another module (such as `core.route_entrypoint`, a per-step subprocess, not a daemon) without a separately reviewed decision. `core.bootstrap.Runtime` builds the five gates and its CLI (`python -m core.bootstrap`) runs `preflight`/`status` only; it does not construct `MissionRunner` or run a loop. `core/continuous_cycle.py` is likewise imported by nothing outside tests. Systemd unit, environment and install files exist only as text inside the runbook, not as files in the repo. Deployment is blocked by findings F-093/F-094 (see the runbook banner and `FINDINGS.md`).

See `HARDWARE_RUNBOOK.md` for the deployment sequence (Stage 0 through Stage 15, plus an inserted
Stage 9b — Reconciliation Sweep Timer, 17 sections total) and `NOT_DONE_YET.md` for the original
30-item audit finding list (treat its individual verdicts as superseded wherever this section says
otherwise).
