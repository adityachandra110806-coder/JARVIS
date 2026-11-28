DRAFT — proposals only, not decisions. Drafted by Codex job R-wave1-sheets-cand06-fable-r1 (gpt-6.2-sol, read-only, repo @ 87aaf21); spot-checked by Claude 2026-11-28 (6 citations re-opened across the three sheets, all matched).

## Sheet 1 · CAND-06 / F-136 — A5 response to `ESCALATE_UNDEFINED`

### Question

After A5 classifies a condition as `ESCALATE_UNDEFINED`, must it hand the matter to a human or higher authority? F-136 is an open governance candidate on `docs/register-candidates` (PR #3). The registration leaves the rule for Aditya to decide. [FINDINGS.md:319 on the candidate branch](https://github.com/adityachandra110806-coder/JARVIS/blob/c9c8c42/02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md#L319)

### Evidence

**§10**, [A5_CONTRACT.md:294–295](/D:/jarvis-work/wave1-research/02-DOCUMENTATION/01-contracts/A5_CONTRACT.md:294)

```text
   response; this contract does not require every `ESCALATE_UNDEFINED`
   to be paired with an `ESCALATE` response, only that it may be.
```

**§11**, [A5_CONTRACT.md:513–517](/D:/jarvis-work/wave1-research/02-DOCUMENTATION/01-contracts/A5_CONTRACT.md:513)

```text
- `ESCALATE_UNDEFINED` → `RECORD` (mandatory) + `ESCALATE`
  (mandatory). §9 defines this outcome as a condition that "cannot
  safely be resolved within the closed A5 event model or authority
  envelope" — escalating it is not an additional policy choice; it is
  what the outcome's own definition already requires.
```

- **Related contract rules.** A2’s `ValidationOutcome.ESCALATE` is an input to A5’s separate judgment. §10’s later paragraph says the resulting A5 outcome is paired with `ESCALATE`. §26 lists an undefined event as a stop condition and prohibits continuation while a stop condition is active. [A5_CONTRACT.md:308–321](/D:/jarvis-work/wave1-research/02-DOCUMENTATION/01-contracts/A5_CONTRACT.md:308) · [A5_CONTRACT.md:1100–1117](/D:/jarvis-work/wave1-research/02-DOCUMENTATION/01-contracts/A5_CONTRACT.md:1100)
- **Code at `87aaf21`.** `a5_gate.evaluate_cycle()` checks the committed A1 claim, records eligibility, and returns `UNAUTHORIZED`, `PROCEED`, `WITHHELD`, or `STOPPED`. The coordinator returns `NOT_PROCEED` for non-proceed gate verdicts and `NO_PLAN` for an absent or invalid A2 plan, including A2’s `ValidationOutcome.ESCALATE`. The cycle driver propagates `NO_PLAN` without consuming a handoff in that iteration. `NO_PLAN` is outside the driver’s terminal set. The three modules have no `ESCALATE_UNDEFINED` producer or A5 response mapping. The driver’s separate F-108 step-level `escalated` status with an attempt ID withholds execution for reconciliation. [a5_gate.py:219–282](/D:/jarvis-work/wave1-research/01-CORE-ENGINE/core/a5_gate.py:219) · [coordinator.py:280–305](/D:/jarvis-work/wave1-research/01-CORE-ENGINE/core/coordinator.py:280) · [continuous_cycle.py:222–226](/D:/jarvis-work/wave1-research/01-CORE-ENGINE/core/continuous_cycle.py:222) · [continuous_cycle.py:280–314](/D:/jarvis-work/wave1-research/01-CORE-ENGINE/core/continuous_cycle.py:280) · [continuous_cycle.py:439–449](/D:/jarvis-work/wave1-research/01-CORE-ENGINE/core/continuous_cycle.py:439)
- **Tests and activation.** Tests pin eligibility withholding and stopping, `NO_PLAN`, and A2’s undeclared-resource `ESCALATE`. The taxonomy checker test uses `ESCALATE_UNDEFINED` as an author-declared value. I found no test pinning the runtime `RECORD`/`ESCALATE` pairing. A5 remains built and reviewed but **unactivated under B9**. Planner-outcome mapping and taxonomy wiring require separate authorization. [test_a5_gate.py:196–230](/D:/jarvis-work/wave1-research/01-CORE-ENGINE/tests/test_a5_gate.py:196) · [test_coordinator.py:132–143](/D:/jarvis-work/wave1-research/01-CORE-ENGINE/tests/test_coordinator.py:132) · [test_continuous_cycle.py:285–300](/D:/jarvis-work/wave1-research/01-CORE-ENGINE/tests/test_continuous_cycle.py:285) · [test_a2_bounded_planning.py:125–148](/D:/jarvis-work/wave1-research/01-CORE-ENGINE/tests/test_a2_bounded_planning.py:125) · [test_event_taxonomy_checker.py:454](/D:/jarvis-work/wave1-research/01-CORE-ENGINE/tests/test_event_taxonomy_checker.py:454) · [CLAUDE.md:88–94](/D:/jarvis-work/wave1-research/CLAUDE.md:88) · [J5:138–143](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/J5-RECONCILIATION-2026-10-21.md:138)

### Options with consequences

| Option | Contract change | Code and tests | Risk and reviewers |
|---|---|---|---|
| **(a) §10 governs** | Make §11 require `RECORD` and allow `ESCALATE` under an explicit owner-approved policy. Qualify §10’s later pairing sentence at lines 318–319. Preserve §26’s stop rule. | Documentation only now. On authorized wiring, test the record-only and handoff cases and verify that an active stop condition blocks continuation. | A stopped case could sit in the audit trail without reaching a decision-maker. A5 maintainer and independent reviewer check consistency. Council reviews the discretionary policy and Aditya rules. |
| **(b) §11 governs** | Replace §10’s optional sentence with “Every `ESCALATE_UNDEFINED` outcome requires `RECORD` and `ESCALATE` as specified in §11.” | Documentation only now. On authorized wiring, test that every A5 undefined outcome records and calls the authorized handoff, and that A2’s signal alone does not trigger it. | The handoff is mandatory, but the contract still leaves delivery failure and repeat attempts underspecified. A5 maintainer and independent reviewer check the boundary. Council reviews the rule and Aditya rules. |
| **(c) Reconcile both sections** | Make §10 define the three concepts and point to a single rule in §11. Proposed §11 text appears below. | Documentation only now. On authorized wiring, test successful handoff, unavailable handoff, replay, §26’s stop behavior, and the separate A2 signal. | Pending-status ownership and retry rules need explicit design. A5 maintainer and the human escalation-path owner review feasibility. An independent reviewer checks the stop and failure cases. Council reviews the policy and Aditya rules. |

Proposed §11 text for **(c)**:

> For each `ESCALATE_UNDEFINED` outcome, A5 must durably `RECORD` the decision and request `ESCALATE` through the authorized human or higher-authority path. If the handoff is unavailable or fails, A5 must record it as pending and surface that status for operator review. A5 must stop when §26 applies. A2’s `ValidationOutcome.ESCALATE` is an input to A5’s classification. It does not by itself trigger the A5 response.

### Recommendation

**Choose (c).** It gives §11 one authoritative rule, requires a handoff request, and makes an undelivered handoff visible. Decide the pending status and its owner in the contract ruling. Leave retry mechanics to the separately authorized wiring design.

### What happens next under each option

- **(a)** Aditya approves the optional rule and identifies who owns the escalation policy. After review, land the §10/§11 correction and record the F-136 disposition.
- **(b)** Aditya approves the mandatory rule. After review, land the §10 correction, record the F-136 disposition, and carry handoff-failure handling into the wiring design.
- **(c)** Aditya approves the reconciled wording and pending-status responsibility. After review, land both edits and record the F-136 disposition. Carry the acceptance cases into the B9 review if activation is later considered.

## Sheet 2 · Fable squad observations

### Question

Should Aditya close out the stopped squad, register additional candidates, or authorize a narrow follow-up on existing rows?

### Evidence

The October decision sheet lists **stay stopped** as the working choice and names F-118 and F-119 as possible follow-ups. Council B58-5 accepted bounded candidate evidence for F-117–F-129 and approved a reviewed register route. J5 independently of that register route records two later audit slices matching **F-118** and proposes no new row. [HP decision sheet:12–21](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/hp-help-2026-10-20-HP-DECISION-SHEET.md:12) · [Council B58:29–45](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/sol-wave-2026-10-03/COUNCIL-B58/RESULT.md:29) · [J5:104–110](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/J5-RECONCILIATION-2026-10-21.md:104) · [J5:118–124](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/J5-RECONCILIATION-2026-10-21.md:118)

| Observation | Disposition |
|---|---|
| **A5 NC-4 · missing halt directory reports `ENFORCED`** | **Absorbed outside the range.** F-098 carries the evidence and links F-090. The reviewer also routed it to F-099 as related context. The filesystem-writing portion was unverified in that review. [FINDINGS.md:281–282](/D:/jarvis-work/wave1-research/02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md:281) · [A5 review:9](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/sol-wave-2026-10-03/R-fable-a5-security-8eff01d/RESULT.md:9) |
| **A5 NC-5 · path-containment race** | **Unregistered at `87aaf21`, with a documented review and deferral.** It overlaps the subject of **F-131** on PR #3, whose evidence classification is `CODE-READ-ONLY` and whose Director scratch results are qualified as unreviewed. Reuse F-131 for this subject. F-120 concerns a different path check. [A5 review:11](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/sol-wave-2026-10-03/R-fable-a5-security-8eff01d/RESULT.md:11) · [Council B58:45](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/sol-wave-2026-10-03/COUNCIL-B58/RESULT.md:45) · [FINDINGS.md:315 on the candidate branch](https://github.com/adityachandra110806-coder/JARVIS/blob/c9c8c42/02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md#L315) |
| **A6 B2 · verification cost under the checkpoint lock** | **Absorbed in F-123.** Verification and append share the lock. Production refusal remains unverified. [FINDINGS.md:306](/D:/jarvis-work/wave1-research/02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md:306) · [A6 review:5](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/sol-wave-2026-10-03/R-fable-a6-profiler-8eff01d/RESULT.md:5) |
| **A6 B3 · per-step cost grows with audit history** | **Merged into F-123.** The no-op step benchmark is supporting evidence for the same audit-append cost. [FINDINGS.md:306](/D:/jarvis-work/wave1-research/02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md:306) · [A6 review:7](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/sol-wave-2026-10-03/R-fable-a6-profiler-8eff01d/RESULT.md:7) |
| **A6 B4 · decision-ledger query scan** | **Absorbed outside the range in F-014’s deferred indexing scope.** The scan is documented and production contention remains unmeasured. [FINDINGS.md:125](/D:/jarvis-work/wave1-research/02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md:125) · [A6 review:9](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/sol-wave-2026-10-03/R-fable-a6-profiler-8eff01d/RESULT.md:9) |
| **A6 B5 · connection handling in safety checks** | **Absorbed in F-126.** The explicit-close gap on exceptions is recorded. Lasting leak and latency impact remain undetermined. [FINDINGS.md:309](/D:/jarvis-work/wave1-research/02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md:309) · [A6 review:11](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/sol-wave-2026-10-03/R-fable-a6-profiler-8eff01d/RESULT.md:11) |
| **A6 B6 · recursion error with raised plan budgets** | **Absorbed in F-125.** The default budgets cannot reach the observed error. [FINDINGS.md:308](/D:/jarvis-work/wave1-research/02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md:308) · [A6 review:13](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/sol-wave-2026-10-03/R-fable-a6-profiler-8eff01d/RESULT.md:13) |
| **A6 B7 · scanner includes stale copies and worktrees** | **Absorbed in F-127.** Duplicate scanner output remains unverified. [FINDINGS.md:310](/D:/jarvis-work/wave1-research/02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md:310) · [A6 review:15](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/sol-wave-2026-10-03/R-fable-a6-profiler-8eff01d/RESULT.md:15) |
| **A7 P1 · single checkpoint parse** | **Absorbed in F-123 as a remedy proposal.** Removing the second read loses a chance to detect an outside writer. [FINDINGS.md:306](/D:/jarvis-work/wave1-research/02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md:306) · [A7 review:3](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/sol-wave-2026-10-03/R-fable-a7-optimizer-8eff01d/RESULT.md:3) |
| **A7 P2 · verified-prefix memo** | **Absorbed in F-123 as a remedy proposal.** Proposer comparisons were recorded. Speed and memory benefit remain unmeasured. [FINDINGS.md:306](/D:/jarvis-work/wave1-research/02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md:306) · [A7 review:5](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/sol-wave-2026-10-03/R-fable-a7-optimizer-8eff01d/RESULT.md:5) |
| **A7 P3 · shared JSON encoder** | **Absorbed in F-123 as a remedy proposal.** P2+P3 is a combined proposal for the same finding. Material speed gain remains unmeasured. [FINDINGS.md:306](/D:/jarvis-work/wave1-research/02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md:306) · [A7 review:7](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/sol-wave-2026-10-03/R-fable-a7-optimizer-8eff01d/RESULT.md:7) |
| **A7 P4 · decision-ledger index** | **Absorbed outside the range in F-014.** It proposes a remedy for B4’s scan. Query-plan improvement was observed in memory. Write and first-open costs remain unmeasured. [FINDINGS.md:125](/D:/jarvis-work/wave1-research/02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md:125) · [A7 review:9](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/sol-wave-2026-10-03/R-fable-a7-optimizer-8eff01d/RESULT.md:9) |

Every named observation has a record. NC-5 is the only one without a findings row at the pinned commit, and PR #3 already carries its subject.

### Options with consequences

| Option | Consequence |
|---|---|
| **(a) Close out the squad** | Record NC-5 as **“reviewed, not registered at `87aaf21`”** and cross-reference F-131 in PR #3. This closes the squad’s intake while preserving the open findings and the pending PR decision. |
| **(b) Register unabsorbed observations** | Use the existing F-131 proposal for NC-5 if Aditya accepts its wording and evidence level. A second row would duplicate that subject. B4 and P4 already have a durable home in F-014’s deferred scope. |
| **(c) Resume a narrow scope** | Commission one evidence-only pass on F-118’s approval-to-reason binding and one strict validator-level xfail for F-119’s trailing-newline rejection. The value is a clearer basis for deciding F-118 and a focused regression test for F-119. Both subjects are already registered, and F-118 already has two corroborating J5 references. [FINDINGS.md:301–302](/D:/jarvis-work/wave1-research/02-DOCUMENTATION/04-reports-and-reviews/FINDINGS.md:301) · [J5:110](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/J5-RECONCILIATION-2026-10-21.md:110) · [J5:124](/C:/Users/DELL/Downloads/jarvis-audit-2026-09-25/followups/J5-RECONCILIATION-2026-10-21.md:124) |

### Recommendation

**Choose (a).** Close out the squad and record the NC-5/F-131 cross-reference. The other observations already have explicit dispositions. If Aditya needs more evidence to decide F-118 or a regression test for F-119, either can be commissioned against its existing row.

### What happens next under each option

- **(a)** Record the closeout and the table’s dispositions in the owner decision log. Carry NC-5 forward through the existing PR #3 decision.
- **(b)** Reconcile NC-5’s October deferral with the current F-131 wording in PR #3. Have an independent reviewer verify the attribution and evidence level, then return the existing row to Aditya for disposition.
- **(c)** Pin both assignments to an approved commit and end the pass after one handback. Return the F-118 evidence assessment and F-119 test result or patch for independent review and a separate owner decision on adoption.

I inspected source, tests, and records read-only. No project tests were run and no files were written.

RESULT: DONE