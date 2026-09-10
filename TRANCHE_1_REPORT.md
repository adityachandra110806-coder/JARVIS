# TRANCHE 1 REPORT — JARVIS Remediation Campaign

Evidence package, not a certification. Per the Campaign Order's own rule (§2, §27): this report does not declare H0 certified, production-ready, GREEN, or safe for autonomous production. Council retains final governance authority over acceptance and next-stage authorization.

## 1. Executive summary

Tranche 1 (Campaign Order, "JARVIS REMEDIATION CAMPAIGN ORDER — Tranche 1", issued 2026-09-09/consulted 2026-09-10) is complete: all five clusters (T1-A through T1-E) implemented, independently Fablefy-reviewed, and committed. Starting commit `edd27fc`; final commit `55a819c` on branch `master`. 21 commits, all listed in §3.

Of the seven P0 findings this tranche scoped (F-001 through F-007): **six are `FIXED`** (F-001, F-003, F-004, F-005, F-006's three named sub-defects, F-007) and independently reviewed PASS by Fablefy; **F-002 remains `WAITING_FOR_COUNCIL`** (C-4 production activation, deliberately not attempted, per the order's own explicit instruction) and **F-006 itself remains `OPEN`** as an overarching claim — its code-correctness sub-defects are fixed, but genuine OS-level enforcement cannot be demonstrated on this Windows development machine (production target is Ubuntu 24.04 per CLAUDE.md), and Council ruled this evidence gap must stay `evidence=INCOMPLETE-AUDIT`/`disposition=OPEN` regardless of the code fixes. F-012 (CLAUDE.md factual drift, T1-E) is additionally `FIXED`.

The review loop caught and corrected one genuine defect mid-tranche: a first correction attempt for F-001/F-004 (commit `388f711`) shipped a fix that looked complete but was provably inert (a regex that could never match the filenames it claimed to protect); Fablefy's re-review proved this via counterfactual, and a second correction (commit `0f6510c`) was independently verified as genuinely fixing it. This is recorded in full in `campaigns/T1-remediation/G1-review-T1-B.md` as the clearest evidence in this tranche that the review gate is doing real work, not rubber-stamping.

## 2. Starting baseline

- **Canonical tree:** `C:\Users\DELL\Downloads\jarvis-h0`, branch `master`
- **Starting commit:** `edd27fc` (clean working tree; only pre-existing untracked clutter — `.pytest_tmp_*`, `.worktrees/`, `codex/`)
- **Baseline test run** (`pytest -q`): 1213 passed, 5 pre-existing failures, 2 skipped, 5 deselected (`@pytest.mark.live`)
- **Pre-existing failures** (not caused by this campaign, present at baseline and every subsequent run): `capabilities/tests/test_demo_harness.py::test_autonomous_project_composition_stops_at_the_failing_step`, `::test_schedule_task_step_produces_real_authorization_and_audit_rows`; `capabilities/tests/test_reflection.py::test_reflection_loop_produces_real_measured_lift`, `::test_larger_sample_reaches_active_promotion`; `capabilities/tests/test_reflection_integration_evidence.py::test_promoted_reflection_state_does_not_reach_subsequent_execution` — all traced to `capabilities/reflection.py`'s known risk-tier mistier bug (F-013, out-of-tranche), now correctly caught fail-closed by the B-2 registry cross-check rather than silently executing at the wrong tier.
- Full detail: `REMEDIATION_STATE.md`.

## 3. Exact changes (commits, in order)

| Commit | Cluster | Description |
|---|---|---|
| `d81b70d` | T1-A | State establishment — `FINDINGS.md`, `REMEDIATION_STATE.md` |
| `8a49167` | T1-B | Protected-state inventory — classification registry + drift detection |
| `fbb55bb` | T1-C | KillSwitch fail-closed fix (`os.stat()` replacing `os.path.exists()`) |
| `1face2c` | — | Record T1-B/T1-C Fablefy review results |
| `388f711` | T1-B-fix | First correction attempt (Fablefy **FAIL** on the `.sqlite3` sub-issue) |
| `73ef8ee` | — | Record T1-B-fix FAIL |
| `0f6510c` | T1-B-fix-2 | Second correction — genuine `.sqlite3` regex fix |
| `578ce09` | — | Record T1-B-fix-2 PASS — F-001/F-004 `FIXED` |
| `aa8d68b` | — | G0 design for T1-D/T1-E |
| `03bbbc3` | T1-D | Enforcement-report correction (sub-fixes 1a/1b/1c) |
| `e2da71a` | — | Record T1-D PASS — F-006 sub-defects `FIXED` |
| `92ae5de` | T1-E | CLAUDE.md factual-drift correction |
| `55a819c` | — | Record T1-E PASS — F-012 `FIXED` |

Files touched across the tranche: `security/protected_state_registry.py` (new), `security/scope_guard.py`, `core/bootstrap.py`, `core/safety.py`, `tests/test_protected_state_registry.py` (new), `tests/test_bootstrap.py`, `tests/test_h0.py`, `CLAUDE.md`, plus campaign documentation (`FINDINGS.md`, `REMEDIATION_STATE.md`, `REVIEW_INDEX.md`, `campaigns/T1-remediation/*`).

**Not touched, deliberately:** `core/objection.py` (no activation — F-002 stays `WAITING_FOR_COUNCIL`), `core/decision_ledger.py`, `core/coordinator.py`, `core/continuous_cycle.py` (A0-A5 remains dormant), any `capabilities/` module, `configs/services.yaml`, any provider-architecture code.

## 4. Findings ledger summary

Full detail in `FINDINGS.md`. Summary:

| Finding | Disposition |
|---|---|
| F-001 (protected-state inventory) | `FIXED` |
| F-002 (C-4 production activation) | `WAITING_FOR_COUNCIL` — not attempted |
| F-003 (audit checkpoint protection) | `FIXED` |
| F-004 (runtime-state classification) | `FIXED` |
| F-005 (mission_runner.py protection) | `FIXED` |
| F-006 (enforcement-report overclaim) | Three named sub-defects `FIXED`; finding itself `OPEN` (Linux evidence gap) |
| F-007 (KillSwitch fail-closed) | `FIXED` |
| F-012 (CLAUDE.md factual drift) | `FIXED` |
| F-034 (KillSwitch one-way latch DoS tradeoff, new) | `OPEN` — recommend Council record as accepted risk |
| F-035 (`product_memory.db` unregistered, new) | `OPEN` — needs Council scope-expansion decision |
| F-036 (`trust_engine.py`/`permissions.py` staleness, new) | `FIXED` |
| F-037 (`audit_checkpoint_paths` latent fragility, new) | `OPEN` — low-priority hardening |
| F-008 through F-011, F-013 through F-033 (except those above) | Preserved, `OPEN`/`NOT-YET-VERIFIED`/`INCOMPLETE-AUDIT`, out of Tranche 1 scope — none dropped |

## 5. Tests executed

Every cluster's implementation was verified by both the Worker (Codex/Astra) and independently re-verified by the Director (Claude) before committing, then again by Fablefy during review. Final state: `python -m pytest -q` → **5 failed** (the same pre-existing failures throughout), **1235 passed**, **2 skipped**, **5 deselected**. No regression was ever committed — two environment-specific false-failure episodes (Astra's sandbox hitting `PermissionError` on its own `pytest-of-DELL` temp directory, and a one-off Windows-Task-Scheduler interaction under a fresh-tmp/disabled-cache config) were each independently diagnosed as non-reproducing artifacts of the Worker's execution environment, not defects, before any commit — documented in the relevant commit messages (`388f711`, `03bbbc3`) and review files.

Regression tests added this tranche: 9 in `tests/test_protected_state_registry.py` (new file) + follow-up fixes, 1 in `tests/test_bootstrap.py`, ~15 across `tests/test_h0.py` (F-007's `test_halt_file_permission_error_fails_closed`, F-006's `enforcement_report()` coverage tests). Total suite grew from 1213+5+2+5=1225 collected hermetic-relevant tests at baseline to 1235+5+2+5=1247 (accounting for `@pytest.mark.live` deselection remaining constant at 5).

## 6. Empirical security evidence

- **F-007 (KillSwitch)**: genuinely reproduced — a real `os.stat` monkeypatch forcing `PermissionError` was run against both the pre-fix and post-fix code by the Fablefy reviewer, independently, confirming the pre-fix version silently reported `halted=False` and the post-fix version correctly reports `FAIL_CLOSED`.
- **F-001/F-004 (protected-state inventory)**: genuinely reproduced — a live `Runtime()`/`ScopeGuard` probe confirmed all newly-protected paths raise `ScopeViolation`; the drift scanner's final (second-attempt) fix was proven via counterfactual against the real `core/objection.py` source, not a synthetic proxy.
- **F-006 (enforcement-report)**: genuinely reproduced for the code-correctness claims — the Fablefy reviewer reconstructed the pre-fix `ScopeGuard.enforcement_report()`/`KillSwitch.enforcement_report()` from git history and ran live counterfactuals proving the old code would have missed exactly what the new code catches.
- **Genuine OS-level enforcement (root ownership, real permission denial)**: **not empirically demonstrated in this tranche, on this machine.** This dev machine is Windows; every "unenforced" state observed this session reflects Windows' actual permission model (or, per prior audit findings F-017, a weaker NTFS-attribute check), not a simulated or monkeypatched one where the underlying reality was already enforced. No test in this tranche fabricates OS enforcement — see §7.

## 7. Environment limitations

Per Campaign Order §10 and Council's 2026-09-10 evidence-boundary ruling: this development machine is Windows; the daemon's production target is Ubuntu 24.04 (CLAUDE.md). Genuine root-ownership/permission-denial OS enforcement **cannot be produced on this machine**. This tranche did not attempt to manufacture that evidence — F-006 remains explicitly `OPEN` as an overarching claim for exactly this reason, even though its three named code-correctness sub-defects are `FIXED` and reviewed clean. Any future tranche's claim that "OS enforcement is genuinely demonstrated" requires either a real Linux environment or an explicit Council decision about what alternative evidence would suffice — this tranche defers that question rather than guessing at it.

`/route`'s own `preflight` gate was found to hard-fail on this machine for the same underlying reason (kill_switch/scope_guard both genuinely `ADVISORY`), which is why implementation work this tranche routed through direct `codex exec` invocation rather than the `/route` skill — recorded in `REVIEW_INDEX.md`'s implementer-role note.

## 8. Independent-review results

Every cluster and every correction round received a fresh Fablefy (Fable 5.1) adversarial review from a subagent with no inherited context or implementer reasoning — `ROLE_SEPARATION = INDEPENDENT` on every entry in `REVIEW_INDEX.md`. Summary:

| Cluster | Verdict |
|---|---|
| T1-C | PASS |
| T1-B | PASS with findings (led to T1-B-fix) |
| T1-B-fix | **FAIL** (led to T1-B-fix-2) |
| T1-B-fix-2 | PASS |
| T1-D | PASS |
| T1-E | PASS |

No cluster was merged/marked `FIXED` on a reviewer PASS alone without also being independently re-verified by the Director beforehand — consistent with Council's ruling that "a reviewer PASS is evidence, not merge authorization."

## 9. Unresolved findings

F-008 through F-011, F-013 through F-033 (except F-036, `FIXED`), F-034, F-035, F-037 — all preserved in `FINDINGS.md` with their evidence states honestly labeled, none dropped or silently resolved. Full detail there.

## 10. `WAITING_FOR_COUNCIL` decisions

- **F-002**: whether/when to activate `core/objection.py`'s `ObjectionLog` in production. Not attempted this tranche per the Campaign Order's explicit instruction.
- **F-035**: whether `capabilities/*.py`'s `product_memory.db` should be brought into the protected-state classification system, which would require extending scope beyond core/infrastructure/security into the capabilities layer — a scope-expansion decision, not a mechanical fix.
- **F-034**: whether `KillSwitch`'s one-way process latch (a transient stat fault becomes a permanent, restart-only halt) should be formally recorded as an accepted availability tradeoff, rather than left as an implicit side effect a reviewer had to discover.

## 11. `WAITING_FOR_INDEPENDENT_REVIEW` items

None outstanding — every cluster committed this tranche has completed its review cycle (including the one FAIL → correction → PASS cycle for T1-B-fix).

## 12. Remaining incomplete audits

Carried forward from SS101/prior sessions, not touched this tranche: the full list in `campaigns/T1-remediation/` predecessor audit notes and `HANDOVER.md` (a second full-suite/tooling re-run, a second A0-A5 pipeline re-audit, dedicated audits of most `capabilities/` modules, `core/objective_selector.py`, `core/a5_gate.py`, `core/executor.py`, `core/coordinator.py`, `infrastructure/guards.py`, `core/idempotency.py`, `capabilities/local_dispatcher.py`, cross-check of `C3-PROJECTEXEC-1.0.md`/`MASTER_PROMPT.md`/`ORCHESTRATION_BOUNDARY.md`, git-history integrity, `.worktrees/`/stale-branch hygiene, and more). None of these are claimed clean by this report.

## 13. Next-tranche recommendation

Candidates, per Campaign Order §28, requiring Council authorization before scope expansion:

1. **F-009 (DNS-rebinding/SSRF in `web_fetch`)** — a live, empirically-exploited gap (SS101 finding #13), the single highest-severity item not yet addressed.
2. **F-014 (decision-ledger durability)** — real, reproduced concurrency bugs (`sqlite3.OperationalError`, `sqlite3.ProgrammingError`) in a module with no G0/G1 governance record at all.
3. **F-035's scope-expansion question** — a small, well-scoped Council decision that could close a real gap quickly if authorized.
4. **F-011 (interpreter-trace reconstruction)** — the repo's own taint scanner has multiple documented false-negative classes; low urgency but foundational to any future automated-review confidence.
5. **Linux production-environment verification** — genuinely closing F-006 requires this; out of reach without a different environment or an explicit Council decision on alternative evidence.

This report does not select among these — that is Council's call, per the Campaign Order's own authority model.

---

**TRANCHE 1 COMPLETE — READY FOR INDEPENDENT REVIEW**
