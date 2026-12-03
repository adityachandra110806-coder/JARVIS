# JARVIS — Everything waiting for YOUR decision (v2, 2026-11-27)

Built from: FINDINGS.md at master 87aaf21 (counted by script), the repo docs (HANDOVER.md ends at SS389, 2026-10-04),
the governance records in `C:\Users\DELL\Downloads\jarvis-audit-2026-09-25\followups\` (last activity 2026-10-21; ~30k files,
top-level files read fully, job folders not), Claude's memory notes, and today's GitHub work. Three independent sweeps + spot checks.
Nothing below is decided. "HP-DECISION" files and chat answers recorded by AI are NOT decisions (your 10-21 protocol).
v1 of this list had ~40 items and a wrong findings count (73); v2 corrects both.

---------------------------------------------------------------------------------------------------
## A. How decisions and approvals work (do these first — they unblock almost everything)
| # | Decision | Status / evidence |
|---|---|---|
| A1 ✅ | **DECIDED.** (1) Every change goes through a branch and a pull request; nobody pushes to master. (2) Javed reviews code and merges pull requests into master. (3) Aditya makes the governance and product decisions (the A–I list); Javed confirms them as second-person check. (4, as amended by Aditya) Claude, Codex and "Council" may be used as coding aids only; they never commit-approve and are never the final check — everything goes to Javed before master. The old "Council decides / Council per-commit OK" delegation (B59-1) is retired. **Decided by: Aditya (owner), 2026-11-27. Second-person check: pending (Javed).** — Original item: **Commit-approval rule now that Javed is here.** Old Council delegation B59-1 was narrowed then revoked (every commit needs your fresh OK). Is the new rule "PR approved by the other human + merged"? Does Codex/"Council" keep any role? Also retire the old memory rule "Council decides, don't wait for HP". | draft `followups\HP-DECISION-D1-B59-1-2026-10-20.md` (not approved) |
| A2 | **Ratify or re-review work done under unverified authority:** the 4 FINDINGS commits of 10-20 (0927faa, 572f4aa, b1e3b9d, b7eebc8), the code commit **ddc6b30** (F-116B, cites only Council B58-3), and the overnight audit outputs J1–J6 / F-132 r5–r7 (their authorization file was reclassified UNVERIFIED) | none ratified |
| A3 ✅ | **DECIDED – Decision protocol.** (1) A decision is official when Aditya states it explicitly: APPROVE, REJECT, DEFER or EDIT, plus exactly what it covers. (2) It is written down with "Decided by / date / second-person check". (3) Javed confirms it (second-person check); until then it is marked "pending". (4) It is saved in the governance record (A6/A7) and never edited afterwards; changes become a new, linked decision. (5) AI-written drafts, chat answers recorded by AI, and Codex/"Council" rulings are never decisions by themselves. (6) Follow-up PR (Javed reviews): MASTER_PROMPT.md and GOVERNANCE_MAP.md updated to say only humans reopen frozen work, not "Council". Signing keys and identity verification (A5) left for later as a separate decision. **Decided by: Aditya (owner), 2026-11-27 (explicit "approve" in chat on the exact text above). Second-person check: pending (Javed).** — Original item: **Adopt the binding decision protocol** (who, explicit APPROVE/REJECT/DEFER/EDIT, exact scope, your own record, archive, second-person check) — and then amend MASTER_PROMPT.md:72,277 and GOVERNANCE_MAP.md:120-124, which still say frozen milestones are reopened "by Council ruling" | PROPOSED only |
| A4 ✅ (with H1) | **DECIDED – Javed's role.** (1) Code reviewer: reviews and merges every pull request into master. (2) Second-person check for decisions: confirms each of Aditya's decisions (A3 point 3). (3) Not decided now: whether Javed is also the second person for the CP-11 recovery policy (B7) — separate, later decision. (4) Javed must accept these roles; until then the role is "proposed to Javed". **Decided by: Aditya (owner), 2026-11-27 ("Okay, let us do that" on the exact text above). Second-person check: pending (Javed) — Javed's acceptance of the role also pending.** | decided |
| A5 | **Identity method + signing keys** (e.g. FIDO2 or passphrase key, fingerprint confirmed out of band); no keys exist, no commits are signed | blocked |
| A6 ⏸ + A7 ⏸ | **DEFERRED** (proposal: separate private repo JARVIS-GOVERNANCE with DECISIONS/ + as-is import of followups\). Aditya: "stay as it is and decide on a later date after Javed accepts." Until then decisions stay in this file + Claude's memory. **Decided (DEFER) by: Aditya (owner), 2026-11-27. Second-person check: pending (Javed).** — Original A6: **Governance archive location** (proposed `D:\JARVIS-GOVERNANCE-ARCHIVE\`, unconfirmed). Off-PC copy: partly done — 11-04 USB pen drive (unencrypted, single copy) | archive location open |
| A7 | **Governance records under version control:** you already chose A+B+C at SS318 (track a governance dir, commit HANDOVER at checkpoints, off-disk backup). Still to do: confirm under the protocol and carry out — `followups\` (all rulings since 10-04) is NOT in git or on GitHub; HANDOVER.md stops at SS389 | chosen, not executed |
| A8 | **Encrypted backup plan D4-C** (encrypted SSD, keys in password manager + paper, hashes on second medium) — execute or replace; the current USB copy is unencrypted | not done |
| A9 | **Copy the T1A hash (46cf458e…) off this PC** — your own action | not confirmed |

| A3a ✅ | **DECIDED – A3 amendment.** When Aditya explicitly states APPROVE/REJECT/DEFER/EDIT in chat and Claude records it with "Decided by: Aditya", that record IS the official decision (still pending Javed's second-person check). Claude never decides on its own; A1 unchanged. Today's records of A1, A3, A4/H1 and the A6/A7 deferral are valid decisions. Replaces A3 point 5 for this case. **Decided by: Aditya (owner), 2026-11-27. Second-person check: pending (Javed).** | decided |
| P1 ✅ | **DECIDED – Work plan** (`C:\Users\DELL\.claude\plans\before-you-push-i-m-linked-reddy-of-968cc9d8-4b3e-4f3b-8b17-1ce56a6714e0.md`): Claude directs, Codex + Claude share work and cross-review, branch-only, Javed merges, 5-minute progress log while jobs run. **Decided by: Aditya (owner), 2026-11-27. Second-person check: pending (Javed).** | decided |
| A10 ✅ | **DECIDED – Claude's certification is branch-level only** (MASTER_PROMPT.md §1.1): "Claude may give BRANCH-LEVEL acceptance/certification only: a recorded statement, with evidence (tests on Windows+Linux, independent review verdict), that a branch is ready for human review. It never makes anything official and never reaches master. Final milestone acceptance, milestone freeze, H0 certification and authorization of new architectural decisions on master are the owner's (Aditya's) decisions, confirmed by Javed, and happen only through a merged pull request." **Decided by: Aditya (owner), 2026-11-27. Second-person check: pending (Javed).** | decided |
| G-1 ✅ | **DECIDED – Goal pre-authorizations (2026-11-27, before the autonomous goal):** (a) standing OK for Claude/Codex to commit + push FEATURE BRANCHES and open/update PRs without asking (never master; Javed merges); (b) **F-092 (PR #1): APPROVE implementing F-092 with the reviewed drain design; merge only after a real Linux Gate B PASS and Javed's review**; (c) prepare DRAFT PRs for fixes not touching protected/frozen files: F-008, F-010, F-015, F-016, F-017, F-114 rebuild, CAND-03 (each with tests, cross-review, Decision section for Aditya); (d) protected-file fixes (F-030, F-102/F-118, F-109, F-093) NOT now; DEC-13 files untouched; (e) register CAND-01, CAND-03, CAND-04, CAND-06, F-131 as OPEN candidates (no disposition) + one "reviewed, not registered" note for CAND-02/05/07–18; (f) leftovers: fold F-095 into PR #1 if still correct, write G2 HANDOVER continuity record, review Fable leftover tests into a test PR, record DEC-48 CLAUDE.md patch as dropped (superseded); (g) stop when all approved work is drafted, or earlier if an uncovered decision / protected-frozen file / non-green tests / GitHub-master anomaly; if Codex credits run out continue Claude-only and note it; (h) housekeeping: install local pre-push guard blocking master, refresh backup bundle, delete D:\javed copies, delete Claude's scratch clones (keep logs/reports). **Decided by: Aditya (owner), 2026-11-27. Second-person check: pending (Javed).** | decided |
| G-2 ✅ | **DECIDED – Goal extension (Aditya: "include these also wherever you can, whatever possible"):** add to the goal, as preparation only (no decisions): A2 Codex re-review of 0927faa/572f4aa/b1e3b9d/b7eebc8/ddc6b30 + 10-21 overnight outputs; B2 refresh the SS183-F132 scope draft to r7 (DRAFT); register J3 N-1 + interpreter_trace A/B as OPEN candidates too; E triage table of all 75 open findings; F6 revive/drop assessment of old doc patches; F12 F-130 doc fix as draft PR after Codex review; G5 runbook note that `python -m main`/root requirements.txt don't exist (in PR #1); G6 proposed corrected /route skill text as a separate file (no overwrite); I2 redrafted reviewer letter; I4 also delete WSL folders Claude created 2026-11-27; I8 moot-check report; decision packs (options + recommendation) for B1, B3, B4, B6–B10, B12, B13, C1, F8–F10, G1–G4, H2, H4 in Downloads\JARVIS-DECISION-PACKS-2026-11-27.md; how-to notes for A5, A8, A9, B3-send, I5, I6, I7. **Decided by: Aditya (owner), 2026-11-27. Second-person check: pending (Javed).** | decided |
| P2 ✅ | **DECIDED – Codex model rule:** every Codex call uses `--model gpt-6.2-sol` ("Sol 6.2"); if rejected, stop and ask — no fallback. **Decided by: Aditya (owner), 2026-11-27. Second-person check: pending (Javed).** | decided |

## B. Reviews, scope, freezes, hosts
| # | Decision | Status |
|---|---|---|
| B1 | **SS183:** keep deferring the external security review of the Trusted Controller (fix for F-020/F-049; also the P6/P7 acceptance hold), or commission it | deferred (SS318 D2) |
| B2 | **SS183 scope ruling for F-132** — the draft is STALE (cites the r4 design); must be updated to the current r7 scope before you approve or reject it | draft `HP-DECISION-SS183-F132-SCOPE-2026-10-20.md` |
| B3 | **Hire the external human reviewer** for the F-107 AuditLog fix (job post ready, never sent). Widening that review to CP-04/AutonomyDial is deferred until it's done | `hp-help-2026-10-19\D1-REVIEWER-JOB-POST-READY.txt` |
| B4 | **Target host (D3):** which machine JARVIS runs on. Earlier plan: Hetzner Cloud VPS (separate admin email + 2FA), weekly 2-hour Saturday window — account never created | open |
| B5 | **Host gates waiting on B4:** CP-13/F-108 host gate, F-090 v4 fresh-distro runbook gate, CP-09 timer, F-092 gate B (DEC-52: exclusive window + who runs it), CP-12 host facts, F-006 real OS-enforcement proof, F-107 disposable permission proof on WSL `jarvis-f107-proof`, accept/route the 10-19 `host_facts.sh` result | all open |
| B6 | **Reopen DEC-13?** (KillSwitch/AutonomyDial/AuditLog frozen). Needed for F-098, F-099, F-103, F-107, CAND-01 and the **CP-07/08 KillSwitch** implementation (your HP-1..HP-5 choices depend on it) | frozen |
| B7 | **CP-11 recovery anchor policy:** blocked until an external reviewer exists; you chose single-person (D2-a) because no second person existed — Javed may change that (D2-b) | blocked |
| B8 | **H0 certification freeze (SS374)** keep or open a gate; CERT_STATE rev6 is an unratified draft | frozen |
| B9 | **A5 activation** + the other human-reserved A5 items (taxonomy→pipeline connection, planner-outcome mapping, M8, run_python risk-tier dispute F-C2-3/F-C9-6) | not authorized |
| B10 | **Switch on the C-4 "disagree loudly" objection log** in production (F-002, P0; precondition F-111)? Design was authorized, activation never | WAITING |
| B11 ✅ | **DECIDED – Codex:** standing program-wide OK to use Codex (gpt-6.2-sol) as worker/reviewer on feature branches; every dispatch logged; Aditya can re-hold anytime; Codex never approves or merges. **Decided by: Aditya (owner), 2026-11-27. Second-person check: pending (Javed).** | decided |
| B12 | **Queued jobs never run** (each needs per-key OK or drop): COUNCIL-B58, R-cp09-concrete-r3, R-cp0708-integrated-r3, COUNCIL-B59 (CP-09/07/08), W-f131-containment-design-r4b, COUNCIL-B63, R-f130-doc-candidate-r1, R-f132-fence-design-r4 (overtaken). All pinned to old commits | queued |
| B13 | **Master audit campaign:** resume to J7 (readiness dossier) or close it; record the chat-only Evidence-to-Certification dossier spec as a file, or drop it | stopped 10-21 |

## C. F-132 and F-131
| # | Decision | Status |
|---|---|---|
| C1 | **F-132** (top risk): designs r1–r3 and r5–r7 FAILED review, r4 was never independently reviewed; you closed the loop at r7. Authorize r8, a different approach, a human reviewer, or keep parked. r7 review also extends CAND-03 to existing ledger rows | parked |
| C2 | **F-131** is NOT registered in FINDINGS.md: register it (or not), and choose a provider-access route for its containment design | unregistered |

## D. Candidate findings not yet in FINDINGS.md (register / reject / rule)
- **CAND-01** audit masking — Medium, reproduced by author (fix needs B6)
- **CAND-03** recovery step may declare side_effect_free → second dispatch — Medium, reproduced (also existing rows)
- **CAND-04** clock jump — Low–Medium conditional (needs B4)
- **CAND-06 = A5_CONTRACT contradiction** (§10 :294-295 vs §11 :513-517: is ESCALATE optional or mandatory after ESCALATE_UNDEFINED?) — needs a RULING, not rejection
- **J3 N-1** stale observed_state
- CAND-07–09 test weaknesses (Low); CAND-02, 05, 10, 12 Low/conditional; CAND-17 conditional; CAND-11, 13–16, 18 overstated or no supported impact
- **interpreter_trace candidates A/B** (scheduling doc overstates a fix; possible `_confine` directory-swap race) — unregistered
- **Fable squad observations** (A5 NC-4/NC-5, A6 B2–B7, A7 P1–P4) — possibly not all absorbed into F-117..F-129; keep squad stopped or resume a defined scope (e.g. F-118 reproduction, F-119 xfail)
Record: `followups\J5-RECONCILIATION-2026-10-21.md`

## E. Findings register: **75 open** = 71 OPEN + 4 waiting/partial — **2 P0, 19 High**, 30 Medium, 15 Low, rest unclassified
- **P0:** F-002 (objection log not wired — see B10), F-006 (enforcement reporting can overclaim OS enforcement — see B5)
- **High:** F-008, F-010, F-015, F-016, F-017, F-018, F-030, F-093, F-096, F-098, F-099, F-100, F-102, F-103, F-105, F-107, F-109, F-118, F-132
- **Deferred by you:** F-115 (until you invest in quorum/key infrastructure)
- **Stale rows to correct (record-only):** F-100 (fix already in code), F-105 (possibly fixed), F-112 (test was committed 84c2716), F-116 (F-116A/B committed 8eff01d/ddc6b30, row still "candidate")
Each open finding needs: fix / accept risk / defer / close — one branch + PR with a written Decision section.

## F. Uncommitted or unfinished work
| # | Decision | Status |
|---|---|---|
| F1 | **PR #1 – F-092 drain fix:** your decision on implementing F-092 this way (written into the PR), fix 2 flaky Linux tests | draft PR |
| F2 | **PR #1 – runbook rewrite:** accept? Does it replace the F-090 v4 track? | draft PR |
| F3 | **PR #2 – team rules** (CONTRIBUTING.md + hooks): approve wording with Javed | open PR |
| F4 | **F-114 fix** (exists only in `D:\JARVIS-H0-SAFETY-SAVES-2026-11-07\` + `D:\jarvis-work\f114-cand-*`): rebuild on the new layout, gate, review, commit — or park. Blocks T2/T3 | deferred 10-20 |
| F5 | **F-095** runbook env-template one-liner (7603fd6): deferred; the runbook is now rewritten in PR #1 — re-route or drop | deferred |
| F6 | **Old reviewed-but-uncommitted docs chain:** DEC-48 CLAUDE.md patch v3c (now needs rebase after the reorg), CLAUDE.md v4 patch (A8's 8 inaccuracies), exec docs v6, D1D2, C4 v2, R123 v4 — revive or drop. CLAUDE.md still has known errors (e.g. "SS95-adjacent" should be SS101; preflight claim line 131). **2026-11-28 record (per G-1(f), not a new decision):** DEC-48 CLAUDE.md patch v3c (`followups\gov-patches-repin-2026-10-10\DEC48-...-v3c-...patch`) recorded as DROPPED (superseded); the file is kept, not applied. The rest of F6 is still open. | uncommitted (DEC-48 part: dropped) |
| F7 | **G2 r5 HANDOVER continuity record** (was to be the last commit after F-114): commit or drop | not committed |
| F8 | **Retrospective decisions draft** (`campaigns/historical-decisions-retrospective/RETROSPECTIVE-DECISIONS.md`, answers NOT_DONE_YET A-5): authorize merge or reject | draft |
| F9 | **CR-002-DEC-1 has two different texts** (`.campaign/decisions/INDEX.md:88` "requires human disambiguation"): choose one | open |
| F10 | **Tranche 1 closure** (REMEDIATION_STATE.md:373 "pending the Human Principal's own closure decision") | open |
| F11 | **Fable-squad leftovers** (A7's 5 unreviewed diffs, A3's 3 salvaged tests, 5 test_fable_periph_*.py, cr014 taxonomy draft) — only in safety saves/worktrees: keep, review or discard | uncommitted |
| F12 | **F-130 documentation-correction candidate** (diff on D:, never reviewed) | queued (B12) |

## G. Product and architecture (owner decisions only you can make)
| # | Decision | Status |
|---|---|---|
| G1 | **DEC-47 – owner decision for 18 components:** 13 capability modules, LocalDispatcher's role, A3 executor (retire vs milestone), core/evidence.py, the daemon — production-later / demo / retire / keep | open |
| G2 | **Classify safety-relevant capabilities** (S/A/N proposal exists, "not adopted"; you said "I'll classify") | open |
| G3 | **Product scope where capability intent is unresolved** (reserved to you by Council 09-25) | open |
| G4 | **NOT_DONE_YET architecture choices:** accept SQLite instead of PostgreSQL/Redis (G-1); write+ratify or drop the Volume I specs (A-2/A-3); close the five Part 9 open decisions (A-4); build vs buy health monitoring (G-2); merge the 10-20 reconciliation (6 resolved, 4 partial, 2 drafted, 8 open) | open |
| G5 | **No daemon / entry point:** runbook names `python -m main` and an app-root requirements.txt that don't exist | open |
| G6 | **/route skill contradicts the code** (`~/.claude/skills/route/SKILL.md`: approval step lacks content_digest/mission_id, health_check=None, exit codes > 5) — correct its text | open |

## H. GitHub and team
| # | Decision | Status |
|---|---|---|
| H1 ✅ | Decided together with A4 (code reviewer + merger + second-person check; CP-11 role left for B7). Awaiting Javed's acceptance | decided |
| H2 | Repo privacy long-term (rewrite history before ever going public?) | private |
| H3 | Branch protection on master (if plan allows) | not set |
| H4 | `.gitattributes` for HANDOVER.md mixed line endings (if Javed's clone shows it modified) | open |
| H5 | Javed accepts invite + clone check | pending |

## I. Housekeeping
| # | Decision | Status |
|---|---|---|
| I1 | Reviewer's `D:\javed\jarvis` and `D:\javed\javis h0` (stale, contain private notes/keys): keep or delete. Has the reviewer's promised new file arrived? `JARVIS-H0-Reorg-Amended.ps1` is now obsolete | kept |
| I2 | Letter to the outside reviewer (`[Your name]` placeholder): send, update, drop | unsent? |
| I3 | Refresh backup bundle to current state; copy to E: pen drive | bundle at 7f122ca |
| I4 | Scratch cleanup: `D:\jarvis-prepush`, `D:\jarvis-final-check`, `D:\jarvis-reorg` temp, WSL `~/jarvis-*`, older ~15 GB deletes, gitignored `.pytest_tmp_*` dirs at repo root, six unreadable `UsersDELL…` dirs | kept |
| I5 | C: drive cleanup (ISOs 12 GB, installers ~3 GB, old worktrees) and 14.7 GB pagefile/hibernation | NO-GO since 10-10 |
| I6 | DEC-43: elevated list-only listing of the ~1,700 locked folders | not run |
| I7 | claude-code-setup plugin (you run the install) — or drop | not installed |
| I8 | Low-confidence old items: .wslconfig draft, Q8(A)/Q8(C)/Q9–Q11, DEC-44 (encrypted drive/VeraCrypt), DEC-51, DEC-42 (/route skill fix WP-12a), pip upgrade (records disagree whether done) — confirm moot or act | unverified |

---------------------------------------------------------------------------------------------------
## Already resolved (do not re-raise)
A2 authority HOLD (committed 6b2eec8); Linux race test → F-112 (84c2716); MASTER_PROMPT clause + FINDINGS register of record (6b2eec8); pytest-cov/PyYAML no-install (10-09); gc.auto=0 (set); REMEDIATION_STATE banner (998756c); 6 Fable reviews (dropped); HP-1..HP-5 + CP-11/12 *choices* (made; implementation open above); CR-1..CR-4 council requests (implemented); event-class taxonomy authorship (moot, frozen v1.0.0); 2026-09 cleanup go/no-go (NO-GO); DEC-50 (6b2eec8); 09-25 reserved items except product scope (done); USB off-machine copy (done 11-04); dirty runbook/cross_device_sync (now PR #1).

## Suggested order
1. **A1, A3, A4, H1** — how approvals and decisions work with Javed (small, unblocks everything).
2. **A6, A7** — where decisions live and get backed up (bring `followups\` under version control).
3. **F1–F3** — finish the two open PRs.
4. **B1, B3, B4, B6** — reviewer hire, SS183, host, DEC-13 (these unlock most High/P0 findings).
5. **G1–G4** — product/architecture owner decisions.
6. Then findings and leftovers one at a time, each as its own branch + PR with a written Decision section.

## Owner decisions recorded 2026-11-28 (Aditya accepted Claude's recommendations in chat; recorded by Claude under A3; second-person check: pending, Javed)
- PR decisions: #3, #4, #5, #6, #8, #9, #10 APPROVE; #7 APPROVE with F-008 option (b); #11 APPROVE, merge only after #1; #1 DEFER until a real Linux Gate B PASS (needs host, B4). Recorded in each PR's Decision section. Javed merges; Claude merges nothing.
- F-015 sub-claim 2: DEFER, with a condition: must be fixed before ObjectionLog is wired into the production Runtime.
- F-016: REOPEN for verification only (reproduce the bootstrap crash gap in a test-only branch, no code change). Unfreezing core/campaign_state.py is a separate, later decision.
- F-017: REOPEN as a Linux-host verification task (not a code fix), run together with PR #1's Gate B (B4).
- CAND-03: REGISTER as a finding (Medium, reproduced, incl. existing ledger rows) and handle together with F-132.

## Owner decisions recorded 2026-11-28, decision session 1 (Aditya answered in chat; recorded by Claude under A3/A3a; second-person check: pending, Javed)
- **B4 (target host): DEFER.** Aditya: "lets decide on a later time about the server". PR #1 Gate B, PR #11's merge, F-017, F-006 and the target-host B5 gates stay blocked.
- **B3 (F-107 external reviewer): APPROVE option 2, find candidates first.** Private outreach or one channel; no files before NDA+SOW; no repository access, no production data. The hire itself is a later, separate B3 decision. Fee range not yet given.
- **C1 (F-132 route): APPROVE option 2, re-scope.** Design only, no code: compare other recovery models, including F-134 (CAND-03) and existing ledger rows; human reviewer as the fallback. Using the overnight r5-r7 material as evidence still waits on A2.
- **B6 (DEC-13): APPROVE option 2, staged.** A bounded KillSwitch reopening for the reviewed CP-07/08 design (r5, accepted by B60) and F-098/F-099; Codex drafts the exact scope (files, findings, proofs) for Aditya's approval before any implementation edit. AuditLog only after the B3 report and B7.
- **B2 (SS183 scope for F-132): DEFER until the C1 re-scope gives a design and its exact files.**

## Owner decisions recorded 2026-11-28, batch 2 (Aditya answered in chat; recorded by Claude under A3; second-person check: pending, Javed)
- **PR #12 (F-134 ruling record): APPROVE**, merge after PR #3.
- **PR #13 (F-016 reproduction test): APPROVE.**
- **F-016 next step: design a fix.** Codex drafts a minimal one-transaction schema fix and the exact unfreeze scope for core/campaign_state.py (frozen, A4 G1-review-v6) for Aditya's approval. No edit to the frozen file before that approval.
- **B12 (eight October queued Codex jobs): drop 7** (COUNCIL-B58, R-cp09-concrete-r3, R-cp0708-integrated-r3, COUNCIL-B59, COUNCIL-B63, R-f130-doc-candidate-r1, R-f132-fence-design-r4; artifacts kept as history); **keep W-f131-containment-design-r4b** for re-pinning only if F-131 design work is chosen (C2).

## Owner decisions recorded 2026-11-28, batch 3 (Aditya answered in chat; recorded by Claude under A3; second-person check: pending, Javed)
- **F9 (CR-002-DEC-1 two texts): Text B** is the operative historical text (the version the campaign cited and acted on). Text A is kept verbatim as the other recovered original. Disambiguation dated 2026-11-28.
- **F10 (Tranche 1): CLOSE WITH EXCEPTIONS.** Open exceptions listed: F-002, F-006, F-035, F-037, F-038; F-034 accepted risk. The closure record's commit count and review-coverage wording (T1-A had no dedicated review) to be corrected. Linux evidence stays a prerequisite for any production-enforcement claim.
- **F8 (retrospective decisions draft): MERGE WITH CORRECTIONS.** Codex corrects it (per-item status; original approvals left open where unknown), then a fresh review, then a PR for the owner's merge decision.
- **CAND-06 / F-136 (A5_CONTRACT §10 vs §11): option (c) reconcile.** One rule in §11: always RECORD and request ESCALATE; if the handoff is unavailable or fails, record it as pending and surface it for operator review; §26 stop still applies; A2's ValidationOutcome.ESCALATE is only an input. Contract text change via a PR.
- **Fable squad observations: CLOSE OUT.** Record per-observation dispositions; NC-5 recorded as "reviewed, not registered at 87aaf21" with a cross-reference to F-131 (PR #3).

## G-3 ✅ DECIDED 2026-11-28: Council decides (amends A1 point 4 and A3 point 5; earlier text left unedited)
Aditya (chat, 2026-11-28): "I want you to use council. ChatGPT council. And take its decision as rulings." Scope answers: **everything still pending** (including unfreezing code, activation, hiring, deletions); recorded as "Ruled by: Council (delegated by Aditya, 2026-11-28). Second-person check: pending (Javed)"; Javed still reviews and merges; Aditya can overrule any ruling; decisions Aditya already made today stand and are not re-ruled.
How it works: Council = a separate read-only Codex session (gpt-6.2-sol), key COUNCIL-<item>-rN, never the worker or reviewer of the same item. Input: checked sheet/pack + evidence + options. Output: RULING + reasons, conditions, dissent. Claude records rulings verbatim and reports each one to Aditya.
Kept limits: Council never merges or pushes; master is never touched; money, accounts, the server and physical drives still need Aditya's hands; irreversible actions (deleting data, unregistering distros) wait for Aditya's next message after the ruling is shown to him.
**Decided by: Aditya (owner), 2026-11-28. Second-person check: pending (Javed).**

## G-3 amendment 2026-11-28 (Aditya, chat): irreversible actions
- Aditya: "Run all Council-approved". Deletions Council approves may be carried out while he is away. Claude still exports or bundles anything that may hold unique work first (e.g. WSL distros, scratch folders with records), verifies the copy, and logs every deletion.
- B3 fee/outreach and the stop rule were not answered; defaults applied: B3 is prepared only (outreach and fee wait for Aditya); the run continues until only Aditya/Javed/server items remain.
**Decided by: Aditya (owner), 2026-11-28. Second-person check: pending (Javed).**


## B3 amended 2026-11-28 (Aditya, chat): Javed is the reviewer
- Aditya: "Javed is going to do all the review work. for B3 and everything that is required, Javed will do it." This replaces B3 option 2 (find outside candidates): **no external hire, no fee, no outreach.** Javed performs the F-107 AuditLog review and the other required human reviews (e.g. B1 security review, the C1 human-reviewer fallback, CP-07/08 / B6 implementation review, and the second person for B7 if chosen), once he accepts his role.
- Claude's B3 prep (bundle manifest at 87aaf21) is redirected to Javed as reviewer input. Council rulings that assumed an external reviewer are reconciled to this decision; Aditya's decision prevails.
**Decided by: Aditya (owner), 2026-11-28. Second-person check: pending (Javed); Javed's acceptance of the reviewer role pending.**


## Council rulings recorded 2026-11-28 (COUNCIL-batchA-f016-b6-pr14-pr15-r1, COUNCIL-batchB-session2-r1). Ruled by: Council (delegated by Aditya, 2026-11-28, G-3). Second-person check: pending (Javed). Aditya may overrule.
- **F-016-scope: APPROVE** unfreeze of 01-CORE-ENGINE/core/campaign_state.py limited to SCHEMA + the schema bootstrap in CampaignStateStore.__init__ (single BEGIN IMMEDIATE/COMMIT after WAL setup); tests only in tests/test_f016_bootstrap_repro.py and tests/test_campaign_state.py. Conditions: keep signature, SQL, trigger behavior, WAL, timeout, retry; Win+Linux tests with Python/SQLite versions; rollback-on-interrupt + repair-with-data evidence; independent review; Council disposition; Javed reviews and approves before merge.
- **B6-scope: EDIT.** KillSwitch only, parent 87aaf21, CP-07/08 + F-098/F-099. (a) APPROVE core/safety.py, new core/safety_binding.py and the named tests; (b) APPROVE core/bootstrap.py, security/protected_state_registry.py, security/scope_guard.py for the stated purposes only; (c) deploy/cp0708/* DRAFT-ONLY, with no privileged install or execution until exact bytes/paths/owners/modes are separately approved; (d) APPROVE a disposable Linux VM with systemd for enforcement proofs (a WSL distro qualifies only for functional checks), B4 stays deferred; (e) DEFER daemon-entry edits and the full integration merge until a named real entry point + shutdown hook is approved (G5). AuditLog stays staged; AutonomyDial frozen.
- **PR #14 (F9/F10/Fable records) merge-readiness: APPROVE** for Javed at a8619d1.
- **PR #15 (CAND-06 contract) merge-readiness: APPROVE** for Javed at 12f1a5d.
- **B10: APPROVE option 2**, F-111 durability evidence plus a proposed Runtime integration and operator plan only; no wiring or activation; F-002 open; F-015 sub-claim 2 fix still required before wiring.
- **B1: APPROVE option 2, scoping only.** *Reconciled with Aditya's later B3 amendment (Javed does all review work): no external quotes or outreach; Claude refreshes the Trusted Controller brief and checklist at 87aaf21 as review input for Javed; any commissioning or disclosure needs a separate ruling.*
- **B7: DEFER option 3.** Keep October's D2-a single-person enrollment, with Aditya as sole recovery signer under B32-2 bounds; CP-11 anchor design may continue; revisit D2-b when a named second participant (e.g. Javed) consents and host, custody and roles are specified. *Reconciled: the "external review" for CP-11 implementation is Javed's review under the B3 amendment.* Open point: locate the standalone B32-2 ruling text.
- **B13: DEFER option 3**, master audit parked after J6 until A2 rules and the Evidence-to-Certification spec is supplied or restated.
- **B8: DEFER option 1**, H0 certification frozen, T-1 blocked; rev6 v3 recorded as the historical working baseline (ratified 10-04) together with the current blocked status.
- **B9: DEFER option 1**, A5 inactive; taxonomy wiring, planner-outcome mapping, M8 and the run_python tier dispute reserved; the return trigger is a bounded activation proposal.

## Council rulings recorded 2026-11-28 (COUNCIL-batchC-c1-pr16-r1). Ruled by: Council (delegated by Aditya, 2026-11-28, G-3). Second-person check: pending (Javed). Aditya may overrule.
- **C1 / F-132: APPROVE option 2 with rev2 Model 5** (synchronous privileged per-unit executor preserving start/stop/exact restart) for ONE detailed design plus independent review, including F-134 and existing ledger rows. The design must prove: (1) effect admission ordering (F-108 release, deadline/revocation, claim expiry, manager admission; durable pre-send marker); (2) exclusive enforcement (all entry points, persistent guard with both stores, unit-scoped rights, F-046 grant withdrawal); (3) legacy-row disposition (restartable fail-closed cutover); (4) outcome and clearance rules (one budget debit, a returned effect never cleared as not_run); (5) exact touch set with separate protected scopes (mission_runner.py, route_entrypoint.py). B2 and A2 remain pending; disposable-Linux validation before implementation acceptance; if the design fails review, unresolved questions go to Javed. No implementation, deployment or closure authorized.
- **PR #16 (F8 retrospective): APPROVE** b92b5a5 for Javed to merge after review.


## Council rulings recorded 2026-11-28 (COUNCIL-batchD-javed-review-inputs-r1). Ruled by: Council (delegated by Aditya, G-3). Second-person check: pending (Javed). Aditya may overrule.
- **B1-a: EDIT.** Javed's review may satisfy SS183's human-review gate only through an explicit case-specific substitution commissioned by Aditya. Aditya decides adoption of Javed's verdict, and the adoption record states 'Second-person check: recused (Javed, report author)'. Javed accepts, records his expertise, and discloses prior involvement. *Claude note: Aditya's B3 amendment ('Javed is going to do all the review work ... for B3 and everything that is required') is recorded as the owner's commission in substance; the formal SS183 substitution line and the adoption decision remain for Aditya.*
- **B1-b: EDIT.** Javed reports one factual verdict (NO MATERIAL BLOCKER / CORRECTIONS REQUIRED / FUNDAMENTAL DESIGN ISSUE / INSUFFICIENT EVIDENCE) plus one SS183 disposition per the mapping table, with an explicit hold when no outcome is supported.
- **B1-c: EDIT.** F-102 is added as a read-only interface question (does the Controller's claim depend on authenticated /route Tier-3 consent?); the full F-102 review stays under DEC-45.
- **B1-d: EDIT.** The authoritative ASTRA attachment is the 70,299-byte blob at cf556b8 (SHA-256 93d0ac01...1aab); the 87aaf21 copy is a current-path reference; the comparison table goes in the cover note.
- **B3-a: APPROVE.** Claude refreshes F-107 evidence at 87aaf21: apply only the hash-pinned D1 r2 patch (SHA-256 f0942f4c...5167, 01-CORE-ENGINE prefix) in isolated scratch worktrees, run full hermetic suites patched and unpatched on Windows and Linux, refresh the caller census. Never committed, pushed or PR'd. Evidence is labelled non-independent and submitted for independent verification.
- **B3-b: EDIT.** Build a new internal bundle for Javed (unpatched audit_log.py, f108_launcher.py, test_f108_proposal.py, test_h0.py, refreshed census, B3-a evidence; bootstrap/route_entrypoint/mission_runner listed by pinned path and hash), a new manifest and SHA256SUMS; the original 38-file archive is preserved.


## Council rulings recorded 2026-11-28 (COUNCIL-batchE-g1-g6-r1). Ruled by: Council (delegated by Aditya, G-3). Second-person check: pending (Javed). Aditya may overrule.
- **G3: APPROVE options 1+3.** Initial production target: operator-supervised infrastructure recovery for explicitly approved local services on one Ubuntu 24.04 host (Aditya is the initial operator; host via B4). Unresolved capability workflows stay in isolated demo/dev. Revisit after B4 + verified F-093/F-094, subject to G5.
- **G2: EDIT option 2.** Adopt the amended S/A/N matrix at 87aaf21: S (12) = local_dispatcher, demo_harness, memory_documents_integration_harness, scheduling, scheduling_demo, deployment, security_assistant, voice, cross_device_sync, cross_device_sync_server, messaging_whatsapp, reflection; A (5) = research, product_memory, smart_home, image_understanding, video_understanding; N (1) = documents. Classify by the highest-risk reachable behaviour; unclassified = S controls; smart-home control moves to S. Review controls per class as in the ruling.
- **G1: APPROVE all 18 dispositions.** research and product_memory are production-later candidates; security_assistant is kept as a defensive dev tool; local_dispatcher is the dev/test dispatcher (PR #7 default-off kept); core/executor.py (A3) is a reviewed test-only milestone; core/evidence.py is kept; scheduling and voice are Windows demo/dev; the rest demo/dev with scope limits; daemon entry production-later (held under G5); no retirements. A docs-only lifecycle PR may add the table.
- **G4: APPROVE option 3.** Record SQLite as the current single-host variance (original rationale unknown); defer Volume I, the five Part 9 items and monitoring with named reopen triggers; keep the October reconciliation as dated review input.
- **G5: EDIT option 2 + conditional design.** Keep PR #1's interim runbook fixes; the systemd unit stays disabled and unstarted; commission a daemon entry-point design only when an F-093/F-094 remedy design is accepted or B6 reaches its integration-merge gate; daemon-entry edits and the B6 full merge stay held.
- **G6: EDIT option 2.** Back up and correct ~/.claude/skills/route/SKILL.md (verify original SHA-256 484E7798...8A5B): prohibit recovery planning/dispatch (stop if any step has 'service'), approval object with step_id + content_digest, mission_id top-level, gpt-6.2-sol for all Codex calls (stop on rejection), BOM-free stdin via cmd.exe, full exit-code table (2-9, legacy). Verify with a failing-preflight scratch payload (exit 2). Show Aditya the diff and hashes; close DEC-42/WP-12a only after verification.


## Council rulings recorded 2026-11-28 (COUNCIL-batchF-pr17-pr18-r1). Ruled by: Council (delegated by Aditya, G-3). Second-person check: pending (Javed). Aditya may overrule.
- **PR #17 (stale-row correction notes): APPROVE** 5f80115 for Javed to merge after review.
- **PR #18 (F-016 fix): APPROVE** 4614fe1 as the batch A protected durable-state disposition; Javed merges after PR #13 lands, he verifies its evidence and approves PR #18. Evidence record completed: Windows Python 3.12.10 / SQLite 3.49.1; Linux (WSL Ubuntu 24.04 jv_venv) 3.12.3 3.45.1; Director (Claude) verification: diff limited to the three ruled files, SQL text byte-identical, Win full 1669 passed / Linux full 1664 passed, focused 22 passed x3 both; independent review R-f016-fix-r1 PASS.


## G6 carried out 2026-11-28 (per Council ruling COUNCIL-batchE-g1-g6-r1, G6; Aditya may overrule)
- Backup: original ~/.claude/skills/route/SKILL.md at D:\jarvis-bundles\route-skill-backup-2026-11-28\SKILL.md.original (SHA-256 484E7798...8A5B, verified equal to live before the change).
- Corrected skill applied: live SHA-256 now 09C32E55E8CFB4DAF687E0B2C17075182BD01698C42DB63ED54B078F2A3054E8. Drafted by Codex W-g6-skill-draft-r1; independent reviews (Claude agents, Codex out of credits): r1 FAIL, r2 FAIL (table row), r3 PASS. Checks: valid front matter, 0 stale model references, no-service guard, Tier-3 approval object with step_id + content_digest, 'no model may satisfy approval', exit table 0/2-9/legacy_exception/any-other.
- Invocation check (scratch env D:\jarvis-work\g6-invocation-check): BOM-free payload, cmd.exe /d /c "python -X utf8 -m core.route_entrypoint < payload.json" -> EXIT 2, preflight.go=false, dispatched=false (blockers: FD_EXEC_UNAVAILABLE, kill switch advisory, scope guard advisory, workspace not nested). DEC-42 / WP-12a (model edits + invocation) closed by this verification; the exit-table update is recorded against WP-12b.
- Rollback: copy the backup file over the live skill.


## Council rulings recorded 2026-11-28 evening (COUNCIL-batchG-pr19-p0-high-r1, COUNCIL-batchI-low-unclassified-r1). Ruled by: Council (delegated by Aditya, G-3). Second-person check: pending (Javed). Aditya may overrule. Full text: followups\wave1-2026-11-28\RULING-*.md
- **PR #19: EDIT then APPROVE.** Claude applied Council's exact locator sentence (c52620f, pushed); Javed may merge after reviewing the head and the delta from d1511e9.
- **P0/High:** F-002, F-006, F-008, F-010, F-015, F-016, F-017, F-098, F-099, F-132 ALREADY DECIDED. **F-100 APPROVE close** (CP-09 code defect fixed). DEFER: F-018 (host + F-093/F-094), F-030 (CP-04/DEC-45 + protected scope), F-093 (O2 v2 G1 re-review), F-096 (one standalone A4 D-P1 design first), F-102 (DEC-45 approval-channel review), F-103 (CP-11 design continues under staged AuditLog gates), F-105 (credit bindings; target verification), F-107 (B3 evidence route), F-109 (bounded Runtime G0 + protected scope), F-118 (reason binding inside the approval-channel design).
- **Low/unclassified:** APPROVE fix: **F-119** (full-string ID validation), **F-122** (error wrapping + enable Windows regression), **F-125** (graph validation for raised budgets), **F-127** (scanner coverage + file closure), **F-129** (guard size before conversion, replace deprecated API); EDIT **F-126** (accept frozen-reader risk; fix guard connection closure in infrastructure/guards.py), **F-112** (Low; correct both executor passages, close after merge), **F-032** (Low; clarify runbook, close after merge), **F-029** (accept kill-switch placement risk; defer principal ambiguity), **F-080** (accept residual risk; clarify rejection guarantee), **F-033** (Informational; scope and assign the remaining audit); APPROVE close **F-095** after PR #1 lands, **F-130** after PR #8 lands, **F-113** (Medium) after separate review, **F-086** (Informational) reconcile campaign records; DEFER F-037, F-079, F-087, F-128, F-031 (Low), F-097 (Medium), F-116 (Low, await A2); F-092 and F-115 already decided.

## Council rulings recorded 2026-11-28 night (COUNCIL-batchH-medium-r2; r1 hung and was abandoned). Ruled by: Council (delegated by Aditya, G-3). Second-person check: pending (Javed). Aditya may overrule. Full text: followups\wave1-2026-11-28\RULING-COUNCIL-batchH-medium-r2.md
- APPROVE fix: **F-019** (freeze the two authority collections), **F-027** (disclosure in five docstrings), **F-124** (case-exact durable claim scan). EDIT fix: **F-025** (validate lessons, preserve allowed=), **F-028** (replace the live scheduling demo with simulation), **F-110** (BOM support + explicit incomplete-scan exit).
- Accept risk: **F-021** (document per-step lifetime), **F-023** (current MissionRunner write scope), **F-076** (EDIT: accept, pair-review retry policies), **F-120** (EDIT: accept for isolated Windows dev/demos).
- DEFER with triggers: F-020, F-022, F-024 (residual; F-119 decided), F-026 (Javed's governance inventory review), F-035, F-038, F-046, F-049 (SS183), F-050 (controller hold), F-094, F-101 (CP-10 v5 candidate), F-104 (CP-12), F-106 (CP-31), F-108 (verifier + host), F-117, F-121, F-123. Already decided: F-090, F-111, F-114.


## Council rulings recorded 2026-11-28 night (COUNCIL-batchJ-protected-fixes-r1). Ruled by: Council (delegated by Aditya, G-3). Second-person check: pending (Javed). Aditya may overrule.
- **F-119-protected: APPROVE** the PROTECTED-file edit to core/identity.py exactly as in 8e574eb (.match -> .fullmatch in is_canonical/is_legacy and the validate path).
- F-122, F-125, F-127, F-110, F-129, F-019, F-025, F-027, F-028, F-124: APPROVE as scoped; none touches a PROTECTED source path. For F-124, any edit to the protected runtime claims DB needs its own ruling. Any PROTECTED file in other fixes needs a separate explicit ruling.


## Council rulings recorded 2026-11-28 night (COUNCIL-batchK-small-items-r1). Ruled by: Council (delegated by Aditya, G-3). Second-person check: pending (Javed). Aditya may overrule. Full text: followups\wave1-2026-11-28\RULING-COUNCIL-batchK-small-items-r1.md
- **A2: EDIT** with a separate disposition per commit (0927faa, 572f4aa, b1e3b9d, b7eebc8, ddc6b30) and for the overnight audit (see full text).
- **F6: EDIT option 1.** Retire CLAUDE.md v4, C4 v2 and R123 v4 from the backlog (artifacts kept); revive D1D2 + executor-docs v6 together in ONE PR, with a narrow A3-freeze exception for comments/docstrings in 01-CORE-ENGINE/core/executor.py (also covers the F-112 executor-passage correction).
- **H2: APPROVE option 1**, keep the repo private; any release only as a separately approved reviewed snapshot in a separate repo.
- **H4: DEFER**, no .gitattributes now; reopen if Javed's clone shows a line-ending-only change in HANDOVER.md.
- **I2: EDIT option 1**, the letter is still needed: update the redraft for the original package sender; Aditya sends it after confirming the recipient.
- **I4: EDIT option 2.** Verified exports plus conditional removal of empty directory trees at 20 exact Windows paths; both proof distros stay registered; ZERO WSL unregisters. **Destructive execution waits for Aditya's next message after he sees this ruling** (stricter than the G-3 amendment; Claude follows the stricter rule).
- **C2: DEFER option 1**, F-131 stays OPEN code-read-only via PR #3 (proposed Medium); r4b stays undispatched; reopen before any non-dev use of local_dispatcher.


## Council ruling recorded 2026-11-28 23:26 (COUNCIL-batchL-f019-scope-r1). Ruled by: Council (delegated by Aditya, G-3). Second-person check: pending (Javed).
- **F-019-scope: EDIT option (b).** Keep the runtime change limited to snapshotting allowed_means and high_risk_means as frozenset; correct both immutability claims (CLAUDE.md wording) in the same PR. Full text + exact file scope: followups\wave1-2026-11-28\RULING-COUNCIL-batchL-f019-scope-r1.md. Next: apply the wording fix on branch fix/f019-freeze-authority-collections, re-review, then PR.


## 2026-11-29 00:11 ALERT: master moved (merged by Javed)
- PR #1 (F-092 drain + runbook) merged by Javed2104 at 2026-11-28T18:37:05Z (00:07 IST 11-29); PR #11 (F-010) merged at 18:37:24Z. origin/master is now 0e4e50a (was 87aaf21).
- This conflicts with the recorded owner decision: PR #1 DEFER until a real Linux Gate B PASS (G-1(b); 2026-11-28 decision). Gate B has not run (B4 deferred). PR #11 was ruled 'merge after #1' (consistent ordering). Claude did not merge anything and has not touched master. **Needs Aditya's attention** (accept as Javed's merge decision, or ask Javed to revert via a PR).
- Remaining open PRs are based on 87aaf21; the merge guide is computed against the new master 0e4e50a.


## 2026-11-29 01:36 PR #1 / Gate B: statement received in Aditya's session, from a person identifying as Javed
- Stated: 'i am javed have been using arch linux hyperland with end 4 dots i have done this testing it is working properly'.
- Claude's note: identity not verifiable from inside the session. Arch Linux (Hyprland/end-4) is not the Gate B target (Ubuntu 24.04 LTS, systemd service layout, runbook stages incl. HALT refusal + reboot tests, F-092 A1-A10 on that host). Recorded as supplementary functional evidence only. Details requested: distro/kernel/Python/SQLite versions, tested commit, pytest output for tests/test_f092_unauth_drain.py (several runs) and the full suite, any runbook stages run.
- Decision on whether this satisfies G-1(b) Gate B, or whether to keep or revert the PR #1 merge: Aditya (owner). Second-person check: n/a (Javed is the merger).

- 2026-11-29 01:43 PR #1/Gate B follow-up: forwarded WhatsApp messages from Javed (01:41-01:42) list commands only (uname -a; os-release; python3/pytest versions; pip list/show; pytest -q | tee pytest-output.txt) and say 'this is all the proofs'. No outputs received yet. Requested: the printed outputs, pytest-output.txt (or its summary line), git rev-parse HEAD, and 3 runs of tests/test_f092_unauth_drain.py from 01-CORE-ENGINE.
- 2026-11-29 01:48 PR #1/Gate B: statement (person identifying as Javed): he demonstrated all the commands to Aditya on a video call; verified; no failures; all passed. No written output was captured. PENDING: Aditya's explicit confirmation and decision: (a) accept the Arch Linux run as satisfying Gate B and keep the merge, or (b) keep the merge but still require the Ubuntu 24.04 deployment Gate B run when B4 is chosen.

## 2026-11-29 01:48 OWNER DECISION: PR #1 merge
- Aditya (chat): "Keep the merge for now; still require the Ubuntu 24.04 Gate B run when the server is chosen."
- Effect: PR #1 (and #11) stay merged on master 0e4e50a. The G-1(b) Gate B requirement remains OPEN: a real Ubuntu 24.04 deployment run (systemd service layout, runbook stages incl. HALT refusal + reboot tests, F-092 A1-A10 on that host) must be done when B4 selects the server. Javed's Arch Linux run (shown on a video call, no written log) is recorded as interim evidence only.
**Decided by: Aditya (owner), 2026-11-29. Second-person check: pending (Javed).**



## 2026-12-03 OWNER DECISIONS + STATE (Aditya, chat; recorded by Claude under A3/A3a)
- **H2 OVERRULED.** Council ruled H2 'keep the repo private' (COUNCIL-batchK-small-items-r1). Aditya made github.com/adityachandra110806-coder/JARVIS PUBLIC on 2026-12-01 and, on 2026-12-03, chose to record this as his overrule of that ruling. **Decided by: Aditya (owner), 2026-12-03. Second-person check: pending (Javed).**
- **Codex hold cleared** (CODEX-HOLD-UNTIL set to 2026-12-03 21:33; gpt-6.2-sol smoke test OK). **Decided by: Aditya (owner), 2026-12-03. Second-person check: pending (Javed).**
- **Work round approved (plan zesty-strolling-ullman, 2026-12-03):** no-restart work only: findings register update; Council-approved small items F-126, F-032, F-080, F-021, F-086, F-033; F-113 close review; Council/design jobs F-093 O2 v2 re-review, F-132 C1.1 ruling, F-096/F-109/F-102+F-118/F-103 designs, rulings on F-133/F-135/F-137; **B6 KillSwitch code may start now** (proofs wait for the VM; draft PR only; Council re-pin of the B6 scope from 87aaf21 to b42e31e first). **Decided by: Aditya (owner), 2026-12-03. Second-person check: pending (Javed).**
- State: Javed merged PRs #13-#28 on 2026-12-03; origin/master b42e31e; local master fast-forwarded by Aditya (verified identical). Open: #29-#34. #33 is based on #31's branch: retarget to master after #31 merges.

## Council rulings recorded 2026-12-03 (wave2; full text: followups\wave2-2026-12-03\<KEY>\RESULT.md). Ruled by: Council (delegated by Aditya, G-3). Second-person check: pending (Javed). Aditya may overrule.
- **COUNCIL-B6-repin-1203-r1: APPROVE re-pin** of the B6 KillSwitch scope (CP-07/08, F-098/F-099) from 87aaf21 to b42e31e with the same file list and gates (git: no approved file changed in 87aaf21..b42e31e). deploy/cp0708/* draft-only; AutonomyDial frozen; AuditLog untouched; daemon-entry edits held (G5); PR stays draft until Windows+Linux functional evidence, disposable Linux systemd proofs, independent security review and Javed's review. Noted: runbook names jarvis.service, r5 design names jarvis-daemon.service; resolve under G5.
- **COUNCIL-f132-c11-1203-r1:** F-108 service recovery is admitted only when the effect-owning manager accepts the exact job before both the release deadline and the claim-lease expiry and before any revocation; the stock-systemd path proposed in r1 is therefore blocked. Model 5 r2 may proceed only as a design revision proving this cutoff (with C1.2 maintenance-quiescence and C1.4 alternate-caller obligations), or return the blocker to Council with service recovery disabled. The prior C1 ruling requires Javed's answers to F132-QUESTIONS-FOR-JAVED.md before another revision. No implementation authorized.
- **COUNCIL-batchM-new-findings-1203-r1:** F-133 DEFER (reopen after Javed's B3 AuditLog review + B7; audit_log.py and mission_runner.py protected); F-135 NEEDS EVIDENCE (clock policy evidence at B4 host selection); F-137 DEFER (reopen on a bounded B9 activation proposal); F-131 DEFER, C2 affirmed; F-134 OPEN under the owner ruling, handled with F-132/C1.
- **R-f113-close-1203-r1 (independent review): VERDICT CLOSE** for F-113 (Medium, fixed by b837670; tests intact at b42e31e); close recorded via the findings-register PR, Javed reviews.- **COUNCIL-f093-route-1203-r1:** upheld the O2 v2 G1 FAIL; commissioned option (a): ONE design-only O2 v3 (external O2-G0-design-v3.md) pinned to b42e31e: conditional acceptance of UID/GID 0 launcher/supervisor (every new epoch starts disarmed; operator authorization), the integrated O2 boundary owns final execution release/cancellation/containment evidence/boundary HALT while F-108 keeps attempt identity and its fence, a reconciled Stage 6 / Stage 15 / P1 sweep preflight contract, PR #1 layout as interim baseline. Then Director verification, bounded independent G1, Council disposition. Design only; no implementation.- **2026-12-03 ~22:00 CODEX STOPPED (Aditya: almost out of credits).** CODEX-HOLD-UNTIL set back to 2099. Stopped mid-run: W-b6-killswitch-impl-1203-r1 (partial diff saved as WIP commit e451a91 on fix/b6-killswitch-cp0708, untested, unreviewed, no PR) and R-f109-g0-1203-r2 (no output). Finished before the stop: O2 v3 G1 review R-o2-v3-g1-1203-r1 = FAIL (Council return condition applies; F-093 stays parked pending a Council disposition, not yet requested); F-096 design r2 written (W-f096-design-1203-r2), not yet re-reviewed; F-102/F-118 design draft not yet reviewed; F-103 CP-11 design not started. Branch review R-wave2-branches-1203-r1: F-126 PASS (PR #36 opened), 7 branches FAIL with listed corrections (F-086 corrections applied a167b8c; the rest pending, Claude-only).- **2026-12-03 ~22:30 ROUND END.** PRs opened for Javed (all base master): #36 F-126 (Codex review PASS); #37 f122 Windows xfail cleanup; #38 f122 POSIX xfail (needs disposition; merge after #37); #39 findings register; #40 F-032; #41 F-080; #42 F-021; #43 F-086; #44 F-033 (review corrections applied by Claude; no Codex re-review, credits out). B6 WIP e451a91 pushed, no PR. Codex hold 2099.
- **2026-12-03 ~22:45 PRE-RESTART WRAP-UP.** Combined local test copy (never pushed) of PRs #36-#44 on b42e31e: Windows 2025 passed / 0 failed, Linux 1969 passed / 0 failed (posted on #36-#39). B6 WIP e451a91 Windows full suite: 30 failed, 164 errors (interrupted work; no PR). Today's worktrees removed after verifying every branch pushed. origin/master unchanged at b42e31e; nothing merged by Claude.

- **2026-12-04 OWNER DECISION, GATE B ON THE VM (overturns the 2026-12-01 'interim only' decision):** Aditya: "overturn this. I want to do it on the virtual machine." The Gate B VM runs (jarvis-gateb2, Ubuntu 24.04.5) count as the official Gate B (G-1(b)) for PR #1 / F-092: runbook stages, HALT refusal (test 1) and reboot (test 5) PASS, F-092 A1-A10 40/40 x5 on 56ab895, aec1c87 and 57a3ece. Deviations recorded (laptop VM, 2 vCPU / 4 GB, NAT, bundle install, test 10 fixture drill). Still with B4: F-135 clock evidence, F-006 on the production host, real-network isolation, Stage 15. Recorded on PR #1 (issuecomment-7390171545). Decided by: Aditya (owner) 2026-12-04. Second-person check: pending (Javed).
