# F-033: scoped audit task for undocumented H0 bypasses (2026-12-03)

**Status:** TASK DEFINITION, not an audit result. Prepared by Claude (Director) under Council
COUNCIL-batchI-low-unclassified-r1, F-033 (EDIT): "Assign **Informational** to the incomplete
audit record. Defer closing the placeholder until a scoped audit task has an owner, acceptance
criteria and a register cross-reference." Javed reviews this task before the F-033 placeholder
closes, and reviews the audit results when available. Second-person check: pending (Javed).

## 1. What F-033 is

F-033 (`FINDINGS.md`, row F-033) records "undocumented H0 bypasses beyond F-027" as a partial,
non-exhaustive sweep. F-027 already names five capability modules that bypass the H0 gate
sequence by construction (`deployment.py`, `voice.py`, `smart_home.py`, `cross_device_sync.py`,
`security_assistant.py`); PR #28 (merge `b42e31e`) added their docstring disclosures. The audit
below must separate already-known bypasses (F-027, F-008, F-131 and the product-scope rulings)
from new ones.

## 2. Pinned tree

All work is pinned to master **`b42e31e`**. Paths are relative to `01-CORE-ENGINE/`. If master
moves before the audit runs, re-pin and re-list the entry points below first.

## 3. Definition

An **H0 bypass** is any production-reachable code path that can cause an external side effect
(process execution, service control, file write outside its own data store, network send,
device or account action) without passing the gates that apply to that effect:
KillSwitch (`core/safety.py`), AutonomyDial (`core/autonomy.py`), ScopeGuard
(`security/scope_guard.py`), AuditLog phases (`core/audit_log.py`), and, for service recovery,
RecoveryAuthorizer + BlastRadius (`core/recovery_authorization.py`, `infrastructure/guards.py`).
The production chokepoint is `MissionRunner.run_step()` (`core/mission_runner.py`), reached from
`/route` via `core/route_entrypoint.py`. A bypass is **documented** when the module docstring or
a governance record states it and the product-scope ruling allows it
(`02-DOCUMENTATION/03-governance/PRODUCT-SCOPE-AND-LIFECYCLE-2026-11-28.md`).

## 4. Named entry points (found at b42e31e)

Executable entry points (`if __name__ == "__main__"`, non-test):
`core/route_entrypoint.py`, `core/bootstrap.py`, `core/coordinator.py`,
`core/event_taxonomy_checker.py`, `core/f108_launcher.py`, `core/f108_worker.py`,
`core/reconciliation_sweep.py`, `capabilities/cross_device_sync_server.py`,
`capabilities/demo_harness.py`, `capabilities/memory_documents_integration_harness.py`,
`capabilities/scheduling_demo.py`, `tools/interpreter_trace.py`.

Library callers that can reach a side-effect sink (`subprocess`, `os.system`, sockets,
`http.server`, `urllib.request`, `os.replace`, `shutil.rmtree/move`), non-test:
`core/codex_cli_dispatcher.py`, `core/executor.py`, `core/f108_launcher.py`,
`core/f108_output.py`, `core/observation_sources.py`, `core/planner.py`,
`core/recovery_executor.py`, `core/route_entrypoint.py`, `security/exec_verify.py`,
`capabilities/cross_device_sync.py`, `capabilities/demo_harness.py`,
`capabilities/deployment.py`, `capabilities/local_dispatcher.py`,
`capabilities/memory_documents_integration_harness.py`, `capabilities/reflection.py`,
`capabilities/research.py`, `capabilities/scheduling.py`,
`capabilities/security_assistant.py`, `capabilities/smart_home.py`, `capabilities/voice.py`,
`tools/interpreter_trace.py`. Also `core/continuous_cycle.py` (drives the coordinator; A5 is
inactive under B9).

## 5. Method

1. For each entry point and sink above, trace every call path to the sink (use
   `python -m tools.interpreter_trace .` as a starting census, then read the code).
2. For each path, record which of the five gates it passes, with file:line.
3. Classify: (a) passes all applicable gates; (b) known and documented bypass (cite F-027,
   F-008, F-131, product-scope class); (c) **undocumented bypass** (new); (d) not
   production-reachable (test/demo only, with the evidence).
4. Reproduce every (c) item with a hermetic test or a written read-only trace before reporting.

## 6. Acceptance criteria

- Every entry point and sink in section 4 has a row (no silent omissions); any new entry
  point found is added with its evidence.
- Each row cites file:line for every gate check or its absence.
- Every (c) item is reproduced or traced, with severity proposed separately from F-033's
  Informational rating (a confirmed bypass may warrant higher severity, per the ruling's dissent).
- The result is pinned to one commit and lists what was not covered.
- An independent reviewer (not the auditor) checks a sample of rows plus every (c) item.

## 7. Register route

- Each confirmed (c) item is registered as a new OPEN candidate row in `FINDINGS.md`, with
  a cross-reference "found by the F-033 audit", and goes to Council for a disposition.
- F-033 itself closes (Informational) only after Javed accepts the audit result and every
  (c) item has its own row; its close note cites this task file and the result file.

## 8. Owner

- **Auditor:** Claude or a Codex worker (gpt-6.2-sol), as dispatched by the Director.
- **Reviewer of this task and of the results:** Javed (second-person check).
- **Not authorized by this file:** any code change, any remedy, or closing F-033.