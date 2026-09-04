# Council Decision Record — JARVIS-A5-CAMPAIGN-CR-021-DEC-1

Committed at decision time, same day, not retroactively archived —
same practice as `CR-007-DEC-1` through `CR-020-DEC-1`.

## Structured summary (derived from the original text below; the original text, not this summary, is authoritative)

- **DECISION_ID**: JARVIS-A5-CAMPAIGN-CR-021-DEC-1
- **Subject**: Authorization of a correction for the `test_directory_escape_scope_values_are_rejected_by_layer_one[sandbox-root]` finding, following root-cause evidence gathered under `CR-020-DEC-1`
- **Disposition**: Option A — authorize a narrow, two-part correction
- **Charter version/hash**: not restated inside this decision's own text (see CHARTER_VALIDATION below)
- **Scope**: (1) `test_directory_escape_scope_values_are_rejected_by_layer_one` in `tests/test_a3_bounded_execution.py` — replace both `_outside_files(tmp_path.parent, sandbox)` calls with `_outside_files(tmp_path, sandbox)`; (2) `test_promoted_reflection_state_does_not_reach_subsequent_execution` in `capabilities/tests/test_reflection_integration_evidence.py` — add deterministic `try/finally` teardown including `rt.audit.close()`, then audit every `build_throwaway_runtime` call site and correct equivalent missing teardown where directly established. Explicitly does NOT authorize any change to `core/executor.py`, `Runtime`, `AuditLog`, database configuration, synchronization, timeouts, or security policy.
- **Evidence references**: direct code reading of `tests/test_a3_bounded_execution.py` lines 95-100/414-429, `capabilities/tests/test_reflection_integration_evidence.py`, `capabilities/demo_harness.py`'s `build_throwaway_runtime`, `core/audit_log.py`'s `AuditLog.close()`; one uncommitted, already-deleted scratch script confirming GC-dependent (not guaranteed-synchronous) WAL/SHM cleanup
- **Implementation authorization stated**: YES — test/harness-only correction, subject to conditions below
- **Conditions**: teardown must run on success and failure and must not mask the original test exception; run the affected targeted tests plus at least three clean, bare `pytest -q` full-suite runs; obtain fresh independent review before commitment; the finding stays OPEN/DISCLOSED until those runs are green and review passes; if the audit finds a production lifecycle defect, requires touching production components, changes test semantics beyond the stated scan-root change, or any full-suite run still reproduces the finding, stop and return to Council
- **Residual-risk dispositions stated**: which additional `build_throwaway_runtime` callers might structurally overlap the original failure — residual uncertainty noted, does not affect the established assertion-scope defect or the teardown requirement at confirmed call sites

## ORIGINAL_DECISION_ARTIFACT

Recovered verbatim from the session scratchpad file
`council_decision_21_log.txt` (Tier 2 — original session evidence,
committed to this durable record the same day it was issued).

```
DECISION_ID: JARVIS-A5-CAMPAIGN-CR-021-DEC-1
DECISION: Option A — authorize the narrow two-part correction.
CORRECTION_AUTHORIZATION: Test-scope fix plus teardown audit. Authorized changes are: (1) replace both `_outside_files(tmp_path.parent, sandbox)` calls in `test_directory_escape_scope_values_are_rejected_by_layer_one` with `_outside_files(tmp_path, sandbox)`; and (2) give `test_promoted_reflection_state_does_not_reach_subsequent_execution` deterministic `Runtime` teardown using `try/finally`, including at minimum `rt.audit.close()`, then audit every `build_throwaway_runtime` call site and correct equivalent missing teardown in test or throwaway-harness code where directly established. This does not authorize changes to production sandbox enforcement, `Runtime`, `AuditLog`, database configuration, synchronization, timeouts, or security policy. Any broader production-lifecycle correction requires a new Council decision.
RATIONALE: The evidence resolves the uncertainty preserved by CR-019-DEC-1 and investigated under CR-020-DEC-1. Scanning `tmp_path.parent` unconditionally includes sibling pytest temporary directories, so the assertion is structurally vulnerable to unrelated file activity and is not a valid isolation boundary for this test. Scanning `tmp_path` matches the established pattern elsewhere in the same file while retaining coverage of the sandbox sibling, parent-escape, and absolute-path cases; the repository-path case also retains its explicit nonexistence assertion. Separately, the named reflection test constructs a WAL-backed `Runtime` but performs no deterministic audit teardown despite the existing public `AuditLog.close()` method. Correcting that lifecycle gap prevents GC timing from controlling resource release and addresses structurally equivalent contributors rather than merely masking them. No evidence implicates `execute_plan` or Layer 1 containment: all observed unexpected files were unrelated SQLite WAL/SHM artifacts, not attack-payload outputs. Requiring further pre-authorization reproduction under Option C would add little because the assertion-scope defect is established directly and unconditionally; validation properly occurs after the bounded correction.
AUTHORITY_BASIS: The campaign Authority Matrix reserves corrective implementation authorization, evidentiary standing, and finding disposition to Council. CR-018-DEC-1 and CR-019-DEC-1 expressly required causal evidence and separate authorization before correction, while CR-020-DEC-1 required return to Council with findings before any permanent change. Those conditions have now been satisfied. Consistent with CR-015-DEC-1, Council may authorize this narrowly bounded test and harness correction subject to testing and independent review.
DISSENT: None. Residual uncertainty remains about which additional throwaway-runtime callers can overlap the original failure, but it does not affect the conclusively established assertion-scope defect or the need for deterministic teardown at confirmed call sites.
CONDITIONS: Keep implementation confined to the authorized test-scope change and deterministic teardown at confirmed `build_throwaway_runtime` call sites in tests or throwaway harnesses. Teardown must execute on success and failure and must not mask the original test exception. Run the affected targeted tests and at least three clean, bare `pytest -q` full-suite runs. Obtain fresh independent review before commitment. Preserve the finding as OPEN/DISCLOSED until those runs are green and review passes; do not claim an unconditional hermetic baseline earlier. If the audit indicates a production lifecycle defect, requires modification of production components, changes test semantics beyond the stated scan root, or any full-suite run still reproduces the finding, stop and return to Council.
ISSUED_AT: 2026-09-04T18:40:38+05:30
```

## CHARTER_VALIDATION

UNVERIFIABLE — ORIGINAL CHARTER NOT DURABLY PRESENT (see CR-001-DEC-1's
record for the full explanation; identical situation, unchanged by
this decision).

## PROVENANCE

- **ORIGINAL_DECISION_ARTIFACT**: council_decision_21_log.txt (session scratchpad, non-versioned OS temp location, confirmed present at time of this commit)
- **DURABLE_REPOSITORY_RECORD**: this file
- **PROVENANCE_STATUS**: Recovered from the original session scratchpad artifact (Tier 2) and committed the same day it was issued — not a retroactive archival, same as `CR-007-DEC-1` through `CR-020-DEC-1`.
- **INDEPENDENCE_STATUS**: UNVERIFIABLE_BY_COMMISSIONER — identical reasoning to every prior decision.
- **DURABILITY**: DURABLE AT ORIGINAL DECISION TIME — committed same-day.
- **ORIGINAL_DECISION_DATE**: 2026-09-04T18:40:38+05:30
- **DURABLE_REPOSITORY_COMMIT_DATE**: see the commit that introduces this file (not backdated)
- **AUTHENTICITY/INDEPENDENCE**: NOT ESTABLISHED BY THIS OPERATION.

## Origin of this request

Direct follow-up to `CR-020-DEC-1`. Root cause was established through
direct code reading plus one uncommitted, already-deleted scratch
script — no repository file was modified to produce the findings. Per
`CR-020-DEC-1`'s own condition to stop and return to Council with
findings before any permanent correction, this request reported those
findings and asked Council to disposition them, rather than
implementing a fix unilaterally.
