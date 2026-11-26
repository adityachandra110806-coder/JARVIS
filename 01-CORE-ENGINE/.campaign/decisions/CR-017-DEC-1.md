# Council Decision Record — JARVIS-A5-CAMPAIGN-CR-017-DEC-1

Committed at decision time, same day, not retroactively archived —
same practice as `CR-007-DEC-1` through `CR-016-DEC-1`.

## Structured summary (derived from the original text below; the original text, not this summary, is authoritative)

- **DECISION_ID**: JARVIS-A5-CAMPAIGN-CR-017-DEC-1
- **Subject**: Disposition of a newly-discovered reviewer-identity gap — the independent design/implementation reviews backing CR-007-DEC-1 through CR-011-DEC-1 and CR-013-DEC-1 through CR-016-DEC-1 describe the reviewer only as "independent review, fresh instance, no recommendation supplied," never naming a specific reviewer/model, unlike every review artifact in this campaign before this point (which explicitly name "Fable-5")
- **Disposition**: Option B — accept and durably disclose the gap without reopening or invalidating the nine affected decisions; require explicit, verifiable reviewer identification for any future review cited as Council evidence
- **Charter version/hash**: not restated inside this decision's own text (see CHARTER_VALIDATION below — same unresolved status as every prior decision in this campaign)
- **Scope**: evidentiary-integrity disposition only. No implementation, deployment, re-review, rollback, or architectural change authorized or required
- **Evidence references**: the nine affected decision records and their underlying review artifacts (`campaigns/A4-recovery-authorizer-persistence/G1-review-route-entrypoint-wiring.md`/`-v2`/`-v3`, `G1-review-authorizer-wiring-implementation.md`, `G1-review-authorizer-wiring-fix-delta.md`; `campaigns/A5-event-class-taxonomy/G1-review-checker-contract.md`, `G1-review-checker-implementation.md`); contrasted against `campaigns/A4-recovery-authorizer-persistence/G1-review-implementation.md` and `campaigns/A5-campaign-identity/G3-review.md`, both of which do name Fable-5
- **Implementation authorization stated**: N/A — this decision does not authorize or require any implementation
- **Conditions**: durable annotation appended to all nine affected decision records and to `INDEX.md`, stating plainly that reviewer identity is unverified and must not be retroactively asserted; going forward, any review cited as Council evidence must itself state and verify the reviewer's identity, or be presented to Council explicitly as identity-unverified
- **Residual-risk dispositions stated**: reviewer-identity provenance for the nine affected decisions — ACCEPTED_AS_DISCLOSED, permanently unresolvable from the repository as it stands, not treated as evidence the reviews were deficient, fabricated, or non-independent

## ORIGINAL_DECISION_ARTIFACT

Recovered verbatim from the session scratchpad file
`council_decision_17_log.txt` (Tier 2 — original session evidence,
committed to this durable record the same day it was issued).

```
DECISION_ID: JARVIS-A5-CAMPAIGN-CR-017-DEC-1
DECISION: Option B — accept and durably disclose the reviewer-identity gap without reopening or invalidating CR-007-DEC-1 through CR-011-DEC-1 and CR-013-DEC-1 through CR-016-DEC-1; require explicit, verifiable reviewer identification for future reviews cited as Council evidence.
REVIEWER_IDENTITY_GAP_DISPOSITION: accepted as disclosed; going-forward practice change required; no retroactive reconstruction or re-review required
RATIONALE: The repository establishes that substantive adversarial reviews occurred, produced specific falsifiable findings, drove corrections, and were followed by further review and testing. The omission therefore weakens provenance and prevents any verified claim that these reviews were performed by Fable-5, but it does not establish that the reviews were fabricated, non-independent, technically deficient, or outcome-determinative. Reopening completed decisions solely because reviewer identity cannot now be proven would exceed what the evidence supports. The gap is governance-relevant because HANDOVER assigns the independent adversarial-review role specifically to Fable and earlier artifacts expressly identify Fable-5; "independent review, fresh instance" is not equivalent evidence of that identity. Accordingly, the nine affected decisions remain valid as committed, while their evidentiary record must state that reviewer identity is unknown and must not retroactively attribute the reviews to Fable-5 or any other reviewer. This is analogous to CR-001 through CR-006's retrospective durability disclosure in treatment -- preserve the decisions while recording a newly discovered limitation -- but distinct in subject: those records lacked contemporaneous durability, whereas these records lack reviewer-identity provenance.
AUTHORITY_BASIS: The campaign Authority Matrix reserves evidentiary-integrity, independence, self-certification, qualified-review disposition, and the standing of Council authorizations to Council. CR-014-DEC-1 confirms Council authority over whether review evidence satisfies an authorization prerequisite. This decision interprets the evidentiary standing of prior Council decisions and establishes a future prerequisite; it authorizes no implementation, deployment, or architectural change.
DISSENT: none -- residual uncertainty remains because the reviewer identities cannot be established from the repository, but there is no affirmative evidence that a required review did not occur or that any affected technical disposition was unsound.
CONDITIONS: Append, without altering the preserved original decision text, a durable annotation to CR-007-DEC-1 through CR-011-DEC-1 and CR-013-DEC-1 through CR-016-DEC-1, and add a corresponding INDEX disclosure, stating that the cited review artifacts do not identify the reviewer and that Fable-5 involvement is unverified. No annotation may infer or assert a reviewer identity not supported by durable evidence. Before any future Council decision cites a design or implementation review as independent adversarial-review evidence, the review artifact itself must identify the reviewer/model, state freshness and whether a recommendation was supplied, and record the basis on which that identity was verified; if identity cannot be verified, the evidence must be presented to Council explicitly as identity-unverified before reliance. No retroactive log search, re-review, rollback, or production change is required by this decision.
ISSUED_AT: 2026-09-04T01:42:53+05:30
```

## CHARTER_VALIDATION

UNVERIFIABLE — ORIGINAL CHARTER NOT DURABLY PRESENT (see CR-001-DEC-1's
record for the full explanation; identical situation, unchanged by
this decision).

## PROVENANCE

- **ORIGINAL_DECISION_ARTIFACT**: council_decision_17_log.txt (session scratchpad, non-versioned OS temp location, confirmed present at time of this commit)
- **DURABLE_REPOSITORY_RECORD**: this file
- **PROVENANCE_STATUS**: Recovered from the original session scratchpad artifact (Tier 2) and committed the same day it was issued — not a retroactive archival, same as `CR-007-DEC-1` through `CR-016-DEC-1`.
- **INDEPENDENCE_STATUS**: UNVERIFIABLE_BY_COMMISSIONER — identical reasoning to every prior decision.
- **DURABILITY**: DURABLE AT ORIGINAL DECISION TIME — committed same-day.
- **ORIGINAL_DECISION_DATE**: 2026-09-04T01:42:53+05:30
- **DURABLE_REPOSITORY_COMMIT_DATE**: see the commit that introduces this file (not backdated)
- **AUTHENTICITY/INDEPENDENCE**: NOT ESTABLISHED BY THIS OPERATION.

## Origin of this request

This request was not prompted by any new defect discovery in the
implementations it discusses. It was prompted by a direct human request
for a strict, non-exaggerated accounting of what Fable specifically has
verified in this campaign. Re-auditing the review artifacts against
that standard surfaced the gap this decision dispositions. Per the
campaign's standing "ask Council on doubt, don't self-conclude, don't
stop" instruction, this was routed to Council rather than silently
resolved either way (neither "assume it's fine" nor "assume it's
broken").
