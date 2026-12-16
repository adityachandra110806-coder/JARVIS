# REMEDIATION_STATE.md

Continuity/resume artifact for the JARVIS Remediation Campaign.

> **STALE CHECKPOINT NOTICE (added 2026-09-26, Human-Principal-authorized scope):**
> the checkpoint below (2026-09-16) is **historical** — not the current resume point.
> Its "Exact next resumable action" (start the Option G+B controller-service G0) is
> **superseded**: that G0 was written, reviewed, and is **held under HANDOVER.md SS183**
> pending a bounded external security review. The live continuity record is
> HANDOVER.md (SS242 onward). Resume from there. Nothing below has been edited.

## CURRENT CHECKPOINT — 2026-09-16, JARVIS A5 FINALIZATION CAMPAIGN ORDER, P1 confirmed CLOSED / P2 WAITING_FOR_COUNCIL (credits) / P3 in progress (supersedes everything below)

**Current campaign:** JARVIS A5 FINALIZATION CAMPAIGN ORDER (issued 2026-09-16 by the operator).
Priority sequence P1(F-041)→P2(F-042)→P3(F-046 remedy decision)→P4(F-046 implementation)→
P5(F-046 adversarial review/closure)→P6(A5 integrated acceptance)→P7(full adversarial campaign)→
P8(Council final A5 review). Authority model restated even more strictly than the prior
A5-advancement Campaign Order: Council is asserted sole governance authority, no operational agent
may route a decision to a Human Principal for any of a named list of decision categories (scope,
authorization, architecture selection, residual-risk acceptance, etc.). **Conflict recorded, not
resolved**, per established precedent: this directly conflicts with `campaigns/B2-tool-registry/
HUMAN-PRINCIPAL-DEC-1.md`'s standing establishment of the Human Principal as root authority. The
Director continues reporting status to the operator directly (not itself a "decision routing") while
routing every actual governance decision through Council only.

> ADOPTED - 2026-12-15 by the Council under the owner's delegation (COUNCIL-fix1215-w7). Owner may overrule. Second-person check: pending (the second-person reviewer).

**Authority model, resolved (2026-12-15).** The owner is the root authority. The Council rules on pending decisions by the owner's delegation; the owner can overrule any ruling; the second-person reviewer reviews and merges; irreversible actions, HALT removal, force-pushes and owner-only items wait for the owner. Campaign orders that claim Council sole authority or forbid routing decisions to the owner (HANDOVER 10583, 12162, 12280; REMEDIATION_STATE 18-24; line numbers as at `5eaf45d`) are superseded and are not instructions to agents. Rulings on protected files (kernel, `FORBIDDEN_RELATIVE` and separately frozen files) also need the human sign-off line of the adopted 2026-12-15 family and sign-off rule (`COUNCIL-FAMILY-AND-SIGNOFF-RULE-2026-12-15.md`).

**Adversarial-reviewer role note:** this order names "Fablefy" as the required independent
adversarial reviewer, distinct from Codex-as-Worker. This repo's actual available mechanism for a
genuinely different-model reviewer is spawning an `Agent` with `model: "fable"` (Anthropic's Fable
model, distinct from both Claude/Sonrisa-Director and Codex/Astra-Worker) — this is likely what
"Fablefy" refers to operationally in this repo's own history (see `/route` skill's own description:
"closes with Codex review plus a Fable adversarial review"). **Known precedent, must not be
forgotten:** under this same broader A5-advancement effort, Council previously ruled a
Fablefy/Fable-model review **NON-INDEPENDENT from the Director** when commissioned without proper
firewalling (SS131) — a firewalled, freshly-invoked Codex/`gpt-6-astra` "Independent Reviewer" was
substituted and accepted instead for F-041/F-042/F-044/F-046 review rounds so far this session. Per
this new order's own §2 instruction ("If genuine independent Fablefy infrastructure is unavailable:
`ROLE_SEPARATION = SIMULATED / NON-INDEPENDENT`. Do not represent simulated separation as genuine
independent review"), the Director must disclose which mechanism is actually used for each review
going forward and not silently call a Codex-based Independent Reviewer "Fablefy" — they are
different models/mechanisms and the distinction matters for the independence claim's honesty.

**P1 (F-041) — CONFIRMED CLOSED, re-verified this checkpoint, not re-litigated.** `HANDOVER.md`
SS147, commit `a1328aa` ("HANDOVER.md/FINDINGS.md: SS147 -- F-041 CLOSED"), current `HEAD`. Council's
final ruling verified `git diff b3e0334..HEAD --stat` showed only `HANDOVER.md` changed since the
F-041 implementation commit — all three implementation/test files untouched since. `FINDINGS.md`'s
F-041 row reads `FIXED`. No further action per this order's own §4 instruction not to re-open a
closed finding.

**P2 (F-042) — WAITING_FOR_COUNCIL, blocked on Codex/Astra credits exhaustion (infrastructure
block, not a ruling).** Design `campaigns/A5-advancement/G0-design-F042.md` has been through four
correction rounds (mechanical defects rounds 1-2; a dynamic-import detection mechanism defeated by
two successive counterexamples across rounds 3-4, resolved by explicitly bounding the guarantee
rather than continuing to chase an unachievable "universal" static-analysis claim — matching this
new order's own §5 instruction not to reopen that search). A Council submission asking for a ruling
on the bounded-guarantee framing failed 2026-09-15 with `[codex] Codex error: Your workspace is out
of credits.` — recorded as `INFRASTRUCTURE BLOCK`, not reinterpreted as any kind of ruling, per this
order's own §10 instruction. **Next action: check credits with a trivial throwaway call, then
resubmit the same round-4 ruling request unchanged if credits are available.**

**P3 (F-046 remedy decision) — WAITING_FOR_COUNCIL, decision package not yet prepared to this
order's §6 standard.** G0 investigation is Council-ACCEPTED (`campaigns/H0-recovery-privilege/
G0-systemctl-privilege-F046.md`, three independent-review rounds); remedy NOT selected. Four
nonbinding options on record (A: documentation-only; B1: sudo-based grant requiring
`NoNewPrivileges` relaxation for the recovery path; C: polkit-based grant, no code change needed;
D: retarget Stage 10's demo to a real systemd unit). This order's §6 requires comparing remedies
against ten named dimensions (least privilege, attack surface, privilege escalation risk,
operational reliability, failure behavior, auditability, `NoNewPrivileges` compatibility, recovery
functionality, deployment complexity, containment-if-compromised) before requesting Council's
ruling — **not yet done as a dedicated comparison document; next action after P2 is resolved.**

**Completed/closed this session (2026-09-15/16, prior to this campaign order):**
- F-043: `FINDINGS.md` row corrected `WAITING_FOR_COUNCIL`→`N/A` (Council's SS128(d) ruling had
  already answered it; ledger was simply never updated). Council-confirmed, applied. **Uncommitted**
  in the working tree (`git status`: `M FINDINGS.md`).
- F-044: real-subprocess-kill restart test implemented (`tests/_a5_gate_restart_worker.py` new,
  `tests/test_a5_gate.py` additive `test_resume_after_real_subprocess_kill_reconstructs_streak`).
  One exception-safety defect found by Independent Review and fixed (nested `try`/`finally` per
  resource). Director independently ran tests directly, twice, 15 passed/0 failed each time.
  Council closed it. **Uncommitted** in the working tree (`git status`: `M tests/test_a5_gate.py`,
  `?? tests/_a5_gate_restart_worker.py`).
- F-046: see P3 above — G0 accepted, not closed.

**Test baseline, last independently confirmed by the Director (2026-09-15):** `tests/test_a5_gate.py`
alone: 15 passed. Worker's full-suite run (post F-044 implementation, pre cleanup-fix):
1364 passed, 2 skipped, 21 deselected. Full suite has not been rerun by the Director since the
cleanup fix landed — do that before P6 (integrated acceptance), not assumed unchanged.

**Nothing has been committed this session** — `HEAD` remains `a1328aa`. `FINDINGS.md` and
`tests/test_a5_gate.py` carry real, tested, Council-authorized changes (F-043 ledger correction,
F-044 implementation) as uncommitted working-tree state; `tests/_a5_gate_restart_worker.py` is a new
untracked file. Whether/when to commit is not addressed by this checkpoint — ask if unclear before
committing, since no session this far back committed either and there may be a reason.

**Update (2026-09-16, same checkpoint continued): Council ruled on both P2 and P3.**

**P2 (F-042): bounded design ACCEPTED, with two prose narrowings required** — (a) the accepted
guarantee is exactly the enumerated detection boundary (importlib/builtins/`__import__`/
`__builtins__` names + the `"__import__"` string literal), not a broader "every ordinary and
moderately-indirect technique" claim; (b) the claim that defeating the check "requires deliberate
obfuscation" is withdrawn — a static check cannot establish developer intent. **Implementation is
NOT yet authorized**: Council found the round-4 revision (the bounded-guarantee reframing itself)
never went through its own dedicated Independent Review pass — the Director went straight from
self-correcting round 3's finding to submitting to Council, skipping the review step every other
correction round in this campaign had. Council cited `HANDOVER.md` SS130/SS131 (the role-separation
gate established for F-042 specifically) as requiring actual invocation/result evidence, not inline
correction annotations. **Next action: commission a fresh, properly-documented Independent Review of
round 4 specifically (the two narrowed prose claims + the extended predicate set), then resubmit for
final implementation authorization.**

**P3 (F-046): remedy SELECTED — C + D** (polkit-based grant + retarget Stage 10's demo to a real
systemd unit). Reasoning: preserves `NoNewPrivileges=true` confinement entirely while enabling real
recovery functionality; B1 was rejected as adding an unauthorized second privilege-capable component
with no established necessity; D alone can't supply permission. **Implementation partially
authorized, repository artifacts only:** (1) a polkit policy/template restricted to the `jarvis`
identity, `org.freedesktop.systemd1.manage-units`, exact canonical service names (no wildcards),
only `{start,stop,restart}` verbs; (2) a designated dummy service `jarvis-recovery-demo.service` +
rewritten Stage 10 instructions that actually exercise `RecoveryExecutor`/`SystemctlHealthCheck`;
(3) replace Stage 10's Docker-specific grant/demo text; (4) offline policy tests + a reviewable
live-validation *procedure* (not live validation itself). **Explicitly NOT authorized:**
`RecoveryExecutor` code changes, any sudo/pkexec wrapper, a separate privileged helper, production
activation, actual host policy installation, or live service commands. **OS authorization boundary
Council specified:** the polkit grant's own scope must be a separately-approved "service ceiling,"
distinct from `JARVIS_AUTORECOVER_SERVICES` — a service inside the OS ceiling may still need
JARVIS-level human approval (existing rules unchanged); a service outside the OS ceiling needs a
separate OS-grant update first; application config must never auto-expand OS permissions. Only the
dummy-service artifact is authorized now — no production service name supplied or inferred. Live
validation, host deployment, and F-046 closure all remain separately gated after this repository-only
implementation round.

**Exact next action (two independent tracks, can proceed in either order):**
1. Commission a fresh Independent Review of F-042's round-4 design specifically → resubmit to
   Council for final implementation authorization → Worker implements → re-review → Council closes.
2. Commission Worker to implement F-046's now-authorized repository-only scope (polkit
   template/tests, dummy service + Stage 10 rewrite) → Independent Review → Council rules on
   accepting the repository artifacts (separate from any future live-validation authorization).

**Update (2026-09-16, same checkpoint, track 1 completed through implementation, closure pending
reconciliation): F-042 fully implemented and reviewed. `core/executor.py` +17 additive lines
(`FORBIDDEN_PRODUCTION_IMPORTERS`); new `tests/test_a3_isolation_boundary.py` (247 lines,
25 tests). Independent Review of the round-4 design PASSED; Council AUTHORIZED implementation;
Worker implemented it; a second Independent Review confirmed the implementation by inspection plus
three of its own adversarial probes (all caught), blocked only by a known sandbox temp-directory
limitation from executing pytest; the Director independently ran the tests directly (25 passed;
full suite 1,389 passed/2 skipped/21 deselected/0 failed, exact match to Worker's figures). **A
first closure request was not accepted unconditionally** — Council correctly could not verify the
prior rulings' existence in `HANDOVER.md` (they had only been recorded in this file and the design
doc). **`HANDOVER.md` SS148 now contains the full chronology with every ruling quoted verbatim** —
resubmit F-042's closure citing that section directly, not a paraphrase.**

**Update (2026-09-16, same checkpoint, both tracks now complete): F-042 CLOSED (`HANDOVER.md` SS149).
F-046's repository-only implementation delivered, reviewed, and Council-accepted (`HANDOVER.md`
SS150) — two design questions ruled on (identity-scoping abstain-vs-deny confirmed intended; `is-active`
verb ratified as defense-in-depth, rationale corrected). F-046 itself remains `OPEN`: live
validation requires a real deployed JARVIS host, which does not exist anywhere accessible to this
repository/session (`CLAUDE.md`'s own "not-yet-built" daemon framing) — an environmental limitation,
not a stalled authorization. Do not attempt to force live validation on this dev machine.**

**Campaign state: P1-P4 done (P4 repository-only). P5 partially done (repository-artifact review
complete; live-host closure blocked on environment). P6 (integrated acceptance) will likely hit the
same live-host limitation for anything needing real runtime behavior — plan for honestly-bounded
verification, not a forced workaround, when resuming.**

**Update (2026-09-16, FINAL checkpoint this session — full P6/P7 arc): P6 ran to completion
(`P6_INTEGRATED_ACCEPTANCE_REPORT.md`, Council-accepted "P6 COMPLETE" per `HANDOVER.md` SS152 after
one adversarial-review correction round). Two new findings surfaced during P6 (F-047 KillSwitch
restart-test gap; F-048 A5-cycle↔recovery-dispatch integration-test gap) plus a compositional
authority risk found by the adversarial reviewer (F-049, combining F-048 with the pre-existing F-020
unauthenticated-operator-flag gap). Council authorized and this session completed P7's initial
phase:**
- **F-047: CLOSED** (`HANDOVER.md` SS156) — real subprocess-kill restart test for `KillSwitch`.
- **F-048: CLOSED** (`HANDOVER.md` SS156) — real service-bearing step threaded through the actual A5
  step-walk to `RecoveryExecutor`, both denied and permitted cases.
- **F-020/F-049: architecture SELECTED** (`HANDOVER.md` SS157) — Option G (isolated trusted
  controller service) + Option B (polkit, relocated inside the controller) for dial-raises; Option G
  alone for handoff-producer trust. Scoped against the strictest threat model (arbitrary in-process
  code execution included). **A bounded G0 *implementation*-design document (six named deliverables,
  full list in SS157) is authorized but not yet started — this is the single largest piece of
  well-defined, ready-to-start work remaining.**

**A real process lapse was caught and disclosed this session** (a resumed Worker subagent silently
degraded from genuine Codex/Astra to a Claude-model `general-purpose` agent; the code it produced was
independently verified correct and Council accepted it without a redo, but the normal Independent
Review gate was still required and separately satisfied). Corrective practice adopted and used
successfully for the remainder of the session: verify agent type via `ListAgents` immediately after
every dispatch or resume, before trusting any output.

**Exact next resumable action:** start the G0 implementation-design document for the Option G+B
controller-service architecture, per `HANDOVER.md` SS157's six-part authorized scope (trust
boundary/ownership; raise protocol; state separation/migration off the shared autonomy/safety DB
file; publication protocol covering both `CampaignStateStore.create()` and `.transition()`;
integration/residual-claims; a verification/adversarial test matrix separating repository-testable
claims from live-host-only ones). This is a substantial design task in its own right — treat it as a
fresh starting point, not a rushed continuation.

---

> Council reviewed the Phase 1 checkpoint immediately below this one and required three record
> corrections plus flagged that Phase 1's investigation missed `A5_CONTRACT.md` (1307 lines, the
> actual authored A5 governance contract, authored against frozen A4 checkpoint `47bb44b0`) —
> Council itself had already read and cited it directly in its ruling. **Do not resume from the
> Phase-1-only checkpoint below without reading this correction first.**

- **Corrections to the Phase-1 state map, per Council's ruling (this session):**
  1. **"Structurally bounded to Tier-1/2, non-recovery actions only" was WRONG.** Corrected:
     `coordinator.translate_plan_to_steps()` never sets `risk_tier`, which defaults to the
     highest band (Tier-3/`UNDECLARED_RISK_TIER`); `MissionRunner`'s GATE 4 denies Tier-3
     without an approver. The continuous-cycle path today is **denied by default for every
     action**, not "able to execute Tier-1/2 actions" — `dispatched=True` in a test does not by
     itself establish actual execution occurred; see `tests/test_continuous_cycle.py:270`.
  2. **The "KillSwitch mid-mission" comparison point was overstated.** `test_system_halted_mid_mission_propagates_uncaught`
     trips the switch *before* the step-walk loop is entered, not between two already-dispatched
     steps — it does not prove inter-step halting behavior. Retain only its exception-propagation
     evidence.
  3. **"131 passed" + "148 passed" are overlapping test selections, not 279 distinct tests**,
     and neither reproduces the Campaign Order §3 full-suite baseline (the full 1355-test suite
     was not rerun this phase, since no A5 code changed — this should have been stated
     explicitly rather than implied by omission).
- **`A5_CONTRACT.md` is the authoritative A5 governance document** and must be treated as such
  going forward — it already resolves, or bears directly on, all three of Phase 1's
  `WAITING_FOR_COUNCIL` framing questions:
  - **§5** already establishes, as verified repository fact (not an open question), that A3
    (`core/executor.py`) is NOT composed by A5 the way A0/A1/A2/A4 are, and never will be — F-042's
    premise was already-settled contract content; Council's ruling on F-042 is about *hardening
    enforcement* of an already-established boundary (an explicit guard + automated dependency
    check), not new interpretation.
  - **§11 (lines 371-466) and §15** already specify eligibility re-verification once per
    *cycle* (i.e. once per `run_one_continuous_cycle()` call), which is what's currently
    implemented. Council's F-041 ruling extends this to *step*-boundary rechecking within a
    single cycle's multi-step dispatch — a genuine new resolution of a granularity question the
    existing contract text left open, not a restatement of it. Treated as a Council ruling
    recorded in `HANDOVER.md`/the G0 doc, layered on top of the existing contract text — the
    contract document itself is not edited in place, matching this repo's established
    frozen-document convention (cf. `campaigns/T2-remediation/G0-design-F040.md`'s treatment of
    Council rulings vs. frozen source).
  - **§27** already lists "action frequency" among required-but-possibly-unestablished resource/
    time bounds, to be "identified as an explicit dependency/gap" if unestablished rather than
    invented. Council's F-043 ruling is consistent with this: closes the *eligibility-mechanism*
    question (content+streak is the complete, deliberate model; no cadence was ever intended
    *there*) while explicitly NOT closing operational pacing as a deployment dependency —
    matching §27's own framing exactly, not contradicting it.
  - **§30 "Readiness Review"** (a 14-point checklist) and **§31 "Implementation Boundary"**
    ("the existence of this contract does NOT authorize implementation... A5 implementation is
    a future, separately authorized campaign") — grepped `campaigns/`, `.campaign/`, and
    `HANDOVER.md`: **no readiness review document exists anywhere in this repository.** This is
    an explicit, contract-named prerequisite gate for *implementation* specifically; Council's
    ruling authorized *G0 design* work for F-041/F-042/F-044, which this checkpoint reads as
    compatible with §31 (design/investigation, not implementation) but the readiness review
    remains a real, outstanding gate before any Worker implementation begins — flag for the next
    Council submission, not silently assumed either way.
- **Council's concrete rulings, this session (full text: `HANDOVER.md` SS127/next section):**
  - **F-041**: adopt a step-boundary revocation contract — verify eligibility before each next
    step; on revocation, stop the remaining walk, terminate `STOPPED`; an in-flight synchronous
    step may finish under existing controls (no forced interruption/rollback); preserve
    completed-step results, mission identity, audit history, idempotency state; `UNKNOWN`
    withholds further action without asserting revocation. G0 design authorized; must resolve
    streak-accounting interaction (§11's "Persists"/three-consecutive-UNKNOWN counting) so added
    checks don't redefine it.
  - **F-042**: authorize designing an explicit architectural restriction plus an automated
    dependency/reachability regression check that fails loudly on any future direct/transitive
    wiring of `core/executor.py` into the governed path. A comment alone does not close this. No
    runtime bypass, blanket-disabling assertion, deletion, or H0 retrofit approved.
  - **F-043**: no time-based cadence was ever part of A5's intended design — content eligibility
    plus the durable UNKNOWN streak is the complete, deliberate model (`continuous_cycle.py`
    explicitly disclaims sleep/backoff, delegating pacing to its caller). Operational pacing
    remains an open gap as a deployment dependency, not to be invented or declared "enforced."
    No implementation authorized/needed for this finding as such.
  - **F-044**: G0 design authorized for genuine subprocess-death restart-evidence coverage of
    the A5-gate streak-reconstruction function, matching this repo's established real-restart-
    test convention.
  - **Authorized G0 work packages**: A5-02 (this correction pass, IN PROGRESS/this checkpoint),
    F-041 (step-boundary revocation G0 design), F-042 (A3 isolation invariant G0 design), F-044
    (restart evidence G0 design). None is an approved implementation; Fablefy review + a further
    Council gate remain mandatory before any Worker implementation.
- **Next exact resumable action:** write G0 design docs for F-041, F-042, F-044 (each citing
  `A5_CONTRACT.md` as existing authority plus this session's Council ruling as the closing
  decision for the specific open question each addresses); Fablefy-review each; then submit for
  Council's G0-approval + implementation-authorization ruling, flagging the outstanding §30
  Readiness Review question explicitly rather than proceeding around it.

---

## CURRENT CHECKPOINT — 2026-09-14, A5 Advancement Campaign, Phase 1 complete (historical — corrected above, do not resume from here)

> Everything from "## CURRENT CHECKPOINT — 2026-09-10" onward is now history for the prior
> (T1/T2-remediation) campaign, which closed cleanly (F-040 CLOSED, HANDOVER.md SS126). **Do
> not resume from it** for A5 Advancement work — resume from this section.

- **Campaign:** JARVIS A5 Advancement Campaign, per `campaigns/A5-advancement/CAMPAIGN_ORDER.md`
  (committed verbatim, `91b2364`). **Authority-model discrepancy recorded, not resolved** (same
  issue the prior campaign's own Campaign Order raised): see the note at the top of that file
  and `campaigns/B2-tool-registry/HUMAN-PRINCIPAL-DEC-1.md`.
- **Canonical tree:** `C:\Users\DELL\Downloads\jarvis-h0`, branch `master`, HEAD at Phase 1 start
  `397e043`. `git status` clean except pre-existing untracked scratch/log clutter. 12 alternate
  worktrees present, all read-only evidence, none targeted.
- **Phase 1 (state reconstruction) status: COMPLETE.** Per Campaign Order §31, no A5 production
  code was modified this phase — investigation only. Two parallel read-only investigations were
  run (full reports in this session's record; key findings extracted below and in `FINDINGS.md`
  F-041 through F-044).
- **A5 state map (concrete, source-verified):**
  - Real call chain confirmed: `continuous_cycle.run_one_continuous_cycle()` ->
    `coordinator.run_coordinator_cycle()` (AUTHORITY+occupancy, never imports
    `route_entrypoint`/`mission_runner` — enforced by test) -> `continuous_cycle._consume_active_handoff()`
    -> unmodified `route_entrypoint.run_one_step()` -> `MissionRunner.run_step()` — the identical
    function `/route` itself uses. All five H0 gates apply on this path, confirmed by direct
    gate-sequence read.
  - `PlanSafety.validate_plan_graph()` enforced at `continuous_cycle.py` (before dispatch, after
    the one eligibility check) — not inside `MissionRunner` itself (deliberate, per
    `mission_runner.py`'s own docstring; orchestration-layer responsibility).
  - Structurally bounded to Tier-1/2, non-recovery actions only, **by construction**:
    `coordinator.translate_plan_to_steps()` never sets `risk_tier` (defaults to the highest/
    safest band) or `service` (so `RecoveryExecutor`/`RecoveryGuard` are never reached from this
    path) — not a policy choice that could silently drift, a structural absence.
  - `AuthorityEnvelope` (`core/planner.py`) is a frozen dataclass with only immutable-typed
    fields — no mutator API exists anywhere; independently pinned by
    `test_case_j_authority_envelope_is_structurally_immutable`. No self-modification of
    autonomy/risk-tier/authority scope found anywhere in the A0-A5 pipeline (zero matches for
    escalation patterns across all four core pipeline files).
  - **`core/executor.py` (A3) is a second execution path with zero H0-gate coverage** — see
    F-042. Currently unreachable from production (no imports from it in
    coordinator/continuous_cycle/route_entrypoint/mission_runner), scoped to one hardcoded
    write, but not structurally guarded against future accidental wiring.
  - No time-based eligibility cadence exists (F-043) — eligibility is content-plus-streak only.
  - Mid-mission eligibility revocation is not rechecked between steps (F-041) — a real,
    previously-undocumented gap in exactly the dimension Campaign Order §11 asked about.
  - No CLI/systemd entrypoint exists for `continuous_cycle.py`, `objective_selector.py`, or
    `a5_gate.py` (`__main__`/`main()` grep: zero matches in all three). Only `coordinator.py`
    has a CLI, scoped to a manual operator `release` action. Concretely confirms CLAUDE.md's
    "built and reviewed, not activated" framing at the code level, not just documentation.
  - `core/reconciliation_sweep.py` is H0/A4-adjacent (RecoveryGuard/BlastRadius), **not** part
    of the A0-A5 objective pipeline — scope correction, not a defect.
- **Test-evidence baseline (Campaign Order §18's Layers 1-4), reproduced this session:**
  - `pytest tests/test_a1_objective_selection.py tests/test_a5_gate.py tests/test_decision_ledger_concurrency.py tests/test_campaign_registration.py tests/test_eligibility_streak.py tests/test_campaign_state.py tests/test_coordinator.py tests/test_persistent_recovery_authorizer.py -q` -> **131 passed**, zero warnings.
  - `pytest tests/ -k "a0 or a1 or a2 or a3 or a5 or coordinator or continuous_cycle or decision_ledger" -v --tb=short` -> **148 passed, 964 deselected**, zero warnings.
  - Real crash/restart evidence confirmed via genuine OS-process kills (not same-process
    simulation) for A0 (`test_a0_persistent_state.py`, 3 cases), A1 claim durability
    (`test_a1_objective_selection.py`, incl. `test_restart_does_not_reselect_a_claimed_objective`),
    A3 mid-write (`test_a3_bounded_execution.py`, cases J/K/M), and eligibility-streak
    (`test_eligibility_streak.py`). One exception found and logged as F-044 (A5-gate's own
    restart test is same-process simulation only).
  - Real concurrency confirmed via genuine `threading.Barrier`-synchronized multi-thread races
    (decision_ledger, A1 claims, A5-gate, coordinator, campaign_state, continuous_cycle) and
    genuine multi-OS-process races (`test_decision_ledger_concurrency.py::test_synchronized_process_cold_opens`,
    4 real subprocesses). Zero SQLite lock warnings, zero thread exceptions in any captured run.
  - **Not yet done** (Campaign Order §18 Layers 5-6): Fablefy adversarial review of this state
    map/any implementation, and a full end-to-end mission test through governed execution to
    final state under the specific stress conditions §§9-17 name (this phase was investigation
    only, no implementation to review yet).
- **New findings this phase:** F-041 (mid-mission revocation not rechecked, `WAITING_FOR_COUNCIL`),
  F-042 (A3/executor.py ungated second execution path, `WAITING_FOR_COUNCIL`), F-043 (no
  time-based cadence exists, `WAITING_FOR_COUNCIL` on whether one was ever intended), F-044
  (A5-gate restart test is same-process simulation, `OPEN`, ordinary-engineering candidate).
  Full text: `FINDINGS.md`, "A5 Advancement findings" section.
- **Council escalation status:** per Campaign Order §31, the Director stops here and presents
  the state map, findings, and explicit authority questions (F-041/F-042/F-043's framing
  questions) to Council for a scoping ruling before any Codex/Worker implementation begins.
  **Not yet submitted as of this checkpoint** — next exact action.
- **Next exact resumable action:** submit the Phase 1 state map + F-041/F-042/F-043's framing
  questions to Council; await scoping ruling; only then propose/authorize G0 work packages
  (A5-02 onward per the Campaign Order's own recommended sequence, adjusted to whatever Council
  actually authorizes).

---

## CURRENT CHECKPOINT — 2026-09-10, post-Council-review (T1/T2-remediation campaign, historical)

> Everything from "## Campaign identity" onward in this file is the **original state-establishment checkpoint**, written before any implementation began. It is preserved as history, per Council's own instruction ("preserve it as history, but provide a clearly superseding current checkpoint before closure"). **Do not resume from it** — resume from this section.

- **Tranche 1 status:** all five clusters (T1-A, T1-B [+ correction rounds T1-B-fix, T1-B-fix-2], T1-C, T1-D, T1-E) implemented, independently Fablefy-reviewed, and committed. HEAD is no longer `edd27fcd74dcdd505fef33ae5bcaaf60b64b11ab` (the state-establishment starting commit below) — see `git log --oneline edd27fc..HEAD` for the full 14-commit sequence, or `TRANCHE_1_REPORT.md` for the narrative account.
- **Findings:** F-001, F-003, F-004, F-005, F-007, F-012, F-036 `FIXED`; F-006's three named code-correctness sub-defects `FIXED`, F-006 itself `OPEN` (genuine OS enforcement not demonstrable on this Windows machine); F-002 `WAITING_FOR_COUNCIL` (not attempted); F-034 `ACCEPTED RISK` (Council ruling); F-035/F-037/F-038 `OPEN`. Full ledger: `FINDINGS.md`.
- **Governance status:** Tranche 1 was submitted to Council for final review on 2026-09-10. Council's ruling: **"TRANCHE 1 TECHNICAL REMEDIATION ACCEPTED WITH RECORD CORRECTIONS REQUIRED BEFORE CLOSURE. NOT A CERTIFICATION."** — Council independently verified several claims (including re-deriving the T1-B regex fix from git history and running it against the real `core/objection.py` source) and found the underlying technical work sound, but found the Director's own `TRANCHE_1_REPORT.md` and `FINDINGS.md` contained inaccuracies (wrong commit count, imprecise "FIXED" framing for F-006, an overstated review-coverage claim for T1-A, evidence/disposition vocabulary conflation for F-031-F-033, two dropped SS101 findings). Those corrections have been applied to `FINDINGS.md` and `TRANCHE_1_REPORT.md` in the same commit that records this checkpoint. Full ruling text preserved in `HANDOVER.md` and this session's transcript.
- **Council's Tranche 2 scope ruling** (2026-09-10): F-009 (DNS-rebinding/SSRF) selected as primary candidate — authorizes a bounded G0 design + fresh reproduction plan only, not implementation. F-035 (`product_memory.db`) — bounded scope-expansion authorized for inventory/ownership-analysis/classification design only, not blanket protection. Linux verification required before F-006 can close. F-014 and F-011 explicitly deferred, not accepted risk.
- **Authority-model question** (recorded in the original checkpoint below): resolved in practice, not in principle — the Human Principal explicitly directed "use the council and /loop all decisions" during this tranche, and Council itself, when asked, confirmed its rulings are "bounded" and delegated, not a claim of permanent supremacy over the Human Principal. No unresolved conflict remains blocking work.
- **Next exact resumable action:** none pending within Tranche 1 — it is complete pending the Human Principal's own closure decision on the corrected record. A resuming session should read `TRANCHE_1_REPORT.md` and `FINDINGS.md` in full, confirm `git log` matches what's described, and await either Tranche 2 scoping (per Council's ruling above) or further Human Principal instruction.

- **2026-11-28 owner closure — Tranche 1 CLOSED WITH EXCEPTIONS.**
  - **Open exceptions:** F-002 remains `WAITING_FOR_COUNCIL` for C-4 production activation. F-006 remains `OPEN` with `INCOMPLETE-AUDIT` evidence pending Linux verification. F-035 (product memory DB classification and protection), F-037 (checkpoint-path override hardening), and F-038 (unprotected source modules) remain `OPEN`. F-034 is carried as `ACCEPTED RISK` for the restart-only fail-closed latch.
  - **Record corrections:** The independent-review claim in the checkpoint above overstates coverage. T1-A was documentation-only state establishment and had no dedicated adversarial review. Git counts from `edd27fc` are 13 commits through `55a819c`, 14 through `16472ed` (first report), and 15 through `56cfc94` (Council record corrections).
  - **Evidence boundary:** Linux evidence remains a prerequisite for any production-enforcement claim.
  - Recorded by Claude under A3. Evidence: `04-AUDIT-AND-VERIFICATION/decision-prep-2026-11-28/wave1-drafts/SHEETS-F8-F9-F10-B12-DRAFT.md` (branch `records/decision-prep-2026-11-28`), F10.
    Decided by: Aditya (owner), 2026-11-28. Second-person check: pending (Javed).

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
