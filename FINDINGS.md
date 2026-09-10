# FINDINGS.md

Authoritative findings ledger for the JARVIS Remediation Campaign, Tranche 1.

**Provenance note:** the prior conversational/HANDOVER.md record of these findings (SS101, commit `edd27fc`) is not itself durable evidence per Tranche 1 Campaign Order §6 ("the previous conversational summary is not an authoritative evidence artifact"). Every entry below has been re-verified against the canonical tree in this session before being recorded here. Where an entry has not yet been re-verified this session, its evidence state says so explicitly.

**Evidence states (exactly these four):** `REPRODUCED`, `CODE-READ-ONLY`, `INCOMPLETE-AUDIT`, `NOT-YET-VERIFIED`
**Disposition values (exactly these):** `FIXED`, `MITIGATED`, `ACCEPTED RISK`, `N/A`, `OPEN`, `WAITING_FOR_COUNCIL`, `WAITING_FOR_INDEPENDENT_REVIEW`

---

## P0 Findings (Tranche 1 scope)

### F-001 — Protected-state inventory materially incomplete

- **Severity:** P0
- **Affected module:** `security/scope_guard.py` (`FORBIDDEN_RELATIVE`), `core/bootstrap.py` (`forbidden_absolute=`)
- **Exact claim:** `FORBIDDEN_RELATIVE` (scope_guard.py:56-80) protects `tools/registry.py`, a path that does not exist anywhere in this repository. The real frozen registry, `core/tool_registry.py`, is absent from `FORBIDDEN_RELATIVE`. `core/bootstrap.py:52` passes only `(safety_db, audit_db, autonomy_db, self.halt_file)` as `forbidden_absolute` — the audit checkpoint witness, idempotency ledger, recovery-guard lease store, recovery-claims store, persistent recovery-authorizer state, objection-log DB/checkpoint, and decision-ledger DB are all absent.
- **Evidence state:** `REPRODUCED` — fixed and covered by a passing regression suite this session: `security/protected_state_registry.py` (new classification registry), `security/scope_guard.py` `FORBIDDEN_RELATIVE` corrected (stale path removed, `core/tool_registry.py`/`core/mission_runner.py`/registry-module-itself added), `core/bootstrap.py` now derives `forbidden_absolute` from the registry. `tests/test_protected_state_registry.py` (9 tests) and `tests/test_bootstrap.py::test_runtime_protects_newly_classified_runtime_state` all pass.
- **Reproduction status:** regression tests written and passing against the canonical tree (commit pending, T1-B).
- **Relevant test/evidence location:** `tests/test_protected_state_registry.py`, `tests/test_bootstrap.py::test_runtime_protects_newly_classified_runtime_state`, `tests/test_h0.py::test_governance_source_files_and_existing_entries_blocked` (updated to drop the stale-path expectation).
- **Security/authority impact:** the actual chokepoint registry and multiple durable safety-state stores have zero Layer-1/Layer-2 write protection despite the repo's own "OS-enforced, defense-in-depth" design principle.
- **Current disposition:** `FIXED` — full history: the `tools/registry.py`→`core/tool_registry.py` correction (commit `8a49167`) was solid from the start. A first rework attempt (commit `388f711`) closed the `security/trust_engine.py`/`security/permissions.py` disclosure gap (F-036) but shipped an inert fix for the `.sqlite3` drift-scanner blind spot (Fablefy FAIL, 2026-09-10). A second rework attempt (commit `0f6510c`) added a genuine regex branch for `.sqlite3` filenames with a real positive-catch test; Fablefy's second re-review (2026-09-10) verified it via counterfactual against both prior defects and against the real `core/objection.py` source directly — PASS.
- **Remediation status:** implemented (commits `8a49167`, `388f711`, `0f6510c`) and reviewed clean
- **Reviewer status:** Fablefy PASS, 2026-09-10, second re-review (`campaigns/T1-remediation/G1-review-T1-B.md`, "Second re-review" section)
- **Council dependency:** technical approach approved by Council 2026-09-10 (single classification registry, independent-discovery drift test, no exemptions on the listed artifacts). See `campaigns/T1-remediation/G0-design.md`.
- **Notes:** Campaign Order §9's "complete inventory + explicit classification + drift detection" requirement is implemented via `security/protected_state_registry.py`'s `SOURCE_ARTIFACTS`/`RUNTIME_ARTIFACTS` tables plus an independent regex-based scanner (`discover_undeclared_persistent_state_literals`) that does not consult the registry to decide what counts as a candidate. Documented discovery limits: text-based not AST-based (misses runtime-concatenated filenames), scoped to `core/`, `infrastructure/`, `security/` only. Review found an undisclosed further limit: the `.db` branch requires a `jarvis_` prefix — see F-035.

### F-002 — C-4 objection mechanism not wired into Runtime

- **Severity:** P0
- **Affected module:** `core/objection.py`, `core/bootstrap.py` / production `Runtime` construction
- **Exact claim:** `ObjectionLog` (`core/objection.py`) is constructed nowhere outside its own test file. Confirmed by repo-wide grep for `ObjectionLog(` this session: only `tests/test_objection.py` constructs it.
- **Evidence state:** `CODE-READ-ONLY`
- **Reproduction status:** N/A (absence-of-caller finding, confirmed by exhaustive grep)
- **Security/authority impact:** C-4's "disagree loudly" mechanism has zero behavioral effect on the live system today.
- **Current disposition:** `WAITING_FOR_COUNCIL` (per Campaign Order §12: do not activate C-4 in production without Council authorization; internal hardening/testing only)
- **Remediation status:** N/A for activation. Internal correctness hardening of `core/objection.py` itself (independent of activation) is in-scope if time permits, tracked separately.
- **Reviewer status:** none yet
- **Council dependency:** YES — production activation requires an explicit Council ruling. Do not manufacture one.
- **Notes:** Because it is unwired, it also has no `forbidden_absolute` protection entry even conceptually possible yet (see F-001).

### F-003 — Audit checkpoint witness lacks required host-level protection

- **Severity:** P0
- **Affected module:** `core/audit_log.py` (checkpoint witness file, `f"{db_path}.checkpoint"`)
- **Exact claim:** `core/audit_log.py`'s own docstring (lines ~28-35) describes the checkpoint file as an independent tamper witness requiring host-level protection; `core/bootstrap.py:52` does not include the checkpoint path in `forbidden_absolute`.
- **Evidence state:** `REPRODUCED` — `security/protected_state_registry.py::audit_checkpoint_paths()` now derives the checkpoint + lock paths from `audit_db` (mirroring `AuditLog`'s own `f"{db_path}.checkpoint"` derivation), and `core/bootstrap.py` includes both in `forbidden_absolute`. Covered by `tests/test_protected_state_registry.py::test_audit_checkpoint_paths_mirror_audit_log_derivation` and `tests/test_bootstrap.py::test_runtime_protects_newly_classified_runtime_state`.
- **Reproduction status:** regression tests written and passing (commit `8a49167`).
- **Security/authority impact:** the second independent witness that is supposed to detect audit-row deletion/tampering is itself unprotected — an attacker who can write to the working directory can rewrite both the DB and its witness consistently.
- **Current disposition:** `FIXED` — Fablefy PASS, 2026-09-10. One latent (non-exploitable today) fragility noted and tracked separately as F-037: the derivation assumes `AuditLog`'s default checkpoint path, not the unused-today `checkpoint_path=` override parameter.
- **Remediation status:** implemented (commit `8a49167`) and reviewed. Note: `core/scope_guard.enforcement_report()` still only iterates the source-file set and does not yet check `forbidden_absolute` entries (including this checkpoint) for OS-writability — that correction is T1-D, not this cluster.
- **Reviewer status:** Fablefy PASS, 2026-09-10
- **Council dependency:** none for the mechanical fix.
- **Notes:** Campaign Order §8 explicitly warns: "Do not merely append filenames to a static list" — implemented as part of the same classification system as F-001/F-004, not a standalone append.

### F-004 — Runtime durable-state protection incomplete (no explicit classification)

- **Severity:** P0
- **Affected module:** repo-wide — every security-relevant persistent artifact
- **Exact claim:** none of the following have an explicit protected/exempted/classified status anywhere in the codebase: `jarvis_intent.db` (idempotency ledger), `jarvis_recovery_guard.db`, `jarvis_recovery_claims.db`, `jarvis_recovery_authorizer.db` (persisted blast-radius counters), objection-log DB/checkpoint, `jarvis_decisions.db` (A0 decision ledger).
- **Evidence state:** `REPRODUCED` — all four now classified `PROTECTED` in `security/protected_state_registry.py::RUNTIME_ARTIFACTS` and included in `core/bootstrap.py`'s `forbidden_absolute`. The three genuinely unbound artifacts (`core/objection.py`'s checkpoint, `core/decision_ledger.py`, `core/coordinator.py`'s CLI-admin path) are classified `UNRESOLVED` with an explicit rationale each, per Council's 2026-09-10 instruction not to invent production paths for unwired components. Covered by `tests/test_protected_state_registry.py` (resolution + unresolved-artifact tests) and `tests/test_bootstrap.py`.
- **Reproduction status:** regression tests written and passing (commit pending, T1-B).
- **Security/authority impact:** same class as F-001/F-003 — durable safety/authorization state is writable by any process with filesystem access to the working directory.
- **Current disposition:** `FIXED` — the four resolvable artifacts were correctly covered from commit `8a49167`. `core/objection.py`'s two previously-missing files (`objections.sqlite3`, `objection_state.sqlite3`) are now both registered (`388f711`) and genuinely reachable by the drift scanner after the regex fix (`0f6510c`, Fablefy PASS 2026-09-10, verified directly against the real `core/objection.py` source). **Residual, lower-priority, non-blocking item:** the `decision_ledger` `UNRESOLVED` rationale still doesn't name `core/continuous_cycle.py` as a second (still-dormant) production-shaped consumer of `DecisionLedger` — cosmetic precision gap, not tracked as a separate finding, candidate for a future documentation pass.
- **Remediation status:** implemented (commits `8a49167`, `388f711`, `0f6510c`) and reviewed clean
- **Reviewer status:** Fablefy PASS, 2026-09-10, second re-review
- **Council dependency:** Council ruled 2026-09-10 that no exemption is authorized for any of the four resolvable artifacts; the three UNRESOLVED entries stay UNRESOLVED (not EXEMPT, not invented) per that same ruling. That ruling still stands; this is an implementation-completeness gap, not a governance question.

### F-005 — MissionRunner absent from protected inventory

- **Severity:** P0
- **Affected module:** `core/mission_runner.py`
- **Exact claim:** `core/mission_runner.py` — the module that itself calls `ScopeGuard.check_path()` at GATE 3 and is the real production execution chokepoint — is not present in `FORBIDDEN_RELATIVE` and therefore has no OS/ScopeGuard write protection itself.
- **Evidence state:** `REPRODUCED` — `core/mission_runner.py` added to `FORBIDDEN_RELATIVE` and `security/protected_state_registry.py::SOURCE_ARTIFACTS`. Covered by `tests/test_protected_state_registry.py::test_stale_tools_registry_path_is_gone_and_real_registry_is_protected` and `tests/test_h0.py::test_governance_source_files_and_existing_entries_blocked`.
- **Reproduction status:** regression tests written and passing (commit pending, T1-B).
- **Security/authority impact:** the gate-enforcement chokepoint itself can be silently modified by any process with filesystem write access, invalidating every other gate's guarantee.
- **Current disposition:** `FIXED` — Fablefy PASS, 2026-09-10, positively verified (not just unchallenged): `core/mission_runner.py` confirmed the genuine production chokepoint via `core/route_entrypoint.py`, and protecting it does not self-block `MissionRunner`'s own writes (GATE 3 only calls `check_path()` on a plan step's declared write targets, never on the runner's own ledger writes).
- **Remediation status:** implemented (commit `8a49167`) and reviewed
- **Reviewer status:** Fablefy PASS, 2026-09-10
- **Council dependency:** none for the mechanical fix.

### F-006 — Enforcement reporting can overclaim OS enforcement

- **Severity:** P0
- **Affected module:** `core/bootstrap.py` (`preflight`), `core/safety.py`/`security/scope_guard.py` (`enforcement_report()`)
- **Exact claim:** `core/bootstrap.py:68-69,84-98` computes `os_enforced` from only `KillSwitch.enforcement_report()` and `ScopeGuard.enforcement_report()`, and `ScopeGuard.enforcement_report()` (scope_guard.py, iterating `_forbidden_real`/`_forbidden_absolute_real`) only reflects the incomplete inventory described in F-001/F-004/F-005. `preflight` can therefore print "Controls are OS-enforced" while multiple durable governance artifacts remain fully writable. **Additional contributing mechanism found by the T1-C Fablefy review (2026-09-10):** `core/safety.py:204` (`KillSwitch.enforcement_report()`) and `security/scope_guard.py:266` (`ScopeGuard.enforcement_report()`) both use the same `os.path.exists()`-swallows-`PermissionError` pattern F-007 fixed in `status()` — here, a governance target that genuinely exists but can't be stat'ed is silently excluded from the "unprotected" list rather than counted against it, letting `os_enforced: True` be reported for a target the process actually couldn't examine. In scope for T1-D alongside the inventory-completeness fix.
- **Evidence state:** `REPRODUCED` for the three named code-defect sub-claims (commit `03bbbc3`, Fablefy PASS 2026-09-10, `campaigns/T1-remediation/G1-review-T1-D.md`): (a) `KillSwitch.enforcement_report()`'s `os.path.exists()` swallow fixed; (b) `ScopeGuard.enforcement_report()`'s same swallow AND its blind spot to `_forbidden_absolute_real` (never checking T1-B-protected runtime state) both fixed, verified via live counterfactual reconstruction of the pre-fix code; (c) `preflight()`'s unqualified "Controls are OS-enforced." message replaced with precise wording. `evidence=INCOMPLETE-AUDIT` remains for the overarching claim itself (see disposition).
- **Reproduction status:** the three sub-defects reproduced fixed and reviewed clean. The overarching "OS enforcement is genuinely demonstrated" claim cannot be reproduced/verified on this Windows dev machine — Council ruling, 2026-09-10.
- **Security/authority impact:** the single headline safety signal operators rely on before starting the daemon is misleading by construction until F-001/F-004/F-005 are fixed and the inventory the report reflects is complete. F-001/F-004/F-005 are now FIXED (see above) and T1-D's code fixes make `enforcement_report()` honestly reflect that complete inventory where it CAN be verified — but "honestly reflects what was checked" is not the same claim as "genuine OS enforcement demonstrated," which remains unverified on this machine.
- **Current disposition:** `OPEN` — per Council's 2026-09-10 ruling, F-006 does not close to `FIXED` as an overarching finding: the three named code-correctness sub-defects are `FIXED` (commit `03bbbc3`, Fablefy PASS), but the claim that genuine OS enforcement is demonstrated stays `evidence=INCOMPLETE-AUDIT`/`disposition=OPEN` regardless of these fixes, since real Linux root-ownership/permission-denial evidence cannot be produced on this Windows machine (production target is Ubuntu 24.04 per CLAUDE.md). This finding will only close to `FIXED` given genuine Linux evidence — out of this tranche's reach.
- **Remediation status:** code sub-defects implemented (commit `03bbbc3`) and reviewed clean; overarching claim remains and will remain open pending Linux evidence
- **Reviewer status:** Fablefy PASS, 2026-09-10 (`campaigns/T1-remediation/G1-review-T1-D.md`)
- **Council dependency:** evidence-boundary ruling obtained 2026-09-10 — see above; no further Council action needed for the code fixes themselves.

### F-007 — KillSwitch PermissionError fail-open bug

- **Severity:** P0
- **Affected module:** `core/safety.py:118-124` (`KillSwitch.status()`)
- **Exact claim:** `os.path.exists(self.halt_file)` is CPython stdlib behavior that internally catches `(OSError, ValueError)` — which includes `PermissionError` — and returns `False` rather than raising. The surrounding `try/except Exception` at safety.py:118-124 can therefore never observe a `PermissionError` raised *by* `exists()` itself, because `exists()` never raises one; it silently returns `False`. A halt file that exists but cannot be stat'ed due to a permission error is therefore reported as absent, not as fail-closed.
- **Evidence state:** `REPRODUCED` — `core/safety.py`'s `KillSwitch.status()` now calls `os.stat()` directly (`FileNotFoundError` → absent; any other `OSError` → `HaltSource.FAIL_CLOSED`), per Council's 2026-09-10-approved design. `tests/test_h0.py::test_halt_file_permission_error_fails_closed` patches `os.stat` narrowly (delegating all other paths to the real `os.stat`) to inject a `PermissionError` and a separate generic `OSError`, and proves: (a) a permission-denied halt file fails closed with `FAIL_CLOSED`; (b) `KillSwitch`'s existing one-way process latch (already covered by `test_latch_is_one_way_within_the_process`) correctly keeps the process halted even after the injected fault clears — this is intentional pre-existing behavior, not a new side effect, and the test was corrected mid-session after initially asserting the opposite; (c) a genuine `trip()`-based halt on an unrelated `KillSwitch` instance is unaffected by an injected stat fault on a different halt-file path.
- **Reproduction status:** regression test written and passing against the canonical tree (commit pending, T1-C).
- **Security/authority impact:** Critical — a permission-denied halt file (e.g., misconfigured ownership, a partially-applied hardening step) is indistinguishable from "no halt requested," defeating the one signal `KillSwitch` exists to make authoritative.
- **Current disposition:** `FIXED`
- **Remediation status:** implemented (commit `fbb55bb`) and independently reviewed
- **Reviewer status:** Fablefy PASS, 2026-09-10 (`ROLE_SEPARATION = INDEPENDENT`; reviewer independently reproduced the bug against the pre-fix version and the fix against the post-fix version with its own throwaway script, not by trusting the repo's test). Full review: `campaigns/T1-remediation/G1-review-T1-C.md`. Non-blocking follow-ups from that review: sibling `os.path.exists()` instances folded into F-006; new F-034 (one-way latch DoS-shaped tradeoff) recorded below.
- **Council dependency:** fix design approved by Council 2026-09-10 (this exact `os.stat()`/`FileNotFoundError`/`OSError` shape, preserving the existing catch-all and all other gate ordering).

---

## Preserved findings — out of Tranche 1 scope (must not disappear)

Each entry below is carried forward from SS101 (HANDOVER.md, commit `edd27fc`) and from Campaign Order §13-14. **Evidence state for all of these is `NOT-YET-VERIFIED` in this session** unless noted — they have not been re-reproduced against the canonical tree during Tranche 1 state-establishment; SS101's own descriptions (`REPRODUCED` in that session's methodology, via throwaway/uncommitted scripts) are the prior report, not this ledger's independent confirmation.

| ID | Title | Prior severity | Disposition |
|---|---|---|---|
| F-008 | Unconstrained `run_python` / `schedule_task` free-form-string-to-interpreter reachability (disclosed design decision, `capabilities/local_dispatcher.py:114-163`) | High (disclosed/accepted) | `OPEN` (out-of-tranche) |
| F-009 | DNS-rebinding TOCTOU in `capabilities/research.py` `web_fetch` | High | `OPEN` (out-of-tranche) |
| F-010 | `capabilities/cross_device_sync.py` unauthenticated, unbounded, non-loopback-bound HTTP server | High | `OPEN` (out-of-tranche) |
| F-011 | `tools/interpreter_trace.py` taint-analysis false negatives (write-then-execute, cross-file propagation, return-value taint, no sanitizer model, etc.) | High | `OPEN` (out-of-tranche) |
| F-012 | CLAUDE.md factual drift (Tool/Agent Registry, "disagree loudly" both claimed absent; both exist) | High | `OPEN` — directly relevant to remediated security boundary; documentation correction IS in-scope for T1-E where it concerns F-001/F-002/F-005/F-007 |
| F-013 | `capabilities/reflection.py` risk-tier mistier bug now actively failing `pytest -q` (5 failures) | High | `OPEN` (out-of-tranche; but affects baseline — see REMEDIATION_STATE.md baseline test results) |
| F-014 | `core/decision_ledger.py` (A0): no hash chain, no checkpoint witness, cold-open race → uncaught `sqlite3.OperationalError`, cross-thread `sqlite3.ProgrammingError`, unindexed `decision_id` scan, no G0/G1 record | High | `OPEN` (out-of-tranche) |
| F-015 | `core/objection.py` (C-4) deep-adversarial follow-up: CAS-exhaustion silently swallowed with zero logging; crash-window silent permanent drop; exception-contract violations (`KeyError` vs documented `ValueError`; `UnrecoverableCampaignState` not a `ValueError` subclass); test-count documentation mismatch (39 claimed vs 30 actual); no G1-review file | High | `OPEN` (out-of-tranche) |
| F-016 | `core/campaign_state.py` schema-bootstrap non-atomicity (crash between `CREATE TABLE`/`CREATE TRIGGER` leaves a self-healing deletion-protection gap) | High | `OPEN` (out-of-tranche) |
| F-017 | Windows-dev-masking-Linux-production gaps: `os.access(W_OK)` only tests NTFS read-only attribute; `scope_guard.py` `check_path()` crashes with bare `ValueError` on Windows extended-length (`\\?\`) paths (fix exists in `local_dispatcher.py`'s `_confine()`, never ported); symlink-escape tests self-skip on this host in two modules; `enforcement_report()["os_enforced"]==True` is always achieved via monkeypatch in tests, never a real permission-denied filesystem state | High | `OPEN` (out-of-tranche; directly relevant to F-006/F-007's "no monkeypatched OS evidence" requirement — see REMEDIATION_STATE.md re: Linux availability) |
| F-018 | `persistent_recovery_authorizer.py`/`infrastructure/persistent_guards.py` live-wired into `core/route_entrypoint.py`, but `PersistentRecoveryGuard`'s reconciliation-sweep heartbeat gate is currently unsatisfiable (no sweep scheduler exists) — every real recovery-type `/route` step fails closed today | High | `OPEN` (out-of-tranche; disclosed operational gap, not a hidden one) |
| F-019 | `core/planner.py` `AuthorityEnvelope` "type-level-immutable" overstated: no `__post_init__` field-type validation; plain `list` accepted and left mutable in place | Medium | `OPEN` (out-of-tranche) |
| F-020 | `AutonomyDial.operator=True` is a plain unauthenticated boolean; `permits_planning()` never called anywhere in production (`OBSERVE`/`PROPOSE` behaviorally identical) | Medium | `OPEN` (out-of-tranche) |
| F-021 | `RecoveryAuthorizer` "read once at bootstrap" is actually once per step-dispatch process (`route_entrypoint.py` constructs a fresh `Runtime()` per step) | Medium | `OPEN` (out-of-tranche) |
| F-022 | Blast-radius TIME axis has no `JARVIS_*` env wiring in `core/bootstrap.py` (unrestricted by default) | Medium | `OPEN` (out-of-tranche) |
| F-023 | `AuditLog`'s four-phase model has zero ordering/completeness enforcement inside `AuditLog` itself (caller-only discipline) | Medium | `OPEN` (out-of-tranche) |
| F-024 | `core/identity.py`: `STRICT`/`SEALED` modes code-identical; `audit_ids()` unescaped SQL-identifier interpolation (no production caller); non-string input raises raw `TypeError` not `InvalidId` | Medium | `OPEN` (out-of-tranche) |
| F-025 | `core/plan_safety.py`: `RenderedLesson` no `__post_init__` validation (allowlist-only-by-convention); `continuous_cycle.py`'s `high_risk_actions` defaults to `()` with no wiring to `tool_registry.known_risk_tier()` → `max_high_risk_steps` would be a silent no-op if activated | Medium | `OPEN` (out-of-tranche) |
| F-026 | B-2/C-4 campaign directories missing required G0/G1 pairing (`B2-tool-registry` and `C4-disagree-loudly` have no `G1-review*.md` file; `A5-event-class-taxonomy` has an unpaired G1 with no G0; two campaign dirs use no G0/G1 naming at all) | Medium | `OPEN` (out-of-tranche; directly informs T1's own G0/G1 review-artifact requirement — see REMEDIATION_STATE.md) |
| F-027 | `capabilities/deployment.py`, `voice.py`, `smart_home.py`, `cross_device_sync.py`, `security_assistant.py` bypass the H0 gate sequence by construction with no docstring disclosure of that fact (unlike `scheduling.py`/`local_dispatcher.py`) | Medium | `OPEN` (out-of-tranche; each such bypass is an "unauthorized H0 bypass" per Campaign Order §12 — `WAITING_FOR_COUNCIL` if remediation is ever proposed) |
| F-028 | `capabilities/scheduling_demo.py` creates a real persistent Windows Scheduled Task with zero MissionRunner/audit/authorization involvement if run directly | Medium | `OPEN` (out-of-tranche) |
| F-029 | `core/mission_runner.py` minor asymmetry: first kill-switch check sits outside `run_step()`'s exception handler, post-approval recheck sits inside it (untested asymmetry, currently non-exploitable); approver literally named `"UNKNOWN"` indistinguishable from "no approver supplied" | Low | `OPEN` (out-of-tranche) |
| F-030 | B-2 registry "chokepoint" covers only 4 of 14 listed actions with independent tier backstop; every other action is pure planner self-report (disclosed/tested limitation) | Medium | `OPEN` (out-of-tranche) |
| F-031 | `core/bootstrap.py` raw SQLite failure mode (referenced by Campaign Order §14; not yet independently re-verified this session) | Unknown | `NOT-YET-VERIFIED` |
| F-032 | Ollama/local-inference provider documentation/code mismatch (referenced by Campaign Order §14; not yet independently re-verified this session) | Unknown | `NOT-YET-VERIFIED` |
| F-033 | Undocumented H0 bypasses beyond F-027 (general category, per Campaign Order §14) | Unknown | `INCOMPLETE-AUDIT` |
| F-034 | `KillSwitch`'s pre-existing one-way process latch converts a *transient* stat error (momentary I/O hiccup, a mid-hardening-script permission window) into a *permanent*, restart-only halt for the process's lifetime. Correct given the latch design as it stands (confirmed by the T1-C Fablefy review, 2026-09-10, as consistent with `test_latch_is_one_way_within_the_process`), but an availability/DoS-shaped tradeoff never explicitly recorded as an accepted risk. | Medium (new, found during T1-C review) | `OPEN` — recommend Council record this as an explicit accepted-risk decision rather than an implicit side effect; not a blocker on F-007 |
| F-035 | `capabilities/demo_harness.py`/`capabilities/memory_documents_integration_harness.py`'s `product_memory.db` is a real, currently-writable, unregistered, unprotected persistent store. Found by the T1-B Fablefy review (2026-09-10): the drift scanner's `.db` branch silently requires a `jarvis_` filename prefix (undisclosed limitation, distinct from the two the design doc does disclose), so this evades detection even if `capabilities/` were added to scanned scope. Not covered by F-027 (which is about H0-gate bypass, not undeclared persistent state) or any other existing finding. | Medium (new, found during T1-B review) | `OPEN` — T1-B rework, routed to Codex via `/route` |
| F-036 | `security/protected_state_registry.py::SOURCE_ARTIFACTS` gives confident, unqualified rationale for `security/trust_engine.py` and `security/permissions.py` as if they were real, audited implementations — **neither file exists in the repository**. Same defect class as the original F-001 bug, but undisclosed (unlike `agents/registry.py`, which got an explicit "does not currently exist" note). Found by the T1-B Fablefy review, 2026-09-10. Not a live exposure (blocking a nonexistent path harms nothing) but undercut the registry's "single source of truth, accurate rationale" premise. | Medium (new, found during T1-B review) | `FIXED` — commit `388f711`, Fablefy re-review 2026-09-10 confirmed rationale text now structurally matches the `agents/registry.py` disclosure precedent, `FORBIDDEN_RELATIVE` untouched, no scope creep |
| F-037 | `security/protected_state_registry.py::audit_checkpoint_paths()` assumes `AuditLog`'s default `f"{db_path}.checkpoint"` derivation; `AuditLog.__init__` accepts an optional `checkpoint_path=` override that `core/bootstrap.py` never uses today. Latent, non-exploitable now — would silently diverge from what `AuditLog` actually opens if a future change threads a custom checkpoint path through. Found by the T1-B Fablefy review, 2026-09-10. | Low (new, found during T1-B review) | `OPEN` — hardening item, not blocking F-003's `FIXED` disposition; candidate for T1-B rework or a later cluster |

**Explicitly out of scope for Tranche 1** (per Campaign Order §13/§28): DNS-rebinding/SSRF architecture (F-009), durable-state concurrency (part of F-014), decision-ledger durability/tamper evidence (F-014), objection durability hardening beyond internal correctness (F-015, activation itself is F-002), interpreter-trace reconstruction (F-011), E-2 execution boundaries (F-008), unauthorized capability bypasses (F-027), A0-A5 supporting infrastructure, full documentation reconciliation beyond what directly concerns F-001/F-002/F-005/F-007, Linux production-environment security verification beyond what T1-D's real-OS-evidence requirement demands.

---

## Change log

- 2026-09-10: Initial creation. F-001 through F-007 re-verified against canonical tree (commit `edd27fc`, branch `master`) this session. F-008 through F-033 carried forward from SS101/HANDOVER.md as `NOT-YET-VERIFIED` pending this campaign's own reproduction discipline.
- 2026-09-10: T1-B (F-001/F-003/F-004/F-005) and T1-C (F-007) implemented and covered by passing regression tests, per Council's 2026-09-10 ruling on the technical design (`campaigns/T1-remediation/G0-design.md`). All five moved to `WAITING_FOR_INDEPENDENT_REVIEW` pending Fablefy adversarial review; none are `FIXED` yet (Council: "a reviewer PASS is evidence, not merge authorization"). F-006 remains `OPEN`, deliberately not touched by T1-B/T1-C per Council's instruction to keep T1-D's enforcement-report correction a separate, later cluster.
