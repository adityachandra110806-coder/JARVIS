# Council Decision Record — JARVIS-A5-CAMPAIGN-CR-022-DEC-1

Committed at decision time, same day, not retroactively archived —
same practice as `CR-007-DEC-1` through `CR-021-DEC-1`.

## Structured summary (derived from the original text below; the original text, not this summary, is authoritative)

- **DECISION_ID**: JARVIS-A5-CAMPAIGN-CR-022-DEC-1
- **Subject**: Production-commitment and closure declaration for the `CR-018`/`CR-019`/`CR-020`/`CR-021` test-suite finding (`test_directory_escape_scope_values_are_rejected_by_layer_one[sandbox-root]`)
- **Disposition**: Option A — declare production-committed, finding CLOSED
- **Charter version/hash**: not restated inside this decision's own text (see CHARTER_VALIDATION below)
- **Scope**: closure declaration for the five-file test/harness correction authorized by `CR-021-DEC-1`. No new implementation authorized by this decision.
- **Evidence references**: `CR-018-DEC-1` through `CR-021-DEC-1`; eight cumulative clean, bare `pytest -q` full-suite runs (933 passed, 2 skipped, 5 deselected, identical each time); independent review verdict PASS by an explicitly identified reviewer ("Fable-5, via Agent tool with model explicitly set to fable")
- **Implementation authorization stated**: N/A — this decision declares closure of already-authorized, already-implemented, already-reviewed work
- **Conditions**: commit the exact reviewed and validated five-file correction together with the corresponding `HANDOVER.md`, `INDEX.md`, and durable decision-record updates; no additional post-commit full-suite run required if committed content is identical to what was reviewed; any substantive alteration before commitment requires validation and review proportionate to the alteration
- **Residual-risk dispositions stated**: none new — the finding transitions from OPEN/DISCLOSED to CLOSED; the hermetic baseline may be described as green without qualification once this exact content is committed

## ORIGINAL_DECISION_ARTIFACT

Recovered verbatim from the session scratchpad file
`council_decision_22_log.txt` (Tier 2 — original session evidence,
committed to this durable record the same day it was issued).

```
DECISION_ID: JARVIS-A5-CAMPAIGN-CR-022-DEC-1
DECISION: Option A — declare the authorized correction production-committed and the underlying CR-018/019/020/021 finding CLOSED.
PRODUCTION_COMMITMENT_STATUS: committed — the reviewed five-file correction is production-committed; the finding is CLOSED.
RATIONALE: CR-021-DEC-1's closure conditions are satisfied. The tracked correction remains confined to the five authorized test and throwaway-harness files; the assertion scan root was narrowed as authorized; deterministic AuditLog teardown was added at the confirmed build_throwaway_runtime call sites without changing sandbox enforcement, Runtime, AuditLog, database configuration, synchronization, timeouts, or security policy. The affected targeted tests passed 35/35, and eight clean bare pytest -q full-suite runs produced the identical result of 933 passed, 2 skipped, and 5 deselected with no recurrence. Fresh independent review by the explicitly identified Fable-5 reviewer returned PASS after independently re-deriving the diagnosis, auditing all call sites, attempting to identify a coverage regression, and completing three of those clean full-suite runs. Its two non-blocking observations were corrected within the authorized scope and revalidated by the targeted tests and an additional clean full-suite run. Requiring another run solely after the Git commit would add no material evidence where the committed content is identical to the reviewed and tested working-tree content. Consistent with CR-011-DEC-1 and CR-016-DEC-1, the satisfied review and validation conditions support production commitment. The hermetic baseline may be described as green without the former CR-018 qualification once this exact content is committed.
AUTHORITY_BASIS: The campaign Authority Matrix reserves production-commitment declarations, evidentiary standing, and finding closure to Council. CR-021-DEC-1 expressly conditioned commitment and closure on scoped implementation, successful testing, and fresh independent review; Council has authority to determine that those conditions are satisfied and close the finding.
DISSENT: none
CONDITIONS: Commit the exact reviewed and validated five-file correction, together with the corresponding HANDOVER.md, INDEX.md, and durable decision-record updates. No additional post-commit full-suite run is required if the committed correction content is identical. Any substantive alteration to that correction before commitment requires validation and review proportionate to the alteration.
ISSUED_AT: 2026-09-04T19:12:51.5336295+05:30
```

## CHARTER_VALIDATION

UNVERIFIABLE — ORIGINAL CHARTER NOT DURABLY PRESENT (see CR-001-DEC-1's
record for the full explanation; identical situation, unchanged by
this decision).

## PROVENANCE

- **ORIGINAL_DECISION_ARTIFACT**: council_decision_22_log.txt (session scratchpad, non-versioned OS temp location, confirmed present at time of this commit)
- **DURABLE_REPOSITORY_RECORD**: this file
- **PROVENANCE_STATUS**: Recovered from the original session scratchpad artifact (Tier 2) and committed the same day it was issued — not a retroactive archival, same as `CR-007-DEC-1` through `CR-021-DEC-1`.
- **INDEPENDENCE_STATUS**: UNVERIFIABLE_BY_COMMISSIONER — identical reasoning to every prior decision.
- **DURABILITY**: DURABLE AT ORIGINAL DECISION TIME — committed same-day.
- **ORIGINAL_DECISION_DATE**: 2026-09-04T19:12:51.5336295+05:30
- **DURABLE_REPOSITORY_COMMIT_DATE**: see the commit that introduces this file (not backdated)
- **AUTHENTICITY/INDEPENDENCE**: NOT ESTABLISHED BY THIS OPERATION.

## Origin of this request

Direct follow-up to `CR-021-DEC-1`, filed once its stated closure
conditions (scoped implementation, testing, independent review) were
all satisfied, following this campaign's consistent practice of routing
even a conditions-satisfied closure declaration through Council
(`CR-011-DEC-1`, `CR-016-DEC-1` precedent) rather than self-declaring
it.
