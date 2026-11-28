DRAFT — proposals only, not decisions. Drafted by Codex job R-wave1-dispositions-p0-high-r1 (gpt-6.2-sol, read-only, repo @ 87aaf21); spot-checked by Claude 2026-11-28 (6 citations re-opened across the three sheets, all matched).

Reviewed all 21 findings against [FINDINGS.md](/D:/jarvis-work/wave1-research/02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md) at `87aaf21` and re-checked the prior triage against the pinned source and local review refs. Code paths below are relative to `01-CORE-ENGINE/` unless stated otherwise. I ran no tests or host probes and made no changes. Effort estimates cover the recommended next step or the recorded work. **DECIDED** records Aditya’s direction. F-092 is also **DECIDED** for PR #1 at Linux Gate B and is outside the 21 findings below.

### P0

#### F-002 — Production still does not record C-4 objections

**Current state.** `core/bootstrap.py:40–84` constructs Runtime without an objection log. The only Python construction sites are in `tests/test_objection.py:44,101,366,376`. `security/protected_state_registry.py:190–196` lists the artifacts as unresolved because they have no production path. The finding still holds.  
**Blocked by.** Explicit Council activation approval, F-111 durability evidence for activation, and protected edits to `core/bootstrap.py` and `security/protected_state_registry.py`. C-4 HP DEC-1 authorizes the design.  
**Options**  
- **Fix** — Wire objection recording into the authorized production path and classify its storage once the activation package is approved.
- **Accept risk** — Formally accept operating with C-4 inactive and record the coverage limitation.
- **Defer** — Keep activation pending Council approval and F-111 evidence.
- **Close** — Require reviewed production wiring and state-protection evidence, or formal retirement of the production requirement.

**Recommendation / effort.** Defer activation. The code confirms the gap, and Council still controls activation. **L**  
**If fix.** Codex worker + Claude test + Codex review after authorization.

#### F-006 — Linux OS enforcement is still unverified

**Current state.** The reporting sub-fixes are already present. `security/scope_guard.py:282–303` checks source and absolute runtime targets and reports unverifiable paths. `core/bootstrap.py:190–204` describes the checks performed. `core/safety.py:200–218` reports database writability separately and derives its enforcement flag from HALT-directory writability. The overarching finding remains open.  
**Blocked by.** **B4**, with F-017 supplying host evidence. Integrated acceptance also depends on the approved deployment layout under F-093/F-094.  
**Options**  
- **Fix** — Collect genuine permission-denial evidence on the target Linux host under the service identity and route any discrepancies for remediation.
- **Accept risk** — Record the missing assurance and withhold a production-enforcement claim.
- **Defer** — Keep the P0 open until the Linux verification path is available.
- **Close** — Submit genuine Linux evidence that satisfies the Council closure criterion.

**Recommendation / effort.** Defer closure to B4 and use F-017 as the evidence task. The source confirms the reporting changes, while the gate requires host behavior. **L**  
**If fix.** Human-only for privileged host setup, live verification and sign-off.

### High

#### F-008 — Local Python and scheduled commands can run from free-form input

**Current state.** `capabilities/local_dispatcher.py:39–59,665–689,755–775` discloses the Python boundary and shows both paths without the new opt-in at `87aaf21`. The ledger already flags its old citation. The local PR #7 ref at `2192b01` gates **both** actions behind an operator opt-in at dispatcher construction.  
**Blocked by.** No protected-file, B4 or B3 blocker identified for the selected patch. PR #7 review and merge remain.  
**Options / recommendation / effort.** **DECIDED — option (b), PR #7.** Both actions default off and require explicit operator opt-in. **M**  
**If fix.** Codex worker + Claude test + Codex review.

#### F-010 — Sync server requests can wait indefinitely for input

**Current state.** `capabilities/cross_device_sync.py:50–59,77–92,117–125` has bearer authentication and a 1 MiB body cap, but no handler timeout. `capabilities/cross_device_sync_server.py:9` defaults to loopback. The headline is partly stale. PR #11’s local tip `9410ac7` adds a five-second **socket inactivity timeout**. A continuously active request can still outlast five seconds.  
**Blocked by.** PR #11 is stacked on PR #1 at `370f8c5`. The current stack carries PR #1’s B4 Linux Gate B and Javed second-person review prerequisites.  
**Options / recommendation / effort.** **DECIDED — PR #11.** Record the delivered scope as inactivity timeout coverage. **M**  
**If fix.** Codex worker + Claude test + Codex review. The authorized host operator runs Gate B.

#### F-015 — Objection recording has diagnostics, exception-contract and crash-window gaps

**Current state.** `core/objection.py:321–352` returns CAS exhaustion in `RecordingResult` without logging it and directly indexes the pointer sequence. `core/campaign_state.py:94` defines the corruption exception outside the `ValueError` hierarchy. `core/objection.py:289–315` writes the checkpoint before the SQLite commit. The ledger already qualifies “silently swallowed.” Local PR #6 tip `e80e777` addresses logging and the exception contract. The ledger also records a historical test-count discrepancy, and the pinned C-4 directory has no G1 review file.  
**Blocked by.** PR #6 review for sub-claims 1 and 3. Sub-claim 2 waits for `ObjectionLog` wiring under F-002 per the owner decision.  
**Options / recommendation / effort.** **DECIDED — sub-claims 1 and 3 in PR #6. Sub-claim 2 deferred until `ObjectionLog` is wired.** **M**  
**If fix.** Codex worker + Claude test + Codex review for PR #6.

#### F-016 — An interrupted schema setup can leave the deletion trigger absent

**Current state.** `core/campaign_state.py:78–91,113–132` creates the table and trigger in separate DDL statements without an enclosing transaction. A later successful writable open installs the trigger. The finding still holds at source level, and both local F-016 refs point to `87aaf21`.  
**Blocked by.** No protected-file edit is needed for verify-only work. Any later implementation requires authorization to change protected `core/campaign_state.py`.  
**Options / recommendation / effort.** **DECIDED — verify-only.** Establish the interruption and reopen behavior. **S**  
**If fix.** Codex worker + Claude test + Codex review only if separately authorized after verification.

#### F-017 — Windows and simulated checks leave Linux permissions unverified

**Current state.** `security/scope_guard.py:153–160` uses shared containment, so the Windows extended-path sub-claim is stale. Positive enforcement cases in `tests/test_h0.py:243–329` use simulated permissions. Symlink tests can skip at `tests/test_h0.py:509` and `capabilities/tests/test_local_dispatcher.py:169`.  
**Blocked by.** **B4** and access to the target Linux service identity and deployment layout.  
**Options / recommendation / effort.** **DECIDED — Linux-host verification task.** Its evidence feeds F-006. **L**  
**If fix.** Human-only for privileged host setup and actual permission-denial checks.

#### F-018 — Recovery depends on a sweep timer whose operation is unverified

**Current state.** `core/route_entrypoint.py:352–374` wires the persistent guard. `infrastructure/persistent_guards.py:283–300` refuses admission when the heartbeat is inadmissible. `core/reconciliation_sweep.py:124–170` runs a sweep and writes its heartbeat. The runbook documents the external systemd timer, while live operation remains unestablished. [HARDWARE_RUNBOOK.md](/D:/jarvis-work/wave1-research/02-DOCUMENTATION/03-governance/HARDWARE_RUNBOOK.md:396)  
**Blocked by.** **B4**, F-093 preflight and F-094 sweep confinement.  
**Options**  
- **Fix** — Validate the authorized timer and sweep on Linux, including fresh heartbeats during operation and recovery refusal when they go stale.
- **Accept risk** — Keep recovery unavailable where sweep liveness cannot be established and document the availability cost.
- **Defer** — Keep the finding open until the unit can run in the approved layout.
- **Close** — Require service and timer evidence paired with the observed guard behavior.

**Recommendation / effort.** Defer closure and include it in B4 validation after F-093/F-094. The repository documents the dependency, and the missing evidence is operational. **M**  
**If fix.** Human-only for live systemd verification.

#### F-030 — Only four of 15 tools have an independent recorded risk tier

**Current state.** `core/tool_registry.py:27–52` confirms four recorded tiers across 15 entries. `core/mission_runner.py:491–505` checks for a disagreement only where the registry supplies a tier. The headline count is stale and the ledger already corrects it.  
**Blocked by.** CP-04/DEC-16, **B3/DEC-45** independent security review, and approval for protected `core/tool_registry.py` and `core/mission_runner.py`.  
**Options**  
- **Fix** — Implement the reviewed registry-complete allowlist and independent tier policy.
- **Accept risk** — Explicitly accept planner-supplied tiers on uncovered actions within a restricted operating scope.
- **Defer** — Keep implementation pending the external review and protected-file authorization.
- **Close** — Require accepted policy coverage and evidence across the supported action set.

**Recommendation / effort.** Advance CP-04 design and defer implementation to the review gate. The current check cannot establish complete action coverage. **L**  
**If fix.** Codex worker + Claude test + Codex review, plus the required outside reviewer.

#### F-093 — Preflight requires runtime data to be writable and protected from writes

**Current state.** `core/bootstrap.py:63–75,104–111,126–145` registers runtime stores as protected and requires workspace and data writability. `security/scope_guard.py:282–297` flags writable protected targets and writable parents. This blocks preflight under the prescribed layout. The bootstrap citations have drifted.  
**Blocked by.** DEC-09/O2 v2 bounded G1 re-review and Council disposition, authorization for protected bootstrap/security changes, and **B4** for deployment evidence.  
**Options**  
- **Fix** — Approve and implement a design that preserves required owner writes and verifies the protection boundary.
- **Accept risk** — Accept the deployment block and keep production startup on hold.
- **Defer** — Keep implementation pending O2 v2 review and Council authorization.
- **Close** — Require successful preflight and verified protection in the accepted Linux layout.

**Recommendation / effort.** Advance O2 v2 re-review. The approved design needs to reconcile the two preflight requirements before host acceptance. **L**  
**If fix.** Codex worker + Claude test + Codex review. The authorized operator verifies the deployed layout.

#### F-096 — Recovery admission loses cumulative policy state across processes

**Current state.** `infrastructure/guards.py:170–182,204–210,233–260,328–351` holds debounce, breaker and per-service history on the instance. `infrastructure/persistent_guards.py:254–257,344–348,430–440` opens durable claim storage but updates those counters locally. `core/route_entrypoint.py:352–374,530–538` builds fresh guards through each runner. I found no production `observe()` caller. Durable claims and the authorizer’s global window cover other parts of admission.  
**Blocked by.** A4 D-P1 and separate Council remedy authorization. Edits to the runner, if needed, require protected-file approval.  
**Options**  
- **Fix** — Give A4 durable per-service admission state and a trusted observation feed, then verify behavior across process boundaries.
- **Accept risk** — Explicitly withhold unattended recovery and A5 acceptance while the state remains incomplete.
- **Defer** — Leave D-P1 open pending authorization for the A4 remedy.
- **Close** — Require evidence that cumulative admission constraints and observations survive restart and apply across callers.

**Recommendation / effort.** Seek authorization for an A4-scoped fix. The existing debounce refusal does not supply the missing persistence or observation feed. **L**  
**If fix.** Codex worker + Claude test + Codex review after Council approval.

#### F-098 — Loss of the safety database can erase a durable halt

**Current state.** `core/safety.py:96–106` initializes the schema on a successfully opened store. At `:141–159`, a missing halt row supplies no halt source, so reconstruction can return armed when no other source applies. A store-open error has its own fail-closed path.  
**Blocked by.** CP-07 design, **B6/DEC-13** reopening of frozen `core/safety.py`, and B4 for any production Linux assurance.  
**Options**  
- **Fix** — Design a durable way to distinguish authorized first initialization from loss of previously established safety state.
- **Accept risk** — Record the lost-store boundary and require independent operator HALT controls for the accepted scope.
- **Defer** — Prepare CP-07 design and hold implementation for reopening approval.
- **Close** — Require restart evidence that safety-store loss preserves a halt or fails closed.

**Recommendation / effort.** Advance CP-07 design and defer implementation. A restarted process needs independent evidence about prior safety state. **L**  
**If fix.** Codex worker + Claude test + Codex review after reopening.

#### F-099 — A failed halt write can leave the halt only in memory

**Current state.** `core/safety.py:176–196` latches first, attempts the database write and suppresses persistence failures. A new instance starts with a fresh latch at `:96–106` and checks durable sources at `:127–159`. The failure path remains.  
**Blocked by.** CP-08 design, **B6/DEC-13** reopening of frozen `core/safety.py`, and B4 for any production Linux assurance.  
**Options**  
- **Fix** — Preserve immediate halting and define durable escalation and restart refusal when the primary write fails.
- **Accept risk** — Explicitly accept process-local durability on write failure and require operator intervention before restart.
- **Defer** — Develop CP-08 and keep implementation gated.
- **Close** — Require reviewed evidence of safe restart behavior after a failed halt write.

**Recommendation / effort.** Advance CP-08 design and defer implementation. This is the failure to persist a new halt, which needs its own acceptance case alongside F-098. **L**  
**If fix.** Codex worker + Claude test + Codex review after reopening.

#### F-100 — The guard now rejects heartbeats too far in the future

**Current state.** Stale as an implementation finding. `infrastructure/persistent_guards.py:128–129,293–300,462–477` enforces an inclusive five-second future tolerance and a 900-second age limit. `tests/test_future_heartbeat_guard.py:60–81` covers both boundaries. `f71582f` is in `87aaf21`. The local record-correction branch also acknowledges the fix.  
**Blocked by.** Owner disposition. F-018’s deployment evidence is a separate gate.  
**Options**  
- **Fix** — Reconcile the ledger wording with the committed CP-09 behavior.
- **Accept risk** — Explicitly accept the five-second clock tolerance if the owner wants it recorded as residual risk.
- **Defer** — Leave the status pending review of the CP-09 evidence.
- **Close** — Mark the code finding fixed against `f71582f` and retain F-018 for timer deployment.

**Recommendation / effort.** Close as fixed at code scope. The pinned implementation and boundary tests address the registered defect. **S**  
**If fix.** Codex worker + Claude test + Codex review for any authorized follow-up. The owner changes disposition.

#### F-102 — `/route` cannot establish that a human authorized Tier 3

**Current state.** `core/route_entrypoint.py:209–220,283–295,516–524` checks a step digest and consumes the approval decision and principal from the payload. That path binds content but does not authenticate the human principal.  
**Blocked by.** **B3/DEC-45**, B2 and CP-05/controller gates. F-049 is an adjacent authority review. Any runner change needs protected-file approval.  
**Options**  
- **Fix** — Establish an authenticated approval channel that binds the verified principal to the reviewed action.
- **Accept risk** — Limit the approval feature to an explicitly trusted caller and record the resulting trust assumption.
- **Defer** — Put the channel into DEC-45 external review before controller implementation.
- **Close** — Require reviewed evidence that approval comes from an authenticated human and applies to the action.

**Recommendation / effort.** Advance DEC-45 scoping and defer implementation. Content matching alone leaves the authority question unresolved. **L**  
**If fix.** Codex worker + Claude test + Codex review, plus the required outside reviewer.

#### F-103 — Joint loss of the audit database and witness can look like a clean start

**Current state.** `core/audit_log.py:138–151,624–645` initializes the store and can verify an empty database and absent witness as intact. `:329–343,409–420,647–670` also explains the separate tail-gap qualification: verification detects a pending missing tail, but a later append can leave it as an interior orphan.  
**Blocked by.** CP-11 anchor design, **B6/DEC-13** reopening of frozen `core/audit_log.py`, and **B3/DEC-45** external review. Linux protection claims need host evidence.  
**Options**  
- **Fix** — Design independent evidence of a previously initialized log and define how verification treats missing history.
- **Accept risk** — Limit tamper-evidence claims to cases where the independent witness survives and remains protected.
- **Defer** — Advance CP-11 design and hold implementation for the freeze and review gates.
- **Close** — Require reviewed evidence covering joint loss and the recorded tail-gap behavior.

**Recommendation / effort.** Advance CP-11 and defer implementation. Current verification cannot distinguish joint loss from legitimate initialization. **L**  
**If fix.** Codex worker + Claude test + Codex review, plus the required outside reviewer.

#### F-105 — Executable binding is implemented and awaits deployment acceptance

**Current state.** `core/route_entrypoint.py:305–314,328–347` rejects request-supplied binary overrides and supplies Runtime bindings to both dispatchers. `core/bootstrap.py:40–42,114–120` constructs and verifies those bindings. `security/exec_verify.py:45–99` implements the POSIX file-descriptor identity checks. `a20f9a1` is in `87aaf21`. The ledger already acknowledges the code change.  
**Blocked by.** **B4**, F-093 and O2 acceptance for full closure.  
**Options**  
- **Fix** — Resolve any differences found when verifying the installed executable bindings under the target service identity.
- **Accept risk** — Record source-level containment and withhold deployment assurance.
- **Defer** — Credit CP-13 implementation and keep full disposition pending O2 and host evidence.
- **Close** — Require accepted deployment evidence for both executable bindings.

**Recommendation / effort.** Record implementation and defer full closure. The code is in the pinned tree, and the remaining acceptance is host-specific. **S** for the record action.  
**If fix.** Human-only for the live verification. Any resulting code change uses Codex worker + Claude test + Codex review.

#### F-107 — Two orphan audit checkpoints can stop verification and appends

**Current state.** `core/audit_log.py:292–296,386–446` writes and fsyncs the witness before SQLite commit. `:329–343,399–406,650–657` refuses multiple pending orphans during append and reports verification failure. The counted finding remains applicable.  
**Blocked by.** B16 package and separate Council authority, **B6/DEC-13** reopening of frozen `core/audit_log.py`, and **B3** required external security review.  
**Options**  
- **Fix** — Advance the B16 prevention and operator recovery proposals through review and authorization.
- **Accept risk** — Accept fail-closed audit unavailability and define who may authorize recovery.
- **Defer** — Keep the package in design review and retain the current stop behavior.
- **Close** — Require evidence for safe prevention and authorized recovery with the witness history preserved.

**Recommendation / effort.** Advance the B16 package and defer implementation. Review needs to establish both interruption handling and recovery authority. **L**  
**If fix.** Codex worker + Claude test + Codex review, plus the required outside reviewer. Live recovery is human-only.

#### F-109 — An empty audit path can make audit rows temporary

**Current state.** `core/bootstrap.py:33–34,50,75,88–107` passes an explicitly empty environment value to `AuditLog` and checks chain integrity without validating that the configured path is durable. `core/audit_log.py:138–151,174–178` passes the value to SQLite and derives a relative `.checkpoint`. The ledger’s GO evidence was from emulated Windows preflight.  
**Blocked by.** Council G0 design and independent review, authorization for protected `core/bootstrap.py`, and **B6/DEC-13** if the design edits frozen `core/audit_log.py`. B4 applies to production deployment claims.  
**Options**  
- **Fix** — Reject an explicitly empty audit setting at the Runtime boundary and verify persistence across processes.
- **Accept risk** — Treat audit-path validation as an operator responsibility and record the configuration risk.
- **Defer** — Keep the finding open while the bounded G0 design is reviewed.
- **Close** — Require invalid configuration to be refused and the normal configured store to remain durable.

**Recommendation / effort.** Advance a narrowly scoped Runtime validation fix through G0. It addresses the configuration error at its entry point. **M**  
**If fix.** Codex worker + Claude test + Codex review after protected-file approval.

#### F-118 — Approval does not bind the reasons the human reviewed

**Current state.** `core/route_entrypoint.py:209–220,283–295` hashes the mission, step index and step, while `FixedApprover` receives `reasons` without checking them. `core/mission_runner.py:1081–1105,1736,1760–1769` computes reasons, passes them to the approver and records them with provenance. The candidate is supported at source level.  
**Blocked by.** Council remedy scope, coordination with F-102/CP-05, and protected-runner approval if the fix changes `core/mission_runner.py`. **B3** applies if delivered through the shared F-102 approval-channel review.  
**Options**  
- **Fix** — Bind the approval to the exact reasons presented and obtain fresh approval when those reasons change.
- **Accept risk** — Explicitly accept step-only consent within the approved operating scope.
- **Defer** — Keep the issue open and carry its consent requirement into the approval-channel design.
- **Close** — Require evidence that a changed reason cannot reuse an earlier approval.

**Recommendation / effort.** Include reason binding in the F-102 design with its own acceptance criterion. Authentication and agreement to a specific set of reasons each need verification. **M**  
**If fix.** Codex worker + Claude test + Codex review after scope approval.

#### F-132 — A reconciled recovery caller can still dispatch

**Current state.** `infrastructure/persistent_guards.py:125,550–577` applies a 90-second grace and can terminate a claim and release its lease. `core/mission_runner.py:1293,1397–1404,1509–1517,1583` admits, dispatches and later closes the attempt. The terminal-claim check is in `infrastructure/persistent_guards.py:369–389`. The ledger’s reproduction used a fake dispatcher.  
**Blocked by.** C1/B61-2 design and review, including authorization for any protected runner change.  
**Options / recommendation / effort.** **DECIDED — item C1, separate pack.** B61-2 calls for a claim-bound fence at each recovery side effect, including the race between checking the claim and performing the effect. **L**  
**If fix.** Codex worker + Claude test + Codex review after C1 scope approval.

| ID | Recommendation | Blocked by | Effort |
|---|---|---|---|
| F-002 | Defer production activation | Council, F-111 evidence, protected files | L |
| F-006 | Defer closure to Linux verification | B4/F-017, approved F-093/F-094 layout | L |
| F-008 | **DECIDED** — option (b), PR #7 | PR review and merge | M |
| F-010 | **DECIDED** — PR #11 inactivity timeout | PR #1 stack, Linux Gate B, Javed review | M |
| F-015 | **DECIDED** — PR #6 for 1 and 3, defer 2 until wiring | PR #6 review, F-002 for sub-claim 2 | M |
| F-016 | **DECIDED** — verify only | None for verification | S |
| F-017 | **DECIDED** — Linux-host verification | B4 | L |
| F-018 | Defer closure to live sweep verification | B4, F-093/F-094 | M |
| F-030 | Advance CP-04 design | B3/DEC-45, protected files | L |
| F-093 | Advance O2 v2 re-review | DEC-09, G1/Council, protected files, B4 | L |
| F-096 | Seek A4-scoped D-P1 remedy approval | D-P1, Council | L |
| F-098 | Advance CP-07 design | B6/DEC-13, B4 for Linux assurance | L |
| F-099 | Advance CP-08 design | B6/DEC-13, B4 for Linux assurance | L |
| F-100 | Close as fixed at code scope | Owner disposition | S |
| F-102 | Put approval authentication into DEC-45 review | B3/DEC-45, B2, CP-05 | L |
| F-103 | Advance CP-11 anchor design | B6/DEC-13, B3/DEC-45 | L |
| F-105 | Record implementation and defer full closure | B4, F-093, O2 acceptance | S |
| F-107 | Advance B16 package for review | B16/Council, B6/DEC-13, B3 | L |
| F-109 | Advance bounded Runtime validation through G0 | Council and independent review, protected bootstrap | M |
| F-118 | Include reason binding in F-102 design | Council, F-102 coordination, protected runner if touched | M |
| F-132 | **DECIDED** — C1 separate pack | B61-2 design and review, protected runner if touched | L |

RESULT: DONE