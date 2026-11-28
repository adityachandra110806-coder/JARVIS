# Decision session 2 — B10, B1, B7, B8, B13, B9

**DRAFT rev2. Proposals only, not decisions. Corrected by Codex (gpt-6.2-sol) after independent review R-xcheck-session2-sheet-r1, 2026-11-28.**

Sources: `Pack` is `Downloads/JARVIS-DECISION-PACKS-2026-11-27.md`. `Decisions` is `Downloads/JARVIS-OPEN-DECISIONS-2026-11-27.md`. `Resume` and `Progress` are `Downloads/JARVIS-RESUME-2026-11-28.md` and `Downloads/JARVIS-PROGRESS-LOG-2026-11-28.md`. `Audit/` is `Downloads/jarvis-audit-2026-09-25/followups/`. Repo citations refer to `87aaf21` unless a branch is named. `FINDINGS.md` and `HANDOVER.md` are under `02-DOCUMENTATION/04-reports-and-reviews/`.

The pack quotes and suggestions are for your review. The reply lines are examples for you, Aditya, to use if you choose an option. Javed provides the second-person check.

## Owner decisions already recorded on 2026-11-28

All entries below are pending Javed's second-person check. See `Decisions:130–135`.

- **PRs #3–#10:** APPROVE. PR #7 was approved with F-008 option (b), which defaults `run_python` off. PR #5 covers the F-114 test clock. PR #6 covers F-015 sub-claims 1 and 3. (`Pack:8,13–14`, `Resume:14–21`.)
- **PR #11:** APPROVE, merge after PR #1. **PR #1:** DEFER until a real Linux Gate B PASS. **F-017:** Verify on the Linux host alongside Gate B. (`Decisions:131,134`, `Resume:12,22`.)
- **F-015 sub-claim 2:** DEFER. The crash-window issue must be fixed before ObjectionLog is wired into the production Runtime. **F-016:** Verification only. Test PR #13 reproduced the issue. (`Decisions:132–133`, `Progress:117`.)
- **CAND-03:** F-134, rated Medium, to be handled with F-132. PR #12 records the ruling and is stacked on PR #3. F-131 and F-133–F-137 are absent from master's register at `87aaf21`. PR #3 introduces those rows. (`Decisions:135`, `Progress:75,117`, `Resume:14`, `FINDINGS.md:315–320` on `docs/register-candidates`.)

## Order and dependencies

- **B10 first.** F-002 is the only P0 on this sheet. Evidence work can proceed before the production wiring choice. See B10 below for the F-111 evidence and the F-015 sub-claim 2 condition.
- **B1** pairs well with session 1's **B3** if you want one candidate search for two separately priced reviews. B3 covers F-107 AuditLog. (`Pack:35–39,119`.)
- **B7** can settle CP-11 policy and continue anchor design before deployment. A move to D2-b needs a consenting second participant. CP-11 implementation waits for a commissioned external review. F-103 changes to AuditLog also need a DEC-13 reopening under **B6**. (`Pack:115–121`, `Audit/HP-DECISIONS-2026-10-09.md:122–124`, `FINDINGS.md:286`.)
- **B13** can provide a J7 dossier for **B8**. J7 resumption needs an **A2** ruling on evidence use and your dossier spec. A dossier is one input to B8 if it becomes available. (`Pack:139,221`.)
- **B9** comes last in this proposed order. **B1** affects P6/P7 acceptance, **B8** affects certification progression, and **G1–G3** cover components, safety classes and product scope. **B10** matters if the activation scope relies on objection evidence. (`Pack:159,179`, `Decisions:90–92`.)
- **B4** supplies the host needed for PR #1's Linux Gate B and for F-017. Name any host evidence required for the specific activation scope when proposing a B9 or B10 gate. (`Decisions:36–37,131,134`, `Pack:157,175`.)

---

## 1. B10 — Switch on the objection log in production (P0 F-002)

**Question:** Should the C-4 "disagree loudly" objection log be wired into the production Runtime and turned on, and under what conditions?

**Why it matters:** The log exists and was reviewed. It is unwired, so this mechanism has no effect in production. Before wiring, F-111 calls for evidence of single-orphan behavior when a process is killed after writing a checkpoint, and of what happens after two consecutive post-checkpoint failures. It also calls for review of whether the F-107 admission hold applies to objection writes and who can refuse or recover them. F-015 sub-claim 2 must be fixed before wiring. Use approved PR #6 for sub-claims 1 and 3. (`CLAUDE.md:139`, `FINDINGS.md:29–41,294`, `Decisions:131–132`, `Resume:17`.)

**Authorization:** The governance records reviewed show no file freeze for `core/objection.py`. The T1 freeze and the general reopening procedure still apply to frozen work. The C-4 approval covered the design. F-002 allows internal correctness work and tests, and production wiring needs explicit owner authorization. (`01-CORE-ENGINE/campaigns/C4-disagree-loudly/HUMAN-PRINCIPAL-DEC-1.md:18–23`, `02-DOCUMENTATION/03-governance/MASTER_PROMPT.md:198–211,270–285`, `01-CORE-ENGINE/campaigns/A5-advancement/CAMPAIGN_ORDER.md:105–111`, `FINDINGS.md:29–41`, `Decisions:25,42`.)

| Option | Cost / effort / risk |
|---|---|
| 1. Prepare a conditional activation | Most work. Scope the integration and operator checks. Require reviewed F-111 evidence and the sub-claim 2 fix before wiring. The Runtime gains a dependency, and kept objection records need ongoing care even if the code is rolled back. |
| 2. Evidence work only, then come back | Medium effort. Gather F-111 evidence and outline wiring and operator handling. Carry the deferred crash-window fix as a condition on wiring. F-002 stays open. |
| 3. Defer | Free. The log stays inactive in production. |

**Pack:** "Durability evidence and integration evidence answer different parts of the activation question. Both the missing wiring and recording failure are documented." (`Pack:181`.)

**My suggestion:** Option 2. Gather the durability evidence and draft the integration plan. Bring the deferred crash-window issue back for a separate design choice as part of any wiring proposal.

**What happens next:** If you approve option 2, Codex prepares the evidence and wiring plan. Claude cross-reviews, and Javed checks any PR. You make a separate call on production wiring and activation.

**Reply:** `B10: APPROVE option 2 (F-111 evidence and integration plan only)` · `B10: APPROVE option 1 (prepare gate: scope <scope>, F-111 evidence, sub-claim 2 fix, operator checks)` · `B10: DEFER`

## 2. B1 — External review of the Trusted Controller (SS183)

**Question:** Should we commission an outside human review of the Trusted Controller, and what should it cover?

**Why it matters:** F-020/F-049 and P6/P7 acceptance remain open pending this review. A brief and a handoff checklist already exist. (`Pack:29`, `Decisions:33`, `FINDINGS.md:191`.)

| Option | Cost / effort / risk |
|---|---|
| 1. Commission the scoped review | Name an independent human reviewer, share the refreshed packet under an NDA with controlled disclosure, and request a written verdict. Costs a fee and lead time. The verdict may call for more design work. |
| 2. Scoping and quotes only | Check independence, scope and price before committing money or sharing the packet. Adds one decision step. |
| 3. Defer | Free. F-020/F-049 and P6/P7 acceptance stay open. |

**Pack:** "The packet can support review scoping. Aditya would still need to decide what to do with the reviewer’s findings." (`Pack:41`.)

**My suggestion:** Option 2. Use the same candidate search as B3 if you choose to look for candidates there too. Keep the two scopes and prices separate. (`Pack:35–39`.)

**What happens next:** If you approve option 2, Claude refreshes the brief and checklist to `87aaf21`. You ask for quotes while holding back the packet, and Javed checks reviewer independence. A separate B1 approval covers the hire and controlled disclosure.

**Reply:** `B1: APPROVE option 2 (quotes only, with B3 search, no fee commitment or packet sharing)` · `B1: APPROVE option 1 (reviewer <name>, fee <amount>, scope <scope>, NDA, controlled packet sharing, written verdict)` · `B1: DEFER`

## 3. B7 — CP-11 recovery anchor policy

**Question:** Keep single-person enrollment (D2-a) or move to two-party enrollment (D2-b)? Who should hold the anchor and who should sign for recovery?

**Why it matters:** The October enrollment choice was D2-a with a ceremony log and its hash on a second medium, with D2-b preferred if a trusted second person was named. On October 13 you chose to be the sole recovery signer, with no separate D5-c signer B. On October 16 you reaffirmed single-person recovery within B32-2 bounds, named yourself VPS custodian and held implementation pending a commissioned external review. Javed's proposed A4/H1 role leaves CP-11 participation open. (`Audit/HP-DECISIONS-2026-10-09.md:54–56,84–88,111–126`, `Decisions:16`.)

| Option | Cost / effort / risk |
|---|---|
| 1. Keep D2-a single-person enrollment | Name one anchor admin and keep the ceremony log and its hash on a second medium. Loss of access or the admin's absence can delay recovery. State whether Aditya remains the sole recovery signer under B32-2. |
| 2. Move to D2-b two-party enrollment | Name a consenting second participant and spell out who witnesses enrollment and who holds custody. State separately who signs for recovery. Coordination and availability can delay enrollment or recovery. |
| 3. Defer a policy change | Keep the October choices in place while you consider participants and custody. F-103 anchor design can proceed. |

**Pack:** "The October choice was conditional on a trusted second participant being available. The November A4/H1 record leaves that condition for B7." (`Pack:121`.)

**My suggestion:** Option 3. Ask whether Javed would accept a CP-11 role and what he is willing to do. Revisit D2-b when you have a consenting participant and a clear custody plan.

**What happens next:** For either active policy choice, name a separate anchor host, confirm its custodian, separate credentials and custody conditions, and identify the external review path. The October plan uses an off-site Linux VPS with a separate account, email and 2FA. CP-11 implementation stays on hold pending commissioning of that review. F-103 AuditLog implementation also needs a separate DEC-13 reopening and external review. B3 is the distinct F-107 engagement. (`Audit/HP-DECISIONS-2026-10-09.md:54–56,87–88,124`, `Pack:115–119`, `FINDINGS.md:286`.)

**Reply:** `B7: DEFER policy change (revisit when a participant consents and host/custody are clear)` · `B7: APPROVE D2-a policy (admin <name>, host <host>, separate credentials, custody <conditions>, ceremony log + hash on second medium, recovery signer <name>, review path <path>)` · `B7: APPROVE D2-b policy (consenting participant <name>, host <host>, separate credentials, witness and custody roles <roles>, recovery signer(s) <names>, review path <path>)`

## 4. B13 — Master audit campaign and the J7 dossier

**Question:** Resume to J7, close the campaign or park it? Separately, should we save the Evidence-to-Certification spec?

**Why it matters:** The campaign stopped after J6. J7 could give B8 a readiness summary. The exact October 21 chat spec is unverified. Resumption needs an A2 ruling on evidence use and a dossier spec you recover or define. (`Pack:211,217–221`, `Decisions:14,45`.)

| Option | Cost / effort / risk |
|---|---|
| 1. Resume to J7 and save the spec | Settle A2, recover or explicitly restate the dossier spec, and authorize a current dossier. Old inputs may need fresh evidence. |
| 2. Close and archive | Low effort. Record J6 as the endpoint and choose separately whether to keep or drop the spec. Restarting later costs more. |
| 3. Defer | Park the campaign pending A2 or receipt of the exact spec. Leave the spec alone unless you separately ask to save it. |

**Pack:** "The plan and J6 record support defining J7 scope once the owner settles the evidence basis." (`Pack:223`.)

**My suggestion:** Option 3. If you also want a written record while J7 is parked, Claude could write a clearly marked reconstruction for you to review.

**What happens next:** If you defer, record your trigger and keep the campaign parked. If you ask for a reconstruction, Claude drafts it for your review. J7 resumes only after you settle A2, define the dossier spec and authorize resumption.

**Reply:** `B13: DEFER until <A2 ruling or exact spec received>, leave the spec alone` · `B13: DEFER until <trigger>, also draft a marked reconstruction` · `B13: APPROVE option 1 (A2 evidence basis <scope>, owner-defined spec <reference>)` · `B13: APPROVE option 2 (close; preserve or drop spec <choice>)`

## 5. B8 — H0 certification freeze (SS374)

**Question:** Keep certification frozen, open a records-only reconciliation or reopen one named certification gate?

**Why it matters:** On October 4, Council ratified CERT_STATE rev6 v3 as the working baseline at its declared cutoff. That historical promotion overrode the retained draft labels, and both local baseline files match the recorded v3 SHA-256. H0 certification remains frozen and T-1 blocked. Under A10, certification on master requires your approval through a merged PR and Javed's confirmation. Use approved PR #5 for F-114 test-clock work. The certification choice remains open. (`Audit/A5-FINAL-CERTIFICATION/PROMOTION-AND-STATUS-REFRESH-2026-10-04.md:3,8,21–22`, `HANDOVER.md:20948–20952`, `Decisions:25,40,131`, `Resume:16`.)

| Option | Cost / effort / risk |
|---|---|
| 1. Defer, keep the freeze | Free. Evidence gets older. |
| 2. Records-only gate | Review time. Reconcile rev6, claim map, checklist, S1 and evidence, then bring any conflicts back to you. |
| 3. Conditionally reopen one named gate | Specify the gate and exact evidence. Require Javed's check before it advances. A broad scope could blur partial progress and final certification. |

**Pack:** "A dated working-file promotion and a certification freeze can coexist, as the P10 record explicitly shows." (`Pack:141`.)

**My suggestion:** Option 1 for now. A2 is still open and relevant evidence needs review. Revisit when the evidence basis for a named gate is clear. Use the J7 dossier if it is available. (`Decisions:14,40`, `Pack:135–139`.)

**What happens next:** If you defer, Claude records what would prompt another review and keeps the blocked status on record.

**Reply:** `B8: DEFER, keep freeze (revisit when <evidence basis is clear>)` · `B8: APPROVE option 2 (records-only reconciliation)` · `B8: APPROVE option 3 (one gate <name>, scope <scope>, required evidence <evidence>, Javed check before advancement)`

## 6. B9 — A5 activation and reserved choices

**Question:** Keep A5 switched off, settle some reserved choices, or define a path to activation? The reserved choices include taxonomy wiring, planner-outcome mapping, M8 and the `run_python` risk-tier dispute (F-C2-3/F-C9-6).

**Why it matters:** SS318 allowed A5 implementation and verification while holding activation. An active A5 loop operates within authority granted from outside it. Approved PR #7 covers F-008 option (b), which defaults `run_python` off. The separate risk-tier dispute is still reserved. (`HANDOVER.md:19996–20001`, `02-DOCUMENTATION/01-contracts/A5_CONTRACT.md:23–27,140–146`, `Decisions:41,131`, `Pack:13,149`.)

**Dependencies:** The historical `HANDOVER.md:20669` label B1 means the A5 activation hold. Its B2 is today's B1 Trusted Controller review and P6/P7 hold. B8 covers certification progression. G1–G3 cover components, safety classes and product scope. Call for B10 evidence if the activation scope relies on objection logging. (`Pack:13,159,179`, `Decisions:33,40–42,90–92`.)

| Option | Cost / effort / risk |
|---|---|
| 1. Defer activation and reserved choices | Free. The activation hold and reserved choices stay open. |
| 2. Settle named choices, activation held | Medium effort. Each choice needs evidence and a clear boundary. |
| 3. Define a conditional activation gate | Most integration work. Name the exact scope, authority, prerequisites, evidence and stop conditions for owner review. |

**Pack:** "Existing taxonomy content narrows the taxonomy question to how it connects to the pipeline." (`Pack:161`, `HANDOVER.md:20016`.)

**My suggestion:** Option 1. Use the time to clarify what a bounded activation would need from P6/P7, certification, and G1–G3. If you want one narrow choice sooner, take up the remaining risk-tier dispute on its own. PR #7 already covers the default-off choice.

**What happens next:** If you defer, Claude records which evidence would bring the proposed scope back for review. Any proposed gate should name why it needs objection evidence or Linux host evidence if either applies.

**Reply:** `B9: DEFER (activation and reserved choices)` · `B9: APPROVE option 2 (choices <list>, evidence <evidence>, activation held)` · `B9: APPROVE option 3 (define conditional gate: scope <scope>, authority <limits>, prerequisites <list>, evidence <evidence>, stop conditions <conditions>)`

## Summary

| Item | Suggested reply | Main point to carry forward |
|---|---|---|
| B10 | Option 2, evidence and planning | Review F-111 durability and authority before wiring. Fix F-015 sub-claim 2 before wiring. PR #6 covers sub-claims 1 and 3. |
| B1 | Option 2, scoping and quotes | Hold back the packet and any fee commitment. Commissioning calls for a written verdict. |
| B7 | Option 3, defer a policy change | October's single-person choices stand. Revisit D2-b with a consenting participant and host and custody terms. Implementation has separate review requirements. |
| B13 | Option 3, plain deferral | Saving a reconstruction is a separate choice. Resumption needs an A2 ruling and an owner-defined spec. |
| B8 | Option 1, keep the freeze | Rev6 v3 is the ratified working baseline. H0 stays frozen and T-1 blocked. PR #5 covers F-114. J7 can inform a later review. |
| B9 | Option 1, keep activation held | PR #7 defaults `run_python` off. The risk-tier dispute remains open. Any proposed gate should state which evidence the chosen scope needs. |
