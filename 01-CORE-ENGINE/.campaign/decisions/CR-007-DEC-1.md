# Council Decision Record — JARVIS-A5-CAMPAIGN-CR-007-DEC-1

Unlike `CR-001-DEC-1` through `CR-006-DEC-1`, this record was committed
to the repository at decision time, not retroactively archived after
the fact — closing, going forward, the exact durability gap the
governance-repair operation (`896e3af`, `010d9c0`) existed to fix for
the earlier six. See `PROVENANCE` below for the resulting difference in
status.

## Structured summary (derived from the original text below; the original text, not this summary, is authoritative)

- **DECISION_ID**: JARVIS-A5-CAMPAIGN-CR-007-DEC-1
- **Subject**: Disposition of the FAILED `G0-design-route-entrypoint-wiring.md` (v1) design for wiring `PersistentRecoveryAuthorizer` into `core/route_entrypoint.py`, and scope for a v2 design revision
- **Disposition**: Option A — authorize a v2 design in scope to modify `core/mission_runner.py` to the minimal extent needed to preserve exception priority in `_close_recovery()`
- **Charter version/hash**: not restated inside this decision's own text (see CHARTER_VALIDATION below — same unresolved status as every prior decision in this campaign)
- **Scope**: design and one independent review only, expanded to include `core/mission_runner.py` in addition to `core/route_entrypoint.py` and `core/persistent_recovery_authorizer.py`; no implementation
- **Evidence references**: `campaigns/A4-recovery-authorizer-persistence/G0-design-route-entrypoint-wiring.md` (v1, FAILED), the independent review's findings (reproduced in the request and now durably in `G1-review-route-entrypoint-wiring.md`)
- **Implementation authorization stated**: NO — design and review only; implementation, production commitment, and deployment all explicitly withheld
- **Conditions**: v2 must define deterministic exception priority among an active outer exception, a captured probe failure, `guard.end_attempt()` failure, and `record_recovery()` failure; preserve blast-radius accounting execution on every attempted recovery; retain a distinct exit-code/JSON path when `RecordRecoveryRetryExhausted` is the primary failure; maximize non-masking observability when it is secondary; add bounded jittered retry for SQLite cold-open contention; defer `PersistentRecoveryAuthorizer`/`CampaignStateStore` construction to service-bearing recovery steps only (not unconditional); specify tests forcing every relevant dual-failure pairing through the real `MissionRunner`/entrypoint paths; receive a fresh independent review
- **Residual-risk dispositions stated**: none new — the masking risk identified by the FAIL review is explicitly NOT accepted as residual; it must be designed out or return to Council

## ORIGINAL_DECISION_ARTIFACT

Recovered verbatim from the session scratchpad file
`council_decision_7_log.txt` (Tier 2 — original session evidence,
committed to this durable record on the same day it was issued).

```
DECISION_ID: JARVIS-A5-CAMPAIGN-CR-007-DEC-1
DECISION: Option A — authorize a v2 design that includes the minimal `core/mission_runner.py` change necessary to preserve exception priority.
DESIGN_REVISION_STATUS: authorized — design and one independent review only. The v2 design must cover exception-priority preservation, recovery-step-only lazy construction, bounded retry for concurrent SQLite initialization, structured handling of an otherwise-unmasked `RecordRecoveryRetryExhausted`, and corresponding real-path tests. No implementation, production commitment, or deployment is authorized.
MISSION_RUNNER_MODIFICATION_IN_SCOPE: yes — limited to recovery-accounting closure control flow necessary to ensure that `RecordRecoveryRetryExhausted` cannot replace an already-propagating `SystemHalted`, a captured probe failure, `ClaimReconciled` from `guard.end_attempt()`, or another pre-existing `BaseException`. When no prior exception exists, retry exhaustion must remain a surfaced failure rather than being swallowed.
FAILED_V1_RECORD_DISPOSITION: commit as historical record — commit both the v1 design and its independent FAIL review, clearly labeled FAILED, non-authoritative, and superseded by this decision. The review findings reproduced in the request must be preserved in a dedicated review artifact and linked to this decision; neither artifact may be represented as implementation authority or settled design.
RATIONALE: The source confirms that `_close_recovery()` invokes `record_recovery()` from a `finally`, while the persistent implementation can raise `RecordRecoveryRetryExhausted`. Ordinary exception replacement would therefore defeat the explicit `SystemHalted` propagation discipline in `MissionRunner` and the production-committed `ClaimReconciled` propagation guarantee authorized by CR-006-DEC-1. Option B would alter the already-reviewed Gap E contract—under which retry exhaustion is raised and surfaced—and risks converting accounting uncertainty into a silent or weakly coupled side channel. The control-flow owner is `core/mission_runner.py`; correcting exception priority there is the narrowest coherent design boundary. This follows CR-002-DEC-1's precedent that a failed review returns to Council and does not trigger an automatic incremental patch, while preserving the separate design, review, and implementation gates established by CR-003 through CR-006. The lesser findings must also be folded into v2: SQLite construction requires bounded retry consistent with `_open_campaign_state_with_retry()`, and persistent-authorizer construction must be deferred to service-bearing recovery steps rather than imposed on unrelated steps.
AUTHORITY_BASIS: The campaign Authority Matrix reserves failed-review disposition, frozen-file scope expansion, residual-risk treatment, and implementation authorization to Council. CR-004-DEC-1 explicitly excluded this live wiring, CR-006-DEC-1 protects the existing `ClaimReconciled` propagation contract, and CR-002-DEC-1 establishes Council return following a failed design review.
DISSENT: none — the exact exception-preservation mechanism and secondary-error observability remain engineering questions for v2 design and independent review, not matters decided here.
CONDITIONS: The v2 design must define deterministic priority among active outer exceptions, captured probe failures, `guard.end_attempt()` failures, and `record_recovery()` failures; preserve execution of blast-radius accounting on every attempted recovery; retain a distinct structured exit-code/JSON path when `RecordRecoveryRetryExhausted` is the primary failure; provide the strongest practical non-masking observability when it is secondary; use bounded jittered retry for SQLite cold-open contention; construct persistence only for service-bearing recovery steps; and specify tests forcing every relevant dual-failure pairing through the real `MissionRunner` and entrypoint paths. It must receive a fresh independent review. Any FAIL or material scope divergence returns to Council. Changes to `core/mission_runner.py`, `core/route_entrypoint.py`, or any other production file require a separate later Council implementation authorization.
ISSUED_AT: 2026-09-03T19:45:40+05:30
```

## CHARTER_VALIDATION

UNVERIFIABLE — ORIGINAL CHARTER NOT DURABLY PRESENT (see CR-001-DEC-1's
record for the full explanation; identical situation, unchanged by
this decision).

## PROVENANCE

- **ORIGINAL_DECISION_ARTIFACT**: council_decision_7_log.txt (session scratchpad, non-versioned OS temp location, confirmed present at time of this commit)
- **DURABLE_REPOSITORY_RECORD**: this file
- **PROVENANCE_STATUS**: Recovered from the original session scratchpad artifact (Tier 2) and committed the same day it was issued — **not a retroactive archival**. This is the first decision in this campaign for which the durable record was created at decision time rather than reconstructed afterward.
- **INDEPENDENCE_STATUS**: UNVERIFIABLE_BY_COMMISSIONER — identical reasoning to every prior decision: the same Claude continuity that authored the evidence packet this decision responded to also requested and interpreted the response. Being committed promptly does not change this.
- **DURABILITY**: DURABLE AT ORIGINAL DECISION TIME — committed same-day, not retroactively archived. This is the one field that differs in substance from CR-001 through CR-006.
- **ORIGINAL_DECISION_DATE**: 2026-09-03T19:45:40+05:30
- **DURABLE_REPOSITORY_COMMIT_DATE**: see the commit that introduces this file (not backdated; issued and committed the same session)
- **AUTHENTICITY/INDEPENDENCE**: NOT ESTABLISHED BY THIS OPERATION — prompt commitment closes the durability gap, not the independence/authenticity gap, which remains open for every decision in this campaign including this one.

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
