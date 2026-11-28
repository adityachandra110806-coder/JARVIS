# Decision session 2 — B10, B1, B7, B8, B13, B9

**DRAFT — options and recommendations, not decisions (prepared by a Claude agent 2026-11-28)**

Sources: `Downloads\JARVIS-DECISION-PACKS-2026-11-27.md` (packs B1, B7, B8, B9, B10, B13), `Downloads\JARVIS-OPEN-DECISIONS-2026-11-27.md` (B1, B7–B10, B13, A2, A4, A10 and the 11-28 records), `Downloads\JARVIS-RESUME-2026-11-28.md`, and the session-1 sheet `DECISION-SESSION-1-B4-B3-C1-B2-B6.md` in this folder.

Note: the packs do not give firm recommendations. Each ends with "Evidence suggests (not a decision)". I quote that line, then add **my suggestion**, clearly marked. Only you decide. Each decision is recorded as "Decided by: Aditya (owner) <date>. Second-person check: pending (Javed)."

## Order and dependencies
- **B10 first.** It is the only P0 here (F-002). It already has a fixed condition from 11-28: F-015 sub-claim 2 must be fixed before ObjectionLog is wired into the production Runtime. F-111 is the other precondition.
- **B1** pairs with session-1 **B3**: both are "hire an outside human reviewer". If B3 = option 2 (candidates first), B1 can use the same search.
- **B7** depends on B3 (it needs an external review path), on **B6** (AuditLog stays frozen until reopened) and on Javed accepting his A4 role, which is still pending.
- **B13 before B8.** B13's J7 dossier would feed B8. Both depend on **A2** (whether the 10-20/10-21 work done under unverified authority is ratified).
- **B9 last.** A5 activation should wait for B1 (P6/P7 acceptance), B8 (certification) and B10 (objection log).
- **B4** (host) does not block anything on this sheet directly, but real Linux evidence will be needed before any activation (B9, B10 option 1).

---

## 1. B10 — Switch on the objection log in production (P0 F-002)
**Question:** Should the C-4 "disagree loudly" objection log be wired into the production Runtime and turned on, and under what conditions?
**Why it matters:** F-002 is P0: the mechanism exists and was reviewed, but the Runtime does not use it, so production has no way to record dissent. F-111 (later objections can be refused for durability reasons) and F-015 sub-claim 2 (crash window, deferred 11-28) must be fixed first.
| Option | Cost / effort / risk |
|---|---|
| 1. Prepare a conditional activation | Most work. Adds a runtime dependency; recording or availability failures possible; operators need training. Code can be reverted, stored objection history cannot simply be dropped. |
| 2. Evidence work only, then come back | Medium effort. F-111 review, F-015 sub-claim 2 design and an integration plan. F-002 stays open meanwhile. |
| 3. Defer | Free. Production still has no objection mechanism. |

**Pack:** "Durability evidence and integration evidence answer different parts of the activation question. Both the missing wiring and recording failure are documented."
**My suggestion:** Option 2. Scope it as three design-only pieces: F-111 durability, F-015 sub-claim 2 (crash window), and a Runtime wiring plan. No wiring and no activation until a second B10 decision. This is the fastest safe path on a P0.
**What happens next:** Codex drafts the three designs. Claude cross-reviews and writes reproduction tests on a test-only branch. Javed reviews any PR. You make the activation call later. Check first whether `core/objection.py` falls under a freeze; if so, code changes need their own reopen decision.
**Reply:** `B10: APPROVE option 2 (evidence/design only: F-111, F-015 sub-claim 2, wiring plan)` · `B10: APPROVE option 1` · `B10: DEFER`

## 2. B1 — External review of the Trusted Controller (SS183)
**Question:** Should we commission an outside human review of the Trusted Controller, and what should it cover?
**Why it matters:** F-020/F-049 and the P6/P7 acceptance gap stay on hold until this review happens. A brief and a handoff checklist already exist.
| Option | Cost / effort / risk |
|---|---|
| 1. Commission the scoped review | Fee, lead time, NDA, controlled disclosure. The report may ask for more design work. |
| 2. Scoping and quotes only | No money yet. Check independence, scope and price first. Adds one more decision step. |
| 3. Defer | Free. F-020/F-049 and P6/P7 stay open. |

**Pack:** "The packet can support review scoping. Aditya would still need to decide what to do with the reviewer's findings."
**My suggestion:** Option 2, run together with the B3 candidate search (one search, two scopes, priced separately). The packet must be refreshed to 87aaf21 before anything is shared.
**What happens next:** Claude refreshes the brief and checklist to the current commit. You ask for quotes. Javed checks the reviewer's independence. The hire is a second B1 decision by you.
**Reply:** `B1: APPROVE option 2 (quotes only, with B3 search)` · `B1: APPROVE option 1, fee <amount>` · `B1: DEFER`

## 3. B7 — CP-11 recovery anchor policy
**Question:** Who enrolls and holds the CP-11 recovery anchor: you alone (D2-a) or you plus a second person (D2-b)?
**Why it matters:** In October you chose D2-a only because no second person existed. Javed now does, but his CP-11 role was left open (A4 point 3). F-103 anchoring work waits on this.
| Option | Cost / effort / risk |
|---|---|
| 1. D2-a single person | Simple. One person controls custody; losing access or being away can block recovery. |
| 2. D2-b two-party (e.g. Javed) | Safer custody. Needs Javed's explicit consent and coordination. |
| 3. Defer | Free. F-103 anchoring stays gated. |

**Pack:** "The October choice was conditional on a trusted second participant being available. The November A4/H1 record leaves that condition for B7."
**My suggestion:** Defer, with a stated lean toward D2-b. Neither active option can start before an external reviewer exists (B3) and AuditLog is reopened (B6). Ask Javed now whether he would take the role, so the choice is ready when the blockers clear.
**What happens next:** You ask Javed. Claude records the trigger. Nothing is enrolled.
**Reply:** `B7: DEFER, lean D2-b, trigger: Javed accepts + B3 reviewer + B6 AuditLog reopen` · `B7: APPROVE D2-b (Javed)` · `B7: APPROVE D2-a`

## 4. B13 — Master audit campaign and the J7 dossier
**Question:** Resume the stopped audit campaign to J7 (readiness dossier), close it, or park it, and do we save the Evidence-to-Certification spec as a file?
**Why it matters:** J7 would give a readiness summary that feeds B8. The spec exists only in a 10-21 chat; if it is not written down, it may be lost.
| Option | Cost / effort / risk |
|---|---|
| 1. Resume to J7 and save the spec | Review effort; stale inputs may need fresh evidence. Needs A2 settled first. |
| 2. Close and archive | Low effort. No readiness summary; restarting later costs more. |
| 3. Defer, but save the spec | Low effort. Campaign parked until A2 is decided. |

**Pack:** "The plan and J6 record support defining J7 scope once the owner settles the evidence basis."
**My suggestion:** Option 3: park the campaign until A2 is decided, but have Claude write the spec into a file now, clearly marked as a reconstruction (the exact chat text is UNVERIFIED). Saving it costs little and avoids losing it.
**What happens next:** Claude writes the spec file (not a decision, just a record) and you confirm it matches what you meant. J7 resumes only after A2 and a new B13 decision.
**Reply:** `B13: DEFER until A2, record the spec as a marked reconstruction` · `B13: APPROVE option 1` · `B13: APPROVE option 2 (close; keep/drop spec)`

## 5. B8 — H0 certification freeze (SS374)
**Question:** Keep certification frozen, open a records-only reconciliation, or reopen one named certification gate?
**Why it matters:** CERT_STATE rev6 is an unratified draft. Under A10, certification is your decision via a merged PR, confirmed by Javed.
| Option | Cost / effort / risk |
|---|---|
| 1. Defer, keep the freeze | Free. Evidence gets older. |
| 2. Records-only gate | Review time. Reconciles rev6, claim map, checklist and evidence, then returns to you. May surface conflicts. |
| 3. Reopen one named gate | Risk of blurring partial progress with real certification. |

**Pack:** "A dated working-file promotion and a certification freeze can coexist, as the P10 record explicitly shows."
**My suggestion:** Option 1 for now. With 2 P0 and 19 High findings open, A2 unresolved and no host (B4), any certification progress would be premature. Trigger to revisit: A2 decided and B13 dossier available.
**What happens next:** Claude records the trigger. Nothing changes.
**Reply:** `B8: DEFER, keep freeze, trigger: A2 + B13 dossier` · `B8: APPROVE option 2 (records-only gate)`

## 6. B9 — A5 activation and reserved choices
**Question:** Keep A5 switched off, settle some of the reserved choices (taxonomy wiring, planner-outcome mapping, M8, run_python tier dispute F-C2-3/F-C9-6), or define a path to activation?
**Why it matters:** A5 is built and reviewed but not active. Activating it gives the system real autonomous authority.
| Option | Cost / effort / risk |
|---|---|
| 1. Defer everything | Free. The reserved choices stay open. |
| 2. Settle named choices, activation held | Medium. Each ruling needs its own evidence; vague boundaries may conflict later. |
| 3. Define an activation gate | Highest risk: may grant more runtime authority than intended. |

**Pack:** "Existing taxonomy content narrows the taxonomy question to how it connects to the pipeline."
**My suggestion:** Option 1. Activation should not be considered before B1 (P6/P7), B8 (certification) and B10 (objection log). If you want one small step, the run_python tier dispute could later be a separate, narrow ruling.
**What happens next:** Claude records the triggers. Nothing changes.
**Reply:** `B9: DEFER, trigger: B1 verdict + B8 + B10 activation` · `B9: APPROVE option 2 (choices: <list>)`
