# REPO_MAP — JARVIS H0, for a new engineer

> **SUPERSEDED as a statement of current status (banner added 2026-12-15, JV-MNT-614 stale-document rule).** This document is a historical record of its own date. What it says exists, is open, is verified or is not built may no longer be true. For current status read [`CURRENT-STATUS-2026-12-15.md`](../CURRENT-STATUS-2026-12-15.md). The scope of this banner is current-status claims only; the text below is unchanged and stays the record of what was written at the time.

**Baseline:** HEAD `3433984`, 319 tracked files, 5.9 MB.

**Read in this order:**
1. `CLAUDE.md` — project orientation.
2. The last few sections of `HANDOVER.md` — current state.
3. `FINDINGS.md` — the defect register.
4. This map.

## What the repository is

JARVIS H0 is a **safety kernel**: five fail-closed gates plus the orchestration that enforces them, meant to plug into a separate "Phase 4" daemon that does not exist in this repo (`ENTRY-001`).

The repo also contains:
- a **fully built but deliberately non-activated** A0–A5 mission pipeline;
- a **product capability layer** that exercises the kernel through demos;
- an unusually large **governance record**.

## Top level

```
core/            33 files  Kernel + orchestration + (not-activated) A0-A5 pipeline — mixed, see below
security/         4 files  ScopeGuard, path_containment (shared containment primitive), protected-state registry
infrastructure/   3 files  RecoveryGuard / circuit breaker (+ persistent variant)
capabilities/    38 files  Product layer (21 modules + capabilities/tests/); own requirements.txt
tools/            2 files  interpreter_trace (static taint tracer)
tests/           46 files  Kernel + pipeline tests; 9 subprocess worker scripts (_*_worker.py)
configs/          2 files  objectives.json (A1 authority, protected), operational_event_taxonomy.json (A5)
campaigns/      124 files  Per-campaign design (G0) / review (G1) records, repro scripts, F-046 polkit policy
.campaign/       27 files  Older evidence/decision/audit store (hidden)
(root)           40 files  ~8 current documents + ~30 dated reports/specs + pytest.ini, audit.sh, .gitignore
```

The following are **not in git but live on disk**. See GX-001, which covers the governance records among them.
- `council-requests/`
- `campaigns/F020-F049-authentication/`
- `campaigns/defect-remediation-2026-09-20/`
- about 45 scratch or temp directories

## Major subsystems

### 1. H0 safety gates (production)

| Gate | File | Purpose |
|---|---|---|
| KillSwitch | `core/safety.py` | halt file + DB + latch |
| AutonomyDial | `core/autonomy.py` | OBSERVE → ACT_AND_REPORT; raising it needs an operator |
| ScopeGuard | `security/scope_guard.py` | uses `security/path_containment.py` (Layer 2); OS ownership is Layer 1 |
| AuditLog | `core/audit_log.py` | hash-chained, watermark |
| RecoveryAuthorizer + BlastRadius | `core/recovery_authorization.py` + `infrastructure/guards.py` | recovery admission |

- **Consumers:** `core/mission_runner.py` and `core/bootstrap.py`.
- **Significance:** these are the whole point of the repo. Every one of them is protected (`do-not-touch.md`).

### 2. Orchestration (the production chokepoint)

- **`core/mission_runner.py`** (1,825 lines): the only place gates run in sequence and the only call site of the effectors (`_dispatch()`).
- **`core/route_entrypoint.py`**: the `/route` subprocess entry (`python -m core.route_entrypoint`).
- **`core/bootstrap.py`**: `Runtime`, plus `python -m core.bootstrap preflight|status`.
- **Supporting:** `core/plan_safety.py` (plan DAG limits), `core/tool_registry.py` (recorded action tiers), `core/identity.py` (IDs).

### 3. Effectors (the only code that acts on the world in production)

- `core/codex_cli_dispatcher.py` runs Codex CLI for ordinary steps.
- `core/recovery_executor.py` runs `systemctl {start,stop,restart}` for `service` steps.
- Both are reached only via `MissionRunner._dispatch()`.

### 4. Durable state (production)

- `core/idempotency.py` (step ledger)
- `core/campaign_state.py`
- `core/persistent_recovery_authorizer.py`
- `infrastructure/persistent_guards.py`
- `core/reconciliation_sweep.py` (systemd timer, ENTRY-002)

Each is SQLite-backed with its own connection logic (DUP-002).

### 5. A0–A5 mission pipeline (built, reviewed, NOT activated)

- **Flow:** `decision_ledger` (A0) → `objective_selector` (A1) → `a5_gate` → `planner` (A2) → `executor` (A3) → `coordinator`.
- **Also part of it:** `continuous_cycle`, `eligibility_streak`, `campaign_registration`, `objection`, `event_*`, `evidence`, `observation_sources`, `resource_kind_constraint`.
- **Reached by:** only tests and their own CLIs.
- **Governance:** each module has its own `campaigns/A*/G0-*` and `G1-*` records.

### 6. Product capability layer

- **Main modules:** `capabilities/local_dispatcher.py` (a many-action dispatcher) and `capabilities/demo_harness.py` (drives it through the real `MissionRunner`).
- **Other capabilities:** documents, image/video, research (SSRF-pinned HTTP), scheduling, memory, sync.
- **Stubs:** six MMI modules have no caller yet (DEAD-005).
- **Dependencies:** it depends on the kernel, never the other way round.

### 7. Governance record

- **`HANDOVER.md`:** 1.4 MB, append-only, SS-numbered. It is the source of truth for decisions.
- **`FINDINGS.md`:** the defect register.
- **Campaign records:** `campaigns/` and `.campaign/`.
- **Council requests:** CR packages in the untracked `council-requests/`.
- **Contracts and runbook:** `GOVERNANCE_MAP.md`, `REVIEW_INDEX.md`, `A5_CONTRACT.md`, `ORCHESTRATION_BOUNDARY.md`, `HARDWARE_RUNBOOK.md`.

## How things start

See `ENTRY_POINTS.md`. In short:
- **systemd:** `jarvis.service` (runs `main`, which is external) and the reconciliation-sweep timer.
- **`/route`:** `core.route_entrypoint`.
- **Operator CLI:** `core.bootstrap`.
- **Developer tools:** `tools.interpreter_trace` and `audit.sh`.
- **Demos:** four `capabilities.*` harnesses.
- **Tests:** they spawn 9 worker scripts by path.

## Where to look for…

| Question | Look at |
|---|---|
| Why is something blocked? | `core/mission_runner.py` `run_step()` gate sequence, then the specific gate module |
| Which files is JARVIS forbidden to write? | `security/scope_guard.py` `FORBIDDEN_RELATIVE` + `security/protected_state_registry.py` |
| Current project state and decisions | the last sections of `HANDOVER.md` (currently SS211) |
| Open defects | `FINDINGS.md` (rows marked `OPEN`) |
| Deployment | `HARDWARE_RUNBOOK.md` (note DRIFT-003/004) |
| Running tests | `pytest -q tests capabilities/tests` (a bare `pytest` collects scratch directories; see boundaries.md) |
