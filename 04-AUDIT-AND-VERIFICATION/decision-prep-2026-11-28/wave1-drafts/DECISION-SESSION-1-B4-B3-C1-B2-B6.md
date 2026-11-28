# Decision session 1 — B4, B3, C1, B2, B6

**DRAFT rev2. Options and suggestions, not decisions.** A Claude agent prepared it on 2026-11-28. Claude corrected it after Codex cross-check R-xcheck-session1-sheet-r1, which found: a superseded B6 review result, the C1/B2/A2 sequencing, the B7 and CAND-01 routes, the B4 scope, the F-134 details, missing reply options, and next steps that read as settled.

Sources: `Downloads\JARVIS-DECISION-PACKS-2026-11-27.md` (packs B3, B4, B6, C1, with the 11-28 corrections block at the top), `Downloads\JARVIS-OPEN-DECISIONS-2026-11-27.md`, `followups\DRAFT-DECISION-SS183-F132-SCOPE-r7-2026-11-28.md` (B2), `followups\hp-help-2026-10-19\D1-REVIEWER-JOB-POST-READY.txt` (B3), `followups\sol-wave-2026-10-03\R-cp0708-integrated-r5-ddc6b30\RESULT.md` and `COUNCIL-B60\RESULT.md` (B6).

The packs end with "Evidence suggests (not a decision)". That line is quoted for each item, and **my suggestion** is marked separately. Only you decide. Each decision is recorded as "Decided by: Aditya (owner) <date>. Second-person check: pending (Javed)." Every "next step" below is a **proposed** assignment. It depends on your choice and on the people named accepting (Javed's role is still pending his acceptance).

## Order and dependencies
- **B4 first.** It has no dependency and unblocks the most work.
- **B3** is independent. Its report feeds the AuditLog part of **B6**, and **B7** (CP-11 anchor, session 2) also needs it.
- **C1 and B2 are separate.** C1 picks the *route* for F-132. B2 rules only on whether the specific r7 touch set and its conditions fall outside the SS183 hold. **A2** governs whether the unratified overnight r5–r7 evidence may be used at all. B2 ratifies nothing retrospectively. Picking a C1 route does not by itself supply a B2 scope ruling or an A2 disposition.
- **B6:** the KillSwitch part rests on the CP-07/08 design, which **passed** review at r5 and was accepted by B60 as the design record. The AuditLog part waits for the B3 report and, for F-103/CP-11, also for B7.
- **CAND-01** is F-133 on PR #3 (approved, not merged). An AuditLog-side remedy needs B6. A runner-side remedy touches protected `mission_runner.py` instead.
- **F-134** (CAND-03) is handled together with F-132, so C1 covers it.

---

## 1. B4 — Target host
**Question:** Which Linux machine is the JARVIS target, who operates it, and in which window, including an **exclusive window for Gate B**?
**Why it matters:** It unblocks the 11-28 dispositions: **PR #1 DEFER until a real Linux Gate B PASS**, then **PR #11 (APPROVED) merges after #1**, and **F-017** verification runs in that same Gate B window. It also unblocks the target-host parts of B5 (CP-13/F-108, F-090, CP-09, CP-12) and the P0 **F-006** proof. Not everything waits for B4: the disposable WSL F-107 permission proof and the October `host_facts.sh` result each have their own disposition.
| Option | Cost / effort / risk |
|---|---|
| 1. Hetzner Cloud VPS (Ubuntu 24.04) | Monthly fee (the pack gives no price; **check the current price**). Needs a separate admin email and 2FA. A checklist exists (`HETZNER-TARGET-HOST-CHECKLIST.md`). |
| 2. A dedicated spare machine | No monthly fee, but hardware, power and access upkeep. The evidence counts only if the machine matches the real deployment. |
| 3. Defer | Free. PR #1 (and so #11), F-017, F-006 and the target-host gates stay blocked. |

**Pack:** "The VPS route has a concrete checklist. Equivalent target facts and operator availability would let Aditya compare a spare machine against it."
**My suggestion:** Option 1, unless you already have a spare Ubuntu 24.04 machine you can dedicate. Name the operator and an exclusive Gate B window (the earlier plan was a weekly 2-hour Saturday window).
**Proposed next step:** You create the account and host. Claude writes the Gate B and host-facts run sheet. The named operator runs it in the window, with Claude assisting. Codex reviews the evidence. Javed reviews PR #1 for merging after a Gate B PASS.
**Reply:** `B4: APPROVE option 1 (Hetzner), operator <name>, Gate B window <day/time>` · `B4: APPROVE option 2 (<machine>), operator <name>, Gate B window <day/time>` · `B4: DEFER`

## 2. B3 — External reviewer for F-107 (AuditLog)
**Question:** Should we engage an independent Linux security reviewer for the F-107 AuditLog patch, and on what terms?
**Why it matters:** F-107 (High) needs outside evidence. The report also feeds the AuditLog part of B6 and B7 (CP-11), and any later widening to CP-04/AutonomyDial.
| Option | Cost / effort / risk |
|---|---|
| 1. Hire now for F-107 only | Flat fee (amount still blank in the post), 2–3 reviewer days, NDA. You decide what is disclosed. The bundle must be re-hashed at 87aaf21 first. |
| 2. Ask for candidates first, decide later | No money yet, but more lead time and screening. Do it by **private outreach** or a public post. Once posted, the text is public. |
| 3. Defer | Free. F-107 and everything behind it waits. |

**Pack:** "The existing questions and deliverables support a narrow engagement with a clear verdict."
**My suggestion:** Option 2, using private outreach or one channel you choose. Share no files before the NDA and SOW are signed, and give **no repository access and no production data** (the post's own restrictions). Then come back with a named reviewer and fee for the final yes.
**Proposed next step:** You fill in the [fee] and [N days] and contact candidates. Claude refreshes and re-verifies the 38-file bundle hashes at 87aaf21 and helps screen against the red-flag list. Codex cross-checks the bundle. Javed checks the reviewer's independence once he accepts his role. The hire itself is a second B3 decision.
**Reply:** `B3: APPROVE option 2 (private outreach | channel <name>), fee range <amount>` · `B3: APPROVE option 1, fee <amount>, <N> days` · `B3: DEFER`

## 3. C1 — F-132 recovery fencing (top risk)
**Question:** After six failed design rounds (r1–r3, r5–r7), what route do we take on F-132?
**Why it matters:** F-132 is High: a slow recovery caller can still dispatch after reconciliation. **F-134 (CAND-03)** is tied to it. You ruled it **Medium** on 11-28. It is reproduced, but only with a fake dispatcher and synthesized admission, so live duplicate effects are unverified. Existing ledger rows with the flag set are in scope. It is handled together with F-132, and PR #12 records that ruling (stacked on PR #3). Its remedy is still open.
| Option | Cost / effort / risk |
|---|---|
| 1. Bounded r8 (design only) | Low cost. A fixed review limit, aimed at the 5 r7 blockers. It could fail again on the same persistence and scope issues. |
| 2. Re-scope: compare other recovery models | More design effort. Comes back with evidence and migration impact, and may change the touch set (which affects B2). |
| 3. Independent human reviewer | Fee, lead time, NDA and disclosure. The most independent view. |
| 4. Defer with a revisit trigger | Free. The High risk and F-134 stay open. |

**Pack:** "The r7 record identifies why existing data matters to the CAND-03 remedy."
**My suggestion:** Option 2. After six failed rounds, another AI revision has low odds. A re-scope that includes F-134 and existing ledger rows from the start is a better next step, with option 3 as the fallback. Any use of the overnight r5–r7 material as evidence still waits on A2. *(This is my view, and it departs from the obvious "r8" path.)*
**Proposed next step:** Codex drafts the alternatives (design only, no code), and Claude cross-reviews them against the r7 blockers. You choose a model. No implementation without later decisions, including B2 for the final touch set.
**Reply:** `C1: APPROVE option 2 (re-scope, design only, include F-134)` · `C1: APPROVE option 1 (r8, max <n> review rounds)` · `C1: APPROVE option 3` · `C1: DEFER until <trigger>`

## 4. B2 — SS183 scope boundary for F-132
**Question:** Is the claim-bound recovery fence (the r7 touch set: `guards.py`, `persistent_guards.py`, `mission_runner.py`, `reconciliation_sweep.py`, plus one new test file) outside the SS183 Trusted Controller hold and SS190 item 4?
**Why it matters:** Without a ruling, F-132 design work could be argued to fall under the SS183 hold. It approves no design, no implementation and no commit. It is **prospective only**: it does not ratify r1–r4 or the overnight r5–r7 work, which stays with A2.
**Conditions in the draft that come with APPROVE:** `recovery_executor.py` stays **read-only** (type and timeout inspection only). `route_entrypoint.py`, `idempotency.py` and the DEC-13 modules stay excluded. **Quarantine clearance** is limited to human attestations and the proposed database operation, and a service whose quiescence is not established stays quarantined. Any widening comes back to you.
| Option | Cost / effort / risk |
|---|---|
| 1. APPROVE the r7 draft scope and conditions | No cost. Classification only. |
| 2. EDIT (widen or narrow files or conditions) | Claude revises the draft first, then you decide on it again. |
| 3. REJECT | F-132 design stays inside the SS183 hold. Any route then needs SS183 work (B1). |
| 4. DEFER | Free. Fits if C1 is a re-scope (the touch set may change) or C1 is deferred. |

**Draft's proposal (B2 draft §1):** "classify the claim-bound recovery fence described by the r7 touch set and conditions below as outside the SS183 Trusted Controller hold and SS190 item 4."
**My suggestion:** If C1 is option 1 (r8): APPROVE. If C1 is a re-scope or DEFER: DEFER B2 until the touch set is known.
**Proposed next step:** Claude records the ruling in the decisions file under A3a, for Javed's second-person check once he accepts the role. Nothing in the code changes.
**Reply:** `B2: APPROVE r7 draft scope and conditions` · `B2: EDIT <change>` · `B2: REJECT` · `B2: DEFER until <trigger>`

## 5. B6 — Reopen DEC-13 frozen components?
**Question:** Should any of KillSwitch, AuditLog or AutonomyDial be unfrozen, and for exactly which files and findings?
**Why it matters:** It is needed to implement F-098/F-099 and CP-07/08 (KillSwitch, and your HP-1..HP-5 choices), and for AuditLog-side remedies to F-103/F-107/F-133 (CAND-01). AutonomyDial needs its own review (B1).
**Status of the KillSwitch design:** the CP-07/08 integrated proposal **passed** independent review at **r5**, and B60 accepted r5 as the design record (the r3 and r4 FAILs remain part of the record). B60 still requires, before any implementation edit: a **distinct, bounded DEC-13 reopening**, a concrete exact-parent implementation with independent security review, and the disposable-host proofs. Target-host proofs wait for B4. Two disclosed limits stay: if HALT and fallbacks F1–F4 all fail, a fresh manual launcher can't be guaranteed to refuse; and class N relies on your custody attestation.
| Option | Cost / effort / risk |
|---|---|
| 1. Bounded reopening of KillSwitch only (CP-07/08 per r5, F-098/F-099) | Moderate. Implementation and review effort, plus a risk of new persistence or recovery bugs, contained by the exact scope and the review gates above. |
| 2. Option 1 now, plus AuditLog later under its own scope | AuditLog starts only after the B3 report (and B7 for F-103/CP-11). |
| 3. Defer (keep the freeze) | Free. F-098/F-099/F-103/F-107 stay open. |

**Pack:** "The register already distinguishes the findings and design routes, giving Aditya a basis for separate reopening scopes."
**My suggestion:** Option 2, staged. A bounded KillSwitch reopening now for CP-07/08 (exact files: `core/safety.py`, plus whatever the r5 design names, nothing else), and AuditLog only after the B3 report and B7. *(This changes the first draft's "defer": that version relied on the superseded r3 FAIL.)*
**Proposed next step:** Codex drafts the exact reopening scope (files, findings, proofs) for your approval. After that, a Codex worker implements, Claude tests on Windows and Linux, an independent review follows, and Javed reviews the PR. Nothing is merged without your Decision section.
**Reply:** `B6: APPROVE option 2 (KillSwitch bounded now; AuditLog after B3 + B7)` · `B6: APPROVE option 1` · `B6: DEFER until <trigger>`
