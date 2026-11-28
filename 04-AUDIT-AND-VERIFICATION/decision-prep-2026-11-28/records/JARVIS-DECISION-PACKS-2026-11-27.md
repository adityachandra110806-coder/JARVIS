# JARVIS decision packs — 2026-11-27

Purpose: give Aditya the evidence, choices and dependencies for the open decisions at repository base 87aaf21. **Preparation only — no decision is made here.**

Index: B1 · B3 · B4 · B6 · B7 · B8 · B9 · B10 · B12 · B13 · C1 · F8 · F9 · F10 · G1 · G2 · G3 · G4 · H2 · H4.

> **CORRECTIONS 2026-11-28 (read before the packs).** A Claude agent re-opened every citation (ollowups\wave1-2026-11-28\DECISION-PACKS-CITATION-CHECK.md). None was missing and one line number was wrong. These notes update statements that the 11-27/28 work and decisions made out of date. The packs below are unchanged.
> - **Header / PR list:** PRs now run #1-#13: #9 G2 HANDOVER SS390, #10 Fable tests, #11 F-010, #12 F-134 ruling (stacked on #3), #13 F-016 test (REPRODUCED). 2026-11-28 owner decisions: #3-#10 APPROVE (#7 with F-008 option b); #11 APPROVE, merge after #1; #1 DEFER until a real Linux Gate B PASS; F-015 sub-claim 2 DEFER until ObjectionLog is wired into the Runtime; F-016 verify-only; F-017 Linux-host task; CAND-03 = F-134 ruled Medium, handled with F-132. All pending Javed.
> - **B4:** the host choice now also gates the 11-28 DEFER of PR #1 (Linux Gate B) and the F-017 Linux-host task.
> - **B6:** "Decisions:56" should read **Decisions:54** (CAND-01). CAND-01 is now F-133 in PR #3 (approved, not merged).
> - **B7:** besides the 10-09 rule, which preferred two-party enrollment (D2-b) if a second person existed, HP-DECISIONS-2026-10-09.md:114, :122 and :124 record the later **single-person** CP-11 choices of 10-13 and 10-16.
> - **B8:** PROMOTION-AND-STATUS-REFRESH-2026-10-04.md line 3 says Council **ratified** rev6 v3, overriding the file's DRAFT labels. Read this beside the decisions list's "unratified". (Under A1, Council rulings are historical evidence only.) PR #5 is approved.
> - **B9:** the "B1" cited at HANDOVER:20669 is a different item with the same label; that line's B2 is the decisions list's B1. PR #7 was approved with option (b) (run_python default-off).
> - **B10:** there are now two conditions before ObjectionLog is wired into production: F-111 durability and **F-015 sub-claim 2** (owner deferral 11-28). PR #6 (sub-claims 1 and 3) is approved.
> - **B12:** R-f130-doc-candidate-r1 is overtaken (PR #8 approved). F-131 is registered in PR #3. See also ollowups\wave1-2026-11-28\SHEETS-F8-F9-F10-B12-DRAFT.md (drop 7, conditionally re-pin F-131 after C2).
> - **C1:** CAND-03 was ruled Medium on 11-28 as F-134 and is handled together with F-132. PR #12 records it.
> - **H4:** the HANDOVER.md byte and line-ending counts apply to 87aaf21 only, because PR #9 appends to HANDOVER.md. Re-checked 11-28 at 87aaf21: index LF / worktree CRLF, 20,951 CRLF, no lone LF/CR, eol attributes unspecified.
> - **G2 (optional):** the cross_device_sync row's "held F-092 fix" is now PR #1.
Aditya makes each decision. Javed provides the second-person check, reviews code and merges PRs. The check remains pending until Javed confirms. Claude, Codex and Council are coding aids only under A1. Older Council rulings are historical evidence. Source: Decisions:13–16,23,25.

PR context at this snapshot: #1 F-092 drain and runbook, #2 team rules, #3 candidate register, #4 record corrections, #5 F-114, #6 F-015, #7 F-008 and #8 F-130. The supplied snapshot and local progress records show these outside master. (Downloads/JARVIS-PROGRESS-LOG-2026-11-27.md:6; Downloads/JARVIS-RESUME-2026-11-27-B.md:38,48–49; Downloads/JARVIS-PROGRESS-LOG-2026-11-28.md:45–46.)

Citation paths: **Decisions** = C:/Users/DELL/Downloads/JARVIS-OPEN-DECISIONS-2026-11-27.md. **Downloads/** = C:/Users/DELL/Downloads/. **Audit/** = Downloads/jarvis-audit-2026-09-25/followups/. **Reports/** = 02-DOCUMENTATION/04-reports-and-reviews/. **Governance/** = 02-DOCUMENTATION/03-governance/. **Campaigns/** = 01-CORE-ENGINE/campaigns/. Template commands below are for Aditya to fill in.

## B1 — External Trusted Controller review

**What is being decided:** Whether to commission the external human review for the Trusted Controller, and what the reviewer should cover.

**Current state:** SS318 D2 records deferral of the P6/P7 external review. The F-049 register ties the Trusted Controller implementation-design hold to that review. A separate brief and handoff checklist exist. (Reports/HANDOVER.md:19996–20009,20317; Reports/FINDINGS.md:131,191; Campaigns/F020-F049-authentication/EXTERNAL-SECURITY-REVIEW-BRIEF.md:3–11,50–56; Campaigns/F020-F049-authentication/REVIEWER-HANDOFF-CHECKLIST.md.)

**Options:**

| Option | What happens | Risks / costs | Reversible? |
| --- | --- | --- | --- |
| Commission the scoped review | Give an independent human reviewer a refreshed Controller evidence packet and request a written verdict. | Fee, lead time and controlled disclosure. The report could require more design work. | Can cancel under the engagement terms. Disclosed material cannot be recalled. |
| Authorize scoping and quotes only | Check reviewer independence, scope and cost before committing funds or sharing the packet. | Adds a decision step and extends the hold. | Yes. |
| Defer | Keep the review and its dependent decisions on hold. | F-020/F-049 and the P6/P7 acceptance gap stay open. | Yes. |

**What each option depends on / unblocks:** Commissioning needs a named reviewer and a refreshed packet. The verdict informs the next F-020/F-049 and P6/P7 decision. B2 concerns F-132 scope. B3 covers a separate AuditLog engagement. (Decisions:33–35; Reports/FINDINGS.md:191.)

**Evidence suggests (not a decision):** The packet can support review scoping. Aditya would still need to decide what to do with the reviewer’s findings. (Campaigns/F020-F049-authentication/EXTERNAL-SECURITY-REVIEW-BRIEF.md:11–56; Decisions:13,25.)

**To decide, Aditya states:** “B1: <APPROVE / EDIT / REJECT / DEFER> <review scope or hold> — Decided by Aditya, <date>.”

## B3 — F-107 external AuditLog reviewer

**What is being decided:** Whether to hire an independent Linux security reviewer for the bounded F-107 AuditLog package and on what terms.

**Current state:** The draft post specifies a fixed fee, two to three working days, an NDA, no repository access or production data, a 12-question written report and a refreshed hash-pinned bundle. The decision list records the post as unsent and puts CP-04/AutonomyDial expansion after the F-107 review. **UNVERIFIED:** present-day posting and hiring status outside that record. (Audit/hp-help-2026-10-19/D1-REVIEWER-JOB-POST-READY.txt:1–28; Decisions:35.)

**Options:**

| Option | What happens | Risks / costs | Reversible? |
| --- | --- | --- | --- |
| Hire for F-107 only | Fill the terms, select an independent reviewer and commission the written report. | Fee, screening time and controlled disclosure. The bundle may need revision before handoff. | Until engagement or disclosure, subject to terms. |
| Solicit candidates first | Post or privately solicit responses, then decide on a named reviewer and fee. | Extra lead time and screening effort. | Yes, with any posted text already disclosed. |
| Defer | Keep the post ready and revisit when the packet or budget is available. | F-107 external evidence and follow-on scoping wait. | Yes. |

**What each option depends on / unblocks:** Reviewer selection needs refreshed hashes and signed terms before sharing. B4/B5 cover host evidence and B6 covers frozen-file changes. B7 also needs an external review path. (Audit/hp-help-2026-10-19/D1-REVIEWER-JOB-POST-READY.txt:1–4,24–28; Decisions:37–39; Reports/FINDINGS.md:286,290.)

**Evidence suggests (not a decision):** The existing questions and deliverables support a narrow engagement with a clear verdict. (Audit/hp-help-2026-10-19/D1-REVIEWER-JOB-POST-READY.txt:12–22.)

**To decide, Aditya states:** “B3: <APPROVE / EDIT / REJECT / DEFER> <scope, terms and next action> — Decided by Aditya, <date>.”

## B4 — Target host

**What is being decided:** Which Linux machine will serve as the JARVIS target, and which test window and operator to reserve.

**Current state:** The October record lists Hetzner Cloud with a separate email, 2FA and a weekly two-hour Saturday window, then records a skipped first window. The later options sheet lists Hetzner, a spare machine and deferral. **UNVERIFIED:** current Hetzner account or host provisioning status outside the decision list. (Audit/HP-DECISIONS-2026-10-09.md:103–107,120–123; Audit/hp-help-2026-10-20-HP-DECISION-SHEET.md:19; Decisions:36–37.)

**Options:**

| Option | What happens | Risks / costs | Reversible? |
| --- | --- | --- | --- |
| Hetzner Cloud VPS | Provision a dedicated Ubuntu target and name the operator and window. | Recurring service cost and account custody. A later host change could require repeating host-specific evidence. | Yes, with migration and re-testing costs. |
| Dedicated spare machine | Name a spare Linux host and validate its environment and availability. | Local hardware, power and access overhead. Evidence depends on how closely it represents the intended deployment. | Yes, with the same evidence caveat. |
| Defer | Keep the host unspecified and leave target-dependent runs pending. | Delays the real-host evidence and operational schedule. | Yes. |

**What each option depends on / unblocks:** A target enables planning for B5: CP-13/F-108, F-090, CP-09, F-092 Gate B, CP-12 and F-006. The F-107 disposable permission proof and the October host-facts record have their own B5 dispositions. PR #1 still needs its Linux Gate B and Javed’s review. (Decisions:26,37; Audit/hp-help-2026-10-19/HETZNER-TARGET-HOST-CHECKLIST.md:1–3,26–34.)

**Evidence suggests (not a decision):** The VPS route has a concrete checklist. Equivalent target facts and operator availability would let Aditya compare a spare machine against it. (Audit/hp-help-2026-10-19/HETZNER-TARGET-HOST-CHECKLIST.md:5–33.)

**To decide, Aditya states:** “B4: <APPROVE / EDIT / REJECT / DEFER> <host, operator and window> — Decided by Aditya, <date>.”

## B6 — DEC-13 frozen components

**What is being decided:** Whether to reopen any of KillSwitch, AuditLog or AutonomyDial, and precisely which files and findings the scope would cover.

**Current state:** Historical DEC-13 permitted bounded proposal work for KillSwitch and AuditLog and held AutonomyDial for external human review. The October record distinguishes CP-07/08 design from implementation. The November G-1 work plan kept DEC-13 files outside its scope. (Audit/claude-substitution-2026-09-28/codex-queue/dispatch-2026-10-03/CDP-A.SOL.RESULT.md:3; Audit/hp-help-2026-10-20-HP-DECISION-SHEET.md:7,23; Decisions:26,38.)

**Options:**

| Option | What happens | Risks / costs | Reversible? |
| --- | --- | --- | --- |
| Reopen KillSwitch only | Allow an exact CP-07/08 implementation scope for review. | New persistence or recovery regressions are possible. Audit findings wait. | Yes at branch stage. Persisted-state changes may need a rollback plan. |
| Reopen KillSwitch and AuditLog in separate scopes | Add an explicitly conditioned AuditLog route for named findings. | More regression and review work. AuditLog changes may interact across fixes. | Yes by scope, with stored-state caveats. |
| Defer | Keep the freeze and permit only work within existing design boundaries. | The documented safety defects remain unresolved. | Yes. |

**What each option depends on / unblocks:** KillSwitch covers F-098/F-099 and the historical HP-1 through HP-5 choices. AuditLog covers F-103/F-107 and CAND-01, subject to B3 and B7 where applicable. Any AutonomyDial reopening needs its own B1 review disposition. (Reports/FINDINGS.md:281–282,286,290; Audit/HP-DECISIONS-2026-10-09.md:13–22; Decisions:33,35,38–39,56.)

**Evidence suggests (not a decision):** The register already distinguishes the findings and design routes, giving Aditya a basis for separate reopening scopes. (Reports/FINDINGS.md:281–282,286,290.)

**To decide, Aditya states:** “B6: <APPROVE / EDIT / REJECT / DEFER> <files, findings and review conditions> — Decided by Aditya, <date>.”

## B7 — CP-11 recovery anchor policy

**What is being decided:** Who participates in CP-11 enrollment and recovery, and under what custody and review conditions.

**Current state:** The October record describes a separately administered anchor, separate identities and a single-person D2-a arrangement with a ceremony-log hash on another medium. It preferred D2-b if a trusted second person were named. The November record leaves Javed’s CP-11 role to this decision, distinct from A4/H1. (Audit/HP-DECISIONS-2026-10-09.md:33,54–59,84–88; Decisions:16,39,100.)

**Options:**

| Option | What happens | Risks / costs | Reversible? |
| --- | --- | --- | --- |
| D2-a single-person enrollment | Name one anchor admin and preserve the ceremony record and off-medium hash. | One person controls enrollment and custody. Loss or absence can hinder recovery. | Before enrollment, yes. A later switch requires a custody transition. |
| D2-b two-party enrollment | Name a consenting second participant and define witness, custody and recovery responsibilities. | Coordination and availability costs. Lost access or an unavailable party can delay recovery. | Before enrollment, yes. A later switch requires a custody transition. |
| Defer | Keep the CP-11 policy and deployment pending review or a named participant. | F-103 anchoring work remains gated. | Yes. |

**What each option depends on / unblocks:** Both active options need an external review path and an anchor host/custody choice. D2-b needs explicit acceptance by Javed or another named person. B6 covers AuditLog implementation and B3 covers the distinct F-107 review. (Reports/FINDINGS.md:286; Audit/HP-DECISIONS-2026-10-09.md:33,54–66; Decisions:16,35,38–39.)

**Evidence suggests (not a decision):** The October choice was conditional on a trusted second participant being available. The November A4/H1 record leaves that condition for B7. (Audit/HP-DECISIONS-2026-10-09.md:84–88; Decisions:16,39.)

**To decide, Aditya states:** “B7: <APPROVE / EDIT / REJECT / DEFER> <D2 option, participants and custody conditions> — Decided by Aditya, <date>.”

## B8 — H0 certification freeze

**What is being decided:** Whether to keep the SS374 freeze, commission a reconciliation gate, or reopen a bounded certification gate after evidence review.

**Current state:** SS374 froze progression. The October 4 P10 record reports promotion of rev6 v3 as a working status artifact and explicitly keeps certification frozen and T-1 blocked. The locally named rev6 file still carries draft/frozen fields. The November list calls rev6 unratified. (Reports/HANDOVER.md:20676–20687,20948–20951; Audit/A5-FINAL-CERTIFICATION/PROMOTION-AND-STATUS-REFRESH-2026-10-04.md:5–22; Audit/A5-FINAL-CERTIFICATION/CERT_STATE.rev6.yaml:1,13,35; Decisions:40.)

**Options:**

| Option | What happens | Risks / costs | Reversible? |
| --- | --- | --- | --- |
| Defer and keep freeze | Keep certification progression paused and retain the blocked status record. | Evidence can age and the next review may take longer. | Yes. |
| Open a records-only gate | Reconcile exact rev6 bytes, claim map, checklist, S1 and outstanding evidence, then return for a separate choice. | Requires review time and could uncover conflicting source records. | Yes. |
| Reopen a named certification gate conditionally | Specify one gate and require exact evidence and Javed’s check before it advances. | An overly broad gate can blur partial progress and final certification. | Yes before issuance. Later claims need linked correction. |

**What each option depends on / unblocks:** A10 governs certification on master. B13 can supply a readiness dossier if A2 evidence provenance is resolved. PR #5 supplies draft F-114 work, separate from a certification result. (Decisions:14,25,40,45; Downloads/JARVIS-PROGRESS-LOG-2026-11-28.md:45.)

**Evidence suggests (not a decision):** A dated working-file promotion and a certification freeze can coexist, as the P10 record explicitly shows. (Audit/A5-FINAL-CERTIFICATION/PROMOTION-AND-STATUS-REFRESH-2026-10-04.md:8–22.)

**To decide, Aditya states:** “B8: <APPROVE / EDIT / REJECT / DEFER> <gate, evidence and scope> — Decided by Aditya, <date>.”

## B9 — A5 activation and reserved choices

**What is being decided:** Whether to keep A5 inactive, resolve individual design choices, or define a bounded path to activation.

**Current state:** SS318 D1 records implementation and verification with activation held. SS319 records existing taxonomy content and leaves pipeline connection and planner-outcome mapping gated. The decision list also reserves M8 and the run_python tier dispute F-C2-3/F-C9-6. C2 records differing historical tier dispositions, and C9 records a closure scoped to specific wiring. (Reports/HANDOVER.md:19996–20016,20212; Decisions:41; 02-DOCUMENTATION/02-capabilities/C2-CODEEXEC-1.0.md:191–196,253–263,297–315; 02-DOCUMENTATION/02-capabilities/C9-SCHEDULING-1.0.md:181–187.)

**Options:**

| Option | What happens | Risks / costs | Reversible? |
| --- | --- | --- | --- |
| Defer activation and reserved choices | Keep the current activation hold. | Taxonomy wiring, outcome mapping, M8 and tier policy remain open. | Yes. |
| Settle named choices with activation held | Make individual rulings and request reviewable evidence for each affected contract. | Decisions can conflict with later scope if their boundaries are vague. | Yes through linked owner decisions. |
| Define a conditional activation gate | Name exact activation scope, prerequisites, evidence and stop conditions for owner review. | Wider integration burden and risk of granting more runtime authority than intended. | Yes before activation. Operational effects may persist afterwards. |

**What each option depends on / unblocks:** B1 affects P6/P7 acceptance. B8 affects certification progression. G1–G3 define components, safety classes and product scope. PR #7 is a draft F-008 fix with its own owner decision. (Reports/HANDOVER.md:20669; Decisions:40–41,90–92; Downloads/JARVIS-RESUME-2026-11-27-B.md:48.)

**Evidence suggests (not a decision):** Existing taxonomy content narrows the taxonomy question to how it connects to the pipeline. (Reports/HANDOVER.md:20016; 01-CORE-ENGINE/configs/operational_event_taxonomy.json.)

**To decide, Aditya states:** “B9: <APPROVE / EDIT / REJECT / DEFER> <named choices or activation gate and prerequisites> — Decided by Aditya, <date>.”

## B10 — Production objection log

**What is being decided:** Whether to integrate and activate C-4’s objection log in production, with F-111 as a durability precondition.

**Current state:** The campaign records design choices. The findings register identifies F-002 as P0 and records that Runtime does not wire the mechanism. F-111 tracks durability-related refusal to record later objections. PR #6 is a separate draft F-015 objection-contract fix. (Campaigns/C4-disagree-loudly/HUMAN-PRINCIPAL-DEC-1.md:12–25,153–198; Reports/FINDINGS.md:29–37,153,294; Decisions:42; Downloads/JARVIS-PROGRESS-LOG-2026-11-28.md:45.)

**Options:**

| Option | What happens | Risks / costs | Reversible? |
| --- | --- | --- | --- |
| Prepare a conditional production activation | Scope the Runtime integration and make reviewed F-111 evidence and operational checks conditions of enabling it. | Additional runtime dependency, possible recording or availability failures, and operator training. | Code can be reverted. Persisted objection history needs continued handling. |
| Authorize evidence work only | Review F-111 and assess integration and operator handling before returning for activation. | A second decision is needed and F-002 remains open meanwhile. | Yes. |
| Defer | Leave production wiring inactive. | Production still lacks the objection mechanism tracked in F-002. | Yes. |

**What each option depends on / unblocks:** F-111 is the named activation precondition. F-015/PR #6 may inform contract review. B9 matters if A5 activation relies on objection evidence. (Decisions:41–42; Reports/FINDINGS.md:29–37,153,294; Downloads/JARVIS-PROGRESS-LOG-2026-11-28.md:45.)

**Evidence suggests (not a decision):** Durability evidence and integration evidence answer different parts of the activation question. Both the missing wiring and recording failure are documented. (Reports/FINDINGS.md:29–37,294.)

**To decide, Aditya states:** “B10: <APPROVE / EDIT / REJECT / DEFER> <F-111 conditions and C-4 wiring or activation scope> — Decided by Aditya, <date>.”

## B12 — October queue dispositions

**What is being decided:** Which old keys to retire, replace with a current scoped job, or defer. Record the choice per key.

**Current state:** B12 calls eight keys queued. Four have October results: COUNCIL-B58 and COUNCIL-B59 are historical rulings, and R-cp09-concrete-r3 and R-cp0708-integrated-r3 both returned FAIL at b837670. The October sheet records CP-07/08 r5 as the design record and CP-09 stopped after r5 FAIL. (Decisions:44; Audit/sol-wave-2026-10-03/COUNCIL-B58/RESULT.md:1; Audit/sol-wave-2026-10-03/COUNCIL-B59/RESULT.md:1; Audit/sol-wave-2026-10-03/R-cp09-concrete-r3-b837670/RESULT.md:1; Audit/sol-wave-2026-10-03/R-cp0708-integrated-r3-b837670/RESULT.md:1; Audit/hp-help-2026-10-20-HP-DECISION-SHEET.md:7.)

The refill plan lists W-f131-containment-design-r4b, COUNCIL-B63, R-f130-doc-candidate-r1 and R-f132-fence-design-r4. PR #8 has a newer F-130 review, and C1 reached r7. **UNVERIFIED:** dispatch completion for the four exact refill keys. (Audit/REFILL-PLAN-2026-10-20.md:2–8; Audit/codex-2026-11/PR-BODY-f130.md:8–14; Audit/J5-RECONCILIATION-2026-10-21.md:91–102.)

**Options:**

| Option | What happens | Risks / costs | Reversible? |
| --- | --- | --- | --- |
| Retire a key | Preserve its brief and results and close the old queue entry. | Any unique unanswered question needs a new entry. | Yes. |
| Replace a key | Name the live question and pin a fresh evidence brief to the current commit. | Review effort and duplicate findings if scope overlaps. | Yes before dispatch. |
| Defer a key | Hold it with an explicit revisit trigger. | The record gets older and the question remains open. | Yes. |

**What each option depends on / unblocks:** CP-07/08 depends on B6, CP-09 on B4/B5, F-131 on C2 and PR #3, F-132 on C1, and F-130 on PR #8. (Decisions:36–38,44,50–51,85; Downloads/JARVIS-RESUME-2026-11-27-B.md:48.)

**Evidence suggests (not a decision):** Existing results establish that the “never run” label is too broad. Newer artifacts can be checked for coverage before adding fresh work. (October result paths above; Audit/J5-RECONCILIATION-2026-10-21.md:91–102.)

**To decide, Aditya states:** “B12: <APPROVE / EDIT / REJECT / DEFER> <key-by-key dispositions> — Decided by Aditya, <date>.”

## B13 — Master audit and J7 dossier

**What is being decided:** Whether to resume to J7, close the campaign, or defer, and whether to preserve the Evidence-to-Certification specification.

**Current state:** The morning summary records that the campaign stopped after J6 and that J7 had not started. The plan calls for a 12-section readiness dossier with requirement verdicts. The November A2 re-review reports matching hashes for ten result files and records that the account of Aditya’s overnight authorizations remains **UNVERIFIED**. **UNVERIFIED:** the exact chat-only Evidence-to-Certification specification. (Audit/MORNING-SUMMARY-2026-10-21.md:23–27; Audit/MASTER-AUDIT-CAMPAIGN-PLAN-2026-10-21.md:22–24; Audit/codex-2026-11/R-a2-ratification-prep-r1/RESULT.md:27–29; Decisions:14,45.)

**Options:**

| Option | What happens | Risks / costs | Reversible? |
| --- | --- | --- | --- |
| Resume to J7 and preserve the spec | Recover or explicitly restate the spec, then authorize a current dossier. | Verification and review effort. Stale or disputed inputs may need fresh evidence. | Yes before issuance. |
| Close and archive | Record J6 as the endpoint and explicitly preserve or drop the spec as a separate choice. | No J7 synthesis. Dropping the spec increases restart effort. | Campaign can reopen. Unrecorded spec text may be lost. |
| Defer | Keep the campaign parked with a trigger such as A2 disposition or receipt of the exact spec. | A readiness summary remains unavailable. | Yes. |

**What each option depends on / unblocks:** Resumption needs an A2 decision about evidence use and an owner-defined dossier spec. J7 can inform B8 under A10. (Decisions:14,25,40,45; Audit/MASTER-AUDIT-CAMPAIGN-PLAN-2026-10-21.md:22–24.)

**Evidence suggests (not a decision):** The plan and J6 record support defining J7 scope once the owner settles the evidence basis. (Audit/MORNING-SUMMARY-2026-10-21.md:25–27; Audit/codex-2026-11/R-a2-ratification-prep-r1/RESULT.md:27–32.)

**To decide, Aditya states:** “B13: <APPROVE / EDIT / REJECT / DEFER> <campaign disposition and spec action> — Decided by Aditya, <date>.”

## C1 — F-132 recovery fencing

**What is being decided:** Whether to authorize one more design revision, consider a different approach, commission a human review, or keep F-132 parked.

**Current state:** F-132 is High and open at the base. The decision list records r1–r3 and r5–r7 as failed, with no independent r4 review. J5 records the stop at r7 and extends CAND-03 to existing ledger rows. PR #3 proposes registering the related candidate. **UNVERIFIED:** production reachability and duplicate live effects. (Reports/FINDINGS.md:314; commit b7eebc8; Decisions:50; Audit/J5-RECONCILIATION-2026-10-21.md:14–19,91–102; Audit/codex-2026-11/R-a2-ratification-prep-r1/RESULT.md:10; Downloads/JARVIS-RESUME-2026-11-27-B.md:15,38,48.)

**Options:**

| Option | What happens | Risks / costs | Reversible? |
| --- | --- | --- | --- |
| Authorize bounded r8 | Commission a design-only revision against the five r7 review findings, with a fixed review limit. | More iteration. Prior reviews show remaining persistence and scope risks. | Yes. |
| Re-scope the design | Compare alternative recovery models and return with evidence and migration implications. | Greater design and compatibility effort. | Yes before implementation. |
| Commission independent human review | Ask a named reviewer to assess the risk and competing approaches. | Fee, lead time and controlled disclosure. | Can stop under the engagement terms. |
| Defer | Keep the issue parked and record a revisit trigger. | The documented risk and CAND-03 questions remain open. | Yes. |

**What each option depends on / unblocks:** B2 sets SS183 scope. A2 governs use of the overnight evidence. Any frozen-file expansion goes through B6. (Decisions:14,34,38,50.)

**Evidence suggests (not a decision):** The r7 record identifies why existing data matters to the CAND-03 remedy. (Audit/J5-RECONCILIATION-2026-10-21.md:94–102.)

**To decide, Aditya states:** “C1: <APPROVE / EDIT / REJECT / DEFER> <route, scope and review limits> — Decided by Aditya, <date>.”

## F8 — Retrospective v1.5 decision record

**What is being decided:** Whether to authorize a PR for the retrospective record of six v1.5-era decisions, request narrower edits, or leave it out.

**Current state:** The draft sits in the base tree under the retrospective campaign and marks itself as a draft requiring fresh authorization. It addresses A-5 and records SQLite, provider adapters, deterministic planning, recovery scope, bounded retry and the historical test baseline. The SQLite entry lacks contemporaneous rationale in the audit reconciliation. (Campaigns/historical-decisions-retrospective/RETROSPECTIVE-DECISIONS.md:1–17,46,75,115,152,183,219; Governance/NOT_DONE_YET.md:183–197; Audit/codex-free-2026-10-20/NOT-DONE-YET-RECONCILIATION-2026-10-20.md:23,37.)

**Options:**

| Option | What happens | Risks / costs | Reversible? |
| --- | --- | --- | --- |
| Authorize the six-entry record | Take a scoped archival PR to Javed and retain dates and provenance limits. | Readers could treat a practice recorded later as contemporaneous policy if caveats are weak. | Yes by linked correction. |
| Edit to record selected entries | Name which entries have sufficient evidence and mark gaps for separate follow-up. | A-5 stays partly unresolved and review takes longer. | Yes. |
| Reject merge | Record the disposition and keep the existing text as a draft source. | The governance record remains incomplete. | Yes by later linked decision. |
| Defer | Wait for corroboration or the G4 decisions. | The draft may become harder to reconcile. | Yes. |

**What each option depends on / unblocks:** F8 addresses A-5’s historical log gap. G4 separately sets forward SQLite policy. A1/A3 govern the PR and decision record. (Decisions:13–15,81,93; Governance/NOT_DONE_YET.md:183–197.)

**Evidence suggests (not a decision):** Practice and rationale have different evidence strength, especially for SQLite. (Audit/codex-free-2026-10-20/NOT-DONE-YET-RECONCILIATION-2026-10-20.md:23,37.)

**To decide, Aditya states:** “F8: <APPROVE / EDIT / REJECT / DEFER> <entries and archival scope> — Decided by Aditya, <date>.”

## F9 — CR-002-DEC-1 duplicate originals

**What is being decided:** Which exact text should be the canonical historical reference for this decision ID.

**Current state:** The index records two complete texts, about a minute apart, with the same substantive decision to redesign G-STRUCT-1 around durable per-claim identity. Candidate A appears identically in two scratchpad files. Candidate B matches the text quoted in HANDOVER and used by the campaign. **UNVERIFIED:** why the request yielded two complete originals and whether A was an intended first ruling. (01-CORE-ENGINE/.campaign/decisions/INDEX.md:84–88; 01-CORE-ENGINE/.campaign/decisions/CR-002-DEC-1.md:11–45,57–87.)

**Options:**

| Option | What happens | Risks / costs | Reversible? |
| --- | --- | --- | --- |
| Designate Candidate A | Cite A as canonical and retain B as the text the campaign used. | A differs from existing HANDOVER quotations. References need a cross-note. | Yes through a linked archival correction. |
| Designate Candidate B | Cite B as canonical and retain A with its provenance note. | Campaign use alone cannot establish why A exists or the original intent. | Yes through a linked correction. |
| Defer | Keep both originals and the anomaly note until more provenance is available. | There is no single canonical citation. | Yes. |

**What each option depends on / unblocks:** A or B would give the index a stable historical citation. Keep both verbatim artifacts for audit. If F8 cites the episode, it can refer to the archival disposition. Current authority follows A1/A3. (01-CORE-ENGINE/.campaign/decisions/INDEX.md:84–93; Decisions:13–15,81–82.)

**Evidence suggests (not a decision):** Candidate B has the stronger link to documented campaign practice. That evidence identifies the text used. (01-CORE-ENGINE/.campaign/decisions/CR-002-DEC-1.md:26–42.)

**To decide, Aditya states:** “F9: <APPROVE / EDIT / REJECT / DEFER> <candidate and archival wording> — Decided by Aditya, <date>.”

## F10 — Tranche 1 closure

**What is being decided:** Whether to close the completed Tranche 1 work package on its corrected evidence, close it with explicit carry-forwards, or keep it open pending a named check.

**Current state:** The remediation record says Tranche 1 is complete and awaiting the owner’s closure. The corrected report records five fully fixed P0 findings, F-006’s code sub-fixes with the overarching finding still open, F-002 waiting, and F-012 fixed. It also distinguishes T1-A documentation from independently reviewed substantive diffs. (Reports/REMEDIATION_STATE.md:373; Reports/TRANCHE_1_REPORT.md:11–21,95–103.)

**Options:**

| Option | What happens | Risks / costs | Reversible? |
| --- | --- | --- | --- |
| Close on corrected scope | Record closure using the report’s existing boundaries and dispositions. | Readers may infer broader closure if the decision omits its scope. | Yes through a linked decision. |
| Close with named follow-ups | Close the tranche and explicitly carry F-002 and F-006 into their own work. | Extra tracking effort and possible duplicate ownership if the register is unclear. | Yes. |
| Defer pending an evidence check | Name the remaining check and keep closure pending. | Leaves a completed work package administratively open. | Yes. |

**What each option depends on / unblocks:** Closure depends on the corrected report, findings and matching commit history. B10 owns F-002 activation, B4/B5 cover F-006’s host evidence and B8 covers certification. (Reports/REMEDIATION_STATE.md:373; Reports/TRANCHE_1_REPORT.md:17–19,89–91; Decisions:36–42.)

**Evidence suggests (not a decision):** The corrected report gives enough granularity to distinguish package completion from open finding dispositions. (Reports/TRANCHE_1_REPORT.md:11–21.)

**To decide, Aditya states:** “F10: <APPROVE / EDIT / REJECT / DEFER> <closure scope, carry-forwards or required evidence> — Decided by Aditya, <date>.”

## G1 — DEC-47 component lifecycle

**What is being decided:** Assign a lifecycle to each of the 18 owner items and specify the roles of LocalDispatcher, A3, core/evidence.py and the daemon.

**Current state:** The inventory counts 17 modules plus the absent daemon. The 13 capability entries cover research, documents, image, video, scheduling, voice, messaging, smart home, security assistant, deployment, cross-device sync, product memory and reflection. Sync server is counted separately, alongside LocalDispatcher, A3 and core/evidence.py. The lifecycle map records LocalDispatcher’s unassigned production role, A3’s milestone status and the reflection link to evidence.py. (Audit/pre-cleanup-2026-09-28/01-MASTER-CODEBASE-INVENTORY.md:20; Audit/pre-cleanup-2026-09-28/02-COMPONENT-LIFECYCLE-MAP.md:16–20; Reports/HANDOVER.md:20780–20782; Decisions:90.)

**Options:**

| Option | What happens | Risks / costs | Reversible? |
| --- | --- | --- | --- |
| Production later or keep | Name each intended role and create scoped work for platform and gate fit. Retain A3 as a milestone if chosen. | Maintenance costs and later integration work. | Yes. |
| Demo or development only | Keep named components available within explicitly bounded use. Decide whether the daemon belongs in the repo or needs a runbook change. | Ambiguous labels can lead to accidental production use. | Yes. |
| Retire selected components | Record replacements or archival plans and review callers before removal. | Lost functionality or historical evidence if dependencies are missed. | Partly, from preserved history. |
| Defer per component | Keep the disputed lifecycle entries open. | Planning and cleanup remain harder. | Yes. |

**What each option depends on / unblocks:** G3 sets intended use, G2 sets safety classification and B4 defines the target environment. (Decisions:36,90–94.)

**Evidence suggests (not a decision):** The inventory already gives Aditya a per-component decision list. (Audit/pre-cleanup-2026-09-28/02-COMPONENT-LIFECYCLE-MAP.md:16–20.)

**To decide, Aditya states:** “G1: <APPROVE / EDIT / REJECT / DEFER> <component-by-component lifecycle and roles> — Decided by Aditya, <date>.”

## G2 — Capability safety classification

**What is being decided:** Whether to adopt, amend or replace the proposed safety-relevant, adjacent and non-safety-relevant classes, and what review controls follow from each.

**Current state:** The October proposal defines S for execution or gate reachability and similar effects, A for adjacent planning, persistence or outbound network activity, and N for pure local transforms. A later read moved the image and video modules into A because they open or write caller-supplied files. Its revised totals are 11 S files, six A and one N. The document is still a proposal. (Audit/commit-prep-2026-10-19/CAPABILITIES-SAFETY-CLASSIFICATION-PROPOSAL.md:1–5,27–34; Decisions:91.)

**Options:**

| Option | What happens | Risks / costs | Reversible? |
| --- | --- | --- | --- |
| Adopt the revised matrix | Apply the October classes to named modules and define review steps. | Some entries rely on the original static scan and could miss changed call paths. | Yes with a versioned change. |
| Amend selected rows or criteria | Check current entry points and intended use before assigning the disputed classes. | More review effort and possible temporary ambiguity. | Yes. |
| Reject and define a replacement | Use per-action or another owner-defined classification scheme. | Larger rewrite and less continuity with prior test planning. | Yes. |
| Defer | Keep the proposal as input only. | No shared classification basis for planning checks. | Yes. |

**What each option depends on / unblocks:** G1 and G3 establish intended use. B9 owns A5 activation and its specific tier dispute. (Decisions:41,90–92.)

**Evidence suggests (not a decision):** The two reclassifications show that reading actual file operations can change a classification based on the first scan. (Audit/commit-prep-2026-10-19/CAPABILITIES-SAFETY-CLASSIFICATION-PROPOSAL.md:27–34.)

**To decide, Aditya states:** “G2: <APPROVE / EDIT / REJECT / DEFER> <criteria, matrix and review rules> — Decided by Aditya, <date>.”

## G3 — Product scope where capability intent is unresolved

**What is being decided:** Which user workflows and environments are in scope for JARVIS, including the allowed degree of autonomy where capability purpose is unsettled.

**Current state:** The September audit ruling reserves abandoning or materially changing product scope where unwired capability intent remains unresolved. A1 assigns the decision to Aditya. HANDOVER and the lifecycle map record open production-versus-demo questions. (Downloads/jarvis-audit-2026-09-25/COUNCIL_RULING_audit_followups.md:47–53; Decisions:13,92; Reports/HANDOVER.md:20731–20732; Audit/pre-cleanup-2026-09-28/02-COMPONENT-LIFECYCLE-MAP.md:16–20.)

**Options:**

| Option | What happens | Risks / costs | Reversible? |
| --- | --- | --- | --- |
| Set a narrow initial product scope | Name a small set of workflows, operators and environments, with explicit boundaries on their actions. | Lower initial coverage and future scope revisions. | Yes, through a linked decision. |
| Set a staged roadmap | Assign capabilities to initial use, production later, demo or out of scope by workflow. | Larger evidence burden and possible premature commitments. | Yes before implementation. |
| Keep unresolved workflows demo-only | Permit only a defined demonstration scope while product intent is developed. | May postpone real workflow feedback and integration planning. | Yes. |
| Defer | Leave disputed workflows out of the current product decision and name a revisit trigger. | Requirements and acceptance criteria remain unsettled. | Yes. |

**What each option depends on / unblocks:** G1 turns intended workflows into component roles. G2 sets safety classes. B9 governs A5 activation and reserved authority choices. (Decisions:41,90–92.)

**Evidence suggests (not a decision):** Documented implementation and testing leave room for different product scopes because the lifecycle record still treats these roles as owner choices. (Audit/pre-cleanup-2026-09-28/02-COMPONENT-LIFECYCLE-MAP.md:16–20.)

**To decide, Aditya states:** “G3: <APPROVE / EDIT / REJECT / DEFER> <workflows, users, environments and autonomy boundaries> — Decided by Aditya, <date>.”

## G4 — NOT_DONE_YET architecture choices

**What is being decided:** Set separate dispositions for storage, Volume I specs, the five Part 9 decisions, monitoring and the October reconciliation.

**Current state:** The historical audit records SQLite against a PostgreSQL/Redis-oriented spec, five unwritten Fixed specs, and built monitoring against a reuse instruction. It lists Part 9 as Volume I, mission data model, memory by type, Tool SDK and Agent SDK triggers. The October reconciliation counts six resolved or moot, four partial, two drafted and eight open, using b837670. **UNVERIFIED:** the exact canonical Part 9 wording and current formal dispositions. (Governance/NOT_DONE_YET.md:126–176,496–528; Audit/codex-free-2026-10-20/NOT-DONE-YET-RECONCILIATION-2026-10-20.md:1–14,19–23,37–38.)

**Options:**

| Option | What happens | Risks / costs | Reversible? |
| --- | --- | --- | --- |
| Retain the current implementation with explicit variances | Retain SQLite and monitoring where fit is demonstrated. Write or retire named specs, record Part 9 choices and refresh the reconciliation. | May preserve architectural drift and increase future migration cost. | Yes as policy. Data and operational changes may be costly. |
| Plan alignment with the canonical architecture | Scope storage migration and monitoring reuse. Write Volume I, check Part 9 and refresh the reconciliation. | Migration, integration and review effort. | Before migration, yes. Later rollback needs planning. |
| Choose per topic | Authorize or defer each topic independently, including whether to merge or archive the reconciliation. | Cross-topic dependencies require explicit owners and dates. | Yes per topic. |
| Defer | Keep the gaps open until canonical sources and workload evidence are available. | Architecture and records continue to diverge. | Yes. |

**What each option depends on / unblocks:** F8 is historical. G1/G3 shape requirements and B4 shapes deployment assumptions. (Decisions:36,81,90–93.)

**Evidence suggests (not a decision):** The reconciliation is a dated starting point. Its own scope gives a reason to verify the canonical source before closing Part 9. (Audit/codex-free-2026-10-20/NOT-DONE-YET-RECONCILIATION-2026-10-20.md:1–14,22.)

**To decide, Aditya states:** “G4: <APPROVE / EDIT / REJECT / DEFER> <one disposition per architecture topic and the reconciliation> — Decided by Aditya, <date>.”

## H2 — Long-term repository privacy

**What is being decided:** Whether to keep the current repository private long-term, publish a clean separate snapshot, or consider releasing history after review.

**Current state:** The decision list and Git guide describe the repository as private. The guide says history contains an email address and local paths. **UNVERIFIED:** current remote visibility and access settings and whether the history contains other sensitive material. (Decisions:101,104; Downloads/JARVIS-GIT-GUIDE.md:4,66–67.)

**Options:**

| Option | What happens | Risks / costs | Reversible? |
| --- | --- | --- | --- |
| Keep private | Retain the existing collaboration arrangement and access boundaries. | External collaboration requires controlled access or a separate evidence bundle. | Yes. |
| Publish a reviewed snapshot separately | Export a chosen revision, review its contents and publish it as a separate repo. | Public copies can persist. Public readers would have limited lineage. | Until publication. |
| Prepare a reviewed history release | Define which history can be public and decide on a rewrite or other redaction before publication. | Rewrites can break commit links and require clone coordination. Existing copies can retain old data. | Preparation is reversible. Publication is not fully reversible. |
| Defer | Leave visibility as recorded and set a trigger for reconsideration. | Publication planning remains open. | Yes. |

**What each option depends on / unblocks:** A public release depends on reviewing the files or history being released and deciding how to retain private evidence. H5 covers Javed’s access and clone check. (Downloads/JARVIS-GIT-GUIDE.md:66–67; Decisions:18–19,101,104.)

**Evidence suggests (not a decision):** The documented email and local-path exposure makes history review material to any option that releases history. (Downloads/JARVIS-GIT-GUIDE.md:67.)

**To decide, Aditya states:** “H2: <APPROVE / EDIT / REJECT / DEFER> <visibility, release scope and history policy> — Decided by Aditya, <date>.”

## H4 — HANDOVER.md line endings

**What is being decided:** Whether to add a path-specific Git attribute if Javed observes a false modification, and what bytes the rule should preserve.

**Current state:** The guide warns about mixed endings and the decision list makes the change conditional on Javed’s clone. In this checkout, the HANDOVER.md index reports LF, the working copy reports CRLF, and text/eol attributes are unspecified. The working copy had 20,951 CRLFs and zero lone LF or CR bytes. **UNVERIFIED:** Javed’s clone status and its actual line endings. (Downloads/JARVIS-GIT-GUIDE.md:66; Decisions:103–104; Reports/HANDOVER.md at 87aaf21, local git ls-files --eol, git check-attr and byte-count checks.)

**Options:**

| Option | What happens | Risks / costs | Reversible? |
| --- | --- | --- | --- |
| Defer pending Javed’s clone check | Keep the current behavior and collect status and EOL evidence if a discrepancy appears. | A false modification could recur without a documented treatment. | Yes. |
| Pin LF for this path if reproduced | Propose a path-specific rule and verify it against clean Windows and Linux clones. | A different working-copy representation can disrupt local tooling or create apparent churn during transition. | Yes, with clone coordination. |
| Test a byte-preserving rule | Compare a path-specific no-conversion rule with existing index and working bytes before proposing a PR. | Existing CRLF and LF copies may compare differently. An unsuitable rule can create a full-file diff. | Yes in a test clone. |

**What each option depends on / unblocks:** H5 provides the second clone. A1 provides the PR route. Compare the rule against current index bytes. (Decisions:13,103–104; Downloads/JARVIS-GIT-GUIDE.md:66.)

**Evidence suggests (not a decision):** The clean local state with distinct index and working-copy endings makes a symptom check on Javed’s clone informative. (Reports/HANDOVER.md at 87aaf21, local git status and git ls-files --eol.)

**To decide, Aditya states:** “H4: <APPROVE / EDIT / REJECT / DEFER> <path rule, trigger and byte-preservation check> — Decided by Aditya, <date>.”
