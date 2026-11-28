# Decision packs: citation check (COMPLETE, 2026-11-28)

Since the pause, PR #12 also exists: the F-134 owner ruling, stacked on PR #3. It is relevant to C1, and possibly to B12 through PR #3.

What was checked: `C:\Users\DELL\Downloads\JARVIS-DECISION-PACKS-2026-11-27.md` (420 lines), against master 87aaf21 and the followups records. This was a read-only check. "Decisions" means `Downloads\JARVIS-OPEN-DECISIONS-2026-11-27.md`.

## Header (line 7, line 9)
| Citation | Status | Note |
|---|---|---|
| Decisions:13–16,23,25 | OK | A1, A2, A3, A4, A3a and A10 (line 24 is P1, which does no harm) |
| PROGRESS-LOG-11-27:6 | OK | PR #1 is a draft and PR #2 is open |
| RESUME-B:38,48–49 | OK | PR #3 is the register PR; #4–#8 are listed |
| PROGRESS-LOG-11-28:45–46 | OK | #4–#8 are pushed |

**Outdated:** line 9 lists PRs #1–#8 only. PRs #9 (G2 HANDOVER SS390), #10 (Fable tests) and #11 (F-010) also exist (see PROGRESS-LOG-11-28:50). On 2026-11-28 the owner decided: #3–#10 APPROVE (#7 with F-008 option b), #11 APPROVE but merge only after #1, and #1 DEFER until a real Linux Gate B PASS (see Decisions:131–136). The pack still describes every PR as undecided.

## B1: external Trusted Controller review
| Citation | Status | Note |
|---|---|---|
| HANDOVER:19996–20009 | OK | D2 = "Defer for now" is at line 20001 (SS318). The range runs into the SS319 header, which does no harm. |
| HANDOVER:20317 | OK | P6/P7 "DO NOT SEND", SS318 D2 = Defer |
| FINDINGS:131 | OK | F-020 |
| FINDINGS:191 | OK | The F-049 row says the G0 implementation design is "HELD under SS183 pending external human security review". |
| EXTERNAL-SECURITY-REVIEW-BRIEF.md:3–11,50–56 | OK | SS183 hold and disposition |
| REVIEWER-HANDOFF-CHECKLIST.md | OK (exists) | Its content was not read line by line |
| Decisions:33–35, 13, 25 | OK | |
| Brief:11–56 | OK | |

Outdated statements: none found.
**Verdict: READY.**

## B3: F-107 AuditLog reviewer
| Citation | Status | Note |
|---|---|---|
| D1-REVIEWER-JOB-POST-READY.txt:1–28 | OK | Fixed fee, 2–3 days, NDA, no repo access, 12 questions, refreshed bundle (lines 3–4) |
| :1–4, 24–28 | OK | |
| :12–22 | OK | |
| Decisions:35 | OK | Post never sent; the CP-04/AutonomyDial widening is deferred |
| Decisions:37–39 | OK | B5, B6, B7 |
| FINDINGS:286,290 | OK | F-103, F-107 |

Outdated statements: none found.
Note: the post asks for answers to 12 questions. HP-DECISIONS-2026-10-09:51 and :85 say "the brief's eight questions plus Council's extras". This is not an error in the pack, but worth knowing.
**Verdict: READY.**

## B4: target host
| Citation | Status | Note |
|---|---|---|
| HP-DECISIONS-2026-10-09.md:103–107 | OK | Hetzner, separate email and 2FA, weekly Saturday window (line 107) |
| :120–123 | OK | First window skipped, line 123 (2026-10-16) |
| hp-help-2026-10-20-HP-DECISION-SHEET.md:19 | OK | Hetzner / spare machine / defer, with defer marked (W) |
| Decisions:36–37 | OK | |
| Decisions:26 | OK | G-1(b): F-092 merges only after a Linux Gate B PASS and Javed's review |
| HETZNER-TARGET-HOST-CHECKLIST.md:1–3,26–34 | OK (file has 34 lines) | |
| :5–33 | OK | |

**Outdated statements:** "PR #1 still needs its Linux Gate B and Javed's review" is still true. It should add that the owner formally decided DEFER for #1 on 2026-11-28, until Gate B, which needs B4. F-017 was also reopened on 11-28 as a Linux-host verification task to run with Gate B, so B4 now also unblocks F-017. The checklist itself (line 3) records an HP DEFER of the host on 2026-10-18; the pack does not mention it.
**Verdict: NEEDS CORRECTION.** (1) Add the 11-28 PR #1 DEFER and the F-017 Linux-host task as things B4 unblocks. (2) Optionally note the 10-18 deferral.

## B6: DEC-13 frozen components
| Citation | Status | Note |
|---|---|---|
| CDP-A.SOL.RESULT.md:3 | OK | DEC-13: bounded reopening proposals for KillSwitch and AuditLog; AutonomyDial only after external review |
| DECISION-SHEET:7,23 | OK | CP-07/08 r5 is the design record; implementation needs a DEC-13 reopening (B60) |
| Decisions:26 | OK | G-1(d): "DEC-13 files untouched" |
| Decisions:38 | OK | |
| FINDINGS:281–282,286,290 | OK | F-098, F-099, F-103, F-107 |
| HP-DECISIONS-2026-10-09.md:13–22 | OK | HP-1..HP-5 |
| Decisions:33,35,38–39 | OK | |
| Decisions:56 | **WRONG LINE, should be 54** | CAND-01 is at line 54; line 56 is CAND-04 |

**Outdated statements:** AuditLog's CAND-01 is now registered as F-133 in draft PR #3, which the owner approved on 11-28 (still unmerged).
**Verdict: NEEDS CORRECTION.** (1) Decisions:56 should be 54. (2) Cite CAND-01 as F-133 (PR #3, approved, unmerged).

## B7: CP-11 recovery anchor
| Citation | Status | Note |
|---|---|---|
| HP-DECISIONS-2026-10-09.md:33 | OK | D1-a anchor; D2-b if a second person exists, else D2-a |
| :54–59 | OK (54–56 relevant) | Lines 57–59 are about host windows and add nothing here |
| :84–88 | OK | Line 86: D2-a plus a ceremony-log hash on a second medium |
| :54–66 | OK | |
| Decisions:16,39,100 | OK | A4(3) leaves the CP-11 role to B7 |
| FINDINGS:286 | OK | F-103: "CP-11 anchor design may proceed" |
| Decisions:35,38–39 | OK | |

**Omission and possibly outdated:** the same file records later, firmer choices that the pack does not mention:
- :114 (2026-10-13): "CP-11 second signer: SINGLE PERSON (the HP only) ... per B28-1 this returns to Council for a different single-person recovery policy".
- :122 (2026-10-16): "D0 (second signer): SINGLE PERSON ... single-person bounds of Council B32-2".
- :124: CP-11 implementation stays blocked until the external review is commissioned.

The pack's line "It preferred D2-b if a trusted second person were named" describes the 10-09 rule only.
**Verdict: NEEDS CORRECTION.** Add the 10-13 and 10-16 single-person choices (:114, :122, :124) and the B28-1/B32-2 single-person policy route to "Current state".

## B8: H0 certification freeze
| Citation | Status | Note |
|---|---|---|
| HANDOVER:20676–20687 | OK | Line 20680: "CERTIFICATION PROGRESSION FROZEN ... until CERT_STATE rev6 is reconciled and Council-ratified" |
| HANDOVER:20948–20951 | OK | P10 promotion at line 20951 |
| PROMOTION-AND-STATUS-REFRESH-2026-10-04.md:5–22 | OK (file has 22 lines) | Line 21: "Still FROZEN: certification. T-1 remains BLOCKED" |
| :8–22 | OK | |
| CERT_STATE.rev6.yaml:1,13,35 | OK | Line 1: "REVISION 6 v2 DRAFT; NOT PROMOTED OR RATIFIED"; line 13: DRAFT_PENDING...; line 35: FROZEN. The file's sha256 bb37e683… matches the promoted v3 bytes. |
| Decisions:40 | OK | "unratified draft" |
| Decisions:14,25,45 | OK | |
| PROGRESS-LOG-11-28:45 | OK | PR #5 F-114 |

**CLAIM PARTLY SUPPORTED:** the pack calls the promotion "a working status artifact". PROMOTION record line 3 says: "Council RATIFIED rev6 v3 as the CURRENT CERT_STATE baseline ... This ruling overrides the promoted files' own pre-ruling 'DRAFT / not adopted' labels." The pack, and Decisions:40 ("unratified"), leave this out. Under A1, Council rulings are historical evidence only, so "not owner-ratified" can still hold. But the owner should see that the record claims Council ratification and that the DRAFT labels in the rev6 file are overridden by that note. Without that, the "still carries draft fields" point misleads.

**Outdated statements:** PR #5 (F-114) was APPROVED by the owner on 11-28 and is not merged. It is still separate from certification.
**Verdict: NEEDS CORRECTION.** (1) State the Council ratification claim in PROMOTION:3 and how it relates to "unratified" under A1. (2) Mark PR #5 as approved, unmerged.

## B9: A5 activation
| Citation | Status | Note |
|---|---|---|
| HANDOVER:19996–20016 | OK | SS318 D1, SS319 |
| HANDOVER:20212 | OK | |
| HANDOVER:20016 | OK | Taxonomy content done; connection, mapping and M8 remain |
| HANDOVER:20669 | **CLAIM PARTLY SUPPORTED** | The line uses the A5 blocker labels: B1 = no activation; B2 = DEC-3 defer, which freezes F-020/F-049. The pack's "B1 affects P6/P7 acceptance" means decision-list B1, which corresponds to HANDOVER's B2. The labels collide; the pack should say so or cite Decisions:33 instead. |
| Decisions:41, 40–41, 90–92 | OK | |
| RESUME-B:48 | OK | PR #7 F-008 |
| C2-CODEEXEC-1.0.md:191–196 | OK | F-C2-3 marked "HISTORICAL / REVERTED"; the in-block note says the current state is HUMAN_DECISION_REQUIRED, risk_tier 1 |
| C2:253–263 | OK | Line 253: HUMAN_DECISION_REQUIRED again after the revert; 257–263: "RESOLVED AGAIN, 2026-08-24" by a direct operator decision |
| C2:297–315 | OK | Status section says F-C2-3 is "now RESOLVED (2026-08-24)" |
| C9-SCHEDULING-1.0.md:181–187 | OK | F-C9-6 RESOLVED 2026-08-24, scoped to the Tier declaration attached to the wiring |
| configs/operational_event_taxonomy.json | OK | File exists |

The "differing historical tier dispositions" claim holds: within C2, the line-196 note (HUMAN_DECISION_REQUIRED) and the later sections (RESOLVED 08-24) disagree. Decisions:41 keeps the dispute owner-reserved, which is consistent with A1 treating the 08-24 delegated decision as historical.

**Outdated statements:** PR #7 (F-008 option b) is described as "a draft F-008 fix with its own owner decision". The owner approved it with option (b) on 11-28 (not merged).
**Verdict: NEEDS CORRECTION.** (1) Fix the HANDOVER:20669 label collision: cite Decisions:33 for the P6/P7 point, or say that HANDOVER's B2 is the decision list's B1. (2) Mark PR #7 as approved with option (b).

## B10: production objection log
| Citation | Status | Note |
|---|---|---|
| HUMAN-PRINCIPAL-DEC-1.md:12–25 | OK | Structured summary |
| :153–198 | OK | Artifacts 4–6 |
| FINDINGS:29–37 | OK | F-002 is P0, WAITING_FOR_COUNCIL |
| FINDINGS:153 | OK (context) | Tranche 1 out-of-scope note naming F-015 and F-002 |
| FINDINGS:294 | OK | F-111 |
| Decisions:41–42 | OK | |
| PROGRESS-LOG-11-28:45 | OK | PR #6 F-015 |

**Outdated statements:**
- PR #6 (F-015) was APPROVED on 11-28.
- The owner also decided on 11-28 that F-015 sub-claim 2 is DEFERRED, with the condition that it must be fixed before ObjectionLog is wired into the production Runtime. This is a new activation precondition alongside F-111, and the pack does not list it.
- FINDINGS:37 still says "WAITING_FOR_COUNCIL". Under A1 the owner, not Council, decides. The pack should note that the register label predates A1.

**Verdict: NEEDS CORRECTION.** Add F-015 sub-claim 2 as a second wiring precondition, and mark PR #6 as approved, unmerged.

## B12: October queue dispositions
| Citation | Status | Note |
|---|---|---|
| Decisions:44 | OK | 8 keys, "never run" |
| COUNCIL-B58/RESULT.md:1 | OK | "# COUNCIL-B58 ruling" |
| COUNCIL-B59/RESULT.md:1 | OK | |
| R-cp09-concrete-r3-b837670/RESULT.md:1 | OK | FAIL |
| R-cp0708-integrated-r3-b837670/RESULT.md:1 | OK | FAIL |
| DECISION-SHEET:7 | OK | |
| REFILL-PLAN-2026-10-20.md:2–8 | OK | All four refill keys listed (file has 10 lines) |
| codex-2026-11/PR-BODY-f130.md:8–14 | OK | r3 PASS |
| J5-RECONCILIATION:91–102 | OK | r7 stop |
| Decisions:36–38,44,50–51,85 | OK | Line 85 is F12 (F-130) |
| RESUME-B:48 | OK | |

**Outdated statements:**
- R-f130-doc-candidate-r1 is overtaken: PR #8 (F-130) was reviewed r3 PASS and APPROVED by the owner on 11-28, so that key can be retired on the evidence.
- "F-131 on C2 and PR #3": F-131 is registered (CODE-READ-ONLY) in PR #3, which was approved on 11-28 and is not merged.

**Verdict: NEEDS CORRECTION** (status updates only). Mark PR #8 and PR #3 as approved, and show R-f130-doc-candidate-r1 as overtaken.

## B13: master audit and J7
| Citation | Status | Note |
|---|---|---|
| MORNING-SUMMARY-2026-10-21.md:23–27 | OK | Line 27: "Campaign stopped here ... J7 dossier not started" |
| :25–27 | OK | |
| MASTER-AUDIT-CAMPAIGN-PLAN-2026-10-21.md:22–24 | OK | J7 = 12-section dossier, line 24 |
| R-a2-ratification-prep-r1/RESULT.md:27–29 | OK | Ten RESULT hashes match; HP chat account UNVERIFIED (line 29) |
| :27–32 | OK | |
| Decisions:14,25,40,45 | OK | |

Outdated statements: none. Note that RESULT.md:25 records that the R-a2 F-108 pytest run failed in the Codex sandbox (no temp dir), so A2 preparation is incomplete (see RESUME-B:40). This does not affect the cited claim.
**Verdict: READY.**

## C1: F-132 recovery fencing
| Citation | Status | Note |
|---|---|---|
| FINDINGS:314 | OK | F-132 is High and OPEN |
| commit b7eebc8 | OK | In git log |
| Decisions:50 | OK | |
| J5-RECONCILIATION:14–19 | OK | r6/r7 review rows |
| J5:91–102 | OK | r7 FAIL with 5 fixes; fix 3 extends CAND-03 to legacy ledger rows (line 98) |
| J5:94–102 | OK | |
| R-a2.../RESULT.md:10 | OK | Production reachability and duplicate live effects unverified |
| RESUME-B:15,38,48 | OK | |
| Decisions:14,34,38 | OK | |

**Outdated statements:** "PR #3 proposes registering the related candidate" is now superseded. The owner decided on 11-28 that CAND-03 is REGISTERED as F-134, Medium, reproduced, including existing ledger rows, to be handled together with F-132. PR #3 was approved (unmerged), and PR #12 now records the F-134 owner ruling (stacked on #3). Any r8 or alternative design must now also cover F-134.
**Verdict: NEEDS CORRECTION.** Add the CAND-03 = F-134 decision, PR #12, and the "handled with F-132" coupling.

## F8: retrospective v1.5 decisions
| Citation | Status | Note |
|---|---|---|
| RETROSPECTIVE-DECISIONS.md:1–17 | OK | Line 3: "DRAFT, not authorized for merge" |
| :46,75,115,152,183,219 | OK | Section headers 2–6 and Summary |
| NOT_DONE_YET:183–197 | OK | A-5 |
| NOT-DONE-YET-RECONCILIATION:23,37 | OK | A-5 DRAFTED NOT MERGED; G-1 "rationale not found" |
| Decisions:13–15,81,93 | OK | |

Outdated statements: none.
**Verdict: READY.**

## F9: CR-002-DEC-1 duplicates
| Citation | Status | Note |
|---|---|---|
| .campaign/decisions/INDEX.md:84–88 | OK | |
| INDEX.md:84–93 | OK | |
| CR-002-DEC-1.md:11–45 | OK | Anomaly section |
| :57–87 | OK | Candidate A (ISSUED_AT 23:52:36), Candidate B (23:53:27) |
| :26–42 | OK | Candidate B matches HANDOVER §54.3 |
| Decisions:13–15,81–82 | OK | |

Outdated statements: none.
**Verdict: READY.**

## F10: Tranche 1 closure
| Citation | Status | Note |
|---|---|---|
| REMEDIATION_STATE.md:373 | OK | "complete pending the Human Principal's own closure decision on the corrected record" |
| TRANCHE_1_REPORT.md:11–21 | OK | Five P0 findings FIXED; F-006 sub-defects fixed |
| :17–19 | OK | |
| :95–103 | OK | T1-A had no dedicated review |
| :89–91 | OK | Environment limitations: OS enforcement not provable on Windows (F-006 host evidence) |
| Decisions:36–42 | OK | |

TRANCHE_1_REPORT:19, read in full: five P0 FIXED; F-006 sub-defects FIXED with the finding still OPEN; "F-002 remains WAITING_FOR_COUNCIL"; "F-012 ... is additionally FIXED". OK.
Outdated statements: none found.
**Verdict: READY.**

## G1: DEC-47 component lifecycle
| Citation | Status | Note |
|---|---|---|
| pre-cleanup-2026-09-28/01-MASTER-CODEBASE-INVENTORY.md:20 | OK | 17 = 13 capability modules + LocalDispatcher, sync server, core/evidence.py, core/executor.py |
| 02-COMPONENT-LIFECYCLE-MAP.md:16–20 | OK | A3 (milestone vs legacy), LocalDispatcher (production role unrecorded), 13 modules, evidence.py (used only by reflection), daemon absent |
| HANDOVER:20780–20782 | OK | 17 + daemon = 18 |
| Decisions:90 | OK | |
| Decisions:36,90–94 | OK | |

Framing note: the map (line 16) assigns the A3 ruling to Council. Under A1, all of these are now Aditya's.
Outdated statements: none.
**Verdict: READY.**

## G2: capability safety classification
| Citation | Status | Note |
|---|---|---|
| commit-prep-2026-10-19/CAPABILITIES-SAFETY-CLASSIFICATION-PROPOSAL.md:1–5 | OK | "PROPOSAL ... not adopted"; S/A/N criteria |
| :27–34 | OK (file has 34 lines) | Image and video moved N to A; revised totals S 11 files, A 6, N 1 (line 34) |
| Decisions:91 | OK | |
| Decisions:41,90–92 | OK | |

Minor outdated point: the proposal is pinned to b837670, and its cross_device_sync row (line 17) says "the held F-092 fix lives here". That fix is now PR #1, deferred on 11-28.
**Verdict: READY.** An optional note about PR #1 would help.

## G3: product scope
| Citation | Status | Note |
|---|---|---|
| Downloads/jarvis-audit-2026-09-25/COUNCIL_RULING_audit_followups.md:47–53 | OK | Line 46 says "RESERVE ... to the Human Principal"; line 53 reserves abandoning or changing product scope where unwired capability intent is unresolved. The file is in the audit root, not in followups, and the pack's path is correct. |
| Decisions:13,92 | OK | |
| HANDOVER:20731–20732 | OK | |
| LIFECYCLE-MAP:16–20 | OK | |
| Decisions:41,90–92 | OK | |

Outdated statements: none.
**Verdict: READY.**

## G4: NOT_DONE_YET architecture choices
| Citation | Status | Note |
|---|---|---|
| NOT_DONE_YET:126–176 | OK | A-2 (five unwritten Volume I specs), A-3, A-4 (Part 9 table at 170–176) |
| NOT_DONE_YET:496–528 | OK | G-1 SQLite; G-2 monitoring |
| NOT-DONE-YET-RECONCILIATION:1–14 | OK | b837670; 6/4/2/8 at line 13 |
| :19–23, :37–38 | OK | |
| :22 | OK | A-4 unverifiable because the canonical document is not in the repo |
| Decisions:36,81,90–93 | OK | |

Outdated statements: none.
**Verdict: READY.**

## H2: repository privacy
| Citation | Status | Note |
|---|---|---|
| Decisions:101,104 | OK | |
| JARVIS-GIT-GUIDE.md:4 | OK | Private repo |
| :66–67 | OK | Line 67: "history contains my email and local paths" |
| :67 | OK | |
| Decisions:18–19 | OK (weak) | A6/A7: governance repo deferred; supports "retain private evidence" loosely |

Outdated statements: none.
**Verdict: READY.**

## H4: HANDOVER.md line endings
| Citation | Status | Note |
|---|---|---|
| JARVIS-GIT-GUIDE.md:66 | OK | |
| Decisions:103–104, 13 | OK | |
| `git ls-files --eol` at 87aaf21 | OK | Re-run: `i/lf w/crlf attr/` |
| `git check-attr text eol` | OK | Both unspecified |
| Byte count | OK | Re-run: CRLF=20951, lone LF=0, lone CR=0 (1,846,932 bytes); `git status` clean for the file |

The guide's phrase "mixed line endings" does not match this checkout, where the index is uniform LF and the working copy uniform CRLF. The pack states this correctly.

**Outdated statement:** PR #9 (G2 HANDOVER SS390, approved 11-28) appends to HANDOVER.md. Once it merges, the byte and EOL counts in the pack will change. The pack should say the counts apply to 87aaf21 only, and that #9 must be checked so it does not add mixed endings.
**Verdict: NEEDS CORRECTION** (minor). Add the PR #9 caveat.

---
## Overall verdicts
| Pack | Verdict | Corrections needed |
|---|---|---|
| Header | NEEDS CORRECTION | Add PRs #9–#12 and the 11-28 owner decisions |
| B1 | READY | |
| B3 | READY | |
| B4 | NEEDS CORRECTION | PR #1 DEFER until Gate B; F-017 as a Linux-host task |
| B6 | NEEDS CORRECTION | Decisions:56 should be 54; CAND-01 = F-133 (PR #3) |
| B7 | NEEDS CORRECTION | Add the 10-13 and 10-16 single-person CP-11 choices (:114, :122, :124) |
| B8 | NEEDS CORRECTION | State the record's claim that Council ratified rev6 (PROMOTION:3); PR #5 approved |
| B9 | NEEDS CORRECTION | HANDOVER:20669 B1/B2 label collision; PR #7 approved with option (b) |
| B10 | NEEDS CORRECTION | F-015 sub-claim 2 as a wiring precondition; PR #6 approved |
| B12 | NEEDS CORRECTION | PR #8 approved, so R-f130 is overtaken; F-131 registered via PR #3 |
| B13 | READY | |
| C1 | NEEDS CORRECTION | CAND-03 = F-134 Medium, handled with F-132; PR #12 |
| F8 | READY | |
| F9 | READY | |
| F10 | READY | |
| G1 | READY | |
| G2 | READY | Optional PR #1 note |
| G3 | READY | |
| G4 | READY | |
| H2 | READY | |
| H4 | NEEDS CORRECTION (minor) | PR #9 caveat |

No citation was NOT FOUND. There was one WRONG LINE (B6, Decisions:56 should be 54). Two claims are only partly supported (B8 on rev6 ratification, B9 on HANDOVER:20669). The other corrections are statements outdated by the 11-27/28 PR work and owner decisions.
