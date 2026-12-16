**1. Verdict: ACCEPT the audit as a qualified static census and triage record—not as exhaustive proof of absence or blanket cleanup authority.**

I read all twelve requested audit files, HANDOVER SS210–SS212, and the source cited below. I made no changes and ran no tests or project code.

The required spot-checks resolve as follows:

| Finding | Council assessment and source evidence |
|---|---|
| **DEAD-002 — `AuditLog._tip`** | **Supported as unused in tracked Python source.** My search found only its definition. It selects the latest hash; `append()` instead obtains that hash from `db_rows`, and `verify_chain()` delegates to the locked verifier. Historical reads also confirmed definition-plus-call in `55580f5`, versus definition-only in `fcc9818`. This supports “obsolete helper,” not an independent certification that a deployed chain is intact. [Definition](/C:/Users/<user>/Downloads/jarvis-h0/core/audit_log.py:194), [append](/C:/Users/<user>/Downloads/jarvis-h0/core/audit_log.py:403), [verification](/C:/Users/<user>/Downloads/jarvis-h0/core/audit_log.py:569). |
| **DRIFT-004 / LEGACY-005 — ownership gap** | **Substantively correct; count incorrect.** The runbook omits the four named existing files and retains `tools/registry.py`. Its directory `chown` is not recursive and does not change existing file ownership. However, `FORBIDDEN_RELATIVE` contains **19 entries, not 22**. This establishes deficient deployment instructions, not the ownership state of an actual host. [Runbook](/C:/Users/<user>/Downloads/jarvis-h0/HARDWARE_RUNBOOK.md:132), [protected list](/C:/Users/<user>/Downloads/jarvis-h0/security/scope_guard.py:66). |
| **DUP-001 — `payload_hash`** | **Supported.** Both function bodies perform the same JSON serialization, UTF-8 encoding, SHA-256 digest and 32-character truncation. Both feed persisted primary keys. Intentional isolation remains unverified. The warning should say that **changing digest semantics** breaks key compatibility; merely extracting an identical implementation does not necessarily do so. [Decision ledger](/C:/Users/<user>/Downloads/jarvis-h0/core/decision_ledger.py:96), [idempotency](/C:/Users/<user>/Downloads/jarvis-h0/core/idempotency.py:92), [decision-key use](/C:/Users/<user>/Downloads/jarvis-h0/core/decision_ledger.py:176), [intent-key use](/C:/Users/<user>/Downloads/jarvis-h0/core/idempotency.py:257). |
| **GX-001 — untracked governance records** | **Confirmed, with two qualifications.** `git ls-files` returned no entries for the three named directories; disk inspection found **4, 16 and 7 files**, respectively. Current HANDOVER differs by **4,937 added lines, zero removed**, spanning **SS148–SS212: 65 sections**. The audit’s 64-section figure describes its earlier snapshot; SS212 explicitly records its subsequent append. Zero configured remotes does **not** prove absence of external backups or off-machine copies. [SS212](/C:/Users/<user>/Downloads/jarvis-h0/HANDOVER.md:16997), [GX-001](/C:/Users/<user>/Downloads/jarvis-audit-2026-09-25/governance-cross-reference.md). |
| **Research handler “false positives”** | **Correct classification: retain both methods.** They override the urllib HTTP/HTTPS handler hooks, invoke the pinned connection classes, and their instances are explicitly registered in the opener used by `fetch_and_extract()`. Their absence from direct named call sites is not dead-code evidence. [Handlers](/C:/Users/<user>/Downloads/jarvis-h0/capabilities/research.py:228), [registration and invocation](/C:/Users/<user>/Downloads/jarvis-h0/capabilities/research.py:376). |

Additional corrections are required:

- **The detector-completeness claim is overstated.** Passing seeded examples does not establish “no blind spots.” The scanner aggregates loaded names across an entire module and its duplicate-definition pass examines module/class bodies, not every function scope. Report “no matches under these detectors,” not proven absence. [Scanner](/C:/Users/<user>/Downloads/jarvis-audit-2026-09-25/tools/deadcode_deep.py:33), [duplicate-definition scope](/C:/Users/<user>/Downloads/jarvis-audit-2026-09-25/tools/deadcode_deep.py:138).
- **DRIFT-001 affects four passages in three test files**, not four test files. The production entrypoint’s remaining reference accurately describes the former wrapper and should remain. [Integration test](/C:/Users/<user>/Downloads/jarvis-h0/tests/test_a4_recovery_integration.py:97), [cycle test](/C:/Users/<user>/Downloads/jarvis-h0/tests/test_continuous_cycle.py:853), [second passage](/C:/Users/<user>/Downloads/jarvis-h0/tests/test_continuous_cycle.py:1069), [route test](/C:/Users/<user>/Downloads/jarvis-h0/tests/test_route_entrypoint.py:352), [accurate historical explanation](/C:/Users/<user>/Downloads/jarvis-h0/core/route_entrypoint.py:54).
- **DUP-003’s “opposite argument naming” is misleading.** Both wrappers take ancestor first and descendant second; only parameter names differ. [Local wrapper](/C:/Users/<user>/Downloads/jarvis-h0/capabilities/local_dispatcher.py:257), [CLI wrapper](/C:/Users/<user>/Downloads/jarvis-h0/core/codex_cli_dispatcher.py:277).
- **The import candidates are credible, but “risk: none” is too absolute.** For example, DEAD-T02 removes a function-local import, which can affect import-time behavior even when its bound name is unused. [Import](/C:/Users/<user>/Downloads/jarvis-h0/capabilities/tests/test_demo_harness.py:244).
- **DRIFT-002 is supported:** CLAUDE’s repository-wide stdlib claim conflicts with the capability dependency manifest. DRIFT-005’s omissions are also supported by the current CLAUDE text and implemented routing/planner surfaces. [CLAUDE](/C:/Users/<user>/Downloads/jarvis-h0/CLAUDE.md:9), [requirements](/C:/Users/<user>/Downloads/jarvis-h0/capabilities/requirements.txt), [routing](/C:/Users/<user>/Downloads/jarvis-h0/core/mission_runner.py:1489), [planner](/C:/Users/<user>/Downloads/jarvis-h0/core/planner.py:420).
- **Stage I’s “no Python module moves” claim is wrong as written.** Moving all of `campaigns/` moves executable Python repro scripts; several locate the repository using `Path(__file__).resolve().parents[2]`. [Example](/C:/Users/<user>/Downloads/jarvis-h0/campaigns/T2-remediation/repro_decision_ledger_concurrency.py:47). The proposal also mislabels the six MMI candidates as DEAD-002 instead of DEAD-005. [Proposal](/C:/Users/<user>/Downloads/jarvis-audit-2026-09-25/reorganization.md).

The saved baseline/final status files match, supporting the audit’s integrity account. I cannot independently certify every historical zero-mutation assertion: present-day status enumeration encountered permission warnings and exposed more untracked entries than the saved snapshot. That is a visibility limitation, not evidence that the audit mutated files. Memory-derived LEGACY-003 and DRIFT-008 remain unverified; neither authorizes action.

**2. Verdict: AUTHORIZE the following bounded follow-ups, in priority order; no blanket commit authorization.**

The standing workflow remains **Worker → Director verification → Independent Review → Council → commit**. SS210’s abbreviated treatment of two specific prose corrections does not create a general exemption. For the prose-only packages below, verification and review can be documentary; new behavioral tests are unnecessary if executable equivalence is established. [SS210](/C:/Users/<user>/Downloads/jarvis-h0/HANDOVER.md:16863).

| Priority | Authorized scope | Conditions |
|---|---|---|
| **1** | **DRIFT-004 + LEGACY-005: correct the runbook in place.** | Add the four omitted existing protected files and replace the obsolete registry path. Reconcile against the complete protected-source list, including retained absent-path protections. **Full review required:** shell instructions affect deployment enforcement. No host permission changes, deployment, executable list generator, or file relocation is authorized. |
| **2** | **CR-1 / F-060: implement the already-selected Option B.** | Documentation only: explain that `resume_after_restart()` remains unwired, returns the recorded streak, and does not restore state or independently authorize action. Clarify current use without converting the contract’s “may” into “must.” No new caller or deletion. Documentary review, executable-equivalence verification, then Council closure/commit ruling. [Prior ruling](/C:/Users/<user>/Downloads/jarvis-h0/HANDOVER.md:16329), [function](/C:/Users/<user>/Downloads/jarvis-h0/core/a5_gate.py:285). |
| **3** | **DRIFT-001: correct the four stale test passages.** | Comments/docstrings only in the three identified test files. Preserve assertions, fixtures and accurate historical references. Worker, Director verification, bounded independent documentary review, then Council. |
| **4** | **DRIFT-002 / DRIFT-005: correct CLAUDE.md.** | Scope stdlib-only language to the kernel; document current containment, recovery routing, cooperating-caller exclusivity and bounded plan-safety guarantees. Preserve non-activation and held-campaign language. Documentary review; no policy expansion. |
| **5** | **`pytest.ini`: add explicit test roots.** | Separate protected configuration change. **Full review required.** Inventory legitimate tests outside the proposed roots, demonstrate intended collection equivalence, preserve live-test selection/override behavior, and explain every exclusion. Do not use collection restriction to conceal failures. The file is explicitly protected because silencing tests changes governance. [Protection](/C:/Users/<user>/Downloads/jarvis-h0/security/scope_guard.py:92). |
| **6** | **DEAD-T01–T12: remove verified unused test imports.** | One isolated cleanup package. Check import side effects and whether T08/T09 reflect missing assertions before removal; preserve remaining multiline imports. Director verification and independent review must confirm collection and relevant tests remain intact. “Cosmetic” does not waive review. |
| **7** | **DEAD-001: bounded removal of `DeploymentError`.** | Refresh tracked/untracked consumer searches and assess external API expectations first. If unresolved consumers emerge, return to Council. Remove only the unused class; do not start raising it or alter failure behavior. Targeted verification and full workflow required. [Definition](/C:/Users/<user>/Downloads/jarvis-h0/capabilities/deployment.py:50). |

For the remaining requested items:

- **DEAD-002 `_tip`: investigation authorized; removal held.** Its unused status is well supported, but protected audit code offers little cleanup benefit. Return with an exact deletion-only proposal and verification scope before implementation.
- **DUP-003/DUP-004 renames: investigation only.** No defect presently requires a rename. DUP-004 functions intentionally produce distinct persistent namespaces; any future proposal must preserve exact key strings and address callers/API compatibility. No shared containment helper is authorized. [Namespace rationale](/C:/Users/<user>/Downloads/jarvis-h0/core/coordinator.py:88).
- Record the audit qualifications in a subsequent governance record; do not silently rewrite SS212 or the completed audit. This ruling itself performs no recording or implementation.

**3. Verdict: RESERVE repository-retention and external-publication decisions to the Human Principal.**

The Human Principal must decide whether to:

- Git-track `council-requests/`, `campaigns/F020-F049-authentication/`, and `campaigns/defect-remediation-2026-09-20/`.
- Commit the accumulated HANDOVER additions—now SS148–SS212, subject to refreshing the exact diff before any future commit.
- Establish an external backup, remote or publication destination.
- Abandon or materially change product scope where unwired capability intent remains unresolved.

Council recommends preserving the governance records durably, but **does not authorize staging or committing them through this ruling**. Any eventual tracking package must enumerate its contents and exclude unrelated scratch output. Tracking the authentication records does not approve their design or lift F-020/F-049’s hold, expressly preserved by SS210. [Standing disposition](/C:/Users/<user>/Downloads/jarvis-h0/HANDOVER.md:16863).

The bounded corrections in item 2 do not need another routine Human Principal permission request merely to enter their authorized workflow.

**4. Verdict: ACCEPT Stage I in principle for revised planning only; RETAIN Stage II as an optional, unapproved concept.**

Required planning changes:

- Split Stage I into **documentation navigation**, **historical-record relocation**, **operational artifacts**, **test-discovery configuration**, and **executable campaign assets**. They have different risks and review requirements.
- Exclude blanket `campaigns/` relocation from “docs-only.” Inventory repro scripts, relative repository discovery, polkit tests and deployment consumers explicitly. The matrix’s blanket “tests affected: none” is insufficient.
- Preserve historical artifact bytes and provide an old-path → new-path map with commit/hash context. A redirect stub alone does not preserve historical line citations. Do not rewrite old HANDOVER sections to repair links.
- Determine whether each proposed archive is historical, normative or unresolved before moving it. Uncertainty about `MASTER_PROMPT.md`, capability specifications or `.campaign/` must remain visible.
- Correct the runbook before extracting deployable units. Resolve the missing `main` integration prerequisite before presenting `jarvis.service` as usable for this checkout; do not invent its replacement.
- Remove implicit approval for shared SQLite helpers, hash consolidation, registry decoupling or “experimental” capability classification. Those are separate design decisions, not directory housekeeping.
- Stage II must specify compatibility, protected old/new paths, ownership transition, external entrypoints, worker paths, rollback and verification. Filesystem blocklist membership and governance control are distinct; pipeline relocation is not automatically low risk.

The README/current-state pointer idea is reasonable. Neither stage is authorized for execution by this ruling.

**5. Verdict: PROHIBIT opportunistic cleanup, authority expansion and evidence destruction.**

Do not:

- Delete the pinned research handlers, tested restart helper, unwired MMIs, subprocess workers, historical evidence, or retained absent-path protections on static reachability grounds.
- Consolidate persisted hashing or SQLite failure/retry behavior under this audit’s authority.
- Move protected code, campaign trees, deployment artifacts or test workers as an incidental cleanup.
- Rewrite, split or bulk-commit HANDOVER; silently alter historical rulings or reviewed patch artifacts.
- Activate A0–A5, alter F-020/F-049’s held disposition, or represent documentation corrections as deployment enforcement.
- Treat SS210’s past commit approvals as approval of new patches, bypass role separation, or mark findings closed before their required review and Council disposition.
- Infer that the unexplained round-2 failure has a known cause merely because round 3 passed. SS210 expressly preserves that uncertainty.

This is a read-only ruling and a bounded authorization framework for subsequent work—not an implementation, review pass, or commit approval.

Codex session ID: <session-id-redacted>
Resume in Codex: codex resume <session-id-redacted>
