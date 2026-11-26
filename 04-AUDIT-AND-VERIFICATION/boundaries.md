# Architectural boundaries

Baseline: HEAD `3433984`. These are observations, not implementation tasks. Nothing here is automatically a security finding or a governance finding.

## Subsystems as they actually exist

| Subsystem | Modules | Reach | Role |
|---|---|---|---|
| **H0 safety gates** | `core/safety.py` (KillSwitch), `core/autonomy.py` (AutonomyDial), `security/scope_guard.py` + `security/path_containment.py` (ScopeGuard), `core/audit_log.py` (AuditLog), `core/recovery_authorization.py` + `infrastructure/guards.py` (RecoveryAuthorizer / BlastRadius / RecoveryGuard) | PROD | The five fail-closed gates |
| **Gate orchestration (chokepoint)** | `core/mission_runner.py` (1,825 lines, the largest module), `core/route_entrypoint.py`, `core/bootstrap.py` (Runtime) | PROD | Runs the gates in sequence for each step |
| **Durable state and persistence** | `core/idempotency.py`, `core/campaign_state.py`, `core/persistent_recovery_authorizer.py`, `infrastructure/persistent_guards.py`, `core/reconciliation_sweep.py` | PROD | SQLite-backed ledgers and leases |
| **Dispatch (effectors)** | `core/codex_cli_dispatcher.py`, `core/recovery_executor.py` | PROD | The only production code that acts on the world, called only from `MissionRunner._dispatch()` |
| **Classification and policy** | `core/tool_registry.py`, `security/protected_state_registry.py`, `core/plan_safety.py`, `core/identity.py` | PROD | Lookup and validation data |
| **A0-A5 mission pipeline** (built, reviewed, NOT activated) | `core/decision_ledger.py` (A0), `objective_selector.py` (A1), `planner.py` (A2), `executor.py` (A3), `a5_gate.py`, `coordinator.py`, `continuous_cycle.py`, `eligibility_streak.py`, `campaign_registration.py`, `objection.py`, `event_*.py`, `evidence.py`, `observation_sources.py`, `resource_kind_constraint.py` | tests and own CLIs only | Governed per module in `campaigns/*` |
| **Product capability layer** | `capabilities/*` (21 modules), including `local_dispatcher.py` (1,025 lines) and `demo_harness.py` | demo entry points only | Uses the kernel through `MissionRunner`; its own pip dependencies |
| **Tooling** | `tools/interpreter_trace.py`, `audit.sh` | developer | Static analysis and audit |

## Dependency direction (from `IMPORT_GRAPH.md`)

`capabilities -> core (15 edges), security (2)`; `core -> security (7), infrastructure (5)`; `infrastructure -> core (1)`; `security -> core (2), infrastructure (1)`.

- **Good: the kernel never imports the product layer.** There are 0 `core/security/infrastructure -> capabilities` edges. The capability layer is a pure client.
- **Good: no import cycles** in the static graph.
- **Observation B-1: layering between the three kernel packages is two-way.** `core`, `security` and `infrastructure` are not layered. `infrastructure/persistent_guards.py -> core/campaign_state.py`, `core -> infrastructure/guards.py`, and `security/protected_state_registry.py -> core/*` together mean "infrastructure" and "security" are not lower layers beneath "core". The package names suggest a layering the code does not have. (Confidence HIGH.)
- **Observation B-2: the protected-state registry imports the production chokepoint.** `security/protected_state_registry.py` imports `core/mission_runner.py`, `core/persistent_recovery_authorizer.py` and `infrastructure/persistent_guards.py`, apparently to read their DB filename constants. `core/bootstrap.py` imports the registry. So loading the classification data loads the whole `MissionRunner` module graph, and any import-time failure in the chokepoint also breaks classification. (Confidence MEDIUM on intent. The coupling itself is HIGH.)
- **Observation B-3: the product layer depends on non-activated pipeline code.** `capabilities/reflection.py` reaches `core/evidence.py`, an A0-A5-era module with no production caller. This is a governance-boundary crossing: an activation decision about `core/evidence.py` also affects `capabilities/`. (HIGH.)
- **Observation B-4: the product layer imports kernel internals directly,** namely `core/bootstrap.py` (Runtime), `core/idempotency.py`, `core/plan_safety.py` and `core/identity.py`, rather than going through a narrow public facade. That's fine today, but every kernel refactor becomes a product-layer migration. (HIGH.)

## Trust, approval and security boundaries

- **Dispatch boundary.** `MissionRunner._dispatch()` is the only call site for both effectors. Since CR-3 (`4fae60e`), `service`-bearing steps route unconditionally to `recovery_dispatcher`. This is well defined.
- **Write-path boundary.** ScopeGuard Layer 2 now depends on `security/path_containment.py`, which is protected: it's in `FORBIDDEN_RELATIVE` and the registry. Layer 1, OS ownership, is documented incompletely (DRIFT-004).
- **Approval boundary.** Approval comes from the `approver(step, reasons)` injected into `MissionRunner`. For `/route` it is the `FixedApprover` built from the payload. That means the approval source is whatever the caller of `route_entrypoint` supplies. This design is documented in `ORCHESTRATION_BOUNDARY.md`, not a new finding.
- **Persistence boundary.** At least 7 separate SQLite stores each have their own open and retry logic (DUP-002). There is no single storage layer.

## Test boundaries

- **Two test roots.** `tests/` has 46 files and covers the kernel and A0-A5. `capabilities/tests/` covers the product layer. `pytest.ini` has no `testpaths`, so a bare `pytest` from the repo root also collects stray scratch directories. That was observed this session as a collection error, and the working command is `pytest tests capabilities/tests`. (HIGH.)
- **Subprocess workers.** 9 worker scripts under `tests/` are real executables started by path. Moving `tests/` breaks them unless the path constants move with them.
- **Governance tests.** `tests/test_protected_state_registry.py` keeps `FORBIDDEN_RELATIVE` and the registry in lockstep, and `tests/test_a2_bounded_planning.py` enforces the planner's allowed-import set. Both are structural invariants any reorganization must keep.

## Hidden and implicit dependencies

- `route_entrypoint` requires `core.reconciliation_sweep` to have run recently. `PersistentRecoveryGuard.begin_attempt()` hard-gates on a heartbeat. This is a runtime dependency on ENTRY-002 (the systemd timer), not an import.
- The A2 crash tests depend on `tests/_a2_plan_worker.py` subclassing `DecisionLedger` and overriding `commit` and `commit_exclusive`. Any new plan-commit API needs a matching hook.
