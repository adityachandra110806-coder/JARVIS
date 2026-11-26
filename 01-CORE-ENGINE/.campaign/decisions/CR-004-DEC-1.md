# Council Decision Record — JARVIS-A5-CAMPAIGN-CR-004-DEC-1

> Archived by a governance-repair operation on 2026-09-03, after a
> forensic reconstruction (same session continuity) found this
> decision existed only as non-durable session-scratchpad evidence and
> a HANDOVER.md quotation. This archival operation preserves the
> recovered decision text; it does not constitute a new Council
> decision and does not independently establish the authenticity or
> independence of the original Council process. See PROVENANCE below.

## Structured summary (derived from the original text below; the original text, not this summary, is authoritative)

- **DECISION_ID**: JARVIS-A5-CAMPAIGN-CR-004-DEC-1
- **Subject**: Gap E disposition (RecoveryAuthorizer/BlastRadius leg) and prioritization of next work
- **Disposition**: Option C — proceed with both workstreams (RecoveryAuthorizer implementation authorized; route-entrypoint propagation design/review may proceed in parallel, modification separately gated)
- **Charter version/hash**: not restated inside this decision's own text (see CHARTER_VALIDATION below)
- **Scope**: RecoveryAuthorizer/BlastRadius leg implementation authorization; route-entrypoint propagation design/review only (explicitly not modification)
- **Evidence references**: RecoveryAuthorizer/BlastRadius leg history (Gap A, Gap B); RecoveryGuard leg's post-CR-003 status (per the request packet this decision responded to)
- **Implementation authorization stated**: YES for RecoveryAuthorizer/BlastRadius leg, standalone; explicitly NOT for wiring either leg into the live daemon or modifying any of the five named frozen files
- **Conditions**: bounded CAS retry with jitter/backoff, document no-cross-thread-sharing constraint, test Gap E under real contention, independent review of actual implementation plus green full suite before production commitment
- **Residual-risk dispositions stated**: Gap E ACCEPTED_RESIDUAL_RISK

## ORIGINAL_DECISION_ARTIFACT

Recovered verbatim from the session scratchpad file
`council_decision_4_log.txt` (Tier 2 — original session evidence; the
final, complete occurrence of the decision block within that log,
lines 2510-2518). No separate Tier 1 artifact exists.

```
DECISION_ID: JARVIS-A5-CAMPAIGN-CR-004-DEC-1
DECISION: Option C — proceed with both workstreams. Disposition Gap E and authorize standalone implementation of the RecoveryAuthorizer/BlastRadius leg as the priority implementation track; route-entrypoint propagation design and review may proceed in parallel, but modification of `core/route_entrypoint.py` requires a separate Council request after that design exists.
GAP_E_DISPOSITION: ACCEPTED_RESIDUAL_RISK
RATIONALE: Gap E increases the probability of bounded retry exhaustion under extreme shared SQLite contention but does not widen the authorization boundary; pre-dispatch failures remain fail-closed, and the post-dispatch exception path is pre-existing rather than introduced by this design. This matches the conservative-direction, availability-only risk accepted for G-CAS-CAPACITY in CR-001-DEC-1. Gap A and Gap B are independently closed, so Gap E need not block implementation, provided its retry/backoff obligation is implemented and tested. In parallel, allowing design and review of G-ROUTEENTRYPOINT-PROPAGATION-1 avoids leaving the production-committed RecoveryGuard mechanism indefinitely unreachable. Actual modification of the frozen entrypoint is premature without a reviewed design and must remain separately governed.
NEXT_WORK_AUTHORIZED: Authorized: implement the reviewed `G0-design-v6.md` RecoveryAuthorizer/BlastRadius mechanism as standalone production code with real-primitive tests; develop and independently review a design for structured `ClaimReconciled` propagation through the real CLI path. Not authorized: wiring either persistence leg into the live daemon; modifying `core/route_entrypoint.py`, `core/bootstrap.py`, `core/mission_runner.py`, `core/recovery_authorization.py`, or `core/campaign_state.py`; treating G-ROUTEENTRYPOINT-PROPAGATION-1 as closed; or committing route-entrypoint integration without a subsequent Council decision.
AUTHORITY_BASIS: The campaign Authority Matrix assigns Council responsibility and accountability for gap disposition, implementation authorization, and prioritization. CR-001-DEC-1 establishes the applicable conservative-direction residual-risk precedent, while CR-002-DEC-1 and CR-003-DEC-1 establish separate design, implementation, independent-review, and frozen-entrypoint gates.
DISSENT: none
CONDITIONS: RecoveryAuthorizer/BlastRadius implementation must preserve the reviewed v6 mechanism, use a generously bounded CAS retry policy with jitter/backoff sized for `authorize()` read contention, document the existing no-cross-thread-instance-sharing constraint, test Gap E with real SQLite contention, and receive independent review of the actual implementation plus a green full suite before production commitment. Route-entrypoint work is limited to design, real-path test planning or scratch validation, and independent review until a separate Council request authorizes modification. That future request must demonstrate structured `ClaimReconciled` handling, preservation of the documented JSON-output contract, real CLI propagation testing, and a credible basis for closing G-ROUTEENTRYPOINT-PROPAGATION-1.
ISSUED_AT: 2026-09-03T12:17:03+05:30
```

## Cross-check against HANDOVER.md's prior quotation (§60.1)

Exact match, verified by direct comparison. No discrepancy found.

## CHARTER_VALIDATION

UNVERIFIABLE — ORIGINAL CHARTER NOT DURABLY PRESENT (see CR-001-DEC-1's
record for the full explanation; identical situation).

## PROVENANCE

- **ORIGINAL_DECISION_ARTIFACT**: council_decision_4_log.txt (session scratchpad, non-versioned OS temp location, confirmed present at time of this archival)
- **DURABLE_REPOSITORY_RECORD**: this file
- **PROVENANCE_STATUS**: Recovered from the original session scratchpad artifact (Tier 2), cross-checked exact-match against HANDOVER.md's quotation.
- **INDEPENDENCE_STATUS**: UNVERIFIABLE_BY_COMMISSIONER — identical reasoning to CR-001-DEC-1.
- **DURABILITY**: RETROACTIVELY ARCHIVED — NOT DURABLE AT ORIGINAL DECISION TIME.
- **ORIGINAL_DECISION_DATE**: 2026-09-03T12:17:03+05:30
- **DURABLE_REPOSITORY_COMMIT_DATE**: see the commit that introduces this file (not backdated)
- **AUTHENTICITY/INDEPENDENCE**: NOT ESTABLISHED BY THIS OPERATION.
