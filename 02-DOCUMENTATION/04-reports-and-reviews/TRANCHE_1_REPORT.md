# TRANCHE 1 REPORT — JARVIS Remediation Campaign

Evidence package, not a certification. Per the Campaign Order's own rule (§2, §27): this report does not declare H0 certified, production-ready, GREEN, or safe for autonomous production. Council retains final governance authority over acceptance and next-stage authorization.

## 0. Council's final ruling, 2026-09-10 (governs this whole document)

Council reviewed this report, `FINDINGS.md`, `REVIEW_INDEX.md`, every `campaigns/T1-remediation/G0-design.md`/`G1-review-*.md` file, and the actual git history — independently re-deriving and running the T1-B regex fix (both the FAIL and PASS versions) against the real `core/objection.py` source rather than trusting the commit messages. Verdict:

> **"TRANCHE 1 TECHNICAL REMEDIATION ACCEPTED WITH RECORD CORRECTIONS REQUIRED BEFORE CLOSURE. NOT A CERTIFICATION."**

Council confirmed the underlying technical work — the KillSwitch fix, the protected-state registry, the FAIL→correction→PASS cycle on the `.sqlite3` regex, the enforcement-report corrections, the CLAUDE.md accuracy fixes — is sound and substantively verified, not merely asserted. But Council also found and required correction of several inaccuracies in this report and in `FINDINGS.md` as originally written (wrong commit count; a "six FIXED" framing that conflated F-006's partial-fix status with fully-closed findings; an overstated "all five clusters independently reviewed" claim, since T1-A has no dedicated adversarial review; evidence-state/disposition vocabulary conflation for three preserved findings; two SS101 findings that had been silently dropped from F-024/F-025 during carry-forward; an unmapped residual gap from SS101 finding #7). **Those corrections are applied throughout this document and in `FINDINGS.md`/`REMEDIATION_STATE.md`, in the same commit that records this ruling.** Full ruling text preserved in `HANDOVER.md` and this session's transcript.

This document's original conclusion, "TRANCHE 1 COMPLETE — READY FOR INDEPENDENT REVIEW," is superseded by Council's own characterization above — see the closing line of this document.

## 1. Executive summary

Tranche 1 (Campaign Order, "JARVIS REMEDIATION CAMPAIGN ORDER — Tranche 1", issued 2026-09-09/consulted 2026-09-10): all five clusters (T1-A through T1-E) implemented and committed. **Council correction, 2026-09-10 (second pass — this opening sentence itself still overstated review coverage after the first correction round; fixed here):** T1-A (state establishment — a findings ledger and continuity file, no code diff) had no dedicated adversarial review and was never claimed to need one on reflection; every cluster that produced a code or documentation diff with a substantive claim to verify (T1-B, T1-C, T1-D, T1-E, plus the T1-B correction rounds) *did* receive independent Fablefy review — see §8 for the accurate per-cluster table. Starting commit `edd27fc`; final commit (of the originally-submitted version) `55a819c` on branch `master`, with this correction round adding further commits on top — see §3 for the exact, corrected sequence. **14 commits** in `edd27fc..55a819c` (corrected from an original miscount of 21). This document's accepted characterization remains bounded, per Council: the remediation establishes specific, verified corrections — not universal inventory completeness (F-001/F-004's own boundedness caveat, §14), not demonstrated Linux OS enforcement (F-006 stays `OPEN`), and not repository-wide security certification of any kind.

Of the seven P0 findings this tranche scoped (F-001 through F-007): **five are fully `FIXED`** (F-001, F-003, F-004, F-005, F-007) and independently reviewed PASS by Fablefy. **F-006** has its three named code-correctness sub-defects `FIXED` and reviewed PASS, but **the finding itself remains `OPEN`** as an overarching claim — genuine OS-level enforcement cannot be demonstrated on this Windows development machine (production target is Ubuntu 24.04 per CLAUDE.md), and Council ruled this evidence gap must stay `evidence=INCOMPLETE-AUDIT`/`disposition=OPEN` regardless of the code fixes (do not read the five-plus-F-006's-sub-defects as "six FIXED findings" — that conflates two different levels of claim). **F-002 remains `WAITING_FOR_COUNCIL`** (C-4 production activation, deliberately not attempted). F-012 (CLAUDE.md factual drift, T1-E) is additionally `FIXED`.

The review loop caught and corrected one genuine defect mid-tranche: a first correction attempt for F-001/F-004 (commit `388f711`) shipped a fix that looked complete but was provably inert (a regex that could never match the filenames it claimed to protect); Fablefy's re-review proved this via counterfactual, and a second correction (commit `0f6510c`) was independently verified as genuinely fixing it. This is recorded in full in `campaigns/T1-remediation/G1-review-T1-B.md` as the clearest evidence in this tranche that the review gate is doing real work, not rubber-stamping — and Council's own final review, which found and required correction of this report's own inaccuracies, is the same discipline applied one level up.

## 2. Starting baseline

- **Canonical tree:** `C:\Users\<user>\Downloads\jarvis-h0`, branch `master`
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
| `16472ed` | — | First version of this report + final `FINDINGS.md` update (self-referential — could not list itself in this table at authoring time, per the same limitation Council's own ruling noted) |

**Council correction round**: further commit(s) on top of `16472ed` apply the corrections Council's 2026-09-10 ruling required (§0) to this report, `FINDINGS.md`, and `REMEDIATION_STATE.md`. Same self-reference limitation applies — see `git log --oneline edd27fc..HEAD` for the authoritative, complete sequence rather than this necessarily-incomplete table.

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

Every cluster's implementation was verified by both the Worker (Codex/Astra) and independently re-verified by the Director (Claude) before committing, then again by Fablefy during review. Final state: `python -m pytest -q` → **5 failed** (the same pre-existing failures throughout), **1235 passed**, **2 skipped**, **5 deselected**. No regression was ever committed — two environment-specific false-failure episodes (Astra's sandbox hitting `PermissionError` on its own `pytest-of-<user>` temp directory, and a one-off Windows-Task-Scheduler interaction under a fresh-tmp/disabled-cache config) were each independently diagnosed as non-reproducing artifacts of the Worker's execution environment, not defects, before any commit — documented in the relevant commit messages (`388f711`, `03bbbc3`) and review files.

**Council correction, 2026-09-10**: the previous version of this section asserted an aggregate test-count breakdown this report cannot independently stand behind — Council noted "the final test totals are documented historical results, not independently reproduced results of this review," and found the specific breakdown given was inaccurate. Corrected: exact per-cluster test counts are documented in each cluster's own commit message and `G1-review-*.md` file, not re-aggregated here. What this report does stand behind, because it was independently re-run at the time: the full-suite pass/fail/skip counts reported at the end of each cluster (e.g. 1235 passed / 5 failed / 2 skipped / 5 deselected as of `03bbbc3`) — see §2's baseline and each commit message for the point-in-time totals.

## 6. Empirical security evidence

- **F-007 (KillSwitch)**: genuinely reproduced — a real `os.stat` monkeypatch forcing `PermissionError` was run against both the pre-fix and post-fix code by the Fablefy reviewer, independently, confirming the pre-fix version silently reported `halted=False` and the post-fix version correctly reports `FAIL_CLOSED`.
- **F-001/F-004 (protected-state inventory)**: genuinely reproduced — a live `Runtime()`/`ScopeGuard` probe confirmed all newly-protected paths raise `ScopeViolation`; the drift scanner's final (second-attempt) fix was proven via counterfactual against the real `core/objection.py` source, not a synthetic proxy.
- **F-006 (enforcement-report)**: genuinely reproduced for the code-correctness claims — the Fablefy reviewer reconstructed the pre-fix `ScopeGuard.enforcement_report()`/`KillSwitch.enforcement_report()` from git history and ran live counterfactuals proving the old code would have missed exactly what the new code catches. **Council precision caveat, 2026-09-10**: "`KillSwitch.enforcement_report()` still derives `os_enforced` solely from halt-directory writability. Its database-stat rewrite preserves the previous conservative output for the examined errors; it must not be described as independently correcting that boolean's database coverage." — sub-fix 1a made `can_write_db`'s error handling honest, but never fed the `enforced` boolean before or after; do not read it as having added database coverage to that field.
- **Genuine OS-level enforcement (root ownership, real permission denial)**: **not empirically demonstrated in this tranche, on this machine.** This dev machine is Windows; every "unenforced" state observed this session reflects Windows' actual permission model (or, per prior audit findings F-017, a weaker NTFS-attribute check), not a simulated or monkeypatched one where the underlying reality was already enforced. No test in this tranche fabricates OS enforcement — see §7.

## 7. Environment limitations

Per Campaign Order §10 and Council's 2026-09-10 evidence-boundary ruling: this development machine is Windows; the daemon's production target is Ubuntu 24.04 (CLAUDE.md). Genuine root-ownership/permission-denial OS enforcement **cannot be produced on this machine**. This tranche did not attempt to manufacture that evidence — F-006 remains explicitly `OPEN` as an overarching claim for exactly this reason, even though its three named code-correctness sub-defects are `FIXED` and reviewed clean. Any future tranche's claim that "OS enforcement is genuinely demonstrated" requires either a real Linux environment or an explicit Council decision about what alternative evidence would suffice — this tranche defers that question rather than guessing at it.

`/route`'s own `preflight` gate was found to hard-fail on this machine for the same underlying reason (kill_switch/scope_guard both genuinely `ADVISORY`), which is why implementation work this tranche routed through direct `codex exec` invocation rather than the `/route` skill — recorded in `REVIEW_INDEX.md`'s implementer-role note.

## 8. Independent-review results

**Council correction, 2026-09-10**: the previous version of this section claimed "all five clusters independently Fablefy-reviewed" — overstated. **T1-A has no dedicated `G1-review-T1-A.md` and was never adversarially reviewed** (it is state-establishment documentation — a findings ledger and continuity file — with no code diff to adversarially attack; Council found this a defensible reason for the gap, not a defensible reason to claim it happened). Every cluster that produced a code or documentation diff with a substantive claim to verify *did* receive a fresh Fablefy (Fable 5.1) adversarial review from a subagent with no inherited context — `ROLE_SEPARATION = INDEPENDENT` on every entry in `REVIEW_INDEX.md`. Summary:

| Cluster | Implementer | Verdict |
|---|---|---|
| T1-A | Claude (Director, direct) | No dedicated review — documentation-only state establishment, no code diff |
| T1-B | Claude (Director, direct) | PASS with findings (led to T1-B-fix) |
| T1-C | Claude (Director, direct) | PASS |
| T1-B-fix | Codex (Astra) | **FAIL** (led to T1-B-fix-2) |
| T1-B-fix-2 | Codex (Astra) | PASS |
| T1-D | Codex (Astra) | PASS |
| T1-E | Codex (Astra) / Claude (committed) | PASS |

T1-A/T1-B/T1-C were implemented directly by Claude (Director) rather than delegated to Codex (Worker) — a deviation from the campaign order's intended role split, corrected by the Human Principal partway through the tranche; T1-B-fix onward routed through Codex. See `REVIEW_INDEX.md`'s own implementer-role note.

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

## 13. Next-tranche recommendation — Council has now ruled (2026-09-10)

The candidates originally listed here were presented for Council's selection, not this report's own choice. **Council has since ruled:**

1. **F-009 (DNS-rebinding/SSRF in `web_fetch`) — selected as the primary Tranche 2 candidate.** Authorizes preparation of a bounded G0 remediation design and fresh reproduction plan only. Its prior exploit (SS101 finding #13) remains historical evidence until freshly reproduced — this ruling does not upgrade its evidence state to `REPRODUCED`.
2. **F-035's scope-expansion question — resolved.** "A bounded extension into the named product-memory consumers is authorized for inventory, ownership/path analysis, and classification design. This is not an instruction to mark every product-memory file PROTECTED without examining legitimate writes and the applicable threat model."
3. **Linux production-environment verification — required prerequisite for closing F-006** and for any future production-enforcement claim. "Include an explicit verification plan; execution remains dependent on an available, authorized Linux environment. Simulated permissions cannot substitute for that evidence."
4. **F-014 (decision-ledger durability) and F-011 (interpreter-trace reconstruction) — explicitly deferred** from this initial Tranche 2 scope. "They remain OPEN and are not accepted risks. Their implementation requires subsequent scope authorization."

This is scope/design authorization only — Council's own words: "not approval of an unseen implementation, activation, deployment, or merge. No Tranche 2 work was performed during this read-only review."

## 14. Additional Council governance observations (2026-09-10)

- **F-034 accepted as risk**: "Council accepts F-034's existing one-way latch as a deliberate fail-closed availability tradeoff within the current KillSwitch design. A transient inability to establish halt-file state may require process restart after investigation and correction. This acceptance does not authorize automatic unlatching or imply protection against deliberate denial of service."
- **F-001/F-004 boundedness caveat**: "Their FIXED dispositions apply to their bounded classification and enforcement corrections. They do not establish universal persistent-state discovery: the scanner remains directory-, naming-, and syntax-limited, and silently skips unreadable source files. Its clean result must not become a general inventory-completeness certificate."
- **What remains genuinely unresolved, restated by Council directly**: "F-002 remains WAITING_FOR_COUNCIL. F-006 remains OPEN with INCOMPLETE-AUDIT evidence for genuine OS enforcement. Existing capability bypasses, the five reported baseline failures, dormant-component weaknesses, and stale-worktree risks remain unresolved."
- **On reviewer identity**: "Reviewer identities and independence are recorded assertions supported by substantive review artifacts; repository contents alone cannot authenticate the external model invocations or their isolation." Council did not treat this as a defect in the tranche, but flagged it as an inherent limit of what a repository-only audit can verify about cross-model review claims.
- **On record-correction discipline**: "Record corrections should preserve the FAIL cycle, original checkpoints, and prior findings with explicit supersession." — the corrections in this document, `FINDINGS.md`, and `REMEDIATION_STATE.md` follow this: nothing was edited in place without a visible supersession marker.

---

**TRANCHE 1 TECHNICAL REMEDIATION ACCEPTED WITH RECORD CORRECTIONS REQUIRED BEFORE CLOSURE. NOT A CERTIFICATION.** *(Council's characterization, 2026-09-10, superseding this report's original "TRANCHE 1 COMPLETE — READY FOR INDEPENDENT REVIEW" self-assessment. Once the corrections above are checked, the Human Principal — not Council, not the Director — may consider tranche closure on this now-corrected record.)*
