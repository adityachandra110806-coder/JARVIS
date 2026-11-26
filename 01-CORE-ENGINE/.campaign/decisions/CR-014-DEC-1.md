# Council Decision Record — JARVIS-A5-CAMPAIGN-CR-014-DEC-1

Committed at decision time, same day, not retroactively archived —
same practice as `CR-007-DEC-1` through `CR-013-DEC-1`.

## Structured summary (derived from the original text below; the original text, not this summary, is authoritative)

- **DECISION_ID**: JARVIS-A5-CAMPAIGN-CR-014-DEC-1
- **Subject**: Disposition of the event-class-taxonomy checker-contract design (`G0-design-checker-contract.md`) and its three-pass internal review history; whether checker implementation is now authorized
- **Disposition**: Option B — technical basis accepted, but one fresh, uninvolved independent review of the exact current committed artifact is required before implementation authorization may even be considered
- **Charter version/hash**: not restated inside this decision's own text (see CHARTER_VALIDATION below)
- **Scope**: review-sufficiency and design-acceptance disposition only; explicitly does not authorize checker implementation, taxonomy content, ratification, production commitment, operational integration, deployment, contract amendment, or A5 activation
- **Evidence references**: `campaigns/A5-event-class-taxonomy/G0-design-checker-contract.md`, `campaigns/A5-event-class-taxonomy/G1-review-checker-contract.md` (three passes, full text)
- **Implementation authorization stated**: NO — explicitly withheld pending a fresh review; even a future authorization would be limited to checker code and tests, never taxonomy content
- **Conditions**: the fresh reviewer must be uninvolved in prior authoring/correction work, inspect the exact current committed design, verify the post-Pass-3 citation correction against the primary source (RFC 8785), and check for regressions in the previously corrected boundary/gating issues; a clean result must be durably recorded before any implementation request
- **Residual-risk dispositions stated**: none new — this is a review-sufficiency gate, not a risk-acceptance decision. §6's open questions may be deferred to implementation EXCEPT that closure/non-overlap must remain `UNDECIDABLE` wherever the design supplies no sound algorithm — an implementer may not invent that semantics without separate design review

## ORIGINAL_DECISION_ARTIFACT

Recovered verbatim from the session scratchpad file
`council_decision_14_log.txt` (Tier 2 — original session evidence,
committed to this durable record the same day it was issued).

```
DECISION_ID: JARVIS-A5-CAMPAIGN-CR-014-DEC-1
DECISION: Option B: accept the design's technical basis, but require one fresh, uninvolved independent review of the exact current artifact before implementation authorization may be considered.
DESIGN_ACCEPTANCE: accepted with named conditions: the current design is technically sufficient for final independent review, but is not yet settled for implementation because the last reviewed version received FAIL and was changed afterward without review of that correction.
IMPLEMENTATION_STATUS: not authorized. Following a clean independent review of the exact current design, implementation authorization must return to Council. Any later authorization remains limited to checker code and tests; it does not authorize taxonomy creation, ratification, production commitment, operational integration, deployment, contract amendment, or A5 activation.
REVIEW_PROCESS_SUFFICIENCY: fresh review still required. The three passes provide strong evidence and satisfy reviewer separation for the versions each pass examined, but they do not independently certify the exact current version: Pass 3 returned FAIL, and its finding was corrected only afterward. Council review does not substitute for the independently assigned reviewer role under A5_CONTRACT.md §32.
OPEN_QUESTIONS_DISPOSITION: no §6 question requires resolution before the fresh review. The digest mechanism and standalone-versus-library form may be resolved during a later authorized implementation round. Delegation provenance may remain reference-based provided Council performs the authority and ratification checks required by CR-013-DEC-1; adding mechanical delegation-authority verification requires reviewed design refinement. The eligibility-condition sub-language and input-vocabulary restructuring may be deferred, but closure and non-overlap must remain UNDECIDABLE wherever the present design supplies no sound algorithm; an implementer may not invent those semantics without separate design review and any required Council or human-principal disposition.
RATIONALE: The design now correctly separates structural validation, authoritative closed-vocabulary checks, internal references, advisory reporting, and mechanically undecidable properties. It also corrects the substantive boundary and architecture errors found during review and preserves CR-013-DEC-1's fail-closed limitation. The review history is unusually rigorous and supports technical acceptance, but independent review attaches to the artifact actually reviewed, not merely to its lineage. Because Pass 3 expressly failed the then-current artifact and no independent reviewer examined the post-failure correction, treating the corrected artifact as independently passed would contradict §32's prohibition on self-certification and the campaign's established design-review gate. The open questions do not block a limited checker because the design already specifies safe behavior where decidability is absent, but they may not be silently converted into policy or semantics during implementation.
AUTHORITY_BASIS: The campaign Authority Matrix and CR-013-DEC-1 reserve unresolved-gap disposition, governance-process rules, checker-implementation authorization, and readiness determinations to Council. This decision evaluates design and review readiness without exercising the human principal's reserved authority over substantive policy.
DISSENT: none
CONDITIONS: The fresh reviewer must be uninvolved in authoring and prior correction work, inspect the exact current committed design, verify the post-Pass-3 correction against the primary source, and check for regressions in the previously corrected boundary and gating issues. A clean result must be durably recorded. Any subsequent implementation request must define its precise surface, preserve UNDECIDABLE behavior, keep advisory findings non-gating, avoid encoding a restriction on Council's ability to inspect submissions, include real-primitive and failure testing, and require independent review of the implementation itself.
ISSUED_AT: 2026-09-04T00:22:10.0936100+05:30
```

## CHARTER_VALIDATION

UNVERIFIABLE — ORIGINAL CHARTER NOT DURABLY PRESENT (see CR-001-DEC-1's
record for the full explanation; identical situation, unchanged by
this decision).

## PROVENANCE

- **ORIGINAL_DECISION_ARTIFACT**: council_decision_14_log.txt (session scratchpad, non-versioned OS temp location, confirmed present at time of this commit)
- **DURABLE_REPOSITORY_RECORD**: this file
- **PROVENANCE_STATUS**: Recovered from the original session scratchpad artifact (Tier 2) and committed the same day it was issued — not a retroactive archival, same as `CR-007-DEC-1` through `CR-013-DEC-1`.
- **INDEPENDENCE_STATUS**: UNVERIFIABLE_BY_COMMISSIONER — identical reasoning to every prior decision.
- **DURABILITY**: DURABLE AT ORIGINAL DECISION TIME — committed same-day.
- **ORIGINAL_DECISION_DATE**: 2026-09-04T00:22:10.0936100+05:30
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
