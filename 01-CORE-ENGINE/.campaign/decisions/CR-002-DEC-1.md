# Council Decision Record — JARVIS-A5-CAMPAIGN-CR-002-DEC-1

> Archived by a governance-repair operation on 2026-09-03, after a
> forensic reconstruction (same session continuity) found this
> decision existed only as non-durable session-scratchpad evidence and
> a HANDOVER.md quotation. This archival operation preserves the
> recovered decision text; it does not constitute a new Council
> decision and does not independently establish the authenticity or
> independence of the original Council process. See PROVENANCE below.

**2026-11-28 owner disambiguation:** Text B is the operative historical
text of CR-002-DEC-1. The campaign quoted it in `HANDOVER.md` §54.3
and acted on it. Text A is preserved verbatim as the other recovered
original. Recorded by Claude under A3. Evidence:
`04-AUDIT-AND-VERIFICATION/decision-prep-2026-11-28/wave1-drafts/SHEETS-F8-F9-F10-B12-DRAFT.md` (branch `records/decision-prep-2026-11-28`), F9.
Decided by: Aditya (owner), 2026-11-28. Second-person check: pending (Javed).

## ANOMALY FOUND DURING ARCHIVAL — READ BEFORE USING THIS RECORD

**This decision has two distinct, complete, differently-worded
candidate originals, not one.** Both share the same `DECISION_ID`, the
same substantive conclusion (Option A — redesign G-STRUCT-1 around
durable per-claim identity, do not extend v6's shared marker slot),
and closely parallel `SCOPING`/`AUTHORITY_BASIS` content — but neither
is a byte-identical duplicate of the other, and their `ISSUED_AT`
timestamps differ by roughly one minute. Per this archival operation's
own governance lock ("Any mismatch is a STOP condition" / "Do not
invent... do not silently pick"), **neither candidate is asserted here
as uniquely canonical.** Both are preserved verbatim below. This
requires human disambiguation — see the forensic report this archival
operation followed from.

**Candidate A** — found in `council_decision_2_log.txt` and
`council_decision_2_final.txt` (two scratchpad files, identical
decision text between them).

**Candidate B** — found in `council_decision_2_log_retry.txt`. This is
the candidate that matches the text HANDOVER.md §54.3 actually quoted
and that this campaign built its subsequent record on (all `HANDOVER.md`
references to CR-002-DEC-1's exact wording, including "do not attempt
a fourth incremental patch to v6," trace to Candidate B, not Candidate
A).

The two files' names ("`_log`" vs. "`_log_retry`") suggest a first and
a retried Council submission for the same request — but both contain a
complete, well-formed decision (not a truncated/crashed one), so this
archival operation cannot determine from the artifacts alone whether
Candidate A represents a genuine first Council output that was then
mistakenly resubmitted, or some other explanation. That determination
is outside this operation's authorized scope.

## Structured summary (derived from Candidate B, the text this campaign actually acted on; Candidate A is preserved as an equally real, unreconciled alternative — see above)

- **DECISION_ID**: JARVIS-A5-CAMPAIGN-CR-002-DEC-1
- **Subject**: G-STRUCT-1 revision-budget exhaustion (three consecutive FAILs) — redesign authorization
- **Disposition**: Option A — Redesign, per-claim durable identity; do not extend v6's shared marker slot
- **Charter version/hash**: not restated inside this decision's own text (see CHARTER_VALIDATION below)
- **Scope**: RecoveryGuard leg, G-STRUCT-1 gate only — design and independent review authorized, not implementation
- **Evidence references**: `G0-design-v4.md`/`v5.md`/`v6.md` and their independent reviews (three consecutive FAIL cycles)
- **Implementation authorization stated**: NO — "authorizes design and independent adversarial review only, not production implementation" (Candidate B); "does not authorize production implementation or deployment" (Candidate A)
- **Conditions**: A fresh design must pass deterministic invariant tests, real cross-process concurrent trials, crash-boundary testing, and the full regression suite before G-STRUCT-1 or Decision D may close (both candidates, closely paraphrased)
- **Residual-risk dispositions stated**: none new; G-LOCKED-RESET/G-CAS-CAPACITY dispositions from CR-001-DEC-1 explicitly unchanged (both candidates)

## ORIGINAL_DECISION_ARTIFACT — Candidate A

Recovered verbatim from `council_decision_2_final.txt` (byte-identical
to the completed decision block inside `council_decision_2_log.txt`).

```
DECISION_ID: JARVIS-A5-CAMPAIGN-CR-002-DEC-1
DECISION: Option A — Redesign G-STRUCT-1 using a fundamentally different architecture.
RATIONALE: The three-cycle budget is exhausted, and each independently verified fix exposed another severe, structurally adjacent concurrency defect. The v6 failure demonstrates that the service-scoped, identity-free marker slot is itself unsound: one claimant can overwrite or erase another claimant's state, causing the legitimate admission winner to abort and leak its real lock for up to 24 hours without a reliable audit signal. An 18.3% reproduction rate under the exact same-service concurrency condition cannot be treated as a bounded residual risk without evidence establishing negligible production exposure. A fourth incremental patch is therefore unjustified. Termination is premature because per-claim identity provides a credible redesign direction.
SCOPING: Replace the single shared marker-slot mechanism; do not incrementally extend v6. Every admission claim must have a durable unique claimant/attempt identity. Creation, ownership validation, transition, reconciliation, and cleanup must be identity-guarded and atomic so that no caller can overwrite, invalidate, reconcile, or delete another caller's claim. The design must specify its state machine and linearization points; handle crashes at every persistence/admission boundary; make cleanup and reconciliation idempotent; prevent dispatch unless the caller has positively confirmed ownership of the successful admission; preserve real successes; release or safely recover every acquired lock; and emit an attributable audit record for every abnormal outcome. Independent review must exercise live-winner/live-loser races, simultaneous claims, ordinary refusal, crashes, timeouts, reconciliation, cleanup, and all relevant interleavings under repeated real concurrent execution, alongside the full regression suite.
AUTHORITY_BASIS: Campaign charter §25 requires Council escalation after three substantive failed revision/review cycles, and the Authority Matrix makes the Council Accountable and Responsible for redesign, requirement-relaxation, and campaign-stop decisions.
DISSENT: None.
CONDITIONS: Authorization covers a fresh G-STRUCT-1 redesign and one independent review of that redesign; it does not authorize production implementation or deployment. Decision D and the RecoveryGuard leg remain blocked pending a PASS verdict and any subsequently required implementation authorization. A failed redesign review returns to Council and must not trigger another incremental patch automatically. RecoveryAuthorizer remains closed and unaffected. CR-001-DEC-1 treatment of G-LOCKED-RESET and G-CAS-CAPACITY remains unchanged.
ISSUED_AT: 2026-09-02T23:52:36+05:30
```

## ORIGINAL_DECISION_ARTIFACT — Candidate B

Recovered verbatim from `council_decision_2_log_retry.txt`. This is
the text HANDOVER.md §54.3 quotes and that this campaign's subsequent
record (v7 design, its independent review, etc.) was built against.

```
DECISION_ID: JARVIS-A5-CAMPAIGN-CR-002-DEC-1
DECISION: Option A — Redesign. Retire the single service-scoped marker mechanism; do not attempt a fourth incremental patch to v6.
RATIONALE: Three independently reviewed cycles each corrected its target but exposed another severe adjacent defect. The v6 failure demonstrates that the mechanism lacks the identity needed to correlate a marker, lease, claimant, cleanup, and reconciliation outcome. Its 18.3% reproduction rate under representative same-service concurrency, 24-hour default lock-leak consequence, and commonly absent audit signal preclude residual-risk acceptance. The issue is architectural rather than an isolated implementation gap.
SCOPING: Develop a new G-STRUCT-1 design in which every admission claim has durable, immutable claimant identity and all mutation, cleanup, reconciliation, and lease-release operations are ownership-conditional. Explore either per-claim durable records/journaling or a unified transactional authority that atomically associates claim identity with lease ownership. A service-level active lease must never be attributed to an uncorrelated claim, one claimant must never overwrite or clear another claimant's state, and every acquired lease must have a demonstrable release or bounded recovery path. The design must explicitly cover simultaneous same-service callers, crashes at every persistence boundary, live claimant/reconciler races, refused-caller cleanup, retry exhaustion, auditability, and policy-bound lockout duration. Reusing v6's single mutable marker slot with additional ordering checks is out of scope.
AUTHORITY_BASIS: The campaign Authority Matrix assigns campaign-stop, redesign, and requirement decisions to Council, and charter §25 requires Council escalation after three substantive failed revision/review cycles.
DISSENT: None.
CONDITIONS: This authorizes design and independent adversarial review only, not production implementation. The redesigned mechanism must pass deterministic invariant tests, real cross-process concurrent trials, crash-boundary testing, and the complete historical regression suite before G-STRUCT-1 or Decision D may close. Decision D remains blocked meanwhile. The RecoveryAuthorizer/BlastRadius leg and the existing dispositions of G-LOCKED-RESET and G-CAS-CAPACITY remain unchanged.
ISSUED_AT: 2026-09-02T23:53:27+05:30
```

## CHARTER_VALIDATION

UNVERIFIABLE — ORIGINAL CHARTER NOT DURABLY PRESENT (see CR-001-DEC-1's
record for the full explanation; identical situation, not repeated in
full here).

## PROVENANCE

- **ORIGINAL_DECISION_ARTIFACT**: two candidates, both session scratchpad files (non-versioned OS temp location, both confirmed present at time of this archival) — see ANOMALY section above.
- **DURABLE_REPOSITORY_RECORD**: this file
- **PROVENANCE_STATUS**: Recovered from original session scratchpad artifacts (Tier 2) — but AMBIGUOUS, not a single clean recovery. Not reconstructed from HANDOVER alone; HANDOVER's own quotation was cross-checked and matches Candidate B exactly.
- **INDEPENDENCE_STATUS**: UNVERIFIABLE_BY_COMMISSIONER (identical reasoning to CR-001-DEC-1). The existence of two differently-worded outputs for one request is, if anything, additional evidence that each invocation was a fresh, non-cached generation rather than a static response — but this is not proof of independence in the deeper sense this operation asks about.
- **DURABILITY**: RETROACTIVELY ARCHIVED — NOT DURABLE AT ORIGINAL DECISION TIME.
- **ORIGINAL_DECISION_DATE**: Candidate A: 2026-09-02T23:52:36+05:30. Candidate B: 2026-09-02T23:53:27+05:30.
- **DURABLE_REPOSITORY_COMMIT_DATE**: see the commit that introduces this file (not backdated)
- **AUTHENTICITY/INDEPENDENCE**: NOT ESTABLISHED BY THIS OPERATION.
