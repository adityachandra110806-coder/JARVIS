# REMEDIATION_STATE.md

Continuity/resume artifact for the JARVIS Remediation Campaign.

## CURRENT CHECKPOINT — 2026-09-10, post-Council-review (supersedes everything below)

> Everything from "## Campaign identity" onward in this file is the **original state-establishment checkpoint**, written before any implementation began. It is preserved as history, per Council's own instruction ("preserve it as history, but provide a clearly superseding current checkpoint before closure"). **Do not resume from it** — resume from this section.

- **Tranche 1 status:** all five clusters (T1-A, T1-B [+ correction rounds T1-B-fix, T1-B-fix-2], T1-C, T1-D, T1-E) implemented, independently Fablefy-reviewed, and committed. HEAD is no longer `edd27fcd74dcdd505fef33ae5bcaaf60b64b11ab` (the state-establishment starting commit below) — see `git log --oneline edd27fc..HEAD` for the full 14-commit sequence, or `TRANCHE_1_REPORT.md` for the narrative account.
- **Findings:** F-001, F-003, F-004, F-005, F-007, F-012, F-036 `FIXED`; F-006's three named code-correctness sub-defects `FIXED`, F-006 itself `OPEN` (genuine OS enforcement not demonstrable on this Windows machine); F-002 `WAITING_FOR_COUNCIL` (not attempted); F-034 `ACCEPTED RISK` (Council ruling); F-035/F-037/F-038 `OPEN`. Full ledger: `FINDINGS.md`.
- **Governance status:** Tranche 1 was submitted to Council for final review on 2026-09-10. Council's ruling: **"TRANCHE 1 TECHNICAL REMEDIATION ACCEPTED WITH RECORD CORRECTIONS REQUIRED BEFORE CLOSURE. NOT A CERTIFICATION."** — Council independently verified several claims (including re-deriving the T1-B regex fix from git history and running it against the real `core/objection.py` source) and found the underlying technical work sound, but found the Director's own `TRANCHE_1_REPORT.md` and `FINDINGS.md` contained inaccuracies (wrong commit count, imprecise "FIXED" framing for F-006, an overstated review-coverage claim for T1-A, evidence/disposition vocabulary conflation for F-031-F-033, two dropped SS101 findings). Those corrections have been applied to `FINDINGS.md` and `TRANCHE_1_REPORT.md` in the same commit that records this checkpoint. Full ruling text preserved in `HANDOVER.md` and this session's transcript.
- **Council's Tranche 2 scope ruling** (2026-09-10): F-009 (DNS-rebinding/SSRF) selected as primary candidate — authorizes a bounded G0 design + fresh reproduction plan only, not implementation. F-035 (`product_memory.db`) — bounded scope-expansion authorized for inventory/ownership-analysis/classification design only, not blanket protection. Linux verification required before F-006 can close. F-014 and F-011 explicitly deferred, not accepted risk.
- **Authority-model question** (recorded in the original checkpoint below): resolved in practice, not in principle — the Human Principal explicitly directed "use the council and /loop all decisions" during this tranche, and Council itself, when asked, confirmed its rulings are "bounded" and delegated, not a claim of permanent supremacy over the Human Principal. No unresolved conflict remains blocking work.
- **Next exact resumable action:** none pending within Tranche 1 — it is complete pending the Human Principal's own closure decision on the corrected record. A resuming session should read `TRANCHE_1_REPORT.md` and `FINDINGS.md` in full, confirm `git log` matches what's described, and await either Tranche 2 scoping (per Council's ruling above) or further Human Principal instruction.

---

## Campaign identity

- **Campaign name:** JARVIS Remediation Campaign
- **Tranche:** 1 — Authoritative State, Findings Ledger, Protected-State Integrity & KillSwitch
- **Issuing document:** "JARVIS REMEDIATION CAMPAIGN ORDER — Tranche 1" (pasted directly into this Claude Code session, 2026-09-10), styled as "Issued by: Council, Date: 2026-09-09"
- **Authority-model discrepancy (recorded per Campaign Order §3/§25, not resolved here):** the order's §1 asserts Council is the sole governance authority and forbids routing decisions to the Human Principal/user. This directly conflicts with durable, committed repository evidence: `campaigns/B2-tool-registry/HUMAN-PRINCIPAL-DEC-1.md` §CHARTER_VALIDATION quotes the Human Principal's own prior instruction verbatim — *"You = Human Principal / ultimate authority... You remain the final authority outside any explicitly delegated Council boundary"* — and states plainly that "the Human Principal is the root of authority in this repository's own governance model." No `COUNCIL-DEC-*.md` or equivalent record exists anywhere in the repo establishing the reverse. Per this order's own §3 ("if repository conventions conflict with this Campaign Order, record the discrepancy... if resolving the discrepancy requires governance judgment, enter WAITING_FOR_COUNCIL"), this is recorded rather than silently resolved in either direction. **This session will continue to surface genuine blockers directly to the person operating this Claude Code session rather than treating an unavailable/self-invoked Council channel as the only valid recipient** — see Open Questions below.
- **Date:** 2026-09-10
- **Council authority status:** Council channel (`codex exec -m gpt-6-astra`) is credit-exhausted as of this session per prior HANDOVER.md record (checked twice in SS101); not re-checked yet this session.

## Canonical working tree

- **Absolute path:** `C:\Users\DELL\Downloads\jarvis-h0`
- **Branch:** `master`
- **Starting commit (HEAD):** `edd27fcd74dcdd505fef33ae5bcaaf60b64b11ab`
- **`git status` at campaign start:** clean (no tracked-file changes); pre-existing untracked clutter only (`.pytest_tmp_*` directories, `.worktrees/`, `codex/` — all predate this campaign, not created by it)
- **Alternate worktrees present (read-only evidence, not remediation targets unless separately authorized):**
  - `.worktrees/b2-implementation` @ `3980783` [b2-implementation-worktree]
  - `.worktrees/b2-tool-registry` @ `3e4ba48` [b2-tool-registry-worktree]
  - `.worktrees/c4-disagree-loudly` @ `d1088ba` [c4-disagree-loudly-worktree]
  - `.worktrees/c4-implementation` @ `359dce5` [c4-implementation-worktree]
  - `.worktrees/cr013-event-ingress` @ `805a20a`
  - `.worktrees/cr013-event-instance` @ `7db5fea`
  - `.worktrees/cr014-resource-kind-enforcement` @ `ef46ba7`
  - `.worktrees/cr014-taxonomy-content` @ `ef46ba7`
  - `.worktrees/cr015-observation-sources` @ `ac81900`
  - `.worktrees/historical-decisions` @ `1fe16d2`
  - `.worktrees/reflection-tier-fix` @ `359dce5`
  - `..\jarvis-h0-worktree-concurrency` @ `075ad0a` [concurrency-recovery-worktree] (sibling directory, outside repo root)
  - All remediation edits will target the canonical tree above only. None of these alternates will be modified or deleted by this campaign.

## Baseline test results (pre-remediation, hermetic default run: `pytest -q`)

- **Result:** `5 failed, 1213 passed, 2 skipped, 5 deselected, 2 warnings in 316.30s`
- **Pre-existing failures (NOT regressions — do not treat any of these as caused by this campaign):**
  1. `capabilities/tests/test_demo_harness.py::test_autonomous_project_composition_stops_at_the_failing_step`
  2. `capabilities/tests/test_demo_harness.py::test_schedule_task_step_produces_real_authorization_and_audit_rows`
  3. `capabilities/tests/test_reflection.py::test_reflection_loop_produces_real_measured_lift`
  4. `capabilities/tests/test_reflection.py::test_larger_sample_reaches_active_promotion`
  5. `capabilities/tests/test_reflection_integration_evidence.py::test_promoted_reflection_state_does_not_reach_subsequent_execution`
  - Root cause confirmed by direct traceback read: `core/mission_runner.py:481`'s `MalformedStep` — the new B-2 registry tier cross-check correctly rejects `run_python` steps that self-declare `risk_tier=1` when `core/tool_registry.py` independently records tier 3 (`capabilities/local_dispatcher.py` DECISION_RECORD F-C2-3). This is `capabilities/reflection.py`'s known mistier bug (F-013 in FINDINGS.md) now surfacing as loud, fail-closed test failures rather than a silent wrong-tier execution — exactly as SS101 previously described. **Out of Tranche 1 scope** (Campaign Order §14 lists it as a finding to preserve, not a T1 target).
- **Deselected (5):** `@pytest.mark.live` tests, excluded by default `addopts` — not run, not evidence either way for anything in this ledger.
- Full raw output preserved at: `C:\Users\DELL\AppData\Local\Temp\claude\C--Users-DELL-Downloads-jarvis-h0\81d8bc23-a682-4f67-9c02-db1e0ed619de\tasks\bigqiboem.output` (session-local, not part of the repo).

## G0/G1 convention (as discovered, not invented)

Confirmed by inspecting `campaigns/*/`:

- Design docs: `G0-design.md` (sometimes versioned: `G0-design-v2.md`, `G0-design-v3.md`, or scoped: `G0-execution-ownership.md`)
- Review docs: `G1-review.md` (sometimes versioned/scoped similarly: `G1-review-v2.md`, `G1-review-checker-implementation.md`)
- Human-Principal-authored decision records use a distinct, explicitly-named pattern: `HUMAN-PRINCIPAL-DEC-N.md` (see `campaigns/B2-tool-registry/HUMAN-PRINCIPAL-DEC-1.md`) — deliberately renamed away from a `*-DEC-*` pattern that could be confused with genuine Council-ruling records, per that file's own "Naming note".
- Genuine Council rulings (where they exist) are recorded elsewhere as `CR-NNN-DEC-1.md`-style records (referenced by `HUMAN-PRINCIPAL-DEC-1.md` but not located under `campaigns/` in this repo layout — likely under a `.campaign/decisions/` path per that file's own references; not independently re-verified this session, flagged as a follow-up).
- **Known gap (F-026):** `B2-tool-registry` and `C4-disagree-loudly` — the two campaigns most relevant to this tranche's F-001/F-002/F-005 — have **no `G1-review*.md` file** despite both having merged, production-affecting implementations. This session's own T1 clusters will follow the discovered convention (`campaigns/<tranche-dir>/G0-design.md` + `G1-review.md`) rather than inventing a new one, and will not silently paper over the pre-existing B2/C4 gap (recorded in FINDINGS.md as F-026, out of Tranche 1 scope to backfill, but named here for visibility).
- This campaign will use `campaigns/T1-remediation/` as its G0/G1 location, created fresh (does not yet exist).

## Findings currently in scope (Tranche 1)

F-001, F-002 (hardening/testing only, not activation), F-003, F-004, F-005, F-006, F-007. Full detail in `FINDINGS.md`.

## Findings explicitly out of scope

F-008 through F-033 (interpreter-trace, DNS-rebinding/SSRF, cross_device_sync exposure, decision-ledger durability, objection deep-hardening beyond internal correctness, AuthorityEnvelope mutability, AutonomyDial boolean, campaign-state schema atomicity, Windows/Linux parity gaps beyond what T1-D's real-OS-evidence rule forces, G0/G1 backfill for B2/C4, capability H0-bypass disclosure, etc.). Full list in `FINDINGS.md`.

## Completed work

- Canonical tree identified and recorded.
- Baseline test run executed and recorded (pre-existing failures distinguished from regressions).
- `campaigns/` directory structure inspected; G0/G1 convention discovered (not invented).
- `security/scope_guard.py`, `core/bootstrap.py`, `core/audit_log.py`, `core/safety.py` re-read directly this session to re-verify F-001, F-003, F-005, F-006, F-007 against current source (not merely carried forward from SS101 prose).
- `FINDINGS.md` created with all P0 findings re-verified and all preserved findings carried forward with honest evidence-state labeling.
- `campaigns/B2-tool-registry/HUMAN-PRINCIPAL-DEC-1.md` read in full — confirms the Human-Principal-is-root-authority convention and surfaces the Campaign Order §1 discrepancy recorded above.

## Pending work (this checkpoint)

Per Campaign Order §30: state establishment is now complete. **No production code has been modified.** Awaiting go-ahead to begin T1-A commit (this state-establishment work itself) before proceeding to T1-B/T1-C/T1-D/T1-E, per the order's own gate ("Only after this checkpoint may implementation begin").

## Blocked work

None yet blocking within Tranche 1's declared scope. Two items are noted as requiring a real decision before they can be marked otherwise:

- F-002 production activation: `WAITING_FOR_COUNCIL` (explicitly deferred by the Campaign Order itself — not attempting).
- The §1 authority-model discrepancy itself: recorded, not resolved. See "Open Questions."

## Matters awaiting Council / awaiting the session operator

- Whether C-4 (`ObjectionLog`) should ever be activated in production — explicitly out of Tranche 1 regardless.
- Whether Council (`codex exec -m gpt-6-astra`) credits have been refilled — not yet re-checked this session.
- **The §1 authority-model conflict** — this state-establishment work proceeded on the basis that the session operator (the person directly instructing this Claude Code session) retains real authority to confirm or redirect Tranche 1's execution plan, consistent with the repository's own committed `HUMAN-PRINCIPAL-DEC-1.md` precedent, notwithstanding the Campaign Order's own §1 text. Flagged for explicit confirmation before implementation begins.

## Independent-review status

None yet — no implementation has occurred. `REVIEW_INDEX.md` not yet created (will be created alongside the first reviewable cluster, T1-C, per Campaign Order §20).

## Last completed checkpoint

State establishment (Campaign Order §30, steps 1-9) complete as of this entry. Step 10 ("report the resulting execution plan") is being delivered directly to the session operator in this same turn.

## Next exact resumable action

If resumed from disk with no conversation history: read this file and `FINDINGS.md` in full, confirm `git rev-parse HEAD` still matches the "Starting commit" above (if not, treat prior progress as unverified and re-baseline), then proceed to **T1-A**: commit `FINDINGS.md` + `REMEDIATION_STATE.md` (this state-establishment work) as its own isolated commit, create `campaigns/T1-remediation/G0-design.md` describing the T1-B/T1-C/T1-D architecture before writing any implementation code, and only then begin T1-B.
