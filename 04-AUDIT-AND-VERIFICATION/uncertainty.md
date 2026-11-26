# Uncertainty register

These are items this audit could not resolve with static evidence. Each one says what evidence is missing.

| ID | Item | What is known | Missing evidence | Confidence now |
|---|---|---|---|---|
| UNC-001 | What `python -m main` (`jarvis.service`, ENTRY-001) runs | No `main` module exists in this repo | The Phase 4 application tree, which is not in this repository | UNKNOWN |
| UNC-002 | External consumers of repo code, for example Phase 4 importing `core.*` | CLAUDE.md: "not yet integrated into the Phase 4 build" | The Phase 4 source; deployment manifests | UNKNOWN |
| UNC-003 | Whether the six capability MMI modules (DEAD-005) are intended future surface or abandoned | Their docstrings self-describe as MMI; they have disclosed gaps | A product-roadmap decision; the Product Tier-1 campaign records in depth | LOW |
| UNC-004 | Whether DUP-001 (`payload_hash` duplicated) is deliberate key-format isolation | The bodies are identical; both are persisted | Original design intent (A0 and idempotency G0 docs, not read in depth) | UNKNOWN |
| UNC-005 | Whether `.campaign/` is still an active evidence sink or legacy (LEGACY-007) | It holds evidence from 2026-09-03 to 2026-09-05; HANDOVER references it | Recent writes, or an explicit statement in the governance records | MEDIUM |
| UNC-006 | Whether the capability specs `C*-*.md` are still normative | They are cited by demo_harness docs and HANDOVER | An explicit spec-of-record statement | MEDIUM |
| UNC-007 | Weak-test candidates: tests whose captured values are never asserted (dead-code §5, 7 tests) | The locals are assigned but not read | A per-test review of intent | MEDIUM |
| UNC-008 | `REMEDIATION_STATE.md` lines 180-181 stale (DRIFT-008) | Memory says they are stale | Re-derivation against current state, not done here | MEDIUM |
| UNC-009 | Round-2 review full-suite failure cause (`test_sync_requires_authentication_for_reads_and_writes`, WinError 10053) | It reproduced twice under full load and passed in isolation | Root cause; Council SS210 says it must stay recorded as unexplained | UNKNOWN |
| UNC-010 | Instance attributes and class-level constants inside classes | Not enumerated by the dead-code pass (only methods were) | A finer-grained attribute-flow analysis | n/a (scope limit) |
| UNC-011 | Code reached only at runtime (coverage) | Static reachability only | Coverage run; the brief forbids executing project code | n/a (scope limit) |
| UNC-012 | Deployed file ownership versus DRIFT-004 | The runbook omits 4 protected files; preflight reports ENFORCED/ADVISORY | A real Ubuntu deployment's `preflight` output | UNKNOWN |
