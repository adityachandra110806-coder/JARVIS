# Council Decision Record — JARVIS-A5-CAMPAIGN-CR-005-DEC-1

> Archived by a governance-repair operation on 2026-09-03, after a
> forensic reconstruction (same session continuity) found this
> decision existed only as non-durable session-scratchpad evidence and
> a HANDOVER.md quotation. This archival operation preserves the
> recovered decision text; it does not constitute a new Council
> decision and does not independently establish the authenticity or
> independence of the original Council process. See PROVENANCE below.

## Structured summary (derived from the original text below; the original text, not this summary, is authoritative)

- **DECISION_ID**: JARVIS-A5-CAMPAIGN-CR-005-DEC-1
- **Subject**: `core/route_entrypoint.py` modification authorization, given a reviewed propagation design but no production reconciliation scheduler
- **Disposition**: Option B — require a production-reachable `reconcile_service()` scheduler design and independent review BEFORE authorizing `core/route_entrypoint.py` modification
- **Charter version/hash**: not restated inside this decision's own text (see CHARTER_VALIDATION below)
- **Scope**: `core/route_entrypoint.py` modification authorization (withheld); scheduler design/review (authorized)
- **Evidence references**: route_entrypoint.py propagation design and its independent review; the disclosed finding that `reconcile_service()` has no production caller (per the request packet this decision responded to)
- **Implementation authorization stated**: NOT authorized — `core/route_entrypoint.py` modification explicitly withheld pending a scheduler design + review + separate Council authorization
- **Conditions**: scheduler design must establish a finite recovery bound, preserve fail-closed/per-claim invariants, address claimant/reconciler and concurrent-admission races, define retry/failure/observability/restart behavior, and specify integration sequencing so the guard cannot become reachable before its reconciliation path
- **Residual-risk dispositions stated**: SCHEDULER_GAP_DISPOSITION: REQUIRES_DESIGN_FIRST (i.e., explicitly NOT accepted as residual)

## ORIGINAL_DECISION_ARTIFACT

Recovered verbatim from the session scratchpad file
`council_decision_5_log.txt` (Tier 2 — original session evidence; the
final, complete occurrence of the decision block within that log,
lines 19626-19634). No separate Tier 1 artifact exists. Note: this
particular request's evidence packet caused the responding Council
process to itself quote CR-001/CR-002/CR-003 text at earlier points in
the same log file (as context it read) — the extraction above is
specifically the terminal, self-contained decision block, not any of
those earlier in-context quotations.

```
DECISION_ID: JARVIS-A5-CAMPAIGN-CR-005-DEC-1
DECISION: Option B — require a production-reachable `reconcile_service()` scheduler design and independent review before authorizing modification of `core/route_entrypoint.py`.
RATIONALE: The reviewed propagation design satisfies CR-003-DEC-1 and CR-004-DEC-1's evidentiary bar and credibly solves `G-ROUTEENTRYPOINT-PROPAGATION-1`. However, enabling `PersistentRecoveryGuard` without any production reconciliation caller would introduce an unbounded-in-practice crash lockout. CR-001-DEC-1 expressly held that an indefinite operational lockout without reconciliation is unacceptable even when conservative-direction, and CR-002-DEC-1 required every acquired lease to have a demonstrable release or bounded recovery path. The existence of a correct but never-invoked reconciliation function does not satisfy that precedent. Unlike the bounded availability risks previously accepted under `G-CAS-CAPACITY`, `G-ENDATTEMPT-BOOKKEEPING-LEAK-1`, and Gap E, this gap presently has no operational bound. The propagation design remains accepted evidence; authorization is withheld solely because its activation would expose the newly established scheduler gap.
ROUTE_ENTRYPOINT_MODIFICATION_STATUS: not authorized -- pending a designed and independently reviewed production invocation path for `reconcile_service()`, followed by a separate Council authorization request
SCHEDULER_GAP_DISPOSITION: REQUIRES_DESIGN_FIRST
AUTHORITY_BASIS: The campaign Authority Matrix assigns Council responsibility for gap disposition, integration authorization, and changes to the frozen entrypoint. CR-003-DEC-1 and CR-004-DEC-1 explicitly reserved `core/route_entrypoint.py` modification for this separate Council decision, while CR-001-DEC-1 and CR-002-DEC-1 establish the controlling bounded-recovery requirement.
DISSENT: none
CONDITIONS: Authorized next work is limited to designing and independently reviewing an automatic, production-reachable reconciliation path, such as a periodic sweep or a correctly ordered lazy admission trigger. The design must establish a finite recovery bound; preserve fail-closed admission and per-claim ownership invariants; address claimant/reconciler and concurrent-admission races; define retry, failure, observability, and restart behavior; and specify integration sequencing so `PersistentRecoveryGuard` cannot become reachable from the real CLI before, or independently of, its reconciliation path. Review must use real persistence and crash-and-resume testing. No modification of `core/route_entrypoint.py`, scheduler implementation, live-daemon wiring, or closure of `G-ROUTEENTRYPOINT-PROPAGATION-1` is authorized by this decision. The accepted dispositions of `G-ENDATTEMPT-BOOKKEEPING-LEAK-1` and Gap E remain unchanged.
ISSUED_AT: 2026-09-03T15:20:03+05:30
```

## Cross-check against HANDOVER.md's prior quotation (§67.1)

Exact match, verified by direct comparison. No discrepancy found.

## CHARTER_VALIDATION

UNVERIFIABLE — ORIGINAL CHARTER NOT DURABLY PRESENT (see CR-001-DEC-1's
record for the full explanation; identical situation).

## PROVENANCE

- **ORIGINAL_DECISION_ARTIFACT**: council_decision_5_log.txt (session scratchpad, non-versioned OS temp location, confirmed present at time of this archival)
- **DURABLE_REPOSITORY_RECORD**: this file
- **PROVENANCE_STATUS**: Recovered from the original session scratchpad artifact (Tier 2), cross-checked exact-match against HANDOVER.md's quotation.
- **INDEPENDENCE_STATUS**: UNVERIFIABLE_BY_COMMISSIONER — identical reasoning to CR-001-DEC-1.
- **DURABILITY**: RETROACTIVELY ARCHIVED — NOT DURABLE AT ORIGINAL DECISION TIME.
- **ORIGINAL_DECISION_DATE**: 2026-09-03T15:20:03+05:30
- **DURABLE_REPOSITORY_COMMIT_DATE**: see the commit that introduces this file (not backdated)
- **AUTHENTICITY/INDEPENDENCE**: NOT ESTABLISHED BY THIS OPERATION.
