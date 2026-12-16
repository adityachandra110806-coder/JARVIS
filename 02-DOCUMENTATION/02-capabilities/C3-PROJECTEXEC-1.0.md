# Certification Contract C3-PROJECTEXEC-1.0

> **SUPERSEDED as a statement of current status (banner added 2026-12-15, JV-MNT-614 stale-document rule).** This document is a historical record of its own date. What it says exists, is open, is verified or is not built may no longer be true. For current status read [`CURRENT-STATUS-2026-12-15.md`](../../CURRENT-STATUS-2026-12-15.md). The scope of this banner is current-status claims only; the text below is unchanged and stays the record of what was written at the time.

**Capability:** #3 — Autonomous project execution (Tier-1 product list)
**Contract ID:** `C3-PROJECTEXEC-1.0`
**Status:** DRAFT CONTRACT — not yet evaluated, not yet certified.
**Author/session:** Claude, 2026-08-22 (same session as `C2-CODEEXEC-1.0.md`).
**Depends on:** `C2-CODEEXEC-1.0.md` for the `run_python` action's own
contract (this capability's demo plan uses `run_python` as one step; that
action's findings, including the open F-C2-3 risk-tier question, apply
identically here and are not re-derived).

---

## 0. What this contract is actually certifying

**A single mechanism: `core.mission_runner.MissionRunner.run()` executing a
plan-safety-validated, hand-authored, multi-step DAG** through the full real
gate sequence (kill switch → recovery authorization → autonomy → scope →
approval → recovery guard → post-approval re-check → idempotency → intent →
authorization → dispatch → outcome), dispatched via `LocalDispatcher`.

Per doctrine §6's mandatory #3 separation into (A) explicit structured plan
execution, (B) planner-generated plan execution, (C) adaptive autonomous
project execution — **this contract covers (A) only.** (B) and (C) have
**zero implementation**: no planner exists anywhere in this repository
(`CLAUDE.md`'s own stated gap), so nothing generates a plan for
`MissionRunner` to run; every plan ever executed, in every session, has been
written by a human or a test/demo author at edit time.

**Precise contract name:** *gated execution of a pre-declared, statically
validated multi-step plan through the real safety-gate sequence.* Not
"autonomous" in the sense of self-directed goal pursuit — the word in the
capability's product name is not evidenced by anything this contract can
certify.

## 1. Interface, as implemented

`MissionRunner(rt, mission_id, dispatcher, ledger=..., actor=...).run(steps)`
where `steps` is a `Sequence[Step]` (`TypedDict`-shaped mapping: `action`,
`args`, `risk_tier`, `description`, `side_effect_free`, optional
`write_paths`, optional `on_failure`), pre-validated by
`core.plan_safety.validate_plan_graph(steps, budget=PlanBudget())` — proves
DAG acyclicity, bounded depth (max 15), max 25 steps, max 3 high-risk steps
(`core/plan_safety.py`, per `CLAUDE.md`).

Real demo composition (`capabilities/demo_harness.py:152-188`,
`demo_autonomous_project`): three steps in one `run()` call —
`write_file` (create `report.txt`) → `run_python` (count lines) →
`read_file` (read result back) — all `risk_tier: 1`, executed in graph
order, asserted `dispatched` for all three.

## 2. Dimension-by-dimension evaluation

| # | Dimension | Requirement | Evidence | Level | Citation | Gap |
|---|---|---|---|---|---|---|
| 1 | Contract | Precise, bounded scope | This document | — | this file | First written this session |
| 2 | Real execution | Real 3-step DAG through real, unmodified `MissionRunner.run()` | `demo_autonomous_project` — real gate sequence, real `IdempotencyLedger`, real `AuditLog` | E3 (Windows, advisory H0) | `demo_harness.py:152-188` | Same environment gap as C2: `capabilities/` was never deployed to the hardened Linux host (`CAMPAIGN_REPORT_SESSION_2026-08-22.md` §E, NOT IN SCOPE) — the underlying `MissionRunner` gate *mechanism* is independently confirmed OS-enforced (354/0 core suite on `jarvis`), but this specific #3 composition was not itself run there. |
| 3 | Negative testing | Plan-safety rejects malformed/unsafe plans | `core/plan_safety.py`'s own test suite (`tests/test_plan_safety.py`, not part of this session's changes) covers acyclicity, depth, step-count, high-risk-count violations | E2 (pre-existing, unmodified) | `core/plan_safety.py` | Not re-verified this session; inherited, not this capability's own new evidence |
| 4 | Adversarial testing | Independent reviewer attempted to break composition | None specific to this 3-step composition. Council/Fable's 2026-08-22 review targeted `LocalDispatcher`'s individual actions and `demo_harness.py`'s cleanup/tier-declaration bugs, not this plan's DAG-level behavior | E1 | `CAMPAIGN_REPORT_SESSION_2026-08-22.md` | No test deliberately fails the middle step to observe DAG-level stop-vs-continue behavior for *this* composition specifically (see dimension 5) |
| 5 | Failure handling | Defined behavior when one step in a multi-step plan fails | `MissionRunner.run()`'s documented default: **a failed/refused step stops that path rather than continuing to the next index** (`core/mission_runner.py:756-761`). **Now demonstrated for this exact composition (F-C3-1, CLOSED this session):** `test_autonomous_project_composition_stops_at_the_failing_step` (`capabilities/tests/test_demo_harness.py`) runs the real write_file→run_python→read_file shape with the middle step deliberately raising, and confirms `read_file` is never dispatched (`report.outcomes` has length 2, not 3) | E3 | `core/mission_runner.py:756-761`; `test_demo_harness.py` | Closed. |
| 6 | Recovery | Resume/retry/reconcile/compensate/abort semantics | `IdempotencyLedger` (frozen, M1/M1b) governs at the step level, unmodified. `run_project()` in `demo_harness.py:76-106` constructs a fresh ledger per call — the demo itself has never been re-run against a crashed/partial prior ledger state to observe reconciliation | E1–E2 | `core/idempotency.py` | Same as C2 dimension 6: inherited generic semantics, not independently exercised against this composition's specific crash-recovery shape |
| 7 | Replay/duplicate semantics | Explicit semantic for re-running the same plan/mission_id | `IdempotencyLedger.begin()` upsert semantics (frozen M1) govern step-level replay | E2 (inherited) | `core/idempotency.py` | Plan-level (not step-level) replay — "what happens if the whole 3-step mission is submitted twice with the same `mission_id`" — not specifically tested for this composition |
| 8 | State | Owner of persisted state | Mission state = `MissionRunner`/`IdempotencyLedger`; capability-local state = none (LocalDispatcher's actions are stateless per-call, except `memory_write`/`memory_read`, unused in this composition) | E2 | `core/mission_runner.py`, `core/idempotency.py` | No conflict found; ownership matches doctrine §13's required separation |
| 9 | Authorization | Step-level tier matches genuine risk | All three demo steps declared `risk_tier: 1`. `write_file`/`read_file` at Tier 1 is plausible (bounded, confined, reversible). **The middle step is `run_python`, inheriting F-C2-3 from `C2-CODEEXEC-1.0.md`, unresolved** — this composition's own correctness is gated on the same open question, not a new one | E1 for the `run_python` step specifically | `demo_harness.py:184-219` | **HUMAN_DECISION_REQUIRED — same instance as F-C2-3, not a separate finding.** A 2026-08-23 attempt to resolve this (Tier 3, real approver) was reverted the same day after a TRUTH-FIRST-ADDENDUM review found it did not meet this repository's own bar for a Tier decision (see C2-CODEEXEC-1.0.md §5's REVERTED note). |
| 10 | Audit | Complete, tamper-evident record | `AuditLog` (frozen, hash-chained) records all three steps' INTENT→AUTHORIZATION→APPROVAL→OUTCOME phases, unmodified | E2 (inherited) | `core/audit_log.py` | Same bound as C2 dimension 10: captures step declarations and outcomes, not what `run_python`'s executed code actually touched |
| 11 | Observability | Can actual multi-step behavior be established after the fact | `report.outcomes` (per-step status/error/result) plus `report.statuses()` — real, printed by `_print_report` in the demo | E2 | `demo_harness.py:109-117` | No aggregate mission-level trace beyond per-step outcomes; no timing/duration data captured |
| 12 | Resource/boundary | Limits on the composition as a whole | `PlanBudget()` bounds step count (25), depth (15), high-risk-step count (3) at the plan-safety layer (pre-existing, unmodified) | E2 (inherited) | `core/plan_safety.py` | No wall-clock budget for the *whole mission* (only per-step, via each action's own `timeout_seconds`) — a maximally-sized 25-step plan's total runtime is unbounded in aggregate |
| 13 | Independent verification | External check beyond self-report | None specific to this composition — no external process cross-checked the demo's `report.txt` content or line count independently of the same Python process that wrote and read it | E1 | — | Weaker than C2's independent-verification evidence (which had Council's own external reproduction); this composition has none |
| 14 | Mutation testing | Removing the gate sequence breaks certification tests | Not performed this session for this composition specifically. `MissionRunner`'s gate sequence has its own general test coverage (`tests/test_mission_runner.py`), unmodified and not re-verified via mutation here | E0 for this composition | — | Not attempted |
| 15 | Evidence provenance | Contract ID/version, code revision, environment, timestamps | This document, §3 below | E2 | this file | — |
| 16 | Certification freshness | Prior evidence validity after code changes | `demo_harness.py`/`core/mission_runner.py`/`core/plan_safety.py` — the first two are in this session's uncommitted diff (demo_harness modified for the F-C2 fixes' sibling file, not this composition's own logic), the third untouched | E1 | `git status` | Same manual-only freshness tracking as C2 |

## 3. Evidence provenance

- **Contract ID/version:** `C3-PROJECTEXEC-1.0` (first version)
- **Code revision:** `HEAD=cb6261d` + uncommitted working tree, unchanged
  since `C2-CODEEXEC-1.0.md`'s provenance section
- **Environment:** Windows dev host, advisory H0 enforcement only, this
  session. Hermetic suite: 496 passed, 1 known pre-existing failure, 1
  skipped, 3 deselected (after this session's F-C2-1/F-C2-2 fixes)
- **Exact command:** `python -m capabilities.demo_harness` →
  `demo_autonomous_project(rt)`
- **Timestamp:** 2026-08-22

## 4. Findings

- **Inherited, not re-derived: F-C2-3** (`run_python` risk-tier question) —
  applies identically to this composition's middle step.
  HUMAN_DECISION_REQUIRED (isolated per the operator's execution-control
  addendum — not re-litigated, not resolved, does not block other
  independent work), tracked once in `C2-CODEEXEC-1.0.md`. A 2026-08-23
  attempt to resolve it (`risk_tier: 3` + a real `Approver` threaded
  through `run_project()`) was reverted the SAME DAY after a TRUTH-FIRST /
  ANTI-GREEN INTEGRITY ADDENDUM review: the resolution relied on
  `CLAUDE.md`'s undefined "critical" catch-all, and this repository's own
  audit trail (`VERIFICATION.md` Defect 8, `NOT_DONE_YET.md` C-3)
  explicitly documents that an un-derivable, implementer-inferred Tier
  reclassification — in either direction — is a violation pattern here,
  not merely a style preference. `demo_autonomous_project`'s middle step
  is back at `risk_tier: 1`, matching the other two steps; the composition
  runs fully unattended again, exactly as it did before this session
  touched it. Status quo ante.
- **F-C3-1 — FIXED this session.** No test demonstrated the documented
  fail-stop behavior against this specific 3-step composition.
  `test_autonomous_project_composition_stops_at_the_failing_step` added
  (`capabilities/tests/test_demo_harness.py`); full hermetic suite re-run:
  504 passed, same 1 known pre-existing failure, zero regressions.

## 5. Proposed classification (PROPOSAL ONLY)

- **Structured plan execution (A):** evidence supports approximately **E2–E3**
  (real execution, generic-but-unverified-at-this-composition failure
  handling, no independent verification, no mutation testing). **Not
  GREEN.**
- **Planner-generated (B) / adaptive autonomous (C):** no evidence;
  correctly out of scope, not scored.
- **Recommended terminal disposition today:** not GREEN. Blocked from
  advancing on the same F-C2-3 authorization question as C2, plus its own
  narrower F-C3-1 evidence gap.
- **Integration/autonomy status:** unchanged from `SESSION_HANDOFF_2026-08-22.md`
  — zero production callers, autonomy-ineligible (no planner exists).

## 6. Next steps (not authorized by this document)

1. F-C2-3 resolution (tracked once, governs both C2 and C3).
2. If directed: add a deliberate-mid-plan-failure test for this composition
   (F-C3-1) as ordinary engineering.
3. Write `C5-FS-1.0` next (Wave 1 order).
