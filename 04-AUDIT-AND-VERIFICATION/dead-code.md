# Dead-code register (deep pass)

Baseline HEAD `3433984`. **These are candidates and observations, not deletion decisions. Nothing here authorizes removal.** Governed items are capped at INVESTIGATE FIRST.

## 1. Method

The pass was entirely static. No repository code was imported or executed. Raw data is in `graph.json`, `reach.json`, `symbols.json`, `deadcode_deep.json` and `dead_tests.json`, and the scripts are in `tools/`.

| # | Check | Scope | Tool |
|---|---|---|---|
| 1 | Module reachability from production entry points (`route_entrypoint`, `bootstrap`, `reconciliation_sweep`) and from every other entry point in `ENTRY_POINTS.md` | 66 source modules | `analyze.py`, `reach.py` |
| 2 | Non-import consumers: `python -m`, subprocess worker paths, doc/path mentions, string module names, monkeypatch targets | all 319 tracked files | `analyze.py` |
| 3 | Top-level functions and classes named nowhere else (whole-word, all 319 files) | source | `symbols.py` |
| A | Unused imports (module and function scope; `__all__`, re-export and string-use aware) | all 130 `.py` | `deadcode_deep.py` |
| B | Unused module-level constants and assignments | all `.py` | same |
| C | Methods never referenced anywhere (dunder, test, fixture, abstract and handler names excluded) | all `.py` | same |
| D | Unreachable statements after `return` / `raise` / `break` / `continue` | all `.py` | same |
| E | Constant-false branches (`if False`, `while 0`) | all `.py` | same |
| F | Shadowed definitions: the same name defined twice in one scope, so the later one wins. For tests, pytest silently drops the earlier one. | all `.py` | same |
| G | Unused pytest fixtures (non-autouse, never requested) | tests | same |
| H | Unused test helper functions | tests | same |
| I | Unused local variables (assigned, never read) | all `.py` | same |
| J | Unused parameters of private functions | all `.py` | same |
| K | Orphan non-code files (no other tracked file names their path or basename) | 189 non-`.py` | same |
| L | Commented-out code (comment bodies that parse as Python statements) | all `.py` | same |
| N | TODO / FIXME / XXX / HACK markers | all `.py` | same |
| T | Dead tests: unconditional skip, `skipif`, `xfail`, `live` marks, tests with no assertion | 1,083 test functions | `dead_tests.py` |

**Detector self-test.** Before any zero result was trusted, every detector A-N was run against a seeded fixture (`tools/selftest_fixture.py`) containing one planted instance of each defect. Every detector found its planted defect ("ALL DETECTORS FIRE"). **The zero counts below are real results, not blind spots.**

## 2. Results at a glance

| Check | Hits (all) | Hits (source) | Verdict |
|---|---|---|---|
| 1 Module reachability | 0 dead modules | — | PROD 22 / entry+demo 20 / test-only 17 / none 2. The 2 are empty package markers, which are needed. |
| 3 Unreferenced top-level symbols | 1 | 1 | **DEAD-001** |
| A Unused imports | 12 | 0 | DEAD-T01..T12 (tests only) |
| B Unused module constants | 0 | 0 | clean |
| C Unreferenced methods | 4 | 4 | **DEAD-002**, **DEAD-003**; 2 false positives (dynamic urllib dispatch) |
| D Unreachable statements | 0 | 0 | clean |
| E Constant-false branches | 0 | 0 | clean |
| F Shadowed definitions | 0 | 0 | clean. No silently dropped duplicate test names. |
| G Unused fixtures | 0 | 0 | clean |
| H Unused test helpers | 0 | 0 | clean |
| I Unused locals | 18 | 3 | 3 source dead stores (benign); 15 in tests |
| J Unused private params | 21 | 8 | all protocol or callback signatures, or documented; benign |
| K Orphan non-code files | 3 | — | DEAD-004 (historical, governed) |
| L Commented-out code | 0 | 0 | clean |
| N TODO/FIXME markers | 0 | 0 | clean |
| T Dead tests | 0 unconditional skip, 0 xfail | — | 13 `skipif` (platform), 21 `live`, 15 no-assert "must not raise" tests (see §5) |
| Module group (test-only reach) | 6 | 6 | **DEAD-005** group, UNCERTAIN, governed |

---

## 3. Source-code candidates

### DEAD-001 -- `capabilities/deployment.py:50` `class DeploymentError(RuntimeError): pass`

| Field | Detail |
|---|---|
| Category | unused exception class |
| Evidence | Its only whole-word occurrence across all 319 files is its own definition. It is never raised, caught or imported. |
| Known consumers | none |
| Potential dynamic consumers | none found: no `getattr`, no string lookup, no `__all__` |
| Entry-point relationship | none; the module is reachable only from tests |
| Configuration / documentation / test references | none / none / none |
| Governance references | the symbol has none; the module appears once in FINDINGS and once in HANDOVER |
| Why it appears unused | A scaffold of Capability #7 (MMI). The failure paths raise or return other types. |
| Alternative explanations | An external (Phase 4) caller catching it by name. There is no evidence of one. |
| Confidence | HIGH that it is unused in-repo; MEDIUM that it is unused everywhere |
| Recommended future investigation | Either make the deployment failure paths raise it, or remove it in an authorized cleanup. Low priority. |

### DEAD-002 -- `core/audit_log.py:194` `AuditLog._tip(self, conn)` (GOVERNED: protected file)

| Field | Detail |
|---|---|
| Category | unused private method (legacy helper) |
| Evidence | Defined once and never called anywhere; the only match is the `def` line. `append()` computes the previous hash inline at `core/audit_log.py:418` (`prev = db_rows[-1][1] if db_rows else GENESIS`). `_tip` issues the equivalent `SELECT row_hash ... ORDER BY seq DESC LIMIT 1`. |
| History | `git show <commit>:core/audit_log.py` gives 2 occurrences of `_tip(` (the definition and a call) in `55580f5` (baseline v1.5) and 1 (the definition only) after `fcc9818` (2026-08-19, "audit-trail and idempotency hardening"). The call was removed in `fcc9818` and the method has been dead since. |
| Known consumers | none; tests don't call it either |
| Potential dynamic consumers | none. It is private and not referenced by string. |
| Safety relevance | **Not a defect.** The chain is still computed on every append and verified by `verify_chain()` (`core/audit_log.py:569`, via `_verify_chain_locked()`). This is dead weight in a tamper-evidence module, and a future reader could mistake it for the append path. |
| Governance | `core/audit_log.py` is in `FORBIDDEN_RELATIVE` and root-owned in production (Gate 4). |
| Confidence | HIGH |
| Recommendation | **INVESTIGATE FIRST.** Any edit to this file needs the full Council workflow. |

### DEAD-003 -- `capabilities/product_memory.py:66` `ProductMemory.all_for(namespace)`

| Field | Detail |
|---|---|
| Category | unused public method |
| Evidence | No reference in any `.py` file or document. `LocalDispatcher` uses only `remember`, `recall` and `forget`. |
| Alternative explanations | A convenience API for a future "list memories" action; it is public-looking. |
| Confidence | HIGH that it is unused, LOW that it is unwanted |
| Recommendation | Keep or remove when the product memory API is next reviewed. |

### False positives from check C (recorded so they are never "cleaned up")

- `capabilities/research.py:229` `_PinnedHTTPHandler.http_open` and `:235` `_PinnedHTTPSHandler.https_open` are **called dynamically by `urllib.request`**, which dispatches to `<scheme>_open` by naming convention on `HTTPHandler` / `HTTPSHandler` subclasses. They are the SSRF connection-pinning hooks (F-040 family). **Load-bearing security code. Do not remove.**

### Unused locals in source (check I): benign dead stores

| Location | Name | Why it is benign |
|---|---|---|
| `capabilities/local_dispatcher.py:484` `__call__` | `namespace` | `_memory_args()` rejects any namespace other than `self.memory_namespace` (`:384`), so the two are always equal. Harmless, but readers may think the step's namespace is used. |
| `core/event_taxonomy_checker.py:295` `_check_event_class_fields` | `responses` | A dead store. Element validation of `permitted_responses` happens in the closed-vocabulary pass (`:374-390`), which re-reads the field. No missing check. |
| `tools/interpreter_trace.py:549` `scan_repo` | `fn_name` | An unused loop variable in `for fn_name, calls in taint_calls.items()`. Cosmetic. |

### Unused private-function parameters in source (check J): all benign

- `capabilities/demo_harness.py:75` `_demo_approver(step, reasons)`: required by the `Approver` protocol, `approver(step, reasons)`.
- `capabilities/messaging_whatsapp.py:52` `_detect_login_surface(title, body_text)`: its docstring deliberately says it "does NOT check the page title" (Fable review 2026-08-22), and the tests pass titles. The signature is kept on purpose.
- `core/event_instance.py:44,61` `_immutable(*args, **kwargs)`: mutation-blocking stubs that must accept any call signature.
- `core/event_taxonomy_checker.py:428` `_pass_internal_reference_integrity(doc, ...)`: the uniform pass signature shared by the other `_pass_*` functions.

## 4. Non-code orphans (check K)

### DEAD-004 -- three tracked files that no other tracked file mentions (HISTORICAL; GOVERNED)

| Path | Size | Assessment |
|---|---|---|
| `.campaign/audit/RULING-2026-09-03-schema-violation-disposition.md` | 4.5 KB | A governance ruling record that nothing cites. It is evidence, so keep it. It could be added to `REVIEW_INDEX.md`. |
| `.campaign/evidence/wsl-linux-execution-evidence.jsonl` | 3.9 KB | WSL/Linux verification evidence from 2026-09-05; nothing cites it. Keep it; it should be indexed. |
| `SESSION_HANDOFF_2026-08-21.md` | 7.6 KB | Superseded by the `2026-08-22` handoff and the HANDOVER SS-sections. Historical. |

- **Confidence:** HIGH that they are unreferenced.
- **Recommendation:** never delete governance evidence. At most, index or archive it (`reorganization.md`, `docs/history/`).

## 5. Test code

### Unused imports (check A): all in tests; the source tree has 0

| ID | Location | Import |
|---|---|---|
| DEAD-T01 | `capabilities/tests/test_demo_harness.py:9` | `glob` |
| DEAD-T02 | `capabilities/tests/test_demo_harness.py:244` | `synthesize_test_video` (function-local import, never used) |
| DEAD-T03 | `capabilities/tests/test_documents.py:1` | `os` |
| DEAD-T04 | `capabilities/tests/test_product_memory.py:3` | `textwrap` |
| DEAD-T05 | `tests/test_a5_gate.py:24` | `pytest` |
| DEAD-T06 | `tests/test_campaign_registration.py:13` | `json` |
| DEAD-T07 | `tests/test_campaign_state.py:9` | `json` |
| DEAD-T08 | `tests/test_persistent_recovery_guard.py:25` | `BreakerState` |
| DEAD-T09 | `tests/test_persistent_recovery_guard.py:26` | `ReconciliationSweepStale` |
| DEAD-T10 | `tests/test_protected_state_registry.py:18` | `pytest` |
| DEAD-T11 | `tests/test_reconciliation_scheduler.py:24` | `textwrap` |
| DEAD-T12 | `tests/test_reconciliation_scheduler.py:27` | `SimpleNamespace` |

- **Confidence:** HIGH. Name-load analysis covers string references and `__all__`.
- **Risk:** none at runtime. `pytest` is on the path regardless.
- **Recommendation:** one cosmetic Worker pass, whenever convenient. DEAD-T08/T09 may be leftovers from tests that once asserted those types; check whether an assertion was lost before removing them.

### Unused locals in tests (check I): 15, all cosmetic

These are mostly unpacked-but-unchecked return values (`returncode`, `stdout`, `stderr` in `capabilities/tests/test_scheduling.py:263-265`, and `st_nlink` in three `test_a3_bounded_execution.py` tests), plus loop counters.

**Worth a look:** tests where a captured value was apparently meant to be asserted.
- `tests/test_mission_runner.py:2501` `second` in `test_close_closes_every_cached_guard_exactly_once`
- `tests/test_reconciliation_scheduler.py:551` `outcome` in `test_negative_control_v1_shaped_guard_is_bypassed_by_approval`
- `tests/test_route_entrypoint.py:548` `note`
- `tests/test_campaign_registration.py:211,462,764` `committed` / `row` / `total`
- `tests/test_persistent_recovery_guard.py:223` `claim_id`
- `tests/test_a1_objective_selection.py:302` `db_path`

These are **not** dead code. Each is a possible *weaker-than-intended test*. Confidence MEDIUM; per-test review is needed. Recorded in `uncertainty.md`.

### Dead tests (check T)

- **Unconditional skip:** 0. **xfail:** 0.
- **`skipif`:** 13, all platform- or availability-conditional (for example the Windows-only path-containment tests).
- **`live`:** 21 tests, excluded by default via `pytest.ini` `addopts = -m "not live"`. They are dead in CI-by-default terms only; they need external services.
- **No assertion:** 15 test functions contain no `assert`, no `pytest.raises` and no call to an asserting helper.
  - **Where they are:** 1 in `test_h0.py`; 4 in `test_mission_runner.py` (plan validation and `validate_step` acceptance); 5 in `test_patch.py` (valid plans pass, idempotent migration); 1 in `test_path_containment.py:131` (an extended-prefix in-repo path is allowed, added this session); 2 in `test_persistent_recovery_guard.py` (`close()` is a no-op or safe twice); 2 in `test_reconciliation_scheduler.py` (admission allowed).
  - **Each is a deliberate "must not raise" test.** It passes only if the call completes without an exception, which is meaningful because the code under test fails closed by raising.
  - **Not dead.** They could be strengthened with an explicit postcondition, a LOW-priority test-quality observation.

## 6. Module-level candidate group

### DEAD-005 -- DEAD-CANDIDATE, INVESTIGATE FIRST (UNCERTAIN; governed)

| Field | Detail |
|---|---|
| Paths | `capabilities/deployment.py`, `messaging_whatsapp.py`, `reflection.py`, `security_assistant.py`, `smart_home.py`, `voice.py` |
| Evidence | Each is imported only by 1-2 test files. None is dispatched by `LocalDispatcher` or `demo_harness`. There are no `-m`, string or config references. |
| Governance | Product Tier-1 campaign. CLAUDE.md: unavailable hardware or credentials are "recorded as real, named gaps rather than simulated". Each module's docstring declares itself a "Capability #N MMI" (minimum meaningful implementation). `reflection.py` has 2 FINDINGS and 16 HANDOVER mentions and reaches `core/evidence.py` (boundary B-3). |
| Why they appear unused | By design, they are awaiting absent real-world dependencies. |
| Confidence | HIGH that they are unused at runtime; LOW that they are "dead" in intent |
| Recommendation | INVESTIGATE FIRST. Future options: wire them into `LocalDispatcher`, or move them to `capabilities/experimental/` (`reorganization.md`). |

## 7. Explicitly NOT dead (so no future cleanup mistakes them)

- **The 9 test workers `tests/_*_worker.py`:** subprocess executables, spawned by path.
- **`demo_harness.py` `demo_*` functions:** called from `main()`, cited in the C2/C3 specs.
- **Campaign repro scripts:** `campaigns/T2-remediation/repro_*.py` and `committed_at_collision_probe.py`, which are historical evidence.
- **Retained `FORBIDDEN_RELATIVE` entries for files that don't exist:** intentional, per F-001 and LEGACY-004.
- **`DecisionLedger.commit()`:** still used. `commit_exclusive()` is additive.
- **The 17 test-only-reachable modules** (A0-A5 pipeline plus the capability MMIs): governed or not-activated code, not dead code.
- **`http_open` / `https_open`:** dynamic urllib dispatch (see §3).
- **`RecoveryAwareDispatcher`:** already removed in `4fae60e`; only stale comments remain (DRIFT-001).

## 8. Limits of this pass

- **Static only.** Code reached only by an external caller outside this repo (the Phase 4 build, or `python -m main`) cannot be seen. See UNC-001.
- **Whole-word text search can under-report.** A symbol whose name also appears as an unrelated word elsewhere counts as "referenced". The scan is therefore conservative: it can miss dead code but does not invent it.
- **Instance attributes and class-level constants inside classes** were not enumerated individually. Only methods were.
- **Coverage-guided dead-code detection** (running the tests with coverage) was out of scope: the brief forbids executing project code.
