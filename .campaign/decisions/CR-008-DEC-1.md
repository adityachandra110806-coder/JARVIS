# Council Decision Record — JARVIS-A5-CAMPAIGN-CR-008-DEC-1

Committed at decision time, same day, not retroactively archived —
same practice as `CR-007-DEC-1`.

## Structured summary (derived from the original text below; the original text, not this summary, is authoritative)

- **DECISION_ID**: JARVIS-A5-CAMPAIGN-CR-008-DEC-1
- **Subject**: Disposition of the `G0-design-route-entrypoint-wiring-v2.md` review's five findings (PASS_WITH_DISCLOSED_GAPS), and whether to authorize implementation
- **Disposition**: Option B — require a v3 design revision closing Findings 1 and 3, followed by fresh independent review, before implementation authorization
- **Charter version/hash**: not restated inside this decision's own text (see CHARTER_VALIDATION below)
- **Scope**: design and one further independent review only; no implementation, production commitment, or deployment authorized
- **Evidence references**: `campaigns/A4-recovery-authorizer-persistence/G0-design-route-entrypoint-wiring-v2.md`, `G1-review-route-entrypoint-wiring-v2.md`
- **Implementation authorization stated**: NO — explicitly withheld; a passing v3 review still requires a separate, later Council implementation-authorization decision
- **Conditions**: v3 must preserve v2's verified priority ordering, unconditional guard/blast-radius accounting, lazy service-gated construction, and bounded jittered retry; must make secondary-failure logging non-throwing (Finding 1); define structured handling for cold-open retry exhaustion (Finding 3); correct and disclose the compound probe-versus-ledger masking state (Finding 2, no code change required); incorporate the two missing test cases (Finding 4); document the private-import coupling (Finding 5); receive a fresh independent review
- **Residual-risk dispositions stated**: Finding 2 (probe-vs-ledger masking) ACCEPTED_RESIDUAL_RISK, pre-existing, conservative-direction; Finding 5 (underscore import) ACCEPTED; Findings 1 and 3 explicitly NOT accepted as residual — REQUIRED_CLOSURE_IN_V3

## ORIGINAL_DECISION_ARTIFACT

Recovered verbatim from the session scratchpad file
`council_decision_8_log_v5.txt` (Tier 2 — original session evidence,
committed to this durable record the same day it was issued). Note:
four prior delivery attempts for this same request failed due to
Codex backend/authentication issues unrelated to this decision's
content (see HANDOVER §78-79 for the full account) — this is the one
successful response, unmodified.

```
DECISION_ID: JARVIS-A5-CAMPAIGN-CR-008-DEC-1
DECISION: B — require a v3 design revision closing Findings 1 and 3, followed by fresh independent review, before implementation authorization.
IMPLEMENTATION_STATUS: not authorized — no production-file modification, implementation, or deployment is authorized. Authorization is limited to preparing v3 and independently reviewing it.
FINDING_DISPOSITIONS:
  finding_1_stderr_write_failure: REQUIRED_CLOSURE_IN_V3 — best-effort secondary-failure logging must be incapable of propagating any BaseException. The revised design and tests must demonstrate that stderr failure cannot replace SystemHalted, ClaimReconciled, a captured probe failure, or another active exception.
  finding_2_probe_vs_ledger_masking: ACCEPTED_RESIDUAL_RISK — pre-existing, not introduced by this wiring, and presently conservative-direction because the probe's propagating exception is SystemHalted. V3 must correct the mutually-exclusive-state claim and explicitly disclose the reachable probe-versus-ledger masking behavior and its exception-taxonomy dependency. No code change is required within this authorization.
  finding_3_sqlite_retry_exhaustion: REQUIRED_CLOSURE_IN_V3 — bounded retry alone does not satisfy the entrypoint's structured-output contract. V3 must define a narrow structured JSON/exit path for CampaignStateStore cold-open retry exhaustion without broadly misclassifying unrelated sqlite3.OperationalError failures.
  finding_4_testing_gaps: REQUIRED_IN_V3_TEST_PLAN — add tests forcing stderr logging failure while a primary exception is propagating and the compound active ledger/audit exception plus captured probe-failure scenario. The implementation round must execute these against the real MissionRunner/entrypoint paths.
  finding_5_underscore_import: ACCEPTED — mechanically verified safe and preferable to duplicating retry logic. V3 and the eventual implementation must retain a one-line import-site comment documenting the intentional private cross-module dependency.
V2_RECORD_DISPOSITION: commit as-is — preserve the v2 design and its PASS_WITH_DISCLOSED_GAPS review as immutable historical artifacts. Do not silently amend the reviewed round; place all corrections and superseding design claims in separately identified v3 design and review artifacts.
RATIONALE: V2 establishes that its central priority-ordering mechanism is sound and preserves ordinary ClaimReconciled propagation, but it does not yet meet the campaign's implementation-authorization bar. Finding 1 recreates the exact exception-masking class this revision was commissioned to eliminate, through a newly introduced path whose fix is trivial and has no meaningful tradeoff. Finding 3 leaves a previously identified entrypoint contract violation reachable after retry exhaustion; reduced probability is not closure, and this is not analogous to a fundamental conservative-direction residual such as Gap E. Authorizing implementation-time departures would make the reviewed design materially incomplete precisely at two known, cheaply fixable boundaries. Requiring v3 preserves the design-review-implementation separation established by CR-002-DEC-1 and reaffirmed through CR-007-DEC-1. Finding 2 is different: it is pre-existing, currently prioritizes the kill-switch signal, and does not justify expanding this revision into broader MissionRunner exception-policy redesign, but it must be stated accurately. Findings 4 and 5 are appropriately resolved through test-plan completion and documented coupling.
AUTHORITY_BASIS: The campaign Authority Matrix reserves failed or qualified-review disposition, residual-risk acceptance, frozen-file scope, and implementation authorization to Council. CR-002-DEC-1 establishes return to design and independent review where material findings remain; CR-004 through CR-006 preserve separate design, implementation, and production-commitment gates; and CR-007-DEC-1 expressly reserved all production changes for this later Council decision.
DISSENT: none
CONDITIONS: V3 must preserve v2's verified priority ordering, unconditional attempts of guard closure and blast-radius accounting, lazy service-gated construction, bounded jittered cold-open retry, and distinct structured handling of primary RecordRecoveryRetryExhausted. It must additionally make secondary-failure logging non-throwing, define structured handling for cold-open retry exhaustion, correct and disclose the compound probe-versus-ledger state, incorporate both missing tests, and document the private helper import. A fresh independent review must verify these points against the real call paths. Any FAIL, remaining safety-relevant masking path, unresolved structured-output violation, or material scope divergence returns to Council. A passing v3 review still requires a separate Council implementation-authorization decision.
ISSUED_AT: 2026-09-03T21:48:22+05:30
```

## CHARTER_VALIDATION

UNVERIFIABLE — ORIGINAL CHARTER NOT DURABLY PRESENT (see CR-001-DEC-1's
record for the full explanation; identical situation, unchanged by
this decision).

## PROVENANCE

- **ORIGINAL_DECISION_ARTIFACT**: council_decision_8_log_v5.txt (session scratchpad, non-versioned OS temp location, confirmed present at time of this commit)
- **DURABLE_REPOSITORY_RECORD**: this file
- **PROVENANCE_STATUS**: Recovered from the original session scratchpad artifact (Tier 2) and committed the same day it was issued — not a retroactive archival, same as `CR-007-DEC-1`.
- **INDEPENDENCE_STATUS**: UNVERIFIABLE_BY_COMMISSIONER — identical reasoning to every prior decision.
- **DURABILITY**: DURABLE AT ORIGINAL DECISION TIME — committed same-day.
- **ORIGINAL_DECISION_DATE**: 2026-09-03T21:48:22+05:30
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
