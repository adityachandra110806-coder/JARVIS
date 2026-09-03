# Council Decision Record — JARVIS-A5-CAMPAIGN-CR-006-DEC-1

> Archived by a governance-repair operation on 2026-09-03, after a
> forensic reconstruction (same session continuity) found this
> decision existed only as non-durable session-scratchpad evidence and
> a HANDOVER.md quotation. This archival operation preserves the
> recovered decision text; it does not constitute a new Council
> decision and does not independently establish the authenticity or
> independence of the original Council process. See PROVENANCE below.

## Structured summary (derived from the original text below; the original text, not this summary, is authoritative)

- **DECISION_ID**: JARVIS-A5-CAMPAIGN-CR-006-DEC-1
- **Subject**: Scheduler mechanism (v2) and `core/route_entrypoint.py` implementation authorization, sequencing
- **Disposition**: Option A — authorize both, subject to strict scheduler-first sequencing
- **Charter version/hash**: not restated inside this decision's own text (see CHARTER_VALIDATION below)
- **Scope**: scheduler mechanism implementation (`infrastructure/persistent_guards.py`, `core/reconciliation_sweep.py`); `core/route_entrypoint.py` modification, conditional on the scheduler's own implementation review passing first
- **Evidence references**: scheduler v2 design and its independent review, including a negative control reproducing the v1 bypass (per the request packet this decision responded to)
- **Implementation authorization stated**: YES for the scheduler, unconditional (subject to its own real-primitive testing and independent review before production commitment); YES for `core/route_entrypoint.py`, CONDITIONAL on the scheduler implementation review passing first
- **Conditions**: extensive — see full text below (hard-gate-cannot-be-bypassed confirmation, real non-pre-authorized claim discovery, fail-closed under missing/stale/delayed heartbeat, cold-start retry under real contention, existing invariants intact; the route review must additionally cover ClaimReconciled exit-code/JSON behavior and crash-and-resume reconciliation)
- **Residual-risk dispositions stated**: sequential-sweep-timing-degraded-case ACCEPTED_RESIDUAL_RISK; observability-gap ACCEPTED_RESIDUAL_RISK_FOR_CODE_IMPLEMENTATION; audit-wording-nicety ACCEPTED_RESIDUAL_RISK

## ORIGINAL_DECISION_ARTIFACT

Recovered verbatim from the session scratchpad file
`council_decision_6_log.txt` (Tier 2 — original session evidence; the
final, complete occurrence of the decision block within that log,
lines 2983-2995). No separate Tier 1 artifact exists.

```
DECISION_ID: JARVIS-A5-CAMPAIGN-CR-006-DEC-1
DECISION: Option A -- authorize implementation of both the scheduler mechanism and the core/route_entrypoint.py propagation fix, subject to strict scheduler-first sequencing.
SCHEDULER_IMPLEMENTATION_STATUS: authorized -- implement the reviewed v2 mechanism, including the ReconciliationSweepStale hard gate in PersistentRecoveryGuard.begin_attempt(), claim-row-based service discovery, bounded cold-open retry, heartbeat handling, and persistent-failure reporting; actual code requires real-primitive testing and independent review before production commitment.
ROUTE_ENTRYPOINT_MODIFICATION_STATUS: authorized conditionally -- core/route_entrypoint.py may be modified only after the scheduler implementation, including its fail-closed heartbeat gate, has passed real-code testing and independent review; the modification must then implement the already-reviewed guard_provider wiring and structured ClaimReconciled handling and receive its own integrated testing and independent review before production commitment.
GAP_DISPOSITIONS:
  sequential-sweep-timing-degraded-case: ACCEPTED_RESIDUAL_RISK -- conservative-direction availability degradation only; prolonged passes may widen lockout but cannot bypass the stale-heartbeat hard gate or cause unsafe admission. Implementation review must test delayed passes and confirm fail-closed behavior.
  observability-gap: ACCEPTED_RESIDUAL_RISK_FOR_CODE_IMPLEMENTATION -- the reviewed JSON results and consecutive-failure counter are required. Full alerting integration is deferred to deployment/operationalization and must be addressed before any production scheduler deployment is authorized.
  audit-wording-nicety: ACCEPTED_RESIDUAL_RISK -- both records are accurate, reconstruction resolves to DENIED, and the wording difference does not affect admission safety. The two-row interpretation should be documented for auditors.
RATIONALE: CR-005-DEC-1 withheld route-entrypoint authorization because a correct but uninvoked reconcile_service() left crash lockout operationally unbounded. Scheduler v2 now supplies the required production-reachable periodic path and closes both v1 safety findings: the heartbeat condition is enforced after approval as an unbypassable begin_attempt() invariant, and reconciliation scope derives from every real non-terminal claim rather than an incomplete authorization registry. Independent integration tests exercised the real MissionRunner/Runtime sequence, including an always-approving human, a non-pre-authorized approved claim, concurrency and cold-start behavior, and a negative control that reproduced the v1 bypass. The propagation design separately passed real prototype testing and satisfies CR-003-DEC-1 and CR-004-DEC-1. Scheduler-first sequencing ensures PersistentRecoveryGuard cannot become reachable through the real CLI without the hard liveness gate already present. The remaining gaps fail conservatively toward additional lockout or concern operational clarity; unlike the indefinite lockout rejected in CR-001-DEC-1, none widens authorization or permits fail-open admission.
AUTHORITY_BASIS: The campaign Authority Matrix reserves implementation authorization, residual-risk disposition, integration sequencing, and modification of the frozen core/route_entrypoint.py entrypoint to Council. CR-003-DEC-1 and CR-004-DEC-1 expressly reserved the propagation modification for a later Council decision, and CR-005-DEC-1 established the scheduler evidence and bounded-recovery prerequisites now satisfied.
DISSENT: none
CONDITIONS: Implement and independently review the scheduler code first. That review must confirm the hard gate cannot be bypassed by approval, real non-pre-authorized claims are discovered, stale or missing heartbeat always fails closed, delayed sequential passes remain fail-closed, cold-start retry works with real SQLite contention, and existing per-claim ownership and reconciliation invariants remain intact. Only after a passing scheduler implementation review may core/route_entrypoint.py be modified. The integrated route review must cover missing, stale, and fresh heartbeat cases through the real CLI gate sequence; ClaimReconciled exit-code and JSON behavior; crash-and-resume reconciliation; and unchanged existing routes and exit contracts. Any implementation-review failure or material design divergence returns the affected authorization to Council. This decision does not authorize systemd/cron deployment, live-daemon wiring beyond the reviewed entrypoint change, or production operation of the scheduler.
ISSUED_AT: 2026-09-03T15:50:03+05:30
```

## Cross-check against HANDOVER.md's prior quotation (§72.1)

Exact match, verified by direct comparison. No discrepancy found.

## CHARTER_VALIDATION

UNVERIFIABLE — ORIGINAL CHARTER NOT DURABLY PRESENT (see CR-001-DEC-1's
record for the full explanation; identical situation).

## PROVENANCE

- **ORIGINAL_DECISION_ARTIFACT**: council_decision_6_log.txt (session scratchpad, non-versioned OS temp location, confirmed present at time of this archival)
- **DURABLE_REPOSITORY_RECORD**: this file
- **PROVENANCE_STATUS**: Recovered from the original session scratchpad artifact (Tier 2), cross-checked exact-match against HANDOVER.md's quotation.
- **INDEPENDENCE_STATUS**: UNVERIFIABLE_BY_COMMISSIONER — identical reasoning to CR-001-DEC-1.
- **DURABILITY**: RETROACTIVELY ARCHIVED — NOT DURABLE AT ORIGINAL DECISION TIME.
- **ORIGINAL_DECISION_DATE**: 2026-09-03T15:50:03+05:30
- **DURABLE_REPOSITORY_COMMIT_DATE**: see the commit that introduces this file (not backdated)
- **AUTHENTICITY/INDEPENDENCE**: NOT ESTABLISHED BY THIS OPERATION.
