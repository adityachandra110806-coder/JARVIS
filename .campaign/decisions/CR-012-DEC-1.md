# Council Decision Record — JARVIS-A5-CAMPAIGN-CR-012-DEC-1

Committed at decision time, same day, not retroactively archived —
same practice as `CR-007-DEC-1` through `CR-011-DEC-1`.

## Structured summary (derived from the original text below; the original text, not this summary, is authoritative)

- **DECISION_ID**: JARVIS-A5-CAMPAIGN-CR-012-DEC-1
- **Subject**: Retroactive disposition of HARDWARE_RUNBOOK.md Stage 9b (deployment/scheduling documentation committed without a preceding Council request, per direct human-operator instruction), plus a going-forward campaign-process rule
- **Disposition**: Option C combined with Option B — accept the candid retroactive process record; require three named technical corrections; retain Council-first review for deployment/scheduling documentation going forward, subject to explicit human-operator override
- **Charter version/hash**: not restated inside this decision's own text (see CHARTER_VALIDATION below)
- **Scope**: documentation corrections only (HARDWARE_RUNBOOK.md, HANDOVER.md); no production code, no frozen file, no real-host deployment or activation authorized
- **Evidence references**: `HARDWARE_RUNBOOK.md` Stage 9b (as committed in `624cf53`), `HANDOVER.md` §83, `core/reconciliation_sweep.py`, `infrastructure/persistent_guards.py`
- **Implementation authorization stated**: the three named corrections authorized as a narrowly bounded documentation repair under this decision, no new request required if they don't alter production code or broaden operational scope; no real-host deployment or activation authorized
- **Conditions**: correct the HALT-sequencing claim (move first-successful-sweep verification into the arming sequence, after HALT removal, before daemon start); remove the inaccurate `Persistent=true` catch-up claim for a monotonic-only timer; remove or accurately qualify the `RandomizedDelaySec` "exact 3x margin" claim; correct corresponding HANDOVER §83 assertions; verify the corrected sequence on a real Ubuntu/systemd target before it is relied upon operationally
- **Residual-risk dispositions stated**: none new — this decision is a documentation-correctness gate, not a residual-risk acceptance

## ORIGINAL_DECISION_ARTIFACT

Recovered verbatim from the session scratchpad file
`council_decision_12_log.txt` (Tier 2 — original session evidence,
committed to this durable record the same day it was issued).

```
DECISION_ID: JARVIS-A5-CAMPAIGN-CR-012-DEC-1
DECISION: Option C combined with Option B — accept the candid retroactive process record, require the named Stage 9b technical corrections below, and retain Council-first review for deployment/scheduling documentation.
STAGE_9B_RECORD_DISPOSITION: accepted with named corrections — (1) Stage 9b cannot produce or verify a heartbeat while `/etc/jarvis/HALT` exists: both `ExecStartPre` and `Runtime.preflight()` refuse execution, contradicting the claim that the heartbeat will be warm before Stage 15; move successful activation and heartbeat verification into the arming sequence after HALT removal and before starting the main daemon, or specify an equivalently safe sequence. (2) `Persistent=true` does not catch up missed activations for a timer using only monotonic directives such as `OnBootSec` and `OnUnitActiveSec`; remove the catch-up claim and ineffective directive, or adopt an appropriate calendar-based timer design. (3) `RandomizedDelaySec=15s` means the effective interval is not exactly 300 seconds and therefore does not preserve a literal "full 3x" margin beneath 900 seconds; either remove the randomized delay or document the nominal and maximum cadence accurately. Correct the corresponding repeated assertions in HANDOVER §83. The functional read-back test remains valid evidence for the heartbeat-reading command, but it does not validate the documented HALT-to-arming deployment sequence or the timer semantics.
GOING_FORWARD_PRACTICE: Direct human-operator instruction is sufficient authority for ordinary documentation maintenance that does not design, authorize, or prescribe operational behavior. Deployment/scheduling runbook content is different: because it supplies executable operational configuration in an area CR-006 through CR-011 expressly reserved for a future governance request, it must route through Council before commitment even when no production code is touched. A human operator may explicitly supersede that campaign rule, but the instruction must be recorded as an express governance override—not treated as falling within a general documentation-only exemption.
RATIONALE: Commit `624cf53` changed only `HARDWARE_RUNBOOK.md` and HANDOVER, touched no frozen or production-code file, deployed nothing, and disclosed the departure rather than concealing it. That supports retroactive acceptance of the process record and leaves Decision D's production-commitment status unchanged. It does not make the technical content acceptable as-is. The Stage 0 HALT state prevents the Stage 9b service from reaching `run_one_sweep()`, while the code's own preflight would independently refuse the pass; consequently, the required Stage 9b verification cannot succeed in the documented deployment order. Separately, the timer's persistence and exact-margin claims do not match the configured monotonic timer and randomized delay. On process, CR-011-DEC-1 states plainly that deployment, scheduling, and systemd/cron configuration remain separately unauthorized and require their own governance request. Executable unit-file instructions are deployment design despite being embedded in documentation. Applying that established boundary is more coherent than creating a broad after-the-fact exemption.
AUTHORITY_BASIS: The campaign Authority Matrix assigns Council responsibility for implementation authorization, deployment/scheduling scope, operational gap disposition, and changes to campaign governance practice. CR-006-DEC-1 reserved scheduler deployment and operationalization; CR-010-DEC-1 and CR-011-DEC-1 repeated that deployment and scheduling require separate governance authorization. This decision adjudicates both the submitted technical record and the requested prospective process rule within that reserved scope.
DISSENT: none
CONDITIONS: The three named corrections are authorized as a narrowly bounded documentation repair under this decision; no new request is required if the changes do not alter production code or broaden operational scope. Verify the corrected units and arming sequence on the Ubuntu/systemd deployment target, including the HALT-present failure case, post-HALT first successful sweep, heartbeat freshness before daemon start, reboot behavior, and effective timer cadence. No real-host deployment or activation is authorized by this decision. Any alternative timer design, production-code change, frozen-file change, or broader deployment action must return to Council.
ISSUED_AT: 2026-09-03T23:32:52.1667653+05:30
```

## CHARTER_VALIDATION

UNVERIFIABLE — ORIGINAL CHARTER NOT DURABLY PRESENT (see CR-001-DEC-1's
record for the full explanation; identical situation, unchanged by
this decision).

## PROVENANCE

- **ORIGINAL_DECISION_ARTIFACT**: council_decision_12_log.txt (session scratchpad, non-versioned OS temp location, confirmed present at time of this commit)
- **DURABLE_REPOSITORY_RECORD**: this file
- **PROVENANCE_STATUS**: Recovered from the original session scratchpad artifact (Tier 2) and committed the same day it was issued — not a retroactive archival, same as `CR-007-DEC-1` through `CR-011-DEC-1`.
- **INDEPENDENCE_STATUS**: UNVERIFIABLE_BY_COMMISSIONER — identical reasoning to every prior decision.
- **DURABILITY**: DURABLE AT ORIGINAL DECISION TIME — committed same-day.
- **ORIGINAL_DECISION_DATE**: 2026-09-03T23:32:52.1667653+05:30
- **DURABLE_REPOSITORY_COMMIT_DATE**: see the commit that introduces this file (not backdated)
- **AUTHENTICITY/INDEPENDENCE**: NOT ESTABLISHED BY THIS OPERATION.
