# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

JARVIS H0 (Hardening Phase 0) is a **safety kernel** for an autonomous infrastructure-recovery daemon. It is not a standalone application — it is the remediation layer for a Phase 4 build, delivering OS-enforced safety gates that prevent autonomous systems from causing uncontrolled harm.

This repo uses **Python 3.12** and the **standard library only** (no pip dependencies beyond pytest).

## Commands

```bash
# Run hermetic tests (default — excludes live/network tests)
pytest -q

# Run live tests only (requires external services)
pytest -q -m live

# Run full suite (overrides addopts)
pytest -m ""

# Run with coverage
pytest --cov core/

# Preflight check (go/no-go gate before daemon start)
python -m core.bootstrap preflight

# Check halt + autonomy state
python -m core.bootstrap status

# Scan for shell injection paths (AST taint trace)
python -m tools.interpreter_trace .
```

## Architecture

### The Five Safety Gates

The H0 modules implement five cooperating subsystems. All are **fail-closed**: any read error, missing file, or permission failure causes the gate to report HALT/DENIED, never to continue.

1. **KillSwitch** (`core/safety.py`) — Three independent halt sources OR-ed together: halt file, safety DB, process latch. No `arm()` API — only `trip()`. Requires root-owned `/etc/jarvis/HALT` for real OS enforcement.

2. **AutonomyDial** (`core/autonomy.py`) — Four levels: `OBSERVE → PROPOSE → APPROVE_TO_ACT → ACT_AND_REPORT`. Daemon can **lower** autonomy freely; raising requires `operator=True`. Tier 3 actions (deploy, delete, critical) never run unattended regardless of level.

3. **ScopeGuard** (`security/scope_guard.py`) — Three-layer write protection:
   - Layer 1 (real): OS file ownership — governance files owned by root
   - Layer 2 (strong): `realpath()` validation catches symlink escape and traversal
   - Layer 3 (advisory): command-line pattern scanning
   - `check_path()` has no override parameter — blocks are unconditional.

4. **AuditLog** (`core/audit_log.py`) — SHA-256 hash-chained rows with a watermark table that detects row deletion. Four phases per action: `INTENT → AUTHORIZATION → APPROVAL → OUTCOME`. Statuses: `NOT_ATTEMPTED`, `UNKNOWN` (intent without outcome, indicates crash mid-action), `SUCCEEDED`, `FAILED`, `DENIED`.

5. **RecoveryAuthorizer + BlastRadius** (`core/recovery_authorization.py`, `infrastructure/guards.py`) — Services pre-authorized via the `JARVIS_AUTORECOVER_SERVICES` environment variable, read once at bootstrap (root-controlled, since only root sets the daemon's environment). `RecoveryAuthorizer.from_config()` supports loading from a `configs/services.yaml`-style dict but has no production caller today — no such file exists in this repo; do not assume one does. Permanent deny list in code (audit, auth, database, vault, JARVIS itself). Four blast-radius axes: WIDTH, DEPTH, TIME, CLASS. Circuit-breaker transitions: `CLOSED → OPEN → HALF_OPEN`.

### Supporting Modules

- **Identity** (`core/identity.py`): Crockford base32 IDs (0–9, A–Z minus I/L/O/U, uppercase). Three validation modes: `STRICT` (write path), `LEGACY` (read path during migration), `SEALED` (post-migration). Use `audit_ids()` to census legacy IDs without modifying them.

- **PlanSafety** (`core/plan_safety.py`): Validates LLM-generated plans before execution. Proves DAG acyclicity, bounded depth (max 15), max 25 steps, max 3 high-risk steps. Lessons injected from an allowlisted strategy enum — never free text — to prevent prompt injection via learned observations.

- **Bootstrap** (`core/bootstrap.py`): Initializes all five gates from environment variables. Reports enforcement status as `ENFORCED` (OS enforced) vs. `ADVISORY` (Python-only, bypassed by a sophisticated attacker).

- **InterpreterTrace** (`tools/interpreter_trace.py`): AST-based taint tracing — detects if model-chosen values can reach `subprocess`, `eval`, `exec`, SQL, filesystem, or deserialization. Reports `CRITICAL` and `HIGH` findings.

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

Databases are SQLite3 at `/srv/jarvis/data/jarvis_*.db`. Target OS is Ubuntu 24.04 LTS; daemon runs as an unprivileged systemd service.

## Testing

- `tests/test_h0.py` — unit tests for all five safety gates
- `tests/test_patch.py` — integration tests
- Tests marked `@pytest.mark.live` require network/external services and are excluded from the default run
- The hermetic baseline **must** pass before the daemon starts (`python -m core.bootstrap preflight`)

## Status and Known Gaps

These modules are delivered but **not yet integrated** into the Phase 4 build. Key open items (from `NOT_DONE_YET.md`):

- The Phase 4 build uses SQLite; the canonical spec calls for PostgreSQL (undocumented deviation)
- Volume I (five Fixed specifications) is unwritten
- No evaluation harness exists to compare planner quality
- Local inference (Ollama/GGUF) is not operational
- Five of six memory types are missing (procedural only today)

See `HARDWARE_RUNBOOK.md` for the 15-stage deployment sequence and `NOT_DONE_YET.md` for the full 30-item audit finding list.
