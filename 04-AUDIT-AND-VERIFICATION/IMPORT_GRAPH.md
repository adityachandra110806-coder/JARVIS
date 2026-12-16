# IMPORT_GRAPH

> **SUPERSEDED as a statement of current status (banner added 2026-12-15, JV-MNT-614 stale-document rule).** This document is a historical record of its own date. What it says exists, is open, is verified or is not built may no longer be true. For current status read [`CURRENT-STATUS-2026-12-15.md`](../CURRENT-STATUS-2026-12-15.md). The scope of this banner is current-status claims only; the text below is unchanged and stays the record of what was written at the time.

Static import graph over tracked Python (AST; relative imports resolved; `from x import y` credited to the owning tracked module). Baseline HEAD `3433984`. Confidence HIGH for static edges; dynamic loading (subprocess of worker scripts, `python -m`) is listed separately in ENTRY_POINTS.md.

## Layer-level edges (src only, count of module->module edges)

| from \ to | count |
|---|---|
| capabilities -> capabilities | 14 |
| capabilities -> core | 15 |
| capabilities -> security | 2 |
| core -> core | 57 |
| core -> infrastructure | 5 |
| core -> security | 7 |
| infrastructure -> core | 1 |
| infrastructure -> infrastructure | 1 |
| security -> core | 2 |
| security -> infrastructure | 1 |
| security -> security | 2 |

Kernel -> capabilities edges: NONE (kernel does not depend on the product layer)

## Per-module (src)

| Module | Reach | Imports (local) | Imported by (src) | Imported by (tests) |
|---|---|---|---|---|
| `capabilities/__init__.py` | TEST-ONLY | - | - | 2 |
| `capabilities/cross_device_sync.py` | ENTRY/DEMO | - | cross_device_sync_server | 2 |
| `capabilities/cross_device_sync_server.py` | ENTRY/DEMO | cross_device_sync | - | 0 |
| `capabilities/demo_harness.py` | ENTRY/DEMO | image_understanding, local_dispatcher, video_understanding, autonomy, bootstrap, idempotency, identity, mission_runner, plan_safety | memory_documents_integration_harness, reflection | 3 |
| `capabilities/deployment.py` | TEST-ONLY | - | - | 1 |
| `capabilities/documents.py` | ENTRY/DEMO | - | local_dispatcher | 3 |
| `capabilities/image_understanding.py` | ENTRY/DEMO | - | demo_harness, local_dispatcher | 3 |
| `capabilities/local_dispatcher.py` | ENTRY/DEMO | documents, image_understanding, product_memory, research, scheduling, video_understanding, mission_runner, __init__, path_containment | demo_harness, memory_documents_integration_harness | 4 |
| `capabilities/memory_documents_integration_harness.py` | ENTRY/DEMO | demo_harness, local_dispatcher, autonomy, idempotency, identity, mission_runner, plan_safety | - | 0 |
| `capabilities/messaging_whatsapp.py` | TEST-ONLY | - | - | 1 |
| `capabilities/product_memory.py` | ENTRY/DEMO | - | local_dispatcher | 1 |
| `capabilities/reflection.py` | TEST-ONLY | demo_harness, evidence, mission_runner, plan_safety | - | 2 |
| `capabilities/research.py` | ENTRY/DEMO | - | repro_dns_rebinding, local_dispatcher | 2 |
| `capabilities/scheduling.py` | ENTRY/DEMO | - | local_dispatcher, scheduling_demo | 3 |
| `capabilities/scheduling_demo.py` | ENTRY/DEMO | scheduling | - | 0 |
| `capabilities/security_assistant.py` | TEST-ONLY | - | - | 1 |
| `capabilities/smart_home.py` | TEST-ONLY | - | - | 1 |
| `capabilities/video_understanding.py` | ENTRY/DEMO | - | demo_harness, local_dispatcher | 4 |
| `capabilities/voice.py` | TEST-ONLY | - | - | 1 |
| `core/__init__.py` | TEST-ONLY | - | - | 4 |
| `core/a5_gate.py` | ENTRY/DEMO | campaign_state, decision_ledger, eligibility_streak, objective_selector | continuous_cycle, coordinator | 5 |
| `core/audit_log.py` | PROD | - | bootstrap | 8 |
| `core/autonomy.py` | PROD | - | demo_harness, memory_documents_integration_harness, bootstrap, mission_runner | 10 |
| `core/bootstrap.py` | PROD | audit_log, autonomy, recovery_authorization, safety, protected_state_registry, scope_guard | demo_harness, reconciliation_sweep, route_entrypoint | 7 |
| `core/campaign_registration.py` | TEST-ONLY | campaign_state, decision_ledger | - | 2 |
| `core/campaign_state.py` | PROD | - | a5_gate, campaign_registration, continuous_cycle, coordinator, eligibility_streak, objection, persistent_recovery_authorizer, persistent_guards | 17 |
| `core/codex_cli_dispatcher.py` | PROD | mission_runner, __init__, path_containment | route_entrypoint | 2 |
| `core/continuous_cycle.py` | TEST-ONLY | a5_gate, campaign_state, coordinator, decision_ledger, eligibility_streak, plan_safety, planner, route_entrypoint | - | 1 |
| `core/coordinator.py` | ENTRY/DEMO | a5_gate, campaign_state, decision_ledger, identity, planner | continuous_cycle | 2 |
| `core/decision_ledger.py` | ENTRY/DEMO | - | committed_at_collision_probe, repro_decision_ledger_concurrency, a5_gate, campaign_registration, continuous_cycle, coordinator, objective_selector, planner | 14 |
| `core/eligibility_streak.py` | ENTRY/DEMO | campaign_state | a5_gate, continuous_cycle | 4 |
| `core/event_ingress.py` | TEST-ONLY | event_instance | observation_sources, resource_kind_constraint | 3 |
| `core/event_instance.py` | TEST-ONLY | event_taxonomy_checker | event_ingress | 2 |
| `core/event_taxonomy_checker.py` | ENTRY/DEMO | - | event_instance | 3 |
| `core/evidence.py` | TEST-ONLY | - | reflection | 1 |
| `core/executor.py` | TEST-ONLY | idempotency, planner, __init__, path_containment | - | 5 |
| `core/idempotency.py` | PROD | - | demo_harness, memory_documents_integration_harness, executor, mission_runner, route_entrypoint | 13 |
| `core/identity.py` | PROD | - | demo_harness, memory_documents_integration_harness, coordinator, mission_runner, objection, route_entrypoint | 7 |
| `core/mission_runner.py` | PROD | autonomy, idempotency, identity, plan_safety, recovery_authorization, safety, tool_registry, guards, scope_guard | demo_harness, local_dispatcher, memory_documents_integration_harness, reflection, codex_cli_dispatcher, reconciliation_sweep, route_entrypoint, protected_state_registry | 9 |
| `core/objection.py` | TEST-ONLY | campaign_state, identity | - | 1 |
| `core/objective_selector.py` | ENTRY/DEMO | decision_ledger | a5_gate | 5 |
| `core/observation_sources.py` | TEST-ONLY | event_ingress, recovery_executor | - | 1 |
| `core/persistent_recovery_authorizer.py` | PROD | campaign_state, recovery_authorization | route_entrypoint, protected_state_registry | 6 |
| `core/plan_safety.py` | PROD | - | demo_harness, memory_documents_integration_harness, reflection, continuous_cycle, mission_runner, planner | 4 |
| `core/planner.py` | ENTRY/DEMO | decision_ledger, plan_safety, tool_registry | continuous_cycle, coordinator, executor | 6 |
| `core/reconciliation_sweep.py` | PROD | bootstrap, mission_runner, guards, persistent_guards | - | 1 |
| `core/recovery_authorization.py` | PROD | - | bootstrap, mission_runner, persistent_recovery_authorizer | 5 |
| `core/recovery_executor.py` | PROD | - | observation_sources, route_entrypoint | 3 |
| `core/resource_kind_constraint.py` | TEST-ONLY | event_ingress | - | 1 |
| `core/route_entrypoint.py` | PROD | bootstrap, codex_cli_dispatcher, idempotency, identity, mission_runner, persistent_recovery_authorizer, recovery_executor, safety, guards, persistent_guards | continuous_cycle | 3 |
| `core/safety.py` | PROD | - | bootstrap, mission_runner, route_entrypoint | 8 |
| `core/tool_registry.py` | PROD | - | mission_runner, planner | 2 |
| `infrastructure/__init__.py` | NONE | - | - | 0 |
| `infrastructure/guards.py` | PROD | - | mission_runner, reconciliation_sweep, route_entrypoint, persistent_guards | 9 |
| `infrastructure/persistent_guards.py` | PROD | campaign_state, guards | reconciliation_sweep, route_entrypoint, protected_state_registry | 9 |
| `security/__init__.py` | PROD | - | local_dispatcher, codex_cli_dispatcher, executor, scope_guard | 1 |
| `security/path_containment.py` | PROD | - | local_dispatcher, codex_cli_dispatcher, executor, scope_guard | 1 |
| `security/protected_state_registry.py` | PROD | mission_runner, persistent_recovery_authorizer, persistent_guards | bootstrap | 1 |
| `security/scope_guard.py` | PROD | __init__, path_containment | bootstrap, mission_runner | 5 |
| `tools/__init__.py` | NONE | - | - | 0 |
| `tools/interpreter_trace.py` | ENTRY/DEMO | - | repro_interpreter_trace_gaps | 1 |

## Import cycles (src)

None found (static).
