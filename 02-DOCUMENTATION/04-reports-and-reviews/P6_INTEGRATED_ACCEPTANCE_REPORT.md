# P6 — Integrated Acceptance & Final A5 Readiness Report

**Status: acceptance/evidence report only. This is not a certification.** Per the JARVIS P6 —
Integrated Acceptance & Final A5 Readiness Campaign Order, this document does not, and could not,
declare A5 certified, JARVIS autonomous, production-ready, safe-for-autonomous-production, or
H0/A5 GREEN. Council alone determines whether this evidence is sufficient.

## 1. Executive summary

A5's individually-authorized findings (F-041, F-042, F-043, F-044) are closed, and F-046's
repository-only remedy is Council-accepted. This report asked a different question than any of
those individual closures answered: **does the system behave correctly when the pieces operate
together, and how much of that claim can actually be demonstrated in this environment?**

Findings, in brief:

- **Every individual A0-A5 durable-state layer has genuine crash/concurrency proof** (real
  subprocess kills or real multi-process races), with one significant exception found this pass:
  `KillSwitch` itself — the single most safety-critical durable-state claim in the repository —
  has only a same-process restart-persistence test, not a real one (new finding **F-047**).
- **The A5 continuous-cycle driver has zero production callers anywhere in the tracked tree.**
  This is not a defect — it is the deliberate, disclosed, "PARTIALLY AUTHORIZED — §6 ONLY" state
  `CLAUDE.md` already states — but this pass independently re-confirmed it by direct grep rather
  than trusting the documentation claim.
- **No test in this checkout exercises A5's step-walk dispatching a real recovery (service-bearing)
  step** — a sharper, pinned-down instance of the already-known "Layer 6" gap (new finding
  **F-048**).
- **Two Authority-category properties carry real, disclosed, unresolved gaps** that materially
  qualify any "authority is enforced" claim: F-019 (`AuthorityEnvelope`'s immutability is
  type-level for its declared fields, but nothing stops a caller from substituting a mutable `list`
  where a `FrozenSet` is expected) and, more significantly, **F-020 (`AutonomyDial`'s
  `operator=True` is a plain, unauthenticated boolean — there is no cryptographic, token-based, or
  external identity check gating who can raise autonomy)**. Neither is new to this session, but
  P6 is the first pass to state plainly that these sit inside the Authority category's own claimed
  guarantees, not adjacent to them.
- **This report went through one adversarial-review round and was corrected as a result.** The
  reviewer found a citation error, an overclaimed evidence-strength label, and — most importantly —
  constructed a plausible (though gated, not demonstrated) compositional risk from combining F-020
  with F-048: an unauthenticated dial-raise combined with the untested recovery-dispatch seam,
  mediated through a coordinator handoff-read function that explicitly documents performing no
  authorization check itself. Recorded as **new finding F-049**, requiring its own Council scoping
  ruling before any remediation (not just implementation authorization), since the F-020 half is an
  authentication-architecture question. See §4.1 for the full chain and its caveats.
- **Every live-host-dependent claim (real systemd/polkit behavior, real UID/GID enforcement, real
  Codex subprocess dispatch, real `ufw` network rules, real reconciliation-sweep timer firing) is
  environment-blocked, not failing** — no live JARVIS deployment host exists anywhere accessible
  to this repository or session.
- **No fixes were made during this pass.** Two new findings (F-047, F-048) were recorded, not
  repaired, per the campaign order's own instruction.

## 2. Canonical baseline

- **Working tree:** `C:\Users\<user>\Downloads\jarvis-h0` (confirmed via `pwd`).
- **Branch:** `master`.
- **HEAD:** `a1328aa69b77dfec85925aae2a59157b80c647c7` ("HANDOVER.md/FINDINGS.md: SS147 -- F-041
  CLOSED") — unchanged for this entire session; nothing has been committed.
- **Tracked-file working-tree state at P6 start:** `FINDINGS.md`, `HANDOVER.md`,
  `HARDWARE_RUNBOOK.md`, `REMEDIATION_STATE.md` (all documentation), `core/executor.py` (F-042's
  17-line additive change), `tests/test_a5_gate.py` (F-044's additive test) — all already
  Council-reviewed and closed/accepted before P6 began. No discrepancy found between this state and
  what `HANDOVER.md` SS148-150 / `FINDINGS.md` claim.
- **Authoritative documents read for this reconciliation:** `HANDOVER.md` (SS128, SS130-131,
  SS135-150), `FINDINGS.md` (full), `REMEDIATION_STATE.md` (full), `A5_CONTRACT.md` (cited
  sections), `CLAUDE.md`, `campaigns/A5-advancement/A5_READINESS_REVIEW.md`,
  `campaigns/A5-advancement/G0-design-F041.md`/`F042.md`/`F044.md`,
  `campaigns/H0-recovery-privilege/G0-systemctl-privilege-F046.md`.
- No production code was modified during state reconstruction, per the campaign order's own
  requirement.

## 3. A5 acceptance matrix

Classification legend (per campaign order §5 — never upgraded merely because source exists, unit
tests pass, or a simulation passes):
**IMPLEMENTED-NOT-INTEGRATED** · **INTEGRATED-LOCALLY-VERIFIED** · **RUNTIME-VERIFIED** ·
**DEPLOYMENT-VERIFIED** · **BLOCKED-INFRASTRUCTURE** · **NOT-IMPLEMENTED** ·
**WAITING-FOR-COUNCIL** · **WAITING-FOR-INDEPENDENT-REVIEW**

### Authority

| Property | Location | Disposition | Evidence limitation |
|---|---|---|---|
| `AuthorityEnvelope` immutability | `core/planner.py:64-80` | INTEGRATED-LOCALLY-VERIFIED | F-019 open: no `__post_init__` field-type validation — a caller could substitute a mutable `list` where a `FrozenSet` is typed. Frozen-dataclass proof (`tests/test_a2_bounded_planning.py:366`) holds only for correctly-typed construction. |
| Operator authentication (`AutonomyDial.set_level(operator=)`) | `core/autonomy.py:102-131` | INTEGRATED-LOCALLY-VERIFIED (asymmetry), **NOT-IMPLEMENTED (authentication)** | F-020 open: `operator` is an unauthenticated boolean, not an identity check. Real asymmetry (`tests/test_h0.py:319-337`) proves the *raise-vs-lower* logic, not *who* may set the flag. |
| Approval gates / content binding | `core/mission_runner.py:369-427,960-1183`; `core/route_entrypoint.py:208-294` | INTEGRATED-LOCALLY-VERIFIED | Real tests for binding, post-approval recheck, and "reached exactly once" (`tests/test_mission_runner.py:536,750,1147-1213`). No live multi-process approval flow exercised (single-process test harness throughout). |
| `AutonomyDial` asymmetric permission (raise vs. lower) | `core/autonomy.py:102-142` | INTEGRATED-LOCALLY-VERIFIED | `tests/test_h0.py:319-342` — solid, no gap found. |
| `ScopeGuard` three-layer containment | `security/scope_guard.py:26-292` | INTEGRATED-LOCALLY-VERIFIED (Layers 1-2); advisory-by-design (Layer 3) | F-017 open: Windows dev environment cannot exercise real Unix permission semantics; `enforcement_report()["os_enforced"]==True` achieved only via monkeypatch in this checkout's own tests. Real OS enforcement against the hardened `jarvis` account was independently verified once, in an earlier session (2026-08-22, per project memory) — not re-confirmed this pass. |
| `PlanSafety` graph-shape enforcement + `mission_runner.validate_step()` field enforcement | `core/plan_safety.py:44-160`; `core/mission_runner.py:438-544` | INTEGRATED-LOCALLY-VERIFIED | F-025 (no `__post_init__` on `RenderedLesson`; `high_risk_actions` defaulting to `()` would be a silent no-op if activated) and F-038 (`plan_safety.py` itself absent from `ScopeGuard`'s own protected-file list) both open, disclosed, non-blocking. |
| `MissionRunner` gate ordering (the full 1-through-7 sequence) | `core/mission_runner.py:822-1354` | RUNTIME-VERIFIED for ordering-sensitive races (`tests/test_mission_runner.py:536,750,1147-1213,1715,1864`) | F-029 open (minor, untested exception-handler asymmetry between the first and post-approval kill-switch check — low severity, non-exploitable per its own disclosure). |

### Safety

| Property | Location | Disposition | Evidence limitation |
|---|---|---|---|
| KillSwitch three OR-ed halt sources | `core/safety.py` | RUNTIME-VERIFIED per-source (`tests/test_h0.py:55,65,83`) | — |
| KillSwitch restart persistence | `core/safety.py` | **INTEGRATED-LOCALLY-VERIFIED only — NOT RUNTIME-VERIFIED (new finding F-047)** | `test_trip_persists_and_halts` is same-process object recreation, not a real subprocess kill — unlike every other A0-A5 durable-state layer checked this pass. |
| Fail-closed on read/permission error (KillSwitch) | `core/safety.py:131-152` | **INTEGRATED-LOCALLY-VERIFIED** (corrected from RUNTIME-VERIFIED, adversarial review) | **Correction (2026-09-16):** `tests/test_h0.py:103`'s test raises `PermissionError` via a **monkeypatched `os.stat`**, proving the exception-handling branch itself works — not real OS-level filesystem permission enforcement. This was originally overclaimed as RUNTIME-VERIFIED; downgraded to reflect that this is real code-logic verification under an injected error, not a demonstrated real-permission-denial scenario. Only KillSwitch independently re-confirmed this pass; the other four H0 gates' fail-closed behavior was not independently re-verified in this P6 pass. |
| Halt propagation mid-mission (MissionRunner's own multi-step `run()`) | `core/mission_runner.py` | RUNTIME-VERIFIED (`tests/test_mission_runner.py:164`) | Exercises `run([step1,step2,step3])` in one call — a different code shape than A5's actual per-step-call production path (see next row). |
| Halt propagation mid-mission (A5 continuous-cycle's actual per-step-call shape) | `core/continuous_cycle.py` | INTEGRATED-LOCALLY-VERIFIED (inferred from gate contract) — **not directly tested** | `test_system_halted_mid_mission_propagates_uncaught` trips the switch *before* entering the step-walk, not between two dispatched steps — confirmed by direct re-read to still be true, matching Council's own SS128(a) finding. No test injects a halt between two separate `run_one_step()` calls. |
| Recovery circuit breaker (CLOSED/OPEN/HALF_OPEN) | `infrastructure/guards.py:56-320` | INTEGRATED-LOCALLY-VERIFIED | Transition-level test depth not independently re-verified this pass (test files confirmed present: `tests/test_mission_runner.py`, `tests/test_a4_recovery_integration.py`, `tests/test_patch.py`). |
| Blast-radius (WIDTH/DEPTH/TIME/CLASS) | `core/recovery_authorization.py` | WIDTH/DEPTH/CLASS: INTEGRATED-LOCALLY-VERIFIED. TIME axis: **NOT-IMPLEMENTED** | F-022 open, unchanged: no `JARVIS_*` env wiring for the TIME axis in `core/bootstrap.py` — unrestricted by default. |

### Execution

| Property | Location | Disposition | Evidence limitation |
|---|---|---|---|
| `MissionRunner` sole production dispatch chokepoint | `core/mission_runner.py`, `core/route_entrypoint.py` | INTEGRATED-LOCALLY-VERIFIED | `capabilities/local_dispatcher.py`'s `LocalDispatcher` is a real, separate execution surface, not gated by `MissionRunner` — already disclosed (F-027-adjacent), re-confirmed present this pass. |
| Tool-registry tier enforcement | `core/tool_registry.py`; `core/mission_runner.py:474-488` | RUNTIME-VERIFIED | Real test proves *rejection* on conflict (`tests/test_mission_runner.py`), not just registry existence. |
| `RecoveryAwareDispatcher` routing | `core/route_entrypoint.py:319-351` | INTEGRATED-LOCALLY-VERIFIED | `tests/test_route_entrypoint.py`, `tests/test_a4_recovery_integration.py`. |
| Real Codex subprocess dispatch | `core/codex_cli_dispatcher.py` | **BLOCKED-INFRASTRUCTURE** | Long-standing, disclosed since 2026-08-20/21 (`HANDOVER.md` §20-21) — no environment offers both real OS enforcement and a reachable Codex binary simultaneously. Not new to P6. |
| `run_python` risk tier | `core/tool_registry.py:29` | INTEGRATED-LOCALLY-VERIFIED | Confirmed `risk_tier=3`, matches the real-operator F-C2-3 resolution (`aec21f1`). |
| F-046 recovery privilege remedy | `core/recovery_executor.py`; `campaigns/H0-recovery-privilege/` | See §7 below | — |
| A3 isolation boundary (F-042) | `core/executor.py`; `tests/test_a3_isolation_boundary.py` | INTEGRATED-LOCALLY-VERIFIED (CLOSED) | Bounded guarantee only (five enumerated predicates) — see F-042's own closure record for the exact scope. |

### Persistence

| Property | Location | Disposition | Evidence limitation |
|---|---|---|---|
| Audit-log tamper evidence (hash chain + watermark + checkpoint) | `core/audit_log.py` | INTEGRATED-LOCALLY-VERIFIED | Real coordinated row+watermark-deletion test exists (`tests/test_h0.py:863`) — genuine logic verification, but the checkpoint file's real OS-level append-only protection under a deployed account is unverified (no live host). |
| Decision-ledger concurrency (F-014, concurrency half) | `core/decision_ledger.py` | RUNTIME-VERIFIED | Real thread + process tests (`tests/test_decision_ledger_concurrency.py`), Fablefy PASS on record. |
| Decision-ledger tamper evidence (F-014, other half) | `core/decision_ledger.py` | **NOT-IMPLEMENTED** — Council-deferred, not accepted risk | Explicit Council ruling on record: "must follow an explicit threat model... remains deferred and unresolved." |
| Idempotency crash recovery | `core/idempotency.py` | RUNTIME-VERIFIED | Real subprocess-kill mid-write test via A3's own worker (`tests/test_a3_bounded_execution.py`'s `test_case_m_genuine_mid_execution_death_evidence`). |
| Recovery-guard cross-process races | `infrastructure/guards.py`, `infrastructure/persistent_guards.py` | RUNTIME-VERIFIED | `tests/test_recovery_guard_cross_process.py` — real multi-process races + real crash-then-reconcile test. |
| Checkpoint witness mechanism | `core/objection.py` | **IMPLEMENTED-NOT-INTEGRATED** | Zero production callers anywhere in the tracked tree — matches `CLAUDE.md`'s own disclosure exactly. |
| Objection log ("disagree loudly") | `core/objection.py` | **IMPLEMENTED-NOT-INTEGRATED** | Same as above — confirmed by fresh grep this pass, not stale. |
| Campaign state / registration | `core/campaign_state.py`, `core/campaign_registration.py` | RUNTIME-VERIFIED, unusually thorough | 19 test functions including real crashes, real races, exact-payload-replay checks — one of the best-covered properties in the repo. |
| Cross-cutting concurrency coverage | (A0-A5 layers) | RUNTIME-VERIFIED for 7 of 8 layers checked | Real subprocess-kill workers confirmed for A0/A1/A2/A3/A4(recovery-guard)/A5(gate+eligibility)/campaign-registration. **Exception: `KillSwitch` itself — see F-047.** |

### Auditability

| Property | Location | Disposition | Evidence limitation |
|---|---|---|---|
| Audit-log four-phase ordering enforcement | `core/audit_log.py:458-493` | **IMPLEMENTED-NOT-INTEGRATED** (by design — caller-only discipline) | F-023 open: nothing inside `AuditLog` itself prevents calling phases out of order or skipping one — this is the module's own documented design choice, not a bug, but it means the *ordering* guarantee rests entirely on caller discipline, not the module. |
| Evidence records (`core/evidence.py`) | `core/evidence.py`; `capabilities/reflection.py:36` | **IMPLEMENTED-NOT-INTEGRATED** into core A5 dispatch | Correction to a prior session's memory: `capabilities/reflection.py` does now call `core.evidence` — but `reflection.py` itself is a capabilities-layer module, not verified this pass to be wired into any MissionRunner/A5 production path. |
| `UNKNOWN` outcome semantics | `core/audit_log.py:500-526` | INTEGRATED-LOCALLY-VERIFIED | Not independently re-run against a live crash-simulation this pass — relying on existing test-suite presence. |
| Reconciliation sweep | `core/reconciliation_sweep.py` | **BLOCKED-INFRASTRUCTURE** | systemd timer wiring documented, never verified against real hardware from this Windows checkout. |

### Isolation

| Property | Location | Disposition | Evidence limitation |
|---|---|---|---|
| A3 isolation boundary | `core/executor.py`, `tests/test_a3_isolation_boundary.py` | INTEGRATED-LOCALLY-VERIFIED (CLOSED, F-042) | Bounded guarantee only — five enumerated predicates, explicitly not a universal reflection-detection claim. |
| Subprocess sandboxing (`CodexCliDispatcher`'s `sandbox_mode`) | `core/codex_cli_dispatcher.py:180-226` | **BLOCKED-INFRASTRUCTURE / advisory-only** | The module's own docstring admits `workspace-write` "was not itself exercised end-to-end" — delegates entirely to the external Codex CLI's own enforcement, never independently verified. |
| Filesystem boundary (`ScopeGuard`) | `security/scope_guard.py` | INTEGRATED-LOCALLY-VERIFIED (Layers 1-2); advisory (Layer 3) | Same F-017 caveat as the Authority-category row above — one real prior-session verification against a hardened account, not re-confirmed this pass. |
| Network boundary | (none in `core/`) | **NOT-IMPLEMENTED by JARVIS itself** | Entirely OS/firewall (`ufw`) policy per `HARDWARE_RUNBOOK.md` Stage 11 — never enforced by JARVIS's own code; verifying the `ufw` rules themselves is BLOCKED-INFRASTRUCTURE (no live host). |
| Interpreter/code-execution boundary (`run_python`) | `capabilities/local_dispatcher.py` | **IMPLEMENTED-NOT-INTEGRATED** | Tier-3 gate exists and is enforced when reached, but nothing autonomous reaches `run_python` today (no live planner); no Python sandbox exists — the module's own docstring names this as a standing architectural boundary, not yet crossed. |
| AST taint tracer (`tools/interpreter_trace.py`) | — | **NOT-IMPLEMENTED (completeness)**, disclosed | F-011: cross-file/return-value taint propagation (§2b/§2c) still open, low-urgency since "the tracer gates no runtime decision today." |

### A5-specific

| Property | Location | Disposition | Evidence limitation |
|---|---|---|---|
| Eligibility cadence (F-043) | `core/a5_gate.py`, `core/continuous_cycle.py:481` | INTEGRATED-LOCALLY-VERIFIED | Matches Council's ruling exactly — no sleep/backoff anywhere; operational pacing remains a disclosed, open deployment dependency, not invented here. |
| Per-step eligibility recheck (F-041, CLOSED) | `core/a5_gate.py:190`; `core/continuous_cycle.py:397` | INTEGRATED-LOCALLY-VERIFIED | Confirmed unconditional, every iteration including index 0, directly in source (not just test names) — 5+ dedicated tests. |
| Objective claiming (A1) | `core/objective_selector.py`, `core/decision_ledger.py` | RUNTIME-VERIFIED | **Correction (2026-09-16, adversarial review):** this row originally cited `test_continuous_cycle.py`'s `test_concurrent_identical_mission_execution_collision`/`test_crash_mid_claim_never_produces_a_second_run` as the evidence — independently checked and found wrong: those two exercise **execution idempotency** (racing threads consuming an already-published mission; a simulated, in-process `IdempotencyLedger.claim()` left unfinished, not a real process death), not A1 objective-*claim acquisition* itself. The correct citation for real A1 claim evidence is `tests/test_a1_objective_selection.py:200` (real child-process death) and `:355` (real claim-acquisition race) — genuine subprocess-level evidence exists, just not at the citation originally given. |
| Revocation behavior (eligible:false mid-cycle) | `core/continuous_cycle.py` | INTEGRATED-LOCALLY-VERIFIED | **Resolved (2026-09-16, adversarial review):** this row originally left open whether a real file-write drives the test. Independently confirmed it does: `tests/test_continuous_cycle.py:576` writes/removes the real `objectives.json` file, and `:616` triggers that exact change mid-dispatch (during step 2, with a substituted action dispatcher for the step itself). Precise characterization: real eligibility-file boundary coverage, with the dispatched *action* substituted — not a fully mocked scenario, but not 100% real components either. |
| Restart behavior (F-044, CLOSED) | `core/a5_gate.py`; `tests/_a5_gate_restart_worker.py` | **RUNTIME-VERIFIED** | The strongest evidence tier reached anywhere in the A5-specific category — real subprocess kill, real restart reconstruction, 15/15 passing, independently re-confirmed twice this session. **Precision note (2026-09-16, adversarial review):** this proves abrupt process exit *after* a completed `evaluate_cycle()` call, not interruption *during* one — consistent with F-044's own design doc, which already disclosed "abrupt subprocess exit after completed writes, not external SIGKILL, mid-transaction death, or power-loss durability." Restated here so a reader of this report alone doesn't assume more than what's proven. |
| Recovery semantics *within* A5 (the A5-cycle <-> recovery-dispatch seam) | `core/continuous_cycle.py` <-> `core/route_entrypoint.py`/`core/recovery_executor.py` | **NOT-IMPLEMENTED as a tested integration (new finding F-048)** | Zero matches for a service-bearing step anywhere in `test_continuous_cycle.py`/`test_coordinator.py` — each half works alone. **Correction (2026-09-16, adversarial review):** the precise, defensible claim is "no such integration test exists in this checkout," not the stronger historical claim that this seam has "never" been exercised — the narrower claim is what was actually verified. See §4's compositional-risk analysis below — this gap is not merely a coverage hole, it's the untested half of a conditional authority-risk chain (new finding F-049). |
| Execution gating (coordinator steps default to undeclared/Tier-3) | `core/coordinator.py` | INTEGRATED-LOCALLY-VERIFIED | Direct test confirms SS128(a)'s correction still holds (`test_consumed_denies_tier3_coordinator_step_without_approver`). |
| A5 continuous-cycle driver production activation | `core/continuous_cycle.py` | **NOT-IMPLEMENTED (by design, disclosed)** — zero production callers | Confirmed by fresh grep: only the module's own file and its own tests reference `run_one_continuous_cycle`/`run_continuous_operation` anywhere in the tracked tree. Matches `CLAUDE.md`'s "PARTIALLY AUTHORIZED — §6 ONLY" framing exactly, not a new gap. |
| Full-chain end-to-end mission test ("Layer 6 gap") | — | **NOT-IMPLEMENTED**, pre-existing, disclosed, sharpened by F-048 | Re-verified fresh this pass, still real: no test exercises objective→eligibility→planning→safety→authority→MissionRunner→execution→audit→outcome in one function for a real, non-fully-mocked mission. |

## 4. Integrated execution-path analysis

Traced: `objective → eligibility (a5_gate.evaluate_cycle/peek_eligibility) → planning
(objective_selector.run_cycle, coordinator.translate_plan_to_steps) → PlanSafety (graph-shape only)
→ MissionRunner.validate_step() (field-shape) → the 7-gate sequence in run_step() → dispatch
(RecoveryAwareDispatcher → CodexCliDispatcher or RecoveryExecutor) → AuditLog (four phases,
caller-discipline ordered) → outcome (SUCCEEDED/FAILED/DENIED/UNKNOWN) → recovery/reconciliation
(RecoveryGuard/BlastRadius, reconciliation_sweep)`.

**Points where a gate could theoretically be bypassed, a failure could become success, or state
could become ambiguous — checked, none found new this pass beyond what's already disclosed above:**
the effective risk tier is `max(declared, authorized)` (mission_runner.py:958), preventing
under-declaration; the post-approval recheck (mission_runner.py:1174-1183) prevents a
content-swap-after-approval attack; the recovery-authorization freshness recheck
(mission_runner.py:1160-1172) prevents a stale grant surviving a long approval wait; `UNKNOWN` is a
distinct, real outcome (not silently converted to SUCCEEDED/FAILED).

### 4.1 Compositional risk: F-020 combined with F-048 (new finding F-049)

**Correction (2026-09-16, adversarial review):** this document's first draft analyzed F-020
(`operator=True` is an unauthenticated boolean) and F-048 (the A5-cycle↔recovery-dispatch seam is
untested) as separate matrix rows, without asking whether their *combination* creates a risk neither
finding alone fully captures — exactly the compositional question campaign order §9 asks
("Can I find a path through the combination of these components that violates the A5
authority/safety contract?"). An independent adversarial reviewer constructed the following
conditional chain, which this document now records as **F-049**:

1. An in-process caller with access to the autonomy store raises `AutonomyDial` via
   `operator=True` — `core/autonomy.py:102` authenticates no principal behind that boolean (F-020).
2. `core/coordinator.py`'s handoff-read function (~line 386) explicitly documents, in its own
   docstring, that it "performs NO authorization check and NO plan-safety check, and must never be
   treated as performing either" — it only answers "what mission is currently published," relying
   entirely on its caller (`core/continuous_cycle.py`) to separately re-run `evaluate_cycle()` and
   `validate_plan_graph()` before dispatch. **Independently re-verified by the Director**: this
   docstring language is accurate as read directly from `core/coordinator.py:375-386`.
3. If a service-bearing (recovery) step with a declared tier ≤2 exists in an active handoff — via
   any producer, trusted or not, since the read function above does not authenticate the producer —
   and the objective is eligible, the service is on the pre-authorized list, and the dial has been
   raised per step 1, `core/recovery_authorization.py`'s Tier-2 admission plus the raised
   `AutonomyDial` could combine to let `core/continuous_cycle.py:425` forward that step **without an
   approver**, since Tier ≤2 doesn't require one.

**This is a plausible, conditional risk, not a demonstrated bypass.** The reviewer was explicit that
multiple independent gates still apply and were not shown to fail: eligibility, the permanent-deny
list, `ScopeGuard`, guard/reservation admission, the reconciliation-sweep heartbeat gate (a stale or
missing heartbeat is independently rejected — `infrastructure/persistent_guards.py:276`), blast-radius
budget, and idempotency claiming. No test was run and no code path was actually exercised to confirm
an end-to-end escape — this is source-level chain analysis, not an executed exploit. **What makes
this a genuine finding rather than a restatement of F-020/F-048 individually**: F-020 alone assumes
an attacker needs to reach an *unattended-execution* decision to matter, and F-048 alone reads as
"just" a coverage gap — the composition shows a *specific* mechanism (an unauthenticated dial raise
combined with an unauthenticated-producer handoff read) by which the coverage gap in F-048 is exactly
where such a combination would first become observable, which neither finding's own text said
before this review. `A5_CONTRACT.md:44` explicitly states A5 must never grant itself authority —
this chain, if real, would be a boundary case of exactly that prohibition, mediated through two
already-disclosed-but-previously-uncombined gaps rather than a new mechanism.

**Summary of this section's two related findings**: F-048 pins down that the A5-cycle↔recovery-dispatch
seam has no integration test in this checkout; F-049 (§4.1 above) is the sharper compositional
question that gap leaves open — not "is this seam tested" but "what specific risk does its being
untested leave unexamined." Neither was fixed during this analysis, per campaign order §8 — both are
recorded as findings for Council/future authorization to address.

## 5. Tests executed (this P6 pass)

- Full hermetic suite (`pytest tests/ capabilities/tests/`, explicit path targeting required to
  avoid stray unreadable scratch directories at the repo root breaking bare `pytest -q` collection
  on this Windows checkout): **1,389 passed, 2 skipped, 21 deselected, 0 failed** — last
  independently obtained during F-042's closure evidence this same session; no production or test
  file has changed since (only documentation).
- `tests/test_a3_isolation_boundary.py` alone: 25 passed.
- `campaigns/H0-recovery-privilege/policy/policy.test.cjs` (offline Node.js, F-046): 8 passed.
- No new test file was written or executed as part of this P6 pass itself — this pass was
  evidence-gathering and code/test-inventory tracing, not new implementation, per the campaign
  order's own instruction not to fix findings during this stage.

## 6. Empirical evidence summary

**Correction (2026-09-16, adversarial review):** this section's first draft used one blanket
"genuine (non-mocked)" label across evidence of materially different strength. Split here into three
honest tiers instead:

**Real process/OS-level evidence** (separate OS process, real kill signal or real multi-process
race, not a mock or injected error): A0 decision-ledger thread+process concurrency
(`tests/test_decision_ledger_concurrency.py`); A1 objective-claim real child-process death and race
(`tests/test_a1_objective_selection.py:200,355`); A3 executor real mid-write crash recovery
(`tests/test_a3_bounded_execution.py`'s `test_case_m_...`); A4 recovery-guard real cross-process
races and a real crash-then-reconcile test (`tests/test_recovery_guard_cross_process.py` — **with
one nuance**: the reconciliation step in that test is invoked directly after artificially aging the
record, not triggered by a real timer — the *reconciliation logic* is genuinely exercised, the
*production timer trigger* for it is separately `BLOCKED-INFRASTRUCTURE`, per the Auditability
category's reconciliation-sweep row); A5 restart reconstruction (`tests/_a5_gate_restart_worker.py`,
subject to the precision note in the A5-specific matrix row above — abrupt exit after a completed
call, not mid-transaction); campaign-state/registration's extensive real-crash/race suite.

**Real code execution under an injected/synthetic condition** (the real function runs, but the
triggering condition or environment is simulated, not organically real): KillSwitch's fail-closed
branch (`tests/test_h0.py:103`, monkeypatched `os.stat`, not a real permission-denied filesystem
state); MissionRunner's own multi-step halt propagation (real code, single-process test harness);
the 7-gate ordering race tests (real code, synchronous callback-driven interleaving via
`CountingDispatcher`, not genuinely concurrent processes); F-046's offline polkit-rule logic (the
*actual rule file* is executed via Node's `vm.runInContext` — genuine, not a reimplementation — but
against a stubbed `polkit` API and synthetic identity/action objects, not a real `polkitd`).

**Not independently re-verified this pass** (relying on existing test-suite presence/prior-session
record, not freshly re-run): A2 planning; tool-registry tier-conflict rejection (confirmed present
and real by the adversarial reviewer, not re-run by the Director this pass).

Empirical evidence does **not** exist (blocked by missing infrastructure, not by missing effort)
for: real Codex subprocess dispatch; real systemd/polkit authorization on a live host; real UID/GID
enforcement; real `ufw` network rules; real reconciliation-sweep timer firing; real
`ScopeGuard`/`NoNewPrivileges` enforcement under this session's own re-verification (though verified
once in an earlier session against a real hardened account).

## 7. F-046 status (verified, not reopened)

Confirmed consistent with `FINDINGS.md`'s own record, not re-derived from scratch: Council selected
remedy C+D; repository-only implementation (polkit rule + Stage 10 retarget) delivered, offline
tests pass (8/8, genuine rule execution via `vm`), Independent Review found two design questions
both since Council-ruled (abstain-vs-deny for non-`jarvis` identities confirmed intended;
`is-active` verb ratified as defense-in-depth with a corrected rationale). **Repository-only
implementation ACCEPTED. Finding remains OPEN — full closure requires live-host validation this
environment cannot provide.** This is preserved as an honest environmental limitation, not
converted to a technical PASS, per the campaign order's explicit instruction.

## 8. Remaining findings (new this pass)

- **F-047** (Medium): `KillSwitch` restart-persistence test is same-process simulation only, not a
  real subprocess kill — the one durable-state layer in the whole repo missing this proof pattern.
  (An adversarial review independently confirmed this and found one further corroborating
  same-process-only test, `tests/test_steps_2_5.py:37`.)
- **F-048** (Medium): the A5-cycle↔recovery-dispatch integration seam has no test in this checkout
  exercising it, in either direction — a sharper, pinned-down instance of the pre-existing
  "Layer 6" gap.
- **F-049 (Medium, new — added after adversarial review of this report's first draft):** a
  compositional authority risk combining F-020 and F-048 — see §4.1 above for the full chain. Unlike
  F-047/F-048, this is not ordinary test-hardening: the F-020 half of it is an architectural
  authentication question this repository's own precedent says should not be resolved by an
  implementing agent (see `feedback_h0_process_discipline` memory) — **F-049 requires a Council
  scoping ruling before any remediation work begins**, not just before implementation.

None of the three were fixed during this pass. F-047/F-048 are classified per the existing F-044
precedent as ordinary test-hardening candidates, not ambiguous-contract questions requiring a
Council ruling before scoping — but implementation itself still requires the normal
Director→Worker→Independent Review→Council authorization sequence before any code is written, per
this campaign's standing discipline. **F-049 is different in kind**: whether/how to address an
unauthenticated-operator-flag risk is itself the kind of decision this campaign order reserves to
Council (§1: "authorization... architectural policy selection... security-posture tradeoff"), so it
is not even scoped as ordinary engineering yet.

**Pre-existing findings re-confirmed unchanged, not newly discovered:** F-014 (tamper-evidence half,
deferred by Council), F-017 (Windows-masks-Linux enforcement gaps), F-019 (`AuthorityEnvelope`
field-type validation), F-020 (`operator=True` unauthenticated), F-022 (blast-radius TIME axis
unwired), F-023 (audit-log phase-ordering caller-only discipline), F-025 (`RenderedLesson`
validation gap), F-027 (`capabilities/` H0-bypass disclosure gaps, `LocalDispatcher` re-confirmed as
a real, separate, ungated execution surface), F-029 (kill-switch exception-handler asymmetry),
F-038 (`plan_safety.py` absent from `ScopeGuard`'s own protected list).

## 9. Infrastructure limitations

**No live JARVIS deployment host exists anywhere accessible to this repository or session.** This
single limitation is the root cause of every BLOCKED-INFRASTRUCTURE row above: real Codex subprocess
dispatch, real systemd/polkit authorization, real UID/GID/`NoNewPrivileges` enforcement re-verification,
real `ufw` network rules, real reconciliation-sweep timer firing, and F-046's live validation all
require a real, deployed Ubuntu 24.04 host running the actual `jarvis` service account — none of
which this Windows development checkout can provide. A WSL2 `Ubuntu-24.04` environment is available
on this machine and has been used successfully for narrow, non-deployment verification (e.g. general
kernel-behavior fact-checks) in prior sessions, but running the actual JARVIS daemon or installing
real host policy on it would itself constitute an unauthorized deployment action, not a workaround —
not attempted here.

## 10. Independent-review results

**Role-separation disclosure, per the campaign order's own §9 instruction:** this repository's
available mechanism for an adversarial reviewer distinct from the Director is a fresh, firewalled
Codex/`gpt-6-astra` invocation, NOT a literal "Fablefy" product — Council itself ruled (SS131,
inherited from the A5-advancement campaign) that this satisfies the independent-reviewer role for
this repository's governance loop, after finding an earlier Fable-model review insufficiently
firewalled. This report names that mechanism explicitly rather than claiming a "Fablefy" brand that
doesn't exist as separate infrastructure here.

**This report itself has now been through one adversarial-review round.** Verdict: NEEDS-CORRECTION.
The reviewer independently reproduced five claims across categories (confirming most, refuting one —
the A1 objective-claiming citation), found a real citation error (corrected in §3 above), found the
§6 "genuine (non-mocked)" language collapsed materially different evidence strengths (corrected in
§6 above), resolved the revocation-behavior open question the first draft had left unresolved
(corrected in §3), and — the most significant contribution — constructed the F-020×F-048
compositional-risk chain now recorded as F-049 (§4.1). The reviewer explicitly confirmed F-047 and
F-048 are genuine, not search artifacts, and refined F-048's own historical-scope wording. All
corrections from this round have been applied to this document in place, per this repository's
"preserve, don't erase" convention — nothing was silently rewritten.

**A second, confirming adversarial pass over this corrected document has not yet been performed** —
whether one is required before Council rules, or whether Council can rule directly on this
corrected version, is Council's call (see §11, item 1).

## 11. Council decisions required

1. Is this corrected acceptance matrix + integrated execution-path analysis (including the new §4.1
   compositional-risk analysis and F-049) sufficient evidence for Council to rule **"P6 COMPLETE —
   EVIDENCE SUFFICIENT FOR COUNCIL FINAL REVIEW,"** or does Council require a second, confirming
   adversarial-review round over this corrected document before accepting it?
2. Should F-047 and F-048 be authorized for ordinary-engineering remediation now (mirroring F-044's
   precedent), or held for a future, separately-scoped campaign?
3. **F-049 specifically requires a Council scoping ruling, not just implementation authorization**:
   is the F-020 half of this compositional risk (a real operator-identity/authentication mechanism,
   replacing the current unauthenticated boolean) something Council wants scoped as a design
   question now, or held pending a broader authority-architecture decision? This is explicitly not
   something the Director should scope or resolve unilaterally, per this repository's own standing
   discipline on authorization questions.
4. Does Council want the full-chain "Layer 6" end-to-end mission test (which would also close F-048,
   and partially address F-049's untested half) authorized as new evidence-producing test code
   within P6's own scope, or reserved as explicit P7 scope?

## 12. Claims that remain unverified

Every BLOCKED-INFRASTRUCTURE row in §3 is, by definition, an unverified claim pending a live host.
The single most consequential unverified claim: **whether `ScopeGuard`'s OS-enforcement and
`jarvis.service`'s `NoNewPrivileges=true` confinement actually hold on a currently-configured real
host** — verified once, in an earlier session (2026-08-22, per project memory), against the real
hardened account, but not re-confirmed in this P6 pass and not re-confirmable without that same
host.

## 13. Exact evidence required to close blocked items

To close F-046 fully: install the Council-authorized polkit rule and dummy service on a real Ubuntu
24.04 host running the real `jarvis` account, and execute Stage 10's already-written verification
block (`HARDWARE_RUNBOOK.md`, "Verify the boundary holds" section) — this is fully documented and
ready to run, just requires the host.

To upgrade BLOCKED-INFRASTRUCTURE rows generally: a live, deployed JARVIS host (per `CLAUDE.md`'s
own target: Ubuntu 24.04, systemd, the real `jarvis` unprivileged account) running the real daemon,
with the real Codex CLI binary reachable from it.

To close F-047: a new `tests/_killswitch_restart_worker.py` + a real-subprocess-kill counterpart
test in `tests/test_h0.py`, mirroring F-044's exact remediation shape — no live host needed, this is
achievable in the current environment once authorized.

To close F-048: a new integration test that constructs a real service-bearing step, threads it
through `core/continuous_cycle.py`'s step-walk, and confirms it reaches
`RecoveryAwareDispatcher`/`RecoveryExecutor` correctly — also achievable without a live host (using
the existing fake-`systemctl`-shim pattern `tests/test_recovery_executor.py` already established),
once authorized.

To resolve F-049: requires a Council scoping ruling first (§11 item 3), not just a test — the F-020
half is an authentication-architecture question, not something a new test alone can close.

## 14. Final P6 disposition

**COUNCIL RULING OBTAINED (2026-09-16, `HANDOVER.md` SS152): "P6 COMPLETE — EVIDENCE SUFFICIENT FOR
COUNCIL FINAL REVIEW."** Verbatim: *"Acceptance covers completed evidence gathering with disclosed
gaps. It does not close F-047/F-048/F-049 or certify A5... The recorded reviewer verdict remains
NEEDS-CORRECTION; this is Council's acceptance of the corrected document, not a retroactive reviewer
PASS."* No second adversarial pass was required.

**Council additionally ruled, going beyond this report's own §11 questions:** F-049 is **not**
adequately contained by the other gates the adversarial reviewer confirmed still apply — *"the cited
evidence does not show that they authenticate the principal raising autonomy... their continued
operation therefore does not settle F-020's root cause."* A bounded design submission (covering the
operator trust boundary, authenticated authority to raise the dial, autonomy-store write access, and
handoff-producer trust) is now authorized, subject to independent design review and a further
Council ruling before implementation. F-047 and F-048 are authorized for immediate ordinary-engineering
remediation. P7 is accepted with an adjusted, staged scope (initial: F-047/F-048 + the F-020/F-049
design; separate: the full Layer-6 chain test; conditional-later: live-host deployment; deferred:
F-019/F-022/F-023). Full ruling text in `HANDOVER.md` SS152 — this report is not editing that
canonical record, only pointing to it.

## 15. Proposed P7 scope (not executed — proposal only)

Technical work candidates: (a) real Linux deployment of a throwaway JARVIS instance for F-046's live
validation and general `ScopeGuard`/`NoNewPrivileges` re-confirmation; (b) F-047's KillSwitch
real-restart test; (c) F-048's A5-cycle↔recovery integration test (closing the sharpened Layer 6
gap, and partially exercising F-049's untested half); (d) F-019/F-020/F-049's Authority-category
hardening (envelope field-type validation; a real operator-identity mechanism replacing the bare
boolean) — this is likely to itself require a Council scoping ruling on the *design* before any
implementation, given its architectural weight, and F-049 explicitly names this as required, not
optional; (e) F-022's blast-radius TIME axis wiring; (f) F-023's audit-log phase-ordering
enforcement, if Council wants it moved from caller-discipline to enforced.

Council-authorization-requiring work, distinct from the above: **F-049's scoping ruling specifically**
(whether/how to address the compositional risk, and whether that requires resolving F-020 first);
whether F-019/F-020's authority mechanism should be redesigned at all (a real identity/authentication
system is a genuine new architecture question, not ordinary engineering); whether any live-host
deployment is authorized at
all, and on what infrastructure; whether the Layer 6/F-048 gap should be closed before or after any
such deployment.

**P7 is not executed by this document.** This is a proposed scope only, per campaign order §18.
