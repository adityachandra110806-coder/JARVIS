# Retrospective evidence record for six v1.5-era topics (A-5)

Corrected 2026-11-28 per owner decision F8 (merge with corrections). Decided by: Aditya (owner), 2026-11-28. Second-person check: pending (Javed).

**Original retrospective recording date:** 2026-09-08. **Evidence checked against:** `87aaf21`. F8 covers this documentation record. The original decisions, decision dates, approvers, and rationales remain open as stated below.

## Background

The 2026-08-13 audit lists six topics under finding A-5, concerning missing v1.5 entries in the Part 7 Decisions Log. The sections below record the implementation or practice evidenced in the repository. Citation paths are relative to the repository root, and line numbers refer to the pinned commit. (`02-DOCUMENTATION/03-governance/NOT_DONE_YET.md:3,183–192`)

---

## 1. SQLite persistence

**Evidence:** The audit log, decision ledger, and campaign state each open SQLite connections via `sqlite3` and enable write-ahead logging (WAL). The standing guidance describes SQLite databases and scopes “standard library only” to the H0 kernel. It lists third-party dependencies for the capabilities layer. The August audit’s G-1 compares SQLite with the specification’s PostgreSQL requirements. `CLAUDE.md` lists that deviation as unverified. (`01-CORE-ENGINE/core/audit_log.py:174–177`, `01-CORE-ENGINE/core/decision_ledger.py:133–135`, `01-CORE-ENGINE/core/campaign_state.py:119–121`, `CLAUDE.md:9,122,139`, `02-DOCUMENTATION/03-governance/NOT_DONE_YET.md:496–504`)

**OPEN:** The original persistence decision, its date, approver, and rationale for choosing SQLite, and reconciliation with the specification.

---

## 2. Ollama and generic JSON-HTTP adapters

**Evidence:** `prompt_fingerprint()` accepts a provider name, and its unit test supplies `ollama` as a provider value. The breaker tests also use that value as a label. These tests exercise prompt fingerprinting and label selection. (`01-CORE-ENGINE/core/plan_safety.py:236–244,276–277`, `01-CORE-ENGINE/tests/test_patch.py:551–568`)

**OPEN:** Whether Ollama and generic JSON-HTTP were implemented or selected as the two adapters, including any live adapter or transport wiring. The original adapter decision, its date, approver, and rationale are open.

---

## 3. Deterministic planner default or fallback

**Evidence:** `PlannerBreaker.provider_for()` selects the configured label while closed and defaults to the `deterministic` label while open. A unit test exercises the transition after rejects and the return to the configured label after cooldown. A search of tracked Python at the pinned commit found references to `PlannerBreaker`, `provider_for`, and `prompt_fingerprint` only in the helper module and its tests. Separately, the coordinator calls A2’s `run_planning_cycle()`, which invokes the deterministic `propose_plan()`. The September session’s follow-up describes the two mechanisms as structurally separate. (`01-CORE-ENGINE/core/plan_safety.py:248–277`, `01-CORE-ENGINE/tests/test_patch.py:558–568`, `01-CORE-ENGINE/core/coordinator.py:288–302`, `01-CORE-ENGINE/core/planner.py:176–181,399–408`, `02-DOCUMENTATION/04-reports-and-reviews/HANDOVER.md:10307–10315`)

**OPEN:** Live breaker fallback wiring and any runtime linkage from the breaker’s label to A2. The original decision to make deterministic planning the permanent default or fallback, its date, approver, and rationale are open.

---

## 4. Default-empty recovery authorization

**Evidence:** The operative bootstrap path populates `RecoveryAuthorizer.pre_authorized` from `JARVIS_AUTORECOVER_SERVICES`, with an empty set when the variable is unset or empty. `RecoveryAuthorizer.from_config()` can load service mappings with explicit `auto_recover: true`. It has no production caller, and the pinned tree contains no `configs/services.yaml`. The C-3 source string identifies itself as a **proposed** Part 7 entry and describes a config-based Tier 2 exception. (`01-CORE-ENGINE/core/bootstrap.py:76–84`, `01-CORE-ENGINE/core/recovery_authorization.py:109–128,262–280`, `CLAUDE.md:74`)

**OPEN:** The original decision about a declarative service registry as the scope boundary, its date, approver, and rationale.

---

## 5. Bounded recovery retries

**Evidence:** `RecoveryGuard` uses a `GuardPolicy` with `max_attempts_per_window = 3` by default over a one-hour rolling window. It refuses recovery at the cap and also implements a `CLOSED → OPEN → HALF_OPEN` circuit breaker. The authorizer’s separate `BlastRadius` policy has its own defaults, including two distinct services and four total recoveries per hour. (`01-CORE-ENGINE/infrastructure/guards.py:154–166,248–255,278–293,313–324`, `01-CORE-ENGINE/core/recovery_authorization.py:86–99`, `01-CORE-ENGINE/core/bootstrap.py:76–84`)

**OPEN:** Which mechanism the August audit meant by “bounded-retry model,” and the original decision, its date, approver, and rationale.

---

## 6. Environmental test failure baseline

**Evidence:** The handover for 2026-08-16 and 2026-08-19 records `test_symlink_escape_is_blocked` failing on Windows with `WinError 1314` as a known environmental failure due to symlink privileges. The 2026-08-20 entry again reports one known environmental failure with the same cause. At the pinned commit, the test skips if symlink creation raises `OSError`. When symlink creation succeeds, the test expects `ScopeViolation` on the escape path. (`02-DOCUMENTATION/04-reports-and-reviews/HANDOVER.md:698,730–736,2075,2212–2219,2581,2772–2777`, `01-CORE-ENGINE/tests/test_h0.py:503–511`)

**OPEN:** Whether a permanent waiver or baseline policy was adopted, its date, approver, and rationale. The cited runs establish the practice for those sessions. Reruns in every session remain unverified.

---

## Summary

| # | Item | Disposition as of 2026-11-28 |
|---|---|---|
| 1 | SQLite persistence | Record SQLite with WAL in the cited modules. Original choice and specification reconciliation OPEN. |
| 2 | Ollama and generic JSON-HTTP adapters | Record `ollama` as a test value. Adapter pair and original selection OPEN. |
| 3 | Deterministic planner default or fallback | Record tested breaker label selection and the separate A2 deterministic planner call path. Live fallback, runtime linkage, and permanent policy OPEN. |
| 4 | Default-empty recovery authorization | Record operative environment-variable pre-authorization, the unwired config loader, and the proposed C-3 entry. Original registry decision OPEN. |
| 5 | Bounded recovery retries | Record the rolling attempt cap, the guard’s breaker, and the distinct authorizer limits. Original model and its intended scope OPEN. |
| 6 | Environmental test failure baseline | Record the dated Windows baseline reports and the current conditional skip. Permanent waiver and universal rerun practice OPEN. |

## Review history and provenance

**2026-09-08:** The session record attributes the original retrospective’s evidence and uncertainty conditions to the session-scoped Council ruling `CR-24-A7D9`. Its underlying provenance was outside the repository check. The session record reports that the initial Fablefy review failed after the draft missed the helper and tests for items 2 and 3. It records subsequent corrections, two further review rounds, closure of the last wording finding, and a document-only merge at `2a6bdf2`. The merged text retained stale draft and review-status wording. The original wording remains in Git history at the evidence pin. (`02-DOCUMENTATION/04-reports-and-reviews/HANDOVER.md:10272–10299`)

**2026-11-28:** F8 corrects the evidence and dispositions above. The historical gaps remain open for the Human Principal. The second-person check of these corrections is pending.
