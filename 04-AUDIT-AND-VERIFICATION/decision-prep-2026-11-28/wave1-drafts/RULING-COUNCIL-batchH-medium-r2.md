# Council batch H — 30 open Medium findings

Ruled by: Council (delegated by Aditya, 2026-11-28). Second-person check: pending (Javed).

Aditya may overrule any ruling. Javed performs the human reviews and is the only person authorized to merge reviewed PRs. Claude records the rulings and coordinates the approved work. Codex workers may prepare the scoped feature branches below. Master remains protected from direct pushes. B4 remains deferred. [Decision log, lines 138 and 157–172](/C:/Users/DELL/Downloads/JARVIS-OPEN-DECISIONS-2026-11-27.md:157)

I read the rev2 draft, independent cross-check, pinned source and findings at `87aaf21`, and applicable local PR and ruling records. I ran no tests or host probes and made no writes. PR references describe local evidence and recorded approvals. The F-131 and F-133–F-137 rows are outside this batch and exist on the PR #3/#12 stack. PR #17’s approved changes are stale-row notes for F-100 and F-116. [Decision log, lines 131, 145 and 211](/C:/Users/DELL/Downloads/JARVIS-OPEN-DECISIONS-2026-11-27.md:211)

**Codex worker branches.** One worker branch each for planner and lesson inputs (F-019, F-025), capability demos (F-027, F-028), interpreter scanner (F-110 with the already-approved F-127 work), and persistent claim scans (F-124). Keep separately reviewable commits and evidence for each finding. Those scopes touch no frozen or protected file at `87aaf21`.

### F-019

RULING: APPROVE fix. Authorize `core/planner.py` to snapshot `allowed_means` and `high_risk_means` as `frozenset` at construction, with focused tests. This supersedes the prior hold for these two fields only.

Reasons:

- The frozen envelope retains the supplied collection objects. `core/planner.py:67–80`
- The observed mutation concerns `allowed_means`. A list in `high_risk_means` can fail at the later union. `FINDINGS.md:130`, `core/planner.py:158–163`
- The union retains the built-in high-risk set. Freezing the inputs addresses the defect at construction. `core/planner.py:77–80,158–163`

Conditions: Codex implements on the planner and lesson inputs branch. Javed checks mutation isolation for both fields, existing callers, and preservation of the built-in high-risk set.

Dissent / risks: The class advertises immutability for other collection fields too. The evidence and this fix cover the two named fields.

### F-020

RULING: DEFER implementation until the selected Trusted Controller design clears the SS183 review and adoption process and the exact AutonomyDial scope is approved. Reviewer scoping and A5 inactivity are **ALREADY DECIDED**. `Decisions:177,181,185,193–196`

Reasons:

- The autonomy raise check uses a plain boolean. `core/autonomy.py:102–123`
- `permits_planning()` has no production caller in the pinned tree, leaving the planning distinction unwired. `core/autonomy.py:155–158`, `HANDOVER.md:10441`
- The selected architecture puts polkit inside the isolated controller. AutonomyDial remains frozen. `REMEDIATION_STATE.md:173–176`, `Decisions:177`

Conditions: Claude supplies the refreshed B1 brief. Javed reviews after accepting the role. Aditya records the case-specific SS183 substitution and decides adoption of Javed’s verdict. Claude then returns the exact dial and planning-policy scope with F-049 and F-050.

Dissent / risks: Authentication for a dial raise and enforcement of the planning distinction are separate obligations. Review must account for both. `Decisions:193–195`

### F-021

RULING: APPROVE accepting the per-step configuration lifetime risk for the documented root-managed launch path. Record the lifetime and the injected-runtime distinction.

Reasons:

- `/route` constructs a fresh runtime on its ordinary step path. `core/route_entrypoint.py:475–483`
- Runtime construction derives recovery authorization from the process environment. `core/bootstrap.py:76–82`
- The documented service setup sources a root-owned environment file. `HARDWARE_RUNBOOK.md:189–217,301`

Conditions: Claude prepares a record or runbook note coordinated with PR #1. Explain that a fresh runtime reads the current **process environment**, and that an injected or reused runtime keeps its constructed configuration. Javed checks the note. Reopen if a launch path accepts recovery policy from an untrusted environment or requires a stable policy snapshot across steps.

Dissent / risks: Different launch environments can still yield different policies. Risk acceptance depends on the documented ownership and launch assumptions.

### F-022

RULING: DEFER the blast-radius time and window configuration until a protected `core/bootstrap.py` scope expressly includes F-022, or the approved recovery policy requires a time restriction before operation.

Reasons:

- `BlastRadius` defaults to a 3,600-second window with no allowed-hours restriction. `core/recovery_authorization.py:87–94`
- Bootstrap wires width and total only. `core/bootstrap.py:76–82`
- The current bootstrap exception is purpose-limited to the named KillSwitch work. `FINDINGS.md:133`, `Decisions:177`

Conditions: On either trigger, Claude brings an exact proposal covering defaults, timezone and hour-boundary semantics, and fail-closed handling of malformed settings. Javed reviews the proposal and any eventual PR.

Dissent / risks: Width and total limits leave a gap for a policy that requires authorized hours. Treat such a requirement as a pre-operation blocker.

### F-023

RULING: APPROVE accepting caller-enforced phase ordering for the current MissionRunner write scope.

Reasons:

- The phase methods append records independently. `core/audit_log.py:458–493`
- MissionRunner supplies the production phase transitions found in the pinned caller check. `core/mission_runner.py:1379–1385,1461,1482,1713,1767,1794`
- Reconstruction represents a missing outcome as `UNKNOWN`, preserving uncertainty after an incomplete execution. `core/audit_log.py:500–550`, `FINDINGS.md:134`

Conditions: Claude records the scope of acceptance. Javed rechecks it before any additional production phase writer is admitted or if a supported path is shown to produce out-of-order phases. F-101 retains its own disposition for cross-store divergence.

Dissent / risks: Caller discipline can regress. A valid chain alone cannot establish that the sequence of phases was semantically valid.

### F-024

RULING: DEFER the residual identity fixes pending an exact protected-file proposal. The F-119 full-string validation fix is **ALREADY DECIDED**. `Decisions:225`

Reasons:

- `STRICT` and `SEALED` share a canonical check while their comments describe different rollout phases. Non-string inputs can surface a raw type error. `core/identity.py:82–86,97–115`
- `audit_ids()` interpolates identifiers, and the pinned caller check found a test caller. `core/identity.py:130–149`, `tests/test_h0.py:769`
- `/route` validates the mission ID, while MissionRunner’s cited check is on the derived correlation ID. Both source paths subject to a potential fix are protected. `core/route_entrypoint.py:487–494,599–601`, `core/mission_runner.py:369–375`, `security/scope_guard.py:66–89`

Conditions: Claude returns a caller census and exact `identity.py` scope for the supported table/column pairs and `InvalidId` behavior, coordinated with F-119. Before approving a production caller that constructs MissionRunner directly, return a separate mission-ID validation and legacy-compatibility proposal. Javed reviews both. Keep the shared `STRICT`/`SEALED` predicate as rollout semantics unless evidence establishes a missing distinction.

Dissent / risks: Direct callers rely on their current inputs being valid. A restrictive audit identifier contract can also break legitimate migration tooling if the supported pairs are incomplete.

### F-025

RULING: EDIT the fix. Validate `RenderedLesson` field shape and finite numeric values, and skip malformed rules during per-rule extraction and conversion. Strategy membership stays in `sanitize_lessons()` using the caller’s `allowed=` set or the default.

Reasons:

- The frozen dataclass declares fields without validating them. `core/plan_safety.py:179–186`
- Confidence and observation extraction and conversion can raise before a lesson is appended. `core/plan_safety.py:201–215`
- The empty default is already resolved. The two cycle entry points require `high_risk_actions`, and registry wiring remains unverified. `core/continuous_cycle.py:249–253,478–485,500–506`, `FINDINGS.md:136`

Conditions: Codex implements on the planner and lesson inputs branch. Javed checks a malformed rule followed by a valid one, nonfinite confidence, a custom allowed strategy, and ordinary rendering. Claude retains the registry-wiring question as open before A5 activation.

Dissent / risks: Dropping malformed rules reduces the lessons available to the planner. The tests must establish that a bad rule leaves valid peers usable.

### F-026

RULING: DEFER governance closure until Javed has reviewed a pinned inventory and determined which missing artifacts require current review or historical reconciliation.

Reasons:

- B-2 and C-4 have G0 designs with no matching G1 in the pinned campaign directories. `FINDINGS.md:137`, `campaigns/B2-tool-registry/G0-design.md:1`, `campaigns/C4-disagree-loudly/G0-design.md:1`
- A5 has a paired contract review and an implementation G1 whose matching G0 remains unidentified. `FINDINGS.md:137`, `campaigns/A5-event-class-taxonomy/G1-review-checker-implementation.md:1`
- The evidence-closure and retrospective directories raise a separate question about whether G0/G1 pairing applies. `HANDOVER.md:10446`, `DISPOSITIONS-MEDIUM-DRAFT.md:79–84`

Conditions: Claude inventories dated source records and determines which pairings can be established from them. When Javed accepts the role and the inventory is ready, he checks applicability and performs any required current human reviews. Date new reviews as new work and retain any unresolved historical gaps.

Dissent / risks: Alternate historical records may satisfy some pairings. Filenames alone cannot establish review coverage.

### F-027

RULING: APPROVE a disclosure-only fix in the module docstrings for `deployment`, `voice`, `smart_home`, `cross_device_sync`, and `security_assistant`. Their lifecycle and classification are **ALREADY DECIDED**. `Decisions:202–204`

Reasons:

- The register identifies the five H0 disclosure omissions. `FINDINGS.md:138`
- Scheduling has an existing, explicit description of operation outside the H0 gates. `capabilities/scheduling.py:35–41`
- The product ruling limits these capabilities to their respective demo or development roles for this deployment scope. `Decisions:202–204`

Conditions: Codex updates only the five docstrings on the capability demos branch. Each disclosure must describe the actual H0 boundary and applicable usage scope. Coordinate the `cross_device_sync.py` hunk with PR #1. Javed verifies the docstrings against behavior, and Claude records the disclosure fix after merge.

Dissent / risks: Disclosure improves operator understanding. Any proposal to admit these paths to production still needs a gate and lifecycle disposition.

### F-028

RULING: EDIT the fix. Replace the direct-entry demo’s real task registration with an explicitly labeled simulation. Scope the change to `capabilities/scheduling_demo.py` and focused tests.

Reasons:

- The direct demo calls the scheduler and asserts after task creation. `capabilities/scheduling_demo.py:35–44`
- Cleanup runs later, so an intervening failure can leave external state behind. `capabilities/scheduling_demo.py:45–58`
- The finding concerns real task creation outside MissionRunner, audit and authorization. Scheduling already has a Windows demo/development role. `FINDINGS.md:139`, `Decisions:204`

Conditions: Codex implements on the capability demos branch. Javed checks that direct invocation has zero real scheduler calls and that output clearly labels the simulated lifecycle. Claude records the fix after merge. A future live demonstration requires its own gated design.

Dissent / risks: The simulation gives up live Windows integration evidence. It is evidence of demo behavior only.

### F-035

RULING: DEFER registry implementation and closure until the authorized inventory, legitimate-write analysis and classification design support an exact registry proposal. The open Tranche 1 exception is **ALREADY DECIDED**. `Decisions:152`

Reasons:

- Two harnesses use the persistent `product_memory.db` store. `capabilities/demo_harness.py:97–105`, `capabilities/memory_documents_integration_harness.py:83–91`
- The register already authorizes bounded classification design. Its scanner-prefix disclosure correction leaves the store unclassified. `FINDINGS.md:146`
- The registry is protected. The B6 exception covers named KillSwitch purposes. `security/scope_guard.py:78–84`, `Decisions:177`

Conditions: Claude completes the authorized inventory of readers, writers, placement, ownership and safety reliance. Javed reviews the proposed classification and rationale. Return the named registry change for approval once that evidence supports either classification.

Dissent / risks: A broad exemption could outlive the present demo use. The classification must state which new use would invalidate its rationale.

### F-038

RULING: DEFER implementation until a reviewed protected-file proposal covers the three exact source entries. The open Tranche 1 exception is **ALREADY DECIDED**. `Decisions:152`

Reasons:

- `core/objection.py`, `core/plan_safety.py`, and `core/decision_ledger.py` are absent from the protected source set. `FINDINGS.md:151`, `security/scope_guard.py:66–101`
- Registry entries for related runtime stores do not classify the source modules. `security/protected_state_registry.py:83–145,269–291`
- The lockstep test ties protected source paths to the ScopeGuard exact list. `tests/test_protected_state_registry.py:38–43`

Conditions: Claude prepares a three-path classification proposal covering both protected security files, rationale, and lockstep coverage. Javed reviews it before the exact edit scope returns to Council. The B6 permission is limited to its named purposes. `Decisions:177`

Dissent / risks: ScopeGuard covers its declared write boundary. Installed OS ownership and ancestry still require their own evidence.

### F-046

RULING: DEFER live validation and closure until B4 provides an approved Linux/systemd host and the relevant host gates are cleared. Credit the previously accepted repository remedy.

Reasons:

- Stage 10 provisions a bounded practice-unit policy. The recovery executor uses the executable binding. `HARDWARE_RUNBOOK.md:456–535,560–564`, `core/recovery_executor.py:140–166`
- The recorded acceptance explicitly leaves installation, live validation, activation and closure at separate gates. `FINDINGS.md:179`, `HANDOVER.md:12239–12257`
- F-093/F-094 block end-to-end validation, and the later F-132 design must account for withdrawal of the practice grant during its proposed cutover. `PR #1 HARDWARE_RUNBOOK.md:850–860`, `Decisions:188,224`

Conditions: Claude retains this as environment-limited. After B4, Aditya handles authorized privileged setup, Javed reviews practice-unit allow/refusal evidence, and Claude returns it for disposition. End-to-end testing waits for F-093/F-094 clearance. Production activation and closure retain their recorded gates.

Dissent / risks: Offline policy evidence cannot establish the effective policy, service identity or confinement on the selected host.

### F-049

RULING: DEFER implementation and closure until the selected controller design clears the authorized SS183 review and adoption process. The B1 scoping and A5 activation hold are **ALREADY DECIDED**. `Decisions:181,185,193–196`

Reasons:

- The dial’s boolean raise and the handoff read are separate authority gaps that can compose. `core/autonomy.py:102–123`, `core/coordinator.py:371–380`
- The consumer copies and graph-validates the handoff steps. The prior assessment remains a conditional source trace with other gates still in effect. `core/continuous_cycle.py:330–334,367–376`, `FINDINGS.md:191`
- The selected design addresses operator authority and handoff-producer trust and is held at SS183. `REMEDIATION_STATE.md:173–176`, `HANDOVER.md:19385`

Conditions: Claude includes the combined authority analysis in the B1 material. Javed reviews both principals and the state-store boundary under the case-specific process. Aditya decides adoption. Return the exact controller implementation scope before any implementation or proposed A5 activation.

Dissent / risks: There is no demonstrated end-to-end production escape. Evidence that an additional independent gate fails would require severity reassessment.

### F-050

RULING: DEFER the consume-path safeguard and producer-trust fix under the existing controller hold. B1 review scoping is **ALREADY DECIDED**. `Decisions:181,193–196`

Reasons:

- The coordinator read delegates authorization and plan safety to the caller. `core/coordinator.py:371–380`
- The cycle retrieves and graph-validates stored steps, leaving producer identity unresolved. `core/continuous_cycle.py:330–334,367–376`, `FINDINGS.md:233`
- The existing hold expressly includes F-050 alongside F-020/F-049. `HANDOVER.md:15233–15236,19385`

Conditions: Claude includes consume-side rejection of service-bearing handoff steps as a bounded safeguard for Javed to evaluate. After SS183 adoption, return an exact implementation scope and verification of legitimate resumed handoffs. Keep producer authentication as a closure condition.

Dissent / risks: Rejecting service-bearing steps reduces reachable behavior on this path. It leaves producer identity unresolved for other handoffs.

### F-076

RULING: EDIT to accept the duplicated retry implementation as a maintenance risk. Record paired review when either retry policy changes. Keep the current implementations.

Reasons:

- The idempotency cold-open path has a six-attempt bound and its own retry loop. `core/idempotency.py:133–151`
- The persistent guard path explicitly mirrors that policy while opening a different store. `infrastructure/persistent_guards.py:131–149`
- The register already corrects the old claim about campaign-state retry and retains only the duplication concern. `FINDINGS.md:259`

Conditions: Claude records the pairing. Javed compares retryable errors, backoff and termination behavior when either path changes. Reopen on unexplained divergence or measured cold-open failures attributable to this duplication.

Dissent / risks: A constant-equality test would miss differences in exception filtering and timing. Paired review depends on the relationship remaining visible.

### F-090

RULING: DEFER as recorded — **ALREADY DECIDED**. Use the existing PR #1 runbook remedy, with merge held for a real Linux Gate B PASS and Javed’s review. `Decisions:131,138,206,225`

Reasons:

- The pinned runbook’s layout and the guard’s immediate-parent report leave the ancestor ownership issue open. `HARDWARE_RUNBOOK.md:74–79,101–106`, `security/scope_guard.py:282–297`
- PR #1 documents root-owned ancestors and app code, explicit runtime write locations, and corrected dependency setup. `PR #1 HARDWARE_RUNBOOK.md:68–83,317–341`
- The register requires command-sequence and Linux ownership, replacement and legitimate-write evidence. `FINDINGS.md:273`, `PR-BODY-pr1.md:17–28`

Conditions: Claude carries the evidence checklist forward against the exact reviewed PR head. Aditya provides the approved Linux window under B4. Javed performs the required security and deployment review and merges only after the recorded hold clears. Keep F-090 open until its documented evidence and disposition are recorded.

Dissent / risks: Hermetic results and a runbook review cannot establish the behavior of the installed ownership chain. Ancestor-chain preflight changes require their own protected scope.

### F-094

RULING: DEFER implementation under the existing P1 hold. The B4 host deferral and daemon-entry hold are **ALREADY DECIDED**. `Decisions:138,206`

Reasons:

- The confined sweep unit permits writes to `/srv/jarvis/data`, while shared preflight requires a writable workspace. `HARDWARE_RUNBOOK.md:382–384`, `core/bootstrap.py:110,142–143`
- A failed preflight exits before sweep and heartbeat work. `core/reconciliation_sweep.py:124–145`
- P1’s approved design is held behind the F-090 review/disposition/commit sequence and F-092 Gate B, security review and disposition. PR #1 explicitly leaves F-094 unresolved. `FINDINGS.md:277`, `COUNCIL_RULING_O2-P1-G1.md:1,15`, `PR #1 HARDWARE_RUNBOOK.md:592–597`

Conditions: Claude returns the exact P1 scope after those prerequisites clear. Javed reviews confinement, legitimate writes, a completed sweep and a fresh heartbeat in the approved Linux layout. Preserve prescribed preflight and write restrictions. Track F-093 as a separate deployment blocker.

Dissent / risks: Starting the service or timer proves neither successful confined preflight nor heartbeat publication.

### F-101

RULING: DEFER implementation until the existing CP-10 v5 candidate is pinned to its actual parent and returned for the outstanding implementation decision. Use the reviewed read-only advisory proposal.

Reasons:

- The ledger-complete write precedes the audit outcome write. `core/mission_runner.py:1425–1430,1461,1482`
- CP-10 v5 already provides a bounded three-path candidate and reviewed Linux evidence. `COUNCIL-B56/RESULT.md:26–30`, `R-cp10-impl-package-v5-linux-r2-8eff01d/RESULT.md:7–13`
- The proposed advisory reports divergence without granting corrective writes or retry authority. `FINDINGS.md:284`

Conditions: Claude presents the existing candidate, actual parent, exact paths and applicability evidence. Javed checks the candidate and any evidence affected by a rebase. Council decides the bounded implementation scope, including the protected preflight touch, before product edits proceed.

Dissent / risks: The advisory can be incomplete under changing state. Sampled Linux cases do not establish universal snapshot consistency or atomicity.

### F-104

RULING: DEFER implementation until B4 makes the CP-12 target-host proof possible and the exact reconciled CP-12 packet receives its separate implementation decision.

Reasons:

- Recovery, health-probe and Codex child environments are inherited at the cited sites. The binding already forwards spawn keyword arguments. `core/recovery_executor.py:159–166,217–224`, `core/codex_cli_dispatcher.py:239–255`, `core/f108_output.py:23–28`, `security/exec_verify.py:101–106`
- The accepted r3 proposal names six paths and requires sourced review of each needed environment key plus host evidence. `COUNCIL-B55/RESULT.md:11–17`
- The accepted r4 plan is a procedure. Separate launcher-to-worker inheritance remains visible. `COUNCIL-B58/RESULT.md:25`, `core/f108_launcher.py:139–143`, `core/f108_worker.py:69–75`

Conditions: Claude preserves the packet’s reviewed scope and tracks launcher-to-worker inheritance separately. After B4, Aditya enables the approved host checks. Javed verifies service-account HOME and credential provenance, minimal-environment Codex operation, practice action and probe behavior, polkit, and individual key rules. Return the exact candidate and evidence for implementation disposition.

Dissent / risks: Environment inheritance establishes a potential exposure path. The reviewed record has no evidence of actual credential disclosure. `FINDINGS.md:287`

### F-106

RULING: DEFER implementation until a bounded CP-31 implementation proposal based on the accepted G0 r2b is reviewed and its exact frozen-file exceptions are approved.

Reasons:

- Safety, autonomy and sweep paths change state outside the MissionRunner audit flow. The register also calls out coordinator release. `core/safety.py:176–188`, `core/autonomy.py:102–123`, `core/reconciliation_sweep.py:124–154`, `FINDINGS.md:289`
- CP-31 r2b already has design acceptance for the equal-level race and sweep audit-abort paths. `COUNCIL-B56/RESULT.md:13`
- B6 covers named KillSwitch work. AuditLog is staged and AutonomyDial frozen. `Decisions:141,177`

Conditions: Claude prepares the already-permitted bounded proposal against the current parent, covering the named state changes and failure ordering. Javed reviews proof of audit-independent halt and autonomy lowering, and of no completed-pass heartbeat after sweep audit abort. Return the exact touches for approval before implementation.

Dissent / risks: A caller-only wrapper can miss direct state changes. Synchronous audit coupling can impair an urgent halt.

### F-108

RULING: DEFER operational acceptance and closure until a reviewed production verifier and real Linux/systemd evidence establish both bounded return and terminal descendant containment. Record the implemented supervision as partial remediation.

Reasons:

- `/route` invokes parent supervision with a separate launch path and deadline. `core/route_entrypoint.py:589–591`, `core/f108_supervision.py:186–226`
- The launcher refuses Windows and has no positive production containment verifier. `core/f108_launcher.py:133–138,177–194`
- The prior ruling requires target-host lifecycle evidence, including timeout and refusal cleanup, before operational acceptance. `COUNCIL-B24/RULING.md:3,10–13,24–31`

Conditions: Claude records `a20f9a1` and prepares a bounded verifier proposal tied to identifiable workers, descendants and the host lifecycle. Javed reviews it. After B4 and approval of the exact test scope, Aditya authorizes the host window and Javed reviews real-tool elapsed time, timeout and refusal cleanup, and retained process identities. Return for operational and closure decisions.

Dissent / risks: Timely return is compatible with surviving work. A successful test double or a single process-group observation cannot establish terminal containment.

### F-110

RULING: EDIT the fix. Consume UTF-8 BOMs and make a selected file’s syntax, decoding or read failure explicitly mark the CLI scan incomplete. Preserve exit `1` when a CRITICAL finding is present. Use exit `2` for incomplete scans without CRITICAL findings, and `0` for completed scans without CRITICAL findings.

Reasons:

- The current reader uses plain UTF-8 and reports these scan failures at INFO. `tools/interpreter_trace.py:497–502`
- CLI success currently depends on CRITICAL count alone. Severity promotion to HIGH would still exit successfully. `tools/interpreter_trace.py:583–613`
- PR #10 supplies a strict expected failure for the BOM case. Its approval and the adjacent F-127 scanner scope are **ALREADY DECIDED**. `PR #10 tests/test_fable_periph_interpreter_trace.py:480–487`, `Decisions:131,225`

Conditions: Codex coordinates the same scanner worker branch with the approved F-127 file-closure and coverage work. Keep the F-110 exit-contract change reviewable on its own. Reuse the PR #10 test as a passing regression. Javed checks CLI callers, text and JSON diagnostics, each failure class, and the mixed CRITICAL/incomplete case.

Dissent / risks: Consumers may currently treat exit `2` as invocation failure. The incomplete diagnostic must be explicit, and callers that interpret `2` need review.

### F-111

RULING: APPROVE as recorded — **ALREADY DECIDED** under B10. Prepare durability evidence and a proposed Runtime integration and operator plan only. F-111 and F-002 stay open. `Decisions:132,180,224`

Reasons:

- Checkpoint publication precedes transaction start, and verification refuses multiple uncommitted checkpoints. `core/objection.py:255–268,289–319`
- The recorded injected failures show recording refusal. The actual killed-after-checkpoint behavior and recovery remain evidentiary requirements. `ITEM-10-OBJECTION-WEDGE-linux.txt:2–10`, `FINDINGS.md:294`
- PR #6 addresses other F-015 sub-claims. Aditya expressly requires the sub-claim 2 fix before wiring. `PR-BODY-f015.md:4–10`, `Decisions:131–132`

Conditions: Claude coordinates the B10 evidence and proposed plan. Javed reviews killed-after-checkpoint single-orphan behavior, consecutive post-checkpoint failures, refusal and recovery authority, and whether the F-107 admission hold applies. Return a separate wiring decision only after the F-111 evidence and the authorized, verified F-015 sub-claim 2 fix.

Dissent / risks: Moving `BEGIN IMMEDIATE` earlier removes the tested transaction-start window but still permits a later pre-commit orphan.

### F-114

RULING: APPROVE as recorded — **ALREADY DECIDED**. Use PR #5’s existing test-only fix. `Decisions:131`

Reasons:

- The pinned test samples wall time for admission separately from the launcher’s fake clock. `tests/test_f108_proposal.py:244–248,267–268`
- PR #5 uses one test-owned clock and records focused Windows and WSL results. `PR #5 tests/test_f108_proposal.py:244–249`, `PR-BODY-f114.md:6–9`
- The historical T2 failure remains a failed gate with its cause unproven. T2/T3 retain their own exact-tree evidence and disposition. `FINDINGS.md:297`

Conditions: Javed verifies the approved head, regression assertions and exact-tree evidence before merging. Claude records the test remedy when it lands and preserves the historical gate and dependent holds.

Dissent / risks: The synthetic clock step establishes a failure mechanism. The historical T2 event could have another cause.

### F-117

RULING: DEFER canonical service admission until host name semantics are verified and a reviewed proposal covers protected admission paths and existing durable claims.

Reasons:

- Authorization folds service identity, while reservation and claim storage retain the raw service string. `core/recovery_authorization.py:132–137`, `infrastructure/guards.py:94–102`, `infrastructure/persistent_guards.py:192–193`
- Whole-string validation remains a separate concern in the service validator. The proposed admission path touches protected MissionRunner. `core/recovery_executor.py:74–79,111–116`, `core/mission_runner.py:455–460,503–517`
- New input validation cannot repair claims already stored under raw names. `FINDINGS.md:300,307`, `infrastructure/persistent_guards.py:507–529`

Conditions: After B4, Aditya makes the authorized systemd host available and Javed verifies accepted naming, aliases and case behavior. Claude returns a canonical identity and whole-string validation proposal with exact files and safe handling of existing claims. F-124 can proceed independently.

Dissent / risks: A canonicalization rule chosen before the host evidence could collapse genuinely distinct units or reject names the manager legitimately accepts.

### F-120

RULING: EDIT to accept the residual risk only for isolated Windows development and demos under the approved Ubuntu production scope.

Reasons:

- The observed alias behavior concerns an absent protected file on Windows. The registered evidence also identifies declared-path and dispatcher boundaries. `FINDINGS.md:303`, `security/scope_guard.py:66–69,153–175`
- PR #10 pins the absent-file alias cases with strict expected failures. Its test approval is **ALREADY DECIDED**. `PR #10 tests/test_fable_periph_scope_guard.py:97–110`, `Decisions:131`
- The production target is Ubuntu, with unresolved capabilities kept in isolated demo/dev. `Decisions:202–204`

Conditions: Claude records the platform and isolation limits with the accepted risk. Javed checks that the Windows tests remain visible. Reopen before any proposal to use Windows as an enforcement boundary for untrusted writes, or on evidence of an alias effect outside this accepted scope.

Dissent / risks: A writable Windows development checkout can still be sensitive. The acceptance depends on keeping that use isolated.

### F-121

RULING: DEFER implementation until Javed reviews an exact `.git/config` protection proposal and Council approves the protected ScopeGuard touch.

Reasons:

- The existing pattern protects `.git/hooks/` and omits `.git/config`. Repository configuration can influence later Git operations. `security/scope_guard.py:66–108`, `FINDINGS.md:304`
- PR #10 adds a strict expected failure and leaves production behavior unchanged. Its test approval is **ALREADY DECIDED**. `PR #10 tests/test_fable_periph_scope_guard.py:203–211`, `Decisions:131`
- The registry lockstep assertion covers exact source paths, while ScopeGuard patterns are a separate check. `tests/test_protected_state_registry.py:38–43`, `security/scope_guard.py:169–200`

Conditions: Claude prepares a narrow repo-relative `.git/config` candidate and proposed coverage for existing and absent paths. Use the existing PR #10 regression in the proposal. Javed checks ordinary workspaces and the supported checkout layouts before Council rules on the exact edit.

Dissent / risks: A rule for the conventional path may leave alternate Git metadata layouts outside its scope. Direct production write reachability was not established.

### F-123

RULING: DEFER optimization until approved target-like measurements show a material contention or latency problem. Reopen on a reproduced audit-lock timeout or a reproducible breach of the route or sweep operating budget agreed before measurement.

Reasons:

- Appends and verification hold a shared cross-process lock, with a 30-second acquisition deadline. `core/audit_log.py:346–373,394–440,569–573`
- Preflight invokes verification, and the sweep invokes preflight. `core/bootstrap.py:88–94`, `core/reconciliation_sweep.py:124–131`
- Existing shared-host benchmarks show scaling, but no production threshold. The proposed P1 optimization weakens one outside-writer detection opportunity. `FINDINGS.md:306`, `A6-profiler/bench/results/audit.log:1–11`

Conditions: Claude and Javed define the workload and latency budgets before the authorized measurement window, including expected log sizes and concurrent writers. After B4, record lock wait, append, verification and sweep performance. On a trigger, return a design through the staged AuditLog gate with F-103/F-107 interfaces accounted for. Preserve rollback and outside-writer detection in the design criteria.

Dissent / risks: Background contention can dominate single-process benchmark results. Any archive or incremental verification design changes what has to be proved about evidence retention.

### F-124

RULING: APPROVE fix. Enforce a case-exact service claim-key prefix in `_scan_claim_rows()` before decoding returned payloads. Scope the fix to `infrastructure/persistent_guards.py` and focused tests.

Reasons:

- The claim key preserves service case, and the current query uses SQLite `LIKE`. `infrastructure/persistent_guards.py:192–219`
- The sweep discovers service names from durable payloads and uses a per-service scan to make ownership decisions. `infrastructure/persistent_guards.py:507–529,548–562`
- The in-memory check confirmed the mixed-case match. Applying admission changes to future steps would still leave existing rows. `FINDINGS.md:300,307`

Conditions: Codex implements on the persistent claim scans branch. Javed checks existing mixed-case durable rows, delimiter and escaped-character handling, and that each service’s scan excludes the other’s claims before any reconciliation action. The scope permits no claim migration or re-keying.

Dissent / risks: Exact stored-key matching corrects cross-selection. Host-level identity equivalence and the treatment of legacy claims under a future canonical scheme remain F-117 work.

## Summary

| Item | Ruling |
|---|---|
| F-019 | APPROVE fix, freeze the two authority collections |
| F-020 | DEFER, Trusted Controller review and exact AutonomyDial scope |
| F-021 | APPROVE accept risk, document the per-step lifetime |
| F-022 | DEFER, explicit bootstrap scope or required time policy |
| F-023 | APPROVE accept risk, current MissionRunner write scope |
| F-024 | DEFER residual identity fixes, F-119 already decided |
| F-025 | EDIT fix, validate lessons and preserve `allowed=` |
| F-026 | DEFER, Javed’s review of the pinned governance inventory |
| F-027 | APPROVE disclosure fix in the five docstrings |
| F-028 | EDIT fix, replace live scheduling demo behavior with simulation |
| F-035 | DEFER registry disposition, complete authorized classification design |
| F-038 | DEFER, exact three-source protected scope |
| F-046 | DEFER host validation and closure, credit repository remedy |
| F-049 | DEFER, SS183 review and adoption for combined authority risk |
| F-050 | DEFER, existing controller hold covers the consume path |
| F-076 | EDIT accept risk, pair review of retry policies |
| F-090 | DEFER — ALREADY DECIDED, PR #1 and Gate B |
| F-094 | DEFER, preserve P1 sequencing and confinement |
| F-101 | DEFER implementation, return exact CP-10 v5 candidate |
| F-104 | DEFER implementation, CP-12 host proofs and exact candidate |
| F-106 | DEFER implementation, approved CP-31 G0 and exact reopening |
| F-108 | DEFER operational acceptance and closure, verifier plus host evidence |
| F-110 | EDIT fix, BOM support and explicit incomplete-scan exit |
| F-111 | APPROVE as recorded — ALREADY DECIDED, B10 evidence and planning only |
| F-114 | APPROVE as recorded — ALREADY DECIDED, PR #5 test fix |
| F-117 | DEFER, systemd semantics and protected admission scope |
| F-120 | EDIT accept risk for isolated Windows development and demos |
| F-121 | DEFER, exact `.git/config` protection proposal |
| F-123 | DEFER, reproduced lock timeout or operating-budget breach |
| F-124 | APPROVE fix, case-exact durable claim scan |

COUNCIL: DONE