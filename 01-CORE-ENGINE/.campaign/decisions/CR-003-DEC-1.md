# Council Decision Record — JARVIS-A5-CAMPAIGN-CR-003-DEC-1

> Archived by a governance-repair operation on 2026-09-03, after a
> forensic reconstruction (same session continuity) found this
> decision existed only as non-durable session-scratchpad evidence and
> a HANDOVER.md quotation. This archival operation preserves the
> recovered decision text; it does not constitute a new Council
> decision and does not independently establish the authenticity or
> independence of the original Council process. See PROVENANCE below.

## Structured summary (derived from the original text below; the original text, not this summary, is authoritative)

- **DECISION_ID**: JARVIS-A5-CAMPAIGN-CR-003-DEC-1
- **Subject**: G-STRUCT-1 closure disposition (v7/v8 redesign evidence) and Decision D implementation authorization
- **Disposition**: Option D — G-STRUCT-1 CLOSED; Decision D conditionally authorized for implementation
- **Charter version/hash**: not restated inside this decision's own text (see CHARTER_VALIDATION below)
- **Scope**: RecoveryGuard leg implementation authorization, explicitly excluding `core/route_entrypoint.py` wiring until a separate gap closes
- **Evidence references**: v7/v8 design and independent review evidence (per the request packet this decision responded to)
- **Implementation authorization stated**: YES, conditional — "implementation may proceed, but PersistentRecoveryGuard must not be wired into the real CLI entrypoint until G-ROUTEENTRYPOINT-PROPAGATION-1 is CLOSED"
- **Conditions**: real-primitive testing and independent review of the actual implementation before production commitment; route_entrypoint.py integration must add structured ClaimReconciled handling and independently verified evidence
- **Residual-risk dispositions stated**: G-ENDATTEMPT-BOOKKEEPING-LEAK-1 ACCEPTED_RESIDUAL_RISK; G-ROUTEENTRYPOINT-PROPAGATION-1 OPEN (explicitly not closed)

## ORIGINAL_DECISION_ARTIFACT

Recovered verbatim from the session scratchpad file
`council_decision_3_log.txt` (Tier 2 — original session evidence; the
final, complete occurrence of the decision block within that log,
lines 1972-1982). No separate Tier 1 artifact exists.

```
DECISION_ID: JARVIS-A5-CAMPAIGN-CR-003-DEC-1
DECISION: Option D — G-STRUCT-1 is CLOSED; accept the bookkeeping-leak gap as residual risk, retain the route-entrypoint propagation gap as OPEN, and conditionally authorize Decision D for implementation.
GAP_DISPOSITIONS:
  G-ENDATTEMPT-BOOKKEEPING-LEAK-1: ACCEPTED_RESIDUAL_RISK
  G-ROUTEENTRYPOINT-PROPAGATION-1: OPEN
RATIONALE: The v7/v8 evidence independently validates the durable per-claim identity architecture, ownership-conditional mutation and release, all named crash boundaries, and closure of the prior silent-divergence defect without regression. This satisfies CR-002-DEC-1 and closes G-STRUCT-1. The bookkeeping leak requires an anomalous bookkeeping failure, fails conservatively toward bounded lockout, and does not permit double admission or silent state divergence; accepting it is consistent with CR-001-DEC-1 precedent. The route-entrypoint gap cannot truthfully be marked CLOSED because the required handler does not exist. It is currently dormant and therefore does not block implementation of the mechanism, but it must remain OPEN until the handler is implemented and independently verified.
DECISION_D_STATUS: conditionally authorized — implementation may proceed, but PersistentRecoveryGuard must not be wired into the real CLI entrypoint until G-ROUTEENTRYPOINT-PROPAGATION-1 is CLOSED.
AUTHORITY_BASIS: The campaign Authority Matrix assigns Council responsibility and accountability for dispositioning gaps at a blocking gate and authorizing Decision D implementation; CR-001-DEC-1 and CR-002-DEC-1 establish the applicable precedent and conditions.
DISSENT: none
CONDITIONS: Implementation remains a separately commissioned activity and must receive real-primitive testing and independent review before production commitment. Any route_entrypoint.py integration must first add structured ClaimReconciled handling that preserves the documented JSON-output contract, test the real CLI propagation path, and return evidence sufficient to change G-ROUTEENTRYPOINT-PROPAGATION-1 from OPEN to CLOSED. Implementation must preserve the reviewed per-claim identity and ownership-conditional invariants.
ISSUED_AT: 2026-09-03T10:59:07+05:30
```

## Cross-check against HANDOVER.md's prior quotation (§57.4)

Exact match, verified by direct comparison. No discrepancy found.

## CHARTER_VALIDATION

UNVERIFIABLE — ORIGINAL CHARTER NOT DURABLY PRESENT (see CR-001-DEC-1's
record for the full explanation; identical situation).

## PROVENANCE

- **ORIGINAL_DECISION_ARTIFACT**: council_decision_3_log.txt (session scratchpad, non-versioned OS temp location, confirmed present at time of this archival)
- **DURABLE_REPOSITORY_RECORD**: this file
- **PROVENANCE_STATUS**: Recovered from the original session scratchpad artifact (Tier 2), cross-checked exact-match against HANDOVER.md's quotation.
- **INDEPENDENCE_STATUS**: UNVERIFIABLE_BY_COMMISSIONER — identical reasoning to CR-001-DEC-1.
- **DURABILITY**: RETROACTIVELY ARCHIVED — NOT DURABLE AT ORIGINAL DECISION TIME.
- **ORIGINAL_DECISION_DATE**: 2026-09-03T10:59:07+05:30
- **DURABLE_REPOSITORY_COMMIT_DATE**: see the commit that introduces this file (not backdated)
- **AUTHENTICITY/INDEPENDENCE**: NOT ESTABLISHED BY THIS OPERATION.
