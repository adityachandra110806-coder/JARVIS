# Council Decision Record — JARVIS-A5-CAMPAIGN-CR-020-DEC-1

Committed at decision time, same day, not retroactively archived —
same practice as `CR-007-DEC-1` through `CR-019-DEC-1`.

## Structured summary (derived from the original text below; the original text, not this summary, is authoritative)

- **DECISION_ID**: JARVIS-A5-CAMPAIGN-CR-020-DEC-1
- **Subject**: Authorization of a bounded, temporary, instrumentation-only diagnostic into the `test_directory_escape_scope_values_are_rejected_by_layer_one[sandbox-root]` finding (`CR-018-DEC-1`, `CR-019-DEC-1`), following the human principal's explicit selection of the instrumentation-only path from Council's own previously-offered options
- **Disposition**: Option A — authorized as scoped
- **Charter version/hash**: not restated inside this decision's own text (see CHARTER_VALIDATION below)
- **Scope**: temporary, uncommitted logging/timing instrumentation only, confined to `core/audit_log.py`, `core/campaign_state.py`, and/or an uncommitted scratch copy of the failing test. No production behavior, fixture, assertion, timeout, synchronization, checkpoint policy, or database configuration change authorized. No fix authorized.
- **Evidence references**: `CR-019-DEC-1`'s own Option B text and conditions; the human principal's explicit selection of that option, presented via Council's own three-option menu
- **Implementation authorization stated**: NO — diagnostic instrumentation only, must be fully reverted before concluding, nothing may be committed
- **Conditions**: record exact commands, instrumentation points, timestamps, process/thread identities, db paths, connection lifecycle events, transaction/checkpoint observations, WAL/SHM lifetimes, and reproduction outcome; verify every temporary edit/scratch artifact reverted or removed before concluding; do not modify the real test, fixtures, production semantics, or governance artifacts; stop and return to Council with findings before any permanent correction
- **Residual-risk dispositions stated**: none new — the underlying finding remains OPEN/DISCLOSED per `CR-019-DEC-1`; this decision only authorizes further evidence-gathering toward it

## ORIGINAL_DECISION_ARTIFACT

Recovered verbatim from the session scratchpad file
`council_decision_20_log.txt` (Tier 2 — original session evidence,
committed to this durable record the same day it was issued).

```
DECISION_ID: JARVIS-A5-CAMPAIGN-CR-020-DEC-1
DECISION: Option A — authorize the bounded instrumentation-only diagnostic as scoped.
INSTRUMENTATION_AUTHORIZATION: Temporary, uncommitted logging and timing instrumentation may be added only to `core/audit_log.py`, `core/campaign_state.py`, and/or an uncommitted scratch copy of the failing test. Instrumentation may observe SQLite connection creation, ownership, use, closure, WAL/SHM creation and removal, checkpoint activity, transaction state, exceptions, and relevant timing. It must not intentionally alter production behavior, fixtures, assertions, timeout values, synchronization, checkpoint policy, or database configuration. All instrumentation and scratch artifacts must be removed before the diagnostic work concludes; no instrumentation or resulting repository change may be committed.
RATIONALE: CR-019-DEC-1 left the mechanism OPEN/DISCLOSED and expressly required separately authorized investigation before closure. The human principal has now supplied that authorization by selecting the instrumentation-only path. The prior six runs exhausted the useful non-instrumented diagnostic space without distinguishing lifecycle handling, test isolation, assertion scope, or timing interaction. Direct, narrowly bounded observation inside the implicated modules is therefore proportionate and more likely than an import-only scratch script to expose connection and checkpoint events that occur within their internal execution paths. This decision authorizes evidence gathering only and does not prejudge the cause or authorize a correction.
AUTHORITY_BASIS: The campaign Authority Matrix reserves implementation-adjacent diagnostic authorization, evidentiary standing, and corrective authority to Council. CR-018-DEC-1 and CR-019-DEC-1 specifically reserved further investigation and any correction for separate Council authorization. The principal's selection supplies the required new authorization input; Council defines and enforces its operational bounds here.
DISSENT: None. Material uncertainty remains because timing/logging instrumentation can perturb a timing-sensitive failure, so both reproduction and non-reproduction must be reported without treating either alone as proof.
CONDITIONS: Record exact commands, invocation order, instrumentation points, timestamps, process and thread identities, database paths, connection creation and closure events, transaction/checkpoint observations, WAL/SHM lifetimes, and whether the target failure reproduced. Keep diagnostic output outside tracked repository artifacts where practicable. Before concluding, verify that every temporary edit and scratch artifact has been reverted or removed and that no instrumentation is staged or committed. Do not modify the real test, any fixture, assertions, production semantics, or governance artifacts under this authorization. Stop and return to Council with findings before making any permanent correction. The finding remains OPEN/DISCLOSED, and the hermetic baseline must not be represented as unconditionally green. Closure still requires evidence establishing the relevant mechanism, a clean bare `pytest -q` full-suite run, and independent review proportionate to any eventual change.
ISSUED_AT: 2026-09-04T18:33:49+05:30
```

## CHARTER_VALIDATION

UNVERIFIABLE — ORIGINAL CHARTER NOT DURABLY PRESENT (see CR-001-DEC-1's
record for the full explanation; identical situation, unchanged by
this decision).

## PROVENANCE

- **ORIGINAL_DECISION_ARTIFACT**: council_decision_20_log.txt (session scratchpad, non-versioned OS temp location, confirmed present at time of this commit)
- **DURABLE_REPOSITORY_RECORD**: this file
- **PROVENANCE_STATUS**: Recovered from the original session scratchpad artifact (Tier 2) and committed the same day it was issued — not a retroactive archival, same as `CR-007-DEC-1` through `CR-019-DEC-1`.
- **INDEPENDENCE_STATUS**: UNVERIFIABLE_BY_COMMISSIONER — identical reasoning to every prior decision.
- **DURABILITY**: DURABLE AT ORIGINAL DECISION TIME — committed same-day.
- **ORIGINAL_DECISION_DATE**: 2026-09-04T18:33:49+05:30
- **DURABLE_REPOSITORY_COMMIT_DATE**: see the commit that introduces this file (not backdated)
- **AUTHENTICITY/INDEPENDENCE**: NOT ESTABLISHED BY THIS OPERATION.

## Origin of this request

Direct follow-up to `CR-019-DEC-1`. The human principal was presented
with the exact option menu Council itself framed in `CR-019-DEC-1` and
selected the instrumentation-only path (Option B). That selection is
the "separately authorized investigation" `CR-019-DEC-1` required
before further diagnostic work could proceed; this request supplied it
to Council for the operational scoping only Council is positioned to
set, consistent with the Authority Matrix's reservation of
implementation-adjacent diagnostic authorization to Council even when
the human principal has made the underlying choice.
