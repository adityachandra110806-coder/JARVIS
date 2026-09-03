# Council Decision Record — JARVIS-A5-CAMPAIGN-CR-009-DEC-1

Committed at decision time, same day, not retroactively archived —
same practice as `CR-007-DEC-1`/`CR-008-DEC-1`.

## Structured summary (derived from the original text below; the original text, not this summary, is authoritative)

- **DECISION_ID**: JARVIS-A5-CAMPAIGN-CR-009-DEC-1
- **Subject**: Disposition of v3's two new minor findings, and whether to authorize implementation
- **Disposition**: Option A — authorize implementation now; both new findings treated as REQUIRED_IMPLEMENTATION_TIME_CORRECTIONS, no v4 design cycle required
- **Charter version/hash**: not restated inside this decision's own text (see CHARTER_VALIDATION below)
- **Scope**: implementation of the reviewed v3 RecoveryAuthorizer wiring, including `core/mission_runner.py`, `core/route_entrypoint.py`, `core/persistent_recovery_authorizer.py`, and relevant tests
- **Evidence references**: `campaigns/A4-recovery-authorizer-persistence/G0-design-route-entrypoint-wiring-v3.md`, its independent review's findings
- **Implementation authorization stated**: YES — first implementation authorization in this design track. Explicitly NOT production commitment or deployment — completed implementation must receive real-primitive testing and a fresh independent code review before that
- **Conditions**: preserve v2/v3's reviewed exception-priority ordering, unconditional guard/blast-radius accounting, lazy construction, bounded jittered retry, non-throwing secondary-failure logging, narrow `RecoveryAuthorizerUnavailable` translation, exit codes 7/8 and their JSON contracts, the import-site comment; correct the `ledger.fail()` scope error and add the missing `sqlite3` import; use monkeypatched connection failure for retry-exhaustion tests, not a real lock; confirm unrelated `OperationalError`s aren't caught; fresh independent implementation review required before production commitment
- **Residual-risk dispositions stated**: both new findings REQUIRED_IMPLEMENTATION_TIME_CORRECTION (not accepted as residual, but not requiring a separate design cycle either — corrected directly in the implementation and its review)

## ORIGINAL_DECISION_ARTIFACT

Recovered verbatim from the session scratchpad file
`council_decision_9_log.txt` (Tier 2 — original session evidence,
committed to this durable record the same day it was issued).

```
DECISION_ID: JARVIS-A5-CAMPAIGN-CR-009-DEC-1
DECISION: A — authorize implementation now, with both new minor findings treated as REQUIRED_IMPLEMENTATION_TIME_CORRECTIONS; no v4 design or separate design-review cycle is required.
IMPLEMENTATION_STATUS: authorized — implementation of the reviewed v3 RecoveryAuthorizer wiring may proceed, including the necessary changes to `core/mission_runner.py`, `core/route_entrypoint.py`, `core/persistent_recovery_authorizer.py`, and relevant tests. This does not authorize production commitment or deployment; the completed implementation must receive real-primitive testing and fresh independent code review.
FINDING_DISPOSITIONS:
  ledger_fail_scope_and_missing_import: REQUIRED_IMPLEMENTATION_TIME_CORRECTION — the implementation and tests must represent the compound masking scenario as involving `ledger.complete()` only, not `ledger.fail()`, because the latter cannot coincide with the gated post-dispatch probe. `core/route_entrypoint.py` must also add the required `sqlite3` import for its narrow translation of `sqlite3.OperationalError` into `RecoveryAuthorizerUnavailable`.
  testing_item_16_methodology: REQUIRED_IMPLEMENTATION_TIME_CORRECTION — retry-exhaustion testing must monkeypatch `sqlite3.connect` to raise `sqlite3.OperationalError` for every bounded attempt, following `tests/test_idempotency.py`'s established convention. It must not depend on holding a real conflicting SQLite lock across the retry window.
V3_RECORD_DISPOSITION: commit as-is — commit the reviewed v3 design and its PASS_WITH_DISCLOSED_GAPS review as immutable historical artifacts. Do not silently amend the reviewed round. This decision records the authoritative corrections that govern implementation and its review.
RATIONALE: V3 genuinely closes both findings that CR-008-DEC-1 classified as safety-relevant or moderate and required to be resolved before implementation: secondary-failure logging cannot propagate any `BaseException`, and cold-open exhaustion is translated at its unique source into a narrow exception with structured JSON and exit code 8, without catching unrelated SQLite failures. The two new findings are materially different. The `ledger.fail()` overstatement is a localized documentation/test-scope error that does not alter the underlying accepted residual, exception-priority mechanism, or production design; the missing import is a mechanical implementation prerequisite. The real-lock suggestion is a test-methodology defect with an unambiguous, repository-established replacement. Neither issue requires design judgment, changes a safety invariant, reopens Findings 1 or 3, or creates an unresolved structured-output path. Requiring v4 and another independent design review would therefore exceed the bar applied in CR-008-DEC-1, whose extra cycle was justified by materially significant, cheaply fixable defects. Preserving v3 and its qualified review as-is also follows CR-008-DEC-1's immutable-record precedent, while the implementation round provides the appropriate place to enforce and independently verify these direct corrections.
AUTHORITY_BASIS: The campaign Authority Matrix reserves qualified-review disposition, residual-risk acceptance, frozen-file scope, and implementation authorization to Council. CR-007-DEC-1 and CR-008-DEC-1 expressly reserved production-file implementation for this separate Council decision. CR-003 through CR-006 establish that implementation authorization may be conditional on real-primitive testing and independent review before production commitment, while CR-008-DEC-1 establishes preservation of reviewed design/review rounds as immutable historical records.
DISSENT: none
CONDITIONS: Implementation must preserve v2/v3's reviewed exception-priority ordering; unconditional guard closure and blast-radius accounting attempts; lazy service-gated authorizer construction; bounded jittered cold-open retry; non-throwing secondary-failure logging; narrow `RecoveryAuthorizerUnavailable` translation; exit codes 7 and 8 and their distinct structured JSON contracts; and the documented private-helper import comment. Test item 15 must exercise only the reachable `ledger.complete()`-plus-probe compound scenario. Test item 16 must use monkeypatched connection failure and verify bounded exhaustion, exit code 8, valid JSON, and absence of an unhandled traceback. Tests must also confirm that unrelated `sqlite3.OperationalError` failures are not caught by the new handler. A fresh independent implementation review must verify the actual code against these conditions and the real call paths. Any safety-relevant masking path, structured-output regression, broad SQLite misclassification, material design divergence, or implementation-review failure returns to Council before production commitment.
ISSUED_AT: 2026-09-03T22:03:23+05:30
```

## CHARTER_VALIDATION

UNVERIFIABLE — ORIGINAL CHARTER NOT DURABLY PRESENT (see CR-001-DEC-1's
record for the full explanation; identical situation, unchanged by
this decision).

## PROVENANCE

- **ORIGINAL_DECISION_ARTIFACT**: council_decision_9_log.txt (session scratchpad, non-versioned OS temp location, confirmed present at time of this commit)
- **DURABLE_REPOSITORY_RECORD**: this file
- **PROVENANCE_STATUS**: Recovered from the original session scratchpad artifact (Tier 2) and committed the same day it was issued — not a retroactive archival, same as `CR-007-DEC-1`/`CR-008-DEC-1`.
- **INDEPENDENCE_STATUS**: UNVERIFIABLE_BY_COMMISSIONER — identical reasoning to every prior decision.
- **DURABILITY**: DURABLE AT ORIGINAL DECISION TIME — committed same-day.
- **ORIGINAL_DECISION_DATE**: 2026-09-03T22:03:23+05:30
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
