# Council Decision Record — JARVIS-A5-CAMPAIGN-CR-015-DEC-1

Committed at decision time, same day, not retroactively archived —
same practice as `CR-007-DEC-1` through `CR-014-DEC-1`.

## Structured summary (derived from the original text below; the original text, not this summary, is authoritative)

- **DECISION_ID**: JARVIS-A5-CAMPAIGN-CR-015-DEC-1
- **Subject**: Checker-contract implementation authorization, following the fresh, uninvolved review (`CR-014-DEC-1`'s condition)
- **Disposition**: Option A — authorize implementation now, subject to required corrections and a revision to the design's proposed Council-eligibility gate
- **Charter version/hash**: not restated inside this decision's own text (see CHARTER_VALIDATION below)
- **Scope**: checker code and tests only. Explicitly does not authorize taxonomy content, ratification, production commitment, operational integration, deployment, contract amendment, or A5 activation
- **Evidence references**: `campaigns/A5-event-class-taxonomy/G0-design-checker-contract.md`, `campaigns/A5-event-class-taxonomy/G1-review-checker-contract.md` (Pass 4)
- **Implementation authorization stated**: YES — first implementation authorization for this track. Real-primitive testing and a fresh independent implementation review required before production commitment
- **Conditions**: implement the five REQUIRED_IMPLEMENTATION_TIME_CORRECTION items (full field validation, document-level finding representation, aggregation-rule statement, closure/non-overlap heading correction) plus the revised Council-eligibility treatment (below); preserve UNDECIDABLE reporting; preserve advisory-field non-authoritative/non-gating status; tests covering all of the above; fresh independent review before production commitment
- **Residual-risk dispositions stated**: the design's own proposed "three gating passes block Council eligibility" rule is explicitly REJECTED as written and REVISED — checker results may produce a non-binding readiness recommendation, but must never block Council's ability to receive, inspect, or disposition any submission

## ORIGINAL_DECISION_ARTIFACT

Recovered verbatim from the session scratchpad file
`council_decision_15_log.txt` (Tier 2 — original session evidence,
committed to this durable record the same day it was issued).

```
DECISION_ID: JARVIS-A5-CAMPAIGN-CR-015-DEC-1
DECISION: Option A — authorize checker implementation now, subject to the corrections and governance revision stated below.
IMPLEMENTATION_STATUS: authorized — checker code and tests only. This does not authorize taxonomy creation, ratification, production commitment, operational integration, deployment, contract amendment, or A5 activation.
FIVE_GAPS_DISPOSITION: REQUIRED_IMPLEMENTATION_TIME_CORRECTION. No additional design-document revision or design-review cycle is required. Implementation must: validate every required top-level and nested schema field for presence, type, and required non-empty constraints; define an unambiguous representation for document-level findings; state and implement the aggregation rules for document-level PASS/FAIL results; implement the Council-eligibility treatment specified below; and correct the closure/non-overlap heading's implication by preserving the body's rule that the stated precondition is necessary but not presently sufficient for decidability. These corrections must be covered by tests and verified during independent implementation review.
COUNCIL_ELIGIBILITY_GATE_DISPOSITION: revised — the three authoritative conformance results may produce an automated readiness recommendation, but they must not control whether Council can receive, inspect, or disposition a submission. Council access and inspection remain unconditional. Failed authoritative checks must remain prominently visible and may support rejection, return for correction, or other Council disposition, but the checker must not enforce them as an admission barrier. Advisory-field conformance remains excluded from readiness gating and must never restrict Council access.
RATIONALE: CR-014-DEC-1's unmet condition has now been satisfied: a fresh, uninvolved reviewer inspected the exact corrected design, independently verified the previously fragile external and repository citations, checked the corrected authority boundaries, and recorded PASS_WITH_DISCLOSED_GAPS with no HIGH or CRITICAL findings and no regressions. The remaining findings are localized specification-completeness issues with direct, non-policy resolutions. As in CR-009-DEC-1, requiring another design cycle for inexpensive corrections that introduce no design judgment, substantive policy, or weakened safety invariant would add process without materially reducing risk; the implementation round and its independent review provide the appropriate enforcement point. The proposed Council-eligibility rule cannot be adopted as written because CR-014-DEC-1 expressly required that implementation avoid restricting Council's ability to inspect submissions. Revising it into a non-binding readiness signal preserves fail-closed reporting while retaining Council's governance authority.
AUTHORITY_BASIS: The campaign Authority Matrix, CR-013-DEC-1, and CR-014-DEC-1 reserve qualified-review disposition, governance-process rules, checker-implementation authorization, and readiness determinations to Council. This decision authorizes technical implementation and resolves the proposed procedural gate without exercising the human principal's reserved authority over substantive policy.
DISSENT: none
CONDITIONS: Implementation must conform to the reviewed design as modified only by this decision's required corrections; preserve UNDECIDABLE for closure and non-overlap wherever no sound algorithm is supplied; preserve the advisory field's non-authoritative and non-gating status; expose all findings and results without blocking Council inspection; and add tests for the five corrections, canonicalization and digest behavior, schema validation, aggregation, document-level reporting, advisory separation, undecidable outcomes, and relevant failure paths. The completed code must undergo real-primitive testing and fresh independent implementation review. Any material design divergence, invented semantics, authority-boundary regression, failure to implement a required correction, or implementation-review failure must return to Council before production commitment. No taxonomy content may be created through this authorization.
ISSUED_AT: 2026-09-04T00:32:16.9728271+05:30
```

## CHARTER_VALIDATION

UNVERIFIABLE — ORIGINAL CHARTER NOT DURABLY PRESENT (see CR-001-DEC-1's
record for the full explanation; identical situation, unchanged by
this decision).

## PROVENANCE

- **ORIGINAL_DECISION_ARTIFACT**: council_decision_15_log.txt (session scratchpad, non-versioned OS temp location, confirmed present at time of this commit)
- **DURABLE_REPOSITORY_RECORD**: this file
- **PROVENANCE_STATUS**: Recovered from the original session scratchpad artifact (Tier 2) and committed the same day it was issued — not a retroactive archival, same as `CR-007-DEC-1` through `CR-014-DEC-1`.
- **INDEPENDENCE_STATUS**: UNVERIFIABLE_BY_COMMISSIONER — identical reasoning to every prior decision.
- **DURABILITY**: DURABLE AT ORIGINAL DECISION TIME — committed same-day.
- **ORIGINAL_DECISION_DATE**: 2026-09-04T00:32:16.9728271+05:30
- **DURABLE_REPOSITORY_COMMIT_DATE**: see the commit that introduces this file (not backdated)
- **AUTHENTICITY/INDEPENDENCE**: NOT ESTABLISHED BY THIS OPERATION.

## REVIEWER_IDENTITY_DISCLOSURE (added by CR-017-DEC-1, 2026-09-04 — does not alter the text above)

The independent review artifact(s) this decision relies on as
evidentiary support describe the reviewer only as "independent review,
fresh instance, no recommendation supplied" and do not identify the
specific reviewer or model. This breaks with this campaign's earlier,
explicit practice of naming "Fable-5" in every review artifact before
this point (e.g. `campaigns/A4-recovery-authorizer-persistence/G1-review-implementation.md`,
`campaigns/A5-campaign-identity/G3-review.md`). Fable-5 involvement in
the review(s) underlying this decision is **UNVERIFIED** — not
confirmed, and not disproven. Per `CR-017-DEC-1`: this decision remains
valid as committed; this disclosure records a newly discovered
evidentiary-provenance limitation without inferring or asserting any
reviewer identity beyond what the original artifact supports.
