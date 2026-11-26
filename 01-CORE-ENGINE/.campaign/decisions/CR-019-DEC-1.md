# Council Decision Record — JARVIS-A5-CAMPAIGN-CR-019-DEC-1

Committed at decision time, same day, not retroactively archived —
same practice as `CR-007-DEC-1` through `CR-018-DEC-1`.

## Structured summary (derived from the original text below; the original text, not this summary, is authoritative)

- **DECISION_ID**: JARVIS-A5-CAMPAIGN-CR-019-DEC-1
- **Subject**: Disposition of the diagnostic results gathered under `CR-018-DEC-1`'s bounded, read-only investigation authorization into the `test_directory_escape_scope_values_are_rejected_by_layer_one[sandbox-root]` full-suite-only failure
- **Disposition**: Option A — accept as a documented, load/invocation-sensitive test-harness finding. No code, fixture, or test change authorized
- **Charter version/hash**: not restated inside this decision's own text (see CHARTER_VALIDATION below)
- **Scope**: evidentiary/disclosure disposition only. No implementation, correction, or further diagnostic instrumentation authorized
- **Evidence references**: six read-only pytest invocations (bare `pytest -q` full suite x2 failing 2/2 this pass plus 1 more in the prior pass = 3/3 total; isolated single-test x3 passing; four escalating explicit predecessor-subset runs, positions 1-273/1-500/1-700/1-700+AuditLog-cluster, all passing; one explicit full-file-list run operationally equivalent to the full suite, passing, but surfacing a related SQLite `database is locked` warning in `core/campaign_state.py`'s WAL-mode setup); `HANDOVER.md` §58.2 and §63.3 (prior, structurally similar, already-closed SQLite-contention-under-load findings)
- **Implementation authorization stated**: NO
- **Conditions**: record this decision and the underlying finding durably in `HANDOVER.md` as OPEN/DISCLOSED; the hermetic baseline must not be described as unconditionally green while bare `pytest -q` continues to reproduce this named failure — any baseline claim must disclose it explicitly; no production code, test, or fixture may be modified under this decision; closure requires separately authorized investigation or correction, evidence establishing the relevant mechanism, a clean bare `pytest -q` full-suite run, and independent review proportionate to the eventual change
- **Residual-risk dispositions stated**: root cause of the WAL/SHM-leak finding — OPEN/DISCLOSED, neither confirmed as a production defect nor confirmed as benign test-harness pollution; does not block unrelated campaign work; does not reopen any previously committed decision

## ORIGINAL_DECISION_ARTIFACT

Recovered verbatim from the session scratchpad file
`council_decision_19_log.txt` (Tier 2 — original session evidence,
committed to this durable record the same day it was issued).

```
DECISION_ID: JARVIS-A5-CAMPAIGN-CR-019-DEC-1
DECISION: Option A — accept as a documented, load/invocation-sensitive test-harness finding. No code, fixture, or test change is authorized.
FINDING_DISPOSITION: Documented as OPEN/DISCLOSED. The failure is sufficiently reproduced to establish a real baseline-integrity finding, but its cause is not sufficiently established to authorize a correction or declare it benign.
RATIONALE: The standard bare `pytest -q` invocation failed reproducibly, so the finding cannot be dismissed. However, isolated runs, every tested predecessor subset, and an explicit full-file-list invocation passed; no attack-payload-originated file escaped; and the only observed artifacts were unrelated AuditLog WAL/SHM files. The SQLite contention warning and prior HANDOVER.md §58.2/§63.3 history support a timing or lifecycle hypothesis but do not prove it. Authorizing a fixture correction under Option C would therefore exceed the evidence and conflict with the verified-correction discipline reflected in CR-015-DEC-1. Further instrumentation under Option B is not presently required because the bounded diagnostic has reached diminishing returns and no active authorized track depends on immediate closure. Option D would impose an unbounded blocker without evidence of a failed sandbox boundary or pending work requiring that protection. Consistent with CR-001-DEC-1's treatment of characterized but unresolved risks and CR-016-DEC-1's requirement to disclose unrelated suite failures honestly, the proportionate disposition is to preserve the finding as open without overstating either defect or innocence.
AUTHORITY_BASIS: The campaign Authority Matrix assigns Council responsibility for evidentiary standing, gap disposition, implementation authorization, and conditions on production-readiness claims. CR-018-DEC-1 reserved any post-diagnostic disposition or correction authorization to Council; this decision exercises that reserved authority without authorizing repository changes.
DISSENT: None. Material uncertainty remains regarding the precise WAL/SHM creation and teardown mechanism and whether the defect lies in lifecycle handling, test isolation, assertion scope, or an interaction among them.
CONDITIONS: Record this decision and the finding durably in HANDOVER.md as OPEN/DISCLOSED. Do not describe the hermetic baseline as unconditionally green while bare `pytest -q` continues to reproduce this named failure; any baseline claim must disclose it explicitly. Do not modify production code, tests, or fixtures under this decision. Closure requires separately authorized investigation or correction, evidence establishing the relevant mechanism, a clean bare `pytest -q` full-suite run, and independent review proportionate to the eventual change. This open item does not block unrelated campaign work and does not reopen previously committed decisions.
ISSUED_AT: 2026-09-04T03:09:52+05:30
```

## CHARTER_VALIDATION

UNVERIFIABLE — ORIGINAL CHARTER NOT DURABLY PRESENT (see CR-001-DEC-1's
record for the full explanation; identical situation, unchanged by
this decision).

## PROVENANCE

- **ORIGINAL_DECISION_ARTIFACT**: council_decision_19_log.txt (session scratchpad, non-versioned OS temp location, confirmed present at time of this commit)
- **DURABLE_REPOSITORY_RECORD**: this file
- **PROVENANCE_STATUS**: Recovered from the original session scratchpad artifact (Tier 2) and committed the same day it was issued — not a retroactive archival, same as `CR-007-DEC-1` through `CR-018-DEC-1`.
- **INDEPENDENCE_STATUS**: UNVERIFIABLE_BY_COMMISSIONER — identical reasoning to every prior decision.
- **DURABILITY**: DURABLE AT ORIGINAL DECISION TIME — committed same-day.
- **ORIGINAL_DECISION_DATE**: 2026-09-04T03:09:52+05:30
- **DURABLE_REPOSITORY_COMMIT_DATE**: see the commit that introduces this file (not backdated)
- **AUTHENTICITY/INDEPENDENCE**: NOT ESTABLISHED BY THIS OPERATION.

## Origin of this request

Direct follow-up to `CR-018-DEC-1`. No repository file was modified
between that decision and this one — only read-only pytest invocations
were run, exactly as authorized. This request reports those results and
asks Council to disposition the underlying finding, per CR-018-DEC-1's
own condition to "return to Council" once diagnostics were run.
