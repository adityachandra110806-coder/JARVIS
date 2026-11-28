Ruled by: Council (delegated by Aditya, 2026-11-28). Second-person check: pending (Javed).

Aditya may overrule these rulings. Javed performs the human reviews after accepting his role and is the only person authorized to merge. All changes go through PRs. This session made no writes and ran no project tests. `FINDINGS.md` and code citations refer to `87aaf21` unless another revision is named. `Decision log` refers to `JARVIS-OPEN-DECISIONS-2026-11-27.md`, and `Draft` refers to `DISPOSITIONS-P0-HIGH-DRAFT.md`.

### PR #19
RULING: EDIT the source locator at `f2de34a`. Approve the docs-only PR for Javed to merge once the locator is corrected and he has reviewed the resulting head.

Reasons:

- The scope, safety classifications, lifecycle dispositions, deferrals, and daemon hold match the recorded G1–G5 rulings. `Decision log:201–206`; `PRODUCT-SCOPE-AND-LIFECYCLE-2026-11-28.md:5–80`
- The independent review recorded PASS at `d1511e9`. The cached origin head `f2de34a` changes only line 3, which now identifies the text as a restatement and distinguishes G-3 delegation from G3 product scope. `G-RECORDS-REVIEW-claude.md:4–6,57–65,78`; `PRODUCT-SCOPE-AND-LIFECYCLE-2026-11-28.md@f2de34a:3`
- The new locator sends readers to the decision-prep branch for the verbatim ruling and the October reconciliation. That branch contains the decision summary. The two source documents are in separate directories under the audit `followups` tree. `Decision log:201–206`; `G-RECORDS-REVIEW-claude.md:6,19,61–65`; `NOT-DONE-YET-RECONCILIATION-2026-10-20.md:1–13`

Conditions: Claude replaces the sentence beginning “The verbatim ruling” with: “The decision summary and related rulings are in `records/JARVIS-OPEN-DECISIONS-2026-11-27.md` under `04-AUDIT-AND-VERIFICATION/decision-prep-2026-11-28/` on branch `records/decision-prep-2026-11-28`. In the internal audit `followups` archive, the verbatim ruling is at `codex-2026-11/COUNCIL-batchE-g1-g6-r1/RESULT.md` and the October reconciliation is at `codex-free-2026-10-20/NOT-DONE-YET-RECONCILIATION-2026-10-20.md`.” Javed verifies the live PR head, the locator, and the delta from `d1511e9` before merging.

Dissent / risks: A reader with only the main branch may still need access to the internal archive. I checked the cached origin ref and its push record. Live GitHub access was unavailable, so the live head and PR status remain unverified.

### F-002
RULING: APPROVE as recorded — **ALREADY DECIDED** under B10. Keep the P0 open. Prepare F-111 durability evidence, a Runtime integration proposal, and an operator plan.

Reasons:

- The register identifies the missing production constructor and reserves activation for an explicit ruling. `FINDINGS.md:29–41`
- B10 limits the work to evidence and planning and holds Runtime wiring and activation. `Decision log:180`
- F-015 sub-claim 2 must be fixed before production wiring. `Decision log:132`

Conditions: Claude coordinates the evidence and proposal. Javed checks the package after accepting his role. Bring the exact protected touch set and activation scope back for a separate ruling.

Dissent / risks: Production still does not record C-4 objections. F-111 evidence alone cannot establish that production integration preserves them.

### F-006
RULING: DEFER as recorded — **ALREADY DECIDED** under B4 and the Tranche 1 closure exception. Keep the overarching enforcement claim open.

Reasons:

- The three reporting sub-fixes are recorded as fixed. Genuine Linux permission denial remains the closure criterion. `FINDINGS.md:88–94`
- Aditya explicitly kept F-006 blocked with the target-host gates. `Decision log:138`
- Tranche 1 closed with F-006 excepted and retained Linux evidence as a prerequisite for production enforcement. `Decision log:152`

Conditions: Aditya selects the B4 host. Once the deployment layout is accepted, Aditya handles privileged setup and Javed verifies the real permission results under the relevant identities with F-017. Return the evidence for closure.

Dissent / risks: Accurate reporting and disposable B6 proof cover narrower claims than enforcement in the eventual deployment.

### F-008
RULING: APPROVE as recorded — **ALREADY DECIDED**, PR #7 option (b). Both local actions default off and require explicit operator opt-in.

Reasons:

- The pinned finding records both free-form action paths and corrects the stale citation. `FINDINGS.md:119`
- The reviewed branch applies the opt-in to both actions at dispatcher construction. `Draft:35–40`
- Aditya selected option (b), and G1 retains the dispatcher’s dev/test role. `Decision log:131,204`

Conditions: Javed verifies both default-off paths and the scope of the opt-in, then merges PR #7 if satisfied. B9 continues to govern the reserved `run_python` tier question.

Dissent / risks: Opt-in enables real actions. The gate relies on deliberate operator use within the approved dev/test scope.

### F-010
RULING: APPROVE as recorded — **ALREADY DECIDED**, PR #11 after PR #1. The delivered change is a five-second socket inactivity timeout.

Reasons:

- Authentication, the body cap, and the loopback default predate the timeout change. `FINDINGS.md:121`
- PR #11 addresses socket inactivity. Total request duration is outside that scope. `Draft:42–47`
- Aditya approved PR #11 after PR #1, whose real Linux Gate B remains blocked on B4. `Decision log:131,138`

Conditions: After PR #1 clears Gate B and lands, Javed reviews PR #11 on its resulting base and merges if satisfied. Claude records the bounded timeout scope.

Dissent / risks: A connection that continues making progress can remain open beyond five seconds.

### F-015
RULING: EDIT as recorded — **ALREADY DECIDED**. PR #6 covers sub-claims 1 and 3. Keep sub-claim 2 open and require its fix before production Runtime wiring.

Reasons:

- The register distinguishes the returned CAS diagnostic, exception behavior, and durability gap. `FINDINGS.md:126`
- Aditya approved PR #6 and explicitly made the sub-claim 2 fix a prerequisite to wiring. `Decision log:131–132`
- B10 preserves that ordering. The draft’s phrase “until wired” reverses it. `Decision log:180`; `Draft:49–54`

Conditions: Javed reviews and merges PR #6 if satisfied. Claude carries sub-claim 2 and its evidence into the B10 package. Javed checks its eventual fix before production wiring.

Dissent / risks: PR #6’s diagnostics and exception coverage leave the checkpoint-to-commit crash window open.

### F-016
RULING: APPROVE as recorded — **ALREADY DECIDED**, PR #18 at `4614fe1` after PR #13. The bounded schema-transaction fix is the current decision.

Reasons:

- The pinned register records the self-healing deletion-protection gap. `FINDINGS.md:127`
- The verification-only step progressed to approved design work and a precise three-file unfreeze. `Decision log:133,146–147,176`
- Batch F approved PR #18 with Windows and Linux evidence, subject to PR #13 landing and Javed’s review. `Decision log:212`

Conditions: Javed merges PR #13 first. He then verifies the scoped diff, rollback and repair-with-data evidence, and recorded test results before merging the approved PR #18 head.

Dissent / risks: The approval covers schema bootstrap. Other campaign-state transaction behavior lies outside the unfreeze.

### F-017
RULING: APPROVE as recorded — **ALREADY DECIDED** as target-Linux verification alongside PR #1 Gate B.

Reasons:

- The extended-path problem is already corrected. Genuine permission denial and symlink coverage remain to be verified. `FINDINGS.md:128`
- Aditya reopened F-017 for host verification and tied its scheduling to Gate B. `Decision log:134`
- B4 holds the target-host work. `Decision log:138`

Conditions: After B4 and layout approval, Aditya handles privileged host setup. Javed checks and records the permission and symlink outcomes, then routes the applicable evidence to F-006.

Dissent / risks: Windows simulation or a successful symlink case alone leaves the target identity and permission boundary unproven.

### F-018
RULING: DEFER field verification and closure until B4 selects a host and the F-093/F-094 remedies are verified in the approved layout.

Reasons:

- The register establishes the external timer dependency and leaves live operation open. `FINDINGS.md:129`
- Recovery admission refuses missing or inadmissible heartbeat evidence. `infrastructure/persistent_guards.py:283–301`
- Stage 9b documents the timer, while F-093/F-094 govern whether the sweep can operate in the intended layout. `HARDWARE_RUNBOOK.md:341,396–423`; `FINDINGS.md:276–277`

Conditions: Claude puts timer operation, recurring fresh heartbeats, and refusal after heartbeat loss or staleness into the host acceptance checklist. After the trigger, Aditya performs privileged work within the approved host plan and Javed reviews the observed timer, sweep, and admission outcomes.

Dissent / risks: A timer can appear active while the sweep fails or stops producing admissible heartbeats.

### F-030
RULING: DEFER implementation until Javed completes the CP-04/DEC-45 review and Council approves the exact protected scope. Continue the selected registry-complete policy design.

Reasons:

- Four of 15 actions have independent recorded tiers. The register already selects the registry-complete allowlist as the design direction. `FINDINGS.md:141`; `core/tool_registry.py:27–52`
- The current disagreement check applies where there is a recorded tier. `core/mission_runner.py:491–505`
- G-1 holds protected edits, and the B3 amendment assigns human review to Javed. `Decision log:26,169–172`

Conditions: Claude prepares the action inventory, policy, acceptance criteria, and exact proposed files. Javed reviews under CP-04/DEC-45. Return any proposed changes to `core/tool_registry.py` or `core/mission_runner.py` for explicit protected-file approval.

Dissent / risks: Registry coverage can drift as actions are added. Review should require coverage to be checked alongside changes to the supported action set.

### F-093
RULING: DEFER implementation pending O2 v2’s bounded G1 re-review and a separate Council ruling on the exact protected scope.

Reasons:

- Under the current identity model, required state writes conflict with the protected-path checks. `FINDINGS.md:276`; `COUNCIL_RULING_S4-F093-F094.md:3–12`
- The existing O2 decision requires independent review of the three v1 gaps and interactions introduced by the v2 remedies. `COUNCIL_RULING_O2-P1-G1.md:5–15`
- G-1 holds protected fixes, and G5 links daemon design to its separately governed trigger. `Decision log:26,206`

Conditions: Claude repins O2 v2 and prepares the gap-to-remedy-to-verification mapping. Javed performs the bounded G1 review. Council then considers the exact files and scope. Aditya’s B4 decision and verified target-layout preflight remain prerequisites to deployment acceptance.

Dissent / risks: A design review cannot establish that the selected host can enforce the intended boundary while preserving required state writes.

### F-096
RULING: DEFER implementation. Authorize one standalone A4 D-P1 design proposal and return after Javed reviews its scope and verification plan.

Reasons:

- Durable claims and leases coexist with instance-local cumulative policy state and a missing production observation feed. `FINDINGS.md:279`; `Draft:109–119`
- S2 established the gap and placed D-P1 outside the A5 D1 package. `COUNCIL_RULING_A5-S2-and-D1-D4.md:5–17`
- B9 leaves A5 inactive and requires a bounded proposal to revisit activation. `Decision log:185`

Conditions: Codex drafts the persistence and migration design for cumulative admission state, the trusted observation feed, and verification across processes and restarts. Claude coordinates Javed’s review. Return the exact touch set for a new implementation ruling and any required unfreeze.

Dissent / risks: A design can preserve counters yet still make inconsistent decisions if callers consume different observations or race to update shared state.

### F-098
RULING: EDIT as recorded — **ALREADY DECIDED** under staged B6 and B6-scope for CP-07.

Reasons:

- The finding is loss of a previously durable halt when safety state is lost or replaced. `FINDINGS.md:281`
- Aditya selected the scoped KillSwitch reopening for CP-07/08 and F-098/F-099. `Decision log:141`
- The later ruling defines approved files, draft-only deployment assets, proof environment, and the full integration hold. `Decision log:177`

Conditions: Claude coordinates the existing CP-07 work within the named B6 scope. Javed reviews the restart evidence for loss or replacement of previously established safety state. Apply the existing disposable systemd Linux proof boundary, privileged-asset approval gate, and G5 hold.

Dissent / risks: First initialization and loss of prior state must remain distinguishable under the approved design. Disposable evidence leaves target deployment coverage open.

### F-099
RULING: EDIT as recorded — **ALREADY DECIDED** under staged B6 and B6-scope for CP-08.

Reasons:

- A failed durable halt write can leave only the current process latched. `FINDINGS.md:282`; `core/safety.py:176–196`
- Aditya explicitly included F-099 in the bounded CP-07/08 route. `Decision log:141`
- B6-scope defines the permitted work and requires a separate daemon entry and shutdown-hook disposition. `Decision log:177`; `Decision log:206`

Conditions: Claude coordinates the existing CP-08 work within the named scope. Javed checks immediate halt behavior, durable escalation, and restart refusal after a write failure. Apply the existing B6 proof and integration gates.

Dissent / risks: Immediate in-process halt is weaker than restart safety. Evidence needs to cover the failure to persist a newly issued halt separately from F-098’s loss of an existing halt.

### F-100
RULING: APPROVE closure as `FIXED` for the CP-09 code defect at `f71582f`. Authorize the register disposition only.

Reasons:

- The pinned admission path enforces an inclusive heartbeat window before proceeding. `infrastructure/persistent_guards.py:293–301,462–477`
- Tests cover the five-second future limit and the 900-second age limit, including refusal just outside both. `tests/test_future_heartbeat_guard.py:60–81`
- PR #17 was approved as a stale-row correction. Its F-100 note identifies the fix and leaves the row `OPEN`. `Decision log:211`; `FINDINGS.md@5f80115`, F-100 row

Conditions: Claude prepares a separate `FINDINGS.md` disposition PR, coordinated with PR #17 so both records are preserved. Javed verifies the commit and boundary coverage before merging. Keep live timer evidence under F-018.

Dissent / risks: The policy tolerates bounded clock skew. Code closure provides no evidence of timer operation or clock behavior on the target host.

### F-102
RULING: DEFER implementation until Javed completes DEC-45 approval-channel review and Council accepts a bounded CP-05 design and protected touch set.

Reasons:

- The pinned path binds step content while taking the asserted approval decision and principal from the payload. `FINDINGS.md:285`; `core/route_entrypoint.py:209–220,283–295,516–524`
- B1-c already allows only the read-only Controller interface question and reserves the full review to DEC-45. `Decision log:195`
- G-1 holds protected edits, and Aditya assigned human review to Javed. `Decision log:26,169–172`

Conditions: Claude prepares the defensive requirements and evidence for authenticated human consent bound to the reviewed action, with F-118 as a distinct acceptance criterion. Javed reviews under DEC-45. Return the exact changes for scope approval and preserve applicable B2, CP-05, and Controller gates.

Dissent / risks: A trusted-caller assumption can narrow operating scope while leaving the identity claim unverified. Keep F-049 linked as a separate authority finding.

### F-103
RULING: DEFER AuditLog implementation until Javed’s B3 report, the applicable B7 disposition, and an explicit AuditLog reopening cover the proposed CP-11 remedy. Continue the existing anchor design work.

Reasons:

- The register records both joint loss appearing intact and a separate missing-tail detection gap after another append. `FINDINGS.md:286`
- B6 stages AuditLog behind B3 and B7. B7 allows CP-11 anchor design under the existing single-person enrollment bounds. `Decision log:141,177,182`
- Javed is the human reviewer under the amended B3 decision. `Decision log:169–172`

Conditions: Claude coordinates the CP-11 design within B7, with distinct criteria for joint loss and the tail gap. Javed examines the evidence and design. Return the exact AuditLog touch set and the applicable anchor and custody decision for bounded reopening.

Dissent / risks: An anchor that shares the audit store’s failure domain can leave joint loss undetected. Coverage of joint loss can still leave the tail gap unresolved.

### F-105
RULING: DEFER full closure until O2 acceptance, verified F-093 remediation, and target-host CP-13 verification under B4. Credit the implemented executable bindings.

Reasons:

- The pinned register already records rejected request overrides and Runtime-supplied bindings for both executables. `FINDINGS.md:288`
- The source supplies those bindings to the dispatchers and verifies POSIX executable identity. `core/route_entrypoint.py:305–347`; `security/exec_verify.py:45–99`
- Deployment and O2 remain open, and B4 explicitly holds the target-host gates. `Draft:187–198`; `Decision log:138`

Conditions: Claude adds verification of both bindings to the host checklist. After B4 and O2/F-093 acceptance, Aditya handles privileged setup, Javed reviews target service-context evidence, and Claude returns the results for closure.

Dissent / risks: Source-level binding leaves installed executables and the target service context unverified.

### F-107
RULING: DEFER implementation and live recovery until Javed’s B3 report, applicable B7 disposition, and a separate bounded AuditLog reopening. B3 evidence and bundle preparation are **ALREADY DECIDED**.

Reasons:

- The register records the availability failure and distinguishes the accepted G0 design from the open prevention and recovery proposals. `FINDINGS.md:290`
- B3-a and B3-b authorize pinned scratch evidence and an internal bundle for Javed. B6 stages AuditLog behind the human report and B7. `Decision log:141,169–172,197–198`
- The evidence package passed its second review. The patched Linux full run recorded one failure, the same signature appeared on both trees in reruns, and the exact cause is still unproven. `F107-EVIDENCE-INDEPENDENT-REVIEW-claude.md:26–35,42–54,158–163`

Conditions: Claude routes the hash-verified bundle and caveats to Javed. Javed reviews prevention, interruption handling, witness preservation, operator recovery authority, and the Linux failure evidence. Return his report and the exact proposed changes for a reopening ruling. Preserve the current fail-closed behavior.

Dissent / risks: The evidence review validates the package. Small rerun samples leave uncertainty about timing effects, and the operator recovery proposal still needs its own disposition.

### F-109
RULING: DEFER implementation. Continue the existing G0 design for Runtime configuration validation, centered on rejecting an explicitly empty audit path before AuditLog construction.

Reasons:

- Counted Windows evidence establishes an emulated preflight GO with nonpersistent audit rows. Raw preflight remained NO-GO. `FINDINGS.md:292`
- The original ruling permits G0 design and independent review, and requires verification of durable, appropriately protected storage. `COUNCIL-B3-2026-10-07/RULING.md:3–13`
- G-1 holds protected edits and B6 leaves AuditLog staged. `Decision log:26,177`

Conditions: Claude prepares the Runtime-boundary proposal, checks that valid configured and default paths still work, and specifies cross-process persistence evidence. Javed reviews the exact proposal. Return for protected `core/bootstrap.py` approval. Any AuditLog edit also requires an explicit B6 reopening.

Dissent / risks: A nonempty path can still name unsuitable storage. Production Linux and systemd evidence remains outstanding.

### F-118
RULING: DEFER implementation. Carry consent to the exact reasons shown to the approver into the F-102/CP-05 design as a separately verifiable requirement.

Reasons:

- The approval digest covers mission, step index, and step content. The fixed approver does not check the reasons supplied to it. `FINDINGS.md:301`; `core/route_entrypoint.py:209–220,283–295`
- The runner computes and records reasons with provenance, supporting a distinct requirement to reapprove when those reasons change. `Draft:226–236`
- G-1 holds protected implementation, and B1-c leaves full approval-channel review under DEC-45. `Decision log:26,195`

Conditions: Claude includes evidence criteria for matching the reasons presented to the human with the reasons accepted by the gate. Changed reasons require fresh approval. Javed reviews the criterion and the proposed protected touch set under DEC-45. Return for exact scope approval before implementation.

Dissent / risks: A change in display or reason representation can invalidate consent or produce unnecessary reapproval. The design needs an explicit rule for what constitutes the same reasons.

### F-132
RULING: APPROVE as recorded — **ALREADY DECIDED** under C1 option 2 with rev2 Model 5. Proceed with one detailed design and independent review, including F-134 and existing ledger rows.

Reasons:

- The registered recovery race was reproduced with a fake dispatcher. A live duplicate side effect remains unproven. `FINDINGS.md:314`
- Aditya’s C1 re-scope was design-only and included F-134 and existing ledger rows. B2 and A2 remain separate gates. `Decision log:135,140,142,188`
- Batch C specifies the admission, exclusive enforcement, legacy cutover, outcome, and protected touch-set proofs. `Decision log:188`

Conditions: Claude coordinates the one design and independent review within C1. Route unresolved questions to Javed if the design fails review. Bring the design, exact protected scopes, and applicable proof plan back through C1/B2 before implementation acceptance. Use PR #3 and PR #12 for the F-134 record while it is absent from the pinned master, preserving the approved merge order. `Decision log:131,145,188`

Dissent / risks: An accepted design still needs disposable Linux validation against real admission and legacy-state behavior. The existing ruling leaves implementation, deployment, and closure pending.

| Item | Ruling |
|---|---|
| PR #19 | EDIT — correct the source locator, then Javed may merge after review |
| F-002 | ALREADY DECIDED — B10 evidence and planning only |
| F-006 | ALREADY DECIDED — open pending real Linux enforcement evidence |
| F-008 | ALREADY DECIDED — PR #7 option (b) |
| F-010 | ALREADY DECIDED — PR #11 after PR #1 |
| F-015 | ALREADY DECIDED — PR #6 for 1 and 3, fix 2 before wiring |
| F-016 | ALREADY DECIDED — PR #18 after PR #13 |
| F-017 | ALREADY DECIDED — target-Linux verification with Gate B |
| F-018 | DEFER — approved host and verified F-093/F-094 remedies |
| F-030 | DEFER — CP-04/DEC-45 review and protected scope |
| F-093 | DEFER — O2 v2 G1 re-review and protected scope |
| F-096 | DEFER implementation — one standalone A4 D-P1 design |
| F-098 | ALREADY DECIDED — staged B6/CP-07 |
| F-099 | ALREADY DECIDED — staged B6/CP-08 |
| F-100 | APPROVE — close the CP-09 code defect as fixed |
| F-102 | DEFER — DEC-45 approval-channel review and scope ruling |
| F-103 | DEFER — CP-11 design may continue under the staged AuditLog gates |
| F-105 | DEFER full closure — credit implemented bindings, verify on target |
| F-107 | DEFER implementation and recovery — B3 evidence route already decided |
| F-109 | DEFER implementation — bounded Runtime G0 and protected scope |
| F-118 | DEFER implementation — reason binding in the approval-channel design |
| F-132 | ALREADY DECIDED — C1 rev2 Model 5 design and review only |

COUNCIL: DONE