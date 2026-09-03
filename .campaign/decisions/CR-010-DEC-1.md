# Council Decision Record — JARVIS-A5-CAMPAIGN-CR-010-DEC-1

Committed at decision time, same day, not retroactively archived —
same practice as `CR-007-DEC-1` through `CR-009-DEC-1`.

## Structured summary (derived from the original text below; the original text, not this summary, is authoritative)

- **DECISION_ID**: JARVIS-A5-CAMPAIGN-CR-010-DEC-1
- **Subject**: Disposition of the implementation review's one safety-relevant-but-narrow finding and its same-day fix; whether production commitment can now be declared
- **Disposition**: Option B — require a fresh, delta-focused independent review of the fix commit (`093c8c9`) before production commitment; no further design cycle required
- **Charter version/hash**: not restated inside this decision's own text (see CHARTER_VALIDATION below)
- **Scope**: one further independent review, of the `917e3c6..093c8c9` delta specifically; no new implementation
- **Evidence references**: `campaigns/A4-recovery-authorizer-persistence/G1-review-authorizer-wiring-implementation.md`, commits `917e3c6`, `093c8c9`
- **Implementation authorization stated**: N/A — no new implementation; production commitment explicitly withheld pending the delta review
- **Conditions**: the fresh reviewer must inspect the `917e3c6..093c8c9` delta specifically, verify `guard_exc` still wins while `record_exc` is observably logged in the no-prior-failure both-fail case, confirm the logging helper remains incapable of masking the primary exception, run the targeted regression test and a green full suite, and confirm no unrelated production scope changed
- **Residual-risk dispositions stated**: `CampaignStateStore` connection lifetime — ACCEPTED_NON_BLOCKING_OBSERVATION, consistent with the sibling `PersistentRecoveryGuard` leg's already-accepted pattern; the sibling leg's own cold-open handling — OUT_OF_SCOPE_UNCHANGED, no action required

## ORIGINAL_DECISION_ARTIFACT

Recovered verbatim from the session scratchpad file
`council_decision_10_log.txt` (Tier 2 — original session evidence,
committed to this durable record the same day it was issued).

```
DECISION_ID: JARVIS-A5-CAMPAIGN-CR-010-DEC-1
DECISION: B — require a fresh independent, delta-focused review of commit `093c8c9` before declaring production commitment; no further design cycle is required.
PRODUCTION_COMMITMENT_STATUS: not yet committed — pending successful independent review of the fix and its regression coverage.
FIX_DISPOSITION: requires further review — the fix appears technically correct, narrowly scoped, and fully tested, but it modifies the exception-priority/observability logic after the independent reviewer examined commit `917e3c6`.
MINOR_OBSERVATIONS_DISPOSITION: `CampaignStateStore` connection lifetime is ACCEPTED_NON_BLOCKING_OBSERVATION for this gate, consistent with the already-accepted sibling `PersistentRecoveryGuard` pattern; explicit lifecycle hardening may be tracked separately. The sibling leg's cold-open handling is OUT_OF_SCOPE_UNCHANGED and requires no action under this decision.
RATIONALE: CR-009-DEC-1 required fresh independent review of the actual completed implementation before production commitment and expressly returned any safety-relevant masking path to Council. The review satisfied that requirement for commit `917e3c6` but discovered a real observability defect in the exact exception-handling mechanism under review. Commit `093c8c9` plausibly closes it without changing exception precedence or authorization behavior: it logs the pre-empted `record_exc`, retains `guard_exc` as the propagated exception, adds a falsifiable `capsys` assertion, and leaves the full suite green. Nevertheless, this post-review production-code delta has not received the independent scrutiny required for the final production state. CR-009's implementation-time-correction precedent does not remove that requirement because those earlier corrections were subsequently examined by the implementation reviewer; this fix was made afterward. A focused review is proportionate and preserves the campaign's separation between implementation, independent verification, and production commitment.
AUTHORITY_BASIS: The campaign Authority Matrix reserves qualified-review disposition, safety-relevant masking-path disposition, frozen production-file scope, and production commitment to Council. CR-003 through CR-006 established independent review as a precondition to production commitment, and CR-009-DEC-1 explicitly requires this finding to return to Council.
DISSENT: none
CONDITIONS: A fresh independent reviewer must inspect the `917e3c6..093c8c9` production-and-test delta, verify that `guard_exc` still wins while `record_exc` is observably logged in the no-prior-failure both-fail case, confirm the logging helper remains incapable of masking the primary exception, run the targeted regression test and a green full suite, and confirm no unrelated production scope changed. A passing review satisfying these conditions may return for production-commitment declaration; deployment or scheduling remains separately unauthorized and out of scope.
ISSUED_AT: 2026-09-03T22:52:02.1669454+05:30
```

## CHARTER_VALIDATION

UNVERIFIABLE — ORIGINAL CHARTER NOT DURABLY PRESENT (see CR-001-DEC-1's
record for the full explanation; identical situation, unchanged by
this decision).

## PROVENANCE

- **ORIGINAL_DECISION_ARTIFACT**: council_decision_10_log.txt (session scratchpad, non-versioned OS temp location, confirmed present at time of this commit)
- **DURABLE_REPOSITORY_RECORD**: this file
- **PROVENANCE_STATUS**: Recovered from the original session scratchpad artifact (Tier 2) and committed the same day it was issued — not a retroactive archival, same as `CR-007-DEC-1` through `CR-009-DEC-1`.
- **INDEPENDENCE_STATUS**: UNVERIFIABLE_BY_COMMISSIONER — identical reasoning to every prior decision.
- **DURABILITY**: DURABLE AT ORIGINAL DECISION TIME — committed same-day.
- **ORIGINAL_DECISION_DATE**: 2026-09-03T22:52:02.1669454+05:30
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
