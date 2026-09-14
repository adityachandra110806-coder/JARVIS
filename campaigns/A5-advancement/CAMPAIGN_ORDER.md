# JARVIS A5 ADVANCEMENT CAMPAIGN ORDER

> Pasted directly into this Claude Code session, 2026-09-14, styled as "Issued by: Council,
> Date: 2026-09-14". Committed verbatim below for durable, git-tracked provenance, following
> the same treatment `campaigns/*/G0-design*.md` files give prior campaign orders (e.g. the
> Tranche 1/T2-remediation orders referenced throughout `FINDINGS.md`/`HANDOVER.md`).
>
> **Authority-model discrepancy, recorded per this order's own §3-equivalent practice rather
> than silently resolved (see `REMEDIATION_STATE.md`'s prior, identical handling of the same
> issue for the Tranche 1 Campaign Order):** this order's §1/§2 assert Council is the sole
> governance authority and instruct never referring to a Human Principal/owner/user. This
> conflicts with a durable, committed repository record —
> `campaigns/B2-tool-registry/HUMAN-PRINCIPAL-DEC-1.md`, which quotes the Human Principal's own
> prior instruction verbatim ("You = Human Principal / ultimate authority... You remain the
> final authority outside any explicitly delegated Council boundary") and states plainly that
> "the Human Principal is the root of authority in this repository's own governance model." No
> record anywhere in this repository establishes the reverse. Per the established precedent,
> this discrepancy is recorded, not resolved in either direction: the Director continues
> surfacing status and genuine blockers to the person operating this session directly, while
> still routing every actual technical/governance ruling through the Council mechanism
> (`codex exec -m gpt-6-astra`, independently verified each time) exactly as the rest of this
> campaign already does. These are not in conflict -- Council is the delegated authority for
> in-scope technical/governance rulings; the Human Principal remains the one who issues, amends,
> or halts the campaign itself.

---

[Full order text below, verbatim as received]

## 0. MISSION

Advance JARVIS toward completion of its A5 autonomous mission-execution capability, using the
established multi-agent separation-of-powers architecture:

Council -> Claude -> Codex -> Raw Evidence -> Fablefy -> Claude Correction -> Codex -> Fablefy
Re-review -> Council

This campaign is not permission to activate every dormant autonomous capability.

The objective is to determine, implement where authorized, test, adversarially review, and
document the remaining A5 work required to make autonomous mission execution genuinely
operational while preserving the project's authority and safety boundaries.

The implementing worker MUST NOT certify itself.
The Executive MUST NOT self-certify.
Fablefy MUST remain adversarial.
Only an actual Council ruling may authorize a governance decision or certification step.

## 1. NON-NEGOTIABLE AUTHORITY MODEL

Council decides scope, resolves ambiguity, authorizes governance-affecting changes, authorizes
activation of dormant systems, decides residual-risk acceptance, decides whether certification
may proceed, performs final governance review.

Claude acts as Executive/Director: decomposes Council-approved scope, assigns implementation
work to Codex, collects evidence, prepares correction packages, coordinates re-review, does not
self-certify.

Codex implements authorized changes, runs tests/experiments, produces commits and raw evidence;
cannot redefine scope, cannot authorize itself, cannot weaken a failed review, cannot declare
its own implementation safe.

Fablefy independently attacks the implementation via a firewalled review packet (no preferred
verdict/reasoning included); searches for bypasses, races, false claims, missing evidence,
authority violations and regressions; produces an independent finding set.

Claude decomposes corrections -> Codex implements -> Fablefy fresh adversarial review -> Council
final governance determination.

## 2. COUNCIL ESCALATION RULE

Any question involving: activation of dormant governance; production behavior; authority
semantics; autonomy level; A5 taxonomy; risk-tier changes; "run_python" authorization/risk
classification; M8; acceptance of residual risk; deletion/disabling of components; architectural
scope; certification; exceptions; scope expansion; interpretation of an ambiguous frozen
contract -- MUST become `WAITING_FOR_COUNCIL`. Do not ask the Human Principal. Do not infer what
Council would decide. Do not manufacture a Council ruling. If Council has not ruled, the
affected work cannot proceed.

## 3. CURRENT AUTHORITATIVE BASELINE

Start from HEAD `397e043`. Verify independently before making changes. Prior cycle established:
F-040 FIXED/CLOSED; eleven-finding remediation cycle closed; latest suite 1355 passed/2 skipped/
0 failed; Council/Fablefy loops actually exercised; F-040 required multiple correction rounds;
no self-authorized governance decision was used. Do not assume these claims remain true --
reproduce.

## 4. FIRST TASK -- STATE RECONSTRUCTION

Canonical tree path/branch/HEAD; `git status`; enumerate `.worktrees/` and alternates (treat as
read-only evidence); inspect HANDOVER.md, FINDINGS.md, REMEDIATION_STATE.md; inspect authoritative
A5 records; identify current A5 implementation boundary, inactive-but-present code, every current
A5 blocker, and the three standing reserved areas (A5 taxonomy authorship; M8 activation;
`run_python` risk-tier items). Do not begin implementation until this is recorded.

## 5. A5 MUST BE RECONSTRUCTED FROM SOURCE

Do not assume the previous A5 description is still accurate. Determine from the repository: what
A5 implements/doesn't; what §6 contains; what's production-reachable vs. dormant; objective
load/claim/persistence/eligibility/cadence/revocation/recovery mechanics; DecisionLedger/
PlanSafety/MissionRunner interaction; what survives restart; crash/interruption behavior;
duplicate-selection/stale-claim/post-revocation-execution prevention; the planning/execution
authority boundary. Produce a concrete A5 state map.

## 6. DO NOT ACTIVATE DORMANT SYSTEMS BY ACCIDENT

A0-A5 dormant pipeline behavior, C-4 objection logging, M8, and `run_python`'s risk
classification/authorization boundary all remain inactive/unchanged unless Council explicitly
authorizes otherwise. No production callers, continuous-cycle wiring, autonomous background
execution, dormant-planner-to-MissionRunner connections, or hidden production reachability may
be created. Any proposed change requiring one of these -> `WAITING_FOR_COUNCIL`.

## 7. A5 TAXONOMY AUTHORITY BOUNDARY

The A5 taxonomy is governance-sensitive. Do not invent/reinterpret/rename/silently finalize
taxonomy semantics. Document ambiguity, identify the exact decision required, produce
alternatives if useful, route to Council, wait. Technical implementation may proceed only within
an already-authorized taxonomy.

## 8. A5 IMPLEMENTATION TARGET

Subject to Council-authorized scope: Objective acquisition -> Eligibility evaluation ->
Claim/reservation -> Plan generation -> PlanSafety -> Trust/approval -> MissionRunner ->
Execution -> Verification -> State update -> Recovery/retry where authorized -> Audit. Every
transition needs explicit authority and failure behavior. No happy-path-only implementation
qualifies.

## 9. OBJECTIVE CLAIMING

Investigate and, where authorized, correct: persistent objective claiming; restart behavior;
duplicate selection; stale claims; claim release/recovery; concurrency; crash recovery;
eligibility cadence. Independently verify `already_claimed` and
`test_restart_does_not_reselect_a_claimed_objective` against the current tree -- do not assume
the previous finding still holds.

## 10. A5 CADENCE/ELIGIBILITY

Verify an actual enforceable eligibility cadence exists -- not merely documented. Any cadence
rule must be mechanically enforced, not just described.

## 11. REVOCATION

Verify behavior when authorization/eligibility is revoked: before planning; after planning;
before dispatch; during execution; after partial execution; restart after revocation; stale
authorization state. A mission must not continue merely because an earlier authorization existed
if actual authority semantics require revocation to stop it. Discover the authoritative contract
first; do not invent revocation semantics.

## 12. CRASH/RESTART BEHAVIOR

Evaluate A5 as a stateful system. Test process crash, worker restart, Runtime recreation, partial
mission completion, claim/objective/audit persistence, recovery state, duplicate-execution
prevention. Reproduce SQLite-limitation effects under realistic concurrency if relevant. Warnings
are evidence -- do not report a concurrency test as clean while lock/barrier/thread warnings
indicate otherwise.

## 13. CONCURRENCY

Survive realistic concurrent access to shared durable state: simultaneous claims/dispatch,
restart races, duplicate claims/execution, stale claims, multiple Runtime instances/worker
processes. Use actual concurrency, not sequential simulation. Any race found becomes a durable
finding.

## 14. PLAN -> EXECUTION BOUNDARY

Verify A5 cannot bypass PlanSafety, Trust/Approval, ScopeGuard, KillSwitch, MissionRunner, audit
requirements. A5 chooses/produces an objective; it does not directly execute arbitrary actions.
A5 must consume the existing governed execution path -- no second execution path.

## 15. "AUTONOMOUS IN OPERATION, NOT AUTONOMOUS IN AUTHORITY"

A5 may select authorized work, plan, execute authorized actions, monitor, recover within
authorized boundaries, continue across long-running missions. A5 may NOT redefine its authority,
approve its own high-risk actions, modify governance policy, elevate its autonomy level, bypass
Council, modify safety gates, accept its own residual risk, or activate dormant governance
mechanisms.

## 16. RECOVERY

Investigate RecoveryAuthorizer/RecoveryGuard: what persists vs. reconstructed; authorized-once
vs. per-dispatch; restart survival; limit enforcement; blast-radius counter interaction; whether
TIME limits are actually wired; whether recovery could accidentally become an authority
escalation. Do not introduce new recovery policy without Council authorization; technical
defects in an already-authorized mechanism may be fixed within scope.

## 17. DECISION LEDGER

Verify against A5 requirements: concurrent cold-open behavior; cross-thread behavior;
durability; immutability; tamper evidence; restart behavior; ordering; duplicate records; crash
windows. Escalate governance-semantic changes to Council; technical-correctness changes may stay
in scope.

## 18. TEST STRATEGY

Every critical A5 invariant needs: Layer 1 unit; Layer 2 integration (A5 -> PlanSafety ->
Trust/Approval -> MissionRunner); Layer 3 persistence (restart/crash/durable state); Layer 4
concurrency (real concurrent workers/processes); Layer 5 adversarial (Fablefy bypass attempts);
Layer 6 end-to-end mission (objective acquisition through governed execution to final state). A
green unit suite alone does not establish A5 readiness.

## 19. NO TEST WEAKENING

Never delete a failing test, weaken an assertion, skip a test because it exposes a defect, alter
expected behavior to fit the implementation, replace an integration test with a unit test, or
mock away the security boundary. If correct behavior is unclear -> `WAITING_FOR_COUNCIL`.

## 20. FABLEFY REVIEW PACKET

Firewalled: exact commit/diff, relevant source, tests, repro scripts, raw outputs, applicable
contracts, findings ledger, claimed remediation, known limitations. No preferred verdict,
persuasive reasoning, or unsupported claims. Fablefy attacks independently.

## 21. FABLEFY ATTACK OBJECTIVES

Duplicate objective claims; restart-based bypass; stale authorization; revocation bypass;
concurrency races; crash-window inconsistencies; direct execution-path bypass; PlanSafety/
KillSwitch/ScopeGuard bypass; audit omission; state corruption; stale-state reuse; malformed
objective inputs; authority escalation; hidden production reachability; test-only fixes;
documentation/code divergence. A Fablefy PASS does not itself constitute Council approval.

## 22. REVIEW FAILURE LOOP

Fablefy finding -> Claude correction package -> Codex implementation -> new evidence -> fresh
Fablefy review. Never close a finding through wording changes unless the finding genuinely
concerns wording; never downgrade a technical defect to "documentation" merely because the
documentation changed.

## 23. ROLE INDEPENDENCE

If Claude and Fablefy run through the same underlying model/provider/interface,
`ROLE_SEPARATION = SIMULATED / NON-INDEPENDENT` must be recorded. Spawning another subagent does
not automatically establish independence. If genuine independence is unavailable ->
`WAITING_FOR_INDEPENDENT_REVIEW`. Do not bypass the gate.

## 24. G0/G1

Discover the repository's actual convention; do not invent artifact names if one already exists.
For every safety-critical A5 change: G0 design/review -> Codex implementation -> tests/evidence
-> G1 Fablefy adversarial review -> Council review where governance authority is implicated ->
merge only when applicable gates are satisfied. Do not merge around an unavailable review.

## 25. COMMIT DISCIPLINE

Small coherent commits. Recommended sequence (adjust to actual G0/G1 convention if different):
A5-01 state reconstruction/baseline; A5-02 contract/state-map corrections; A5-03 eligibility/
claiming; A5-04 persistence/restart/recovery; A5-05 concurrency hardening; A5-06 governed-
execution integration; A5-07 adversarial regression suite; A5-08 documentation/evidence
reconciliation.

## 26. CONTINUITY

Update `REMEDIATION_STATE.md` after every meaningful work-cluster: current HEAD, completed work,
evidence, tests, findings, review state, blocked items, Council decisions, exact next action.
Preserve existing HANDOVER versioning convention; append superseding state, never rewrite
history deceptively.

## 27. FINDINGS

Every newly discovered issue gets a stable finding ID in `FINDINGS.md`, using exactly the
existing evidence-state and disposition vocabularies. No finding disappears because it's
inconvenient.

## 28. COMPLETION BAR

A5 is not complete because tests are green, a plan generates, one mission succeeds, a demo
works, or documentation says it's autonomous. Requires evidence the authorized path works under
normal execution, restart, failure, recovery, concurrency, revocation, KillSwitch, safety gates,
audit requirements, and adversarial attempts.

## 29. FINAL EVIDENCE PACKAGE

Produce `A5_ADVANCEMENT_REPORT.md`: architecture; starting state; exact changes/commits; test
results; persistence/concurrency/failure-recovery/authority-boundary evidence; Fablefy findings;
correction history; remaining findings; unresolved governance questions;
`WAITING_FOR_COUNCIL`/`WAITING_FOR_INDEPENDENT_REVIEW` items; recommended next stage. Must
distinguish IMPLEMENTED from VERIFIED from ADVERSARIALLY REVIEWED from COUNCIL-ACCEPTED.

## 30. CERTIFICATION PROHIBITION

May produce an evidence package and recommendation. May NOT independently declare H0 certified,
A5 certified, production ready, autonomous production safe, GREEN, or final certification. If
evidence appears sufficient for a certification gate: state "READY FOR COUNCIL REVIEW", not
certified. The certification decision belongs to Council.

## 31. FIRST EXECUTION PHASE

Do NOT immediately modify A5 production code. First execute only: canonical-tree verification;
current-state reconstruction; authoritative A5 contract discovery; baseline test reproduction; A5
reachability map; remaining-blocker identification; taxonomy/authority boundary identification;
persistence/concurrency architecture inspection; creation/update of `REMEDIATION_STATE.md`;
creation/update of relevant findings artifacts; proposed G0 work packages. Then stop at the
checkpoint. Claude must present the resulting work plan and any authority questions to Council.
Only after the applicable Council ruling and G0 approval may Codex begin the corresponding
implementation package.

## 32. CORE PRINCIPLE

The objective is not "make A5 look autonomous." The objective is: make A5 genuinely capable of
autonomous operation while preserving the principle that autonomy in operation never becomes
autonomy in authority. Every claim must be supported by evidence. Every authority decision must
come from Council. Every implementation must come from Codex within authorized scope. Every
safety-critical implementation must survive independent adversarial attack. Every failed attack
must produce correction, new evidence, and fresh review. Every final advancement decision remains
with Council.

COUNCIL DECIDES. CLAUDE DIRECTS. CODEX BUILDS. FABLEFY ATTACKS. CLAUDE CORRECTS. CODEX FIXES.
FABLEFY RE-ATTACKS. COUNCIL DETERMINES WHETHER THE EVIDENCE IS SUFFICIENT TO ADVANCE.
