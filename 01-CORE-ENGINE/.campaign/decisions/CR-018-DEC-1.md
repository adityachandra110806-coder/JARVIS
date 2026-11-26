# Council Decision Record — JARVIS-A5-CAMPAIGN-CR-018-DEC-1

Committed at decision time, same day, not retroactively archived —
same practice as `CR-007-DEC-1` through `CR-017-DEC-1`.

## Structured summary (derived from the original text below; the original text, not this summary, is authoritative)

- **DECISION_ID**: JARVIS-A5-CAMPAIGN-CR-018-DEC-1
- **Subject**: Disposition of a newly-discovered, full-suite-only, reproducible test failure in `tests/test_a3_bounded_execution.py::test_directory_escape_scope_values_are_rejected_by_layer_one[sandbox-root]`, found during a routine frontier-reconstruction pass (not previously documented anywhere in this repository)
- **Disposition**: Option A — authorize a bounded, read-only diagnostic investigation only; no code, test, fixture, or governance-artifact correction authorized
- **Charter version/hash**: not restated inside this decision's own text (see CHARTER_VALIDATION below — same unresolved status as every prior decision in this campaign)
- **Scope**: diagnostic authorization only. Explicitly withholds all corrective implementation authority pending the diagnostic's outcome
- **Evidence references**: fresh `pytest -q` full-suite runs (2/2 reproducing the failure) versus an isolated single-test run (3/3 passing); `CLAUDE.md`'s statement that the hermetic baseline must pass before daemon start; the absence of any prior HANDOVER.md/campaigns/ mention of this test or failure signature
- **Implementation authorization stated**: NO — diagnostics only (deterministic-order runs, predecessor bisection, fresh temp-root comparisons, AuditLog db-path/connection-lifecycle inspection)
- **Conditions**: the finding remains OPEN and the hermetic baseline must not be represented as passing; diagnostics must not modify any repository file; if a production sandbox/AuditLog-lifecycle/shared-state defect is indicated, stop and return to Council without changing code; if fixture-level pollution or assertion-scope error is confirmed, return with root-cause evidence and a narrowly scoped proposed correction for separate authorization
- **Residual-risk dispositions stated**: none yet — this decision defers disposition of the underlying finding to a follow-up decision once diagnostics are run (see `CR-019-DEC-1`)

## ORIGINAL_DECISION_ARTIFACT

Recovered verbatim from the session scratchpad file
`council_decision_18_log.txt` (Tier 2 — original session evidence,
committed to this durable record the same day it was issued).

```
DECISION_ID: JARVIS-A5-CAMPAIGN-CR-018-DEC-1
DECISION: Option A — authorize a bounded, read-only diagnostic investigation only; no code, test, fixture, or governance-artifact correction is authorized.
DIAGNOSTIC_AUTHORIZATION: Read-only diagnosis only. Authorized work includes deterministic-order runs, predecessor-test bisection, fresh temporary-root comparisons, inspection of AuditLog database-path and connection-lifecycle behavior, and collection of evidence sufficient to distinguish production-boundary failure from test-harness pollution or an overbroad assertion.
RATIONALE: The repeatable full-suite failure means the hermetic baseline is not presently green and cannot be dismissed as inert, particularly because the failing assertion belongs to the A3 sandbox-boundary suite. However, the isolated test passes consistently, the rejected execution produces no demonstrated sandbox escape, and the unexpected artifacts are SQLite WAL/SHM companions associated with a separate audit database elsewhere under the pytest temporary root. That evidence supports cross-test lifecycle or scope pollution as a credible hypothesis but does not prove it. Authorizing a fix now would prematurely select a causal classification and correction site. Consistent with CR-001's distinction between characterized evidence and unresolved engineering cause, and CR-016's treatment of an isolated unrelated suite failure, the proportionate disposition is to establish causality first and return the result for authorization.
AUTHORITY_BASIS: The campaign Authority Matrix reserves implementation authorization, security-relevant gap disposition, and the evidentiary standing of test results to Council. This decision exercises that authority by permitting bounded diagnostics while withholding all corrective implementation authority.
DISSENT: None; causal classification remains unresolved, and the current evidence cannot exclude either harness pollution or a production-lifecycle defect.
CONDITIONS: The finding remains OPEN and the hermetic baseline must not be represented as passing. Diagnostics must not modify repository files or intentionally correct behavior. Record exact commands, ordering, triggering predecessor or smallest reproducing subset, paths, process/thread ownership, connection teardown behavior, and whether WAL/SHM creation is synchronous or delayed. If a production sandbox, AuditLog lifecycle, or shared-state defect is indicated, stop and return to Council without changing code. If fixture-level pollution or assertion-scope error is confirmed, return with the root-cause evidence and a narrowly scoped proposed correction for separate authorization. This decision imposes no general A3 work moratorium beyond preserving existing authorization boundaries.
ISSUED_AT: 2026-09-04T02:42:55+05:30
```

## CHARTER_VALIDATION

UNVERIFIABLE — ORIGINAL CHARTER NOT DURABLY PRESENT (see CR-001-DEC-1's
record for the full explanation; identical situation, unchanged by
this decision).

## PROVENANCE

- **ORIGINAL_DECISION_ARTIFACT**: council_decision_18_log.txt (session scratchpad, non-versioned OS temp location, confirmed present at time of this commit)
- **DURABLE_REPOSITORY_RECORD**: this file
- **PROVENANCE_STATUS**: Recovered from the original session scratchpad artifact (Tier 2) and committed the same day it was issued — not a retroactive archival, same as `CR-007-DEC-1` through `CR-017-DEC-1`.
- **INDEPENDENCE_STATUS**: UNVERIFIABLE_BY_COMMISSIONER — identical reasoning to every prior decision.
- **DURABILITY**: DURABLE AT ORIGINAL DECISION TIME — committed same-day.
- **ORIGINAL_DECISION_DATE**: 2026-09-04T02:42:55+05:30
- **DURABLE_REPOSITORY_COMMIT_DATE**: see the commit that introduces this file (not backdated)
- **AUTHENTICITY/INDEPENDENCE**: NOT ESTABLISHED BY THIS OPERATION.

## Origin of this request

This request was not prompted by any new implementation or design work.
It was prompted by a fresh, Council-mandated frontier-reconstruction
pass (read-only repository/Git/governance-record inspection and
existing-test execution, explicitly authorized under this campaign's
own §7.1 practice) that ran the hermetic test suite and found a
previously undocumented, reproducible failure. Per the campaign's
standing "ask Council on doubt, don't self-conclude, don't stop"
instruction, this was routed to Council rather than silently dismissed
or silently treated as blocking.
