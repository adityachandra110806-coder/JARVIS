# Council Decision Records — Index

Minimal index. Not an elaborate governance architecture. CR-001-DEC-1
through CR-006-DEC-1 were archived retroactively by a governance-repair
operation on 2026-09-03 after a forensic reconstruction found none of
them had ever been durably committed to this repository. CR-007-DEC-1
is the first decision in this campaign committed to the repository at
decision time, same day, not retroactively — see each record's own
PROVENANCE/DURABILITY section; the short version for CR-001–006:

**DURABILITY: RETROACTIVELY ARCHIVED — NOT DURABLE AT ORIGINAL DECISION TIME.**
**AUTHENTICITY/INDEPENDENCE: NOT ESTABLISHED BY THIS ARCHIVAL OPERATION.**

CR-007-DEC-1 through CR-016-DEC-1 differ only on the first line:
**DURABILITY: DURABLE AT ORIGINAL DECISION TIME.** Their
authenticity/independence status is unchanged from every other
record — prompt commitment closes the durability gap, not the
independence gap.

| Decision | Subject | Disposition | Original date | Record |
|---|---|---|---|---|
| CR-001-DEC-1 | Decision D readiness (initial) | NOT ready — G-STRUCT-1 OPEN | 2026-09-02T22:27:20+05:30 | [CR-001-DEC-1.md](CR-001-DEC-1.md) |
| CR-002-DEC-1 | G-STRUCT-1 redesign authorization | Option A — Redesign | see record (two candidate originals — see below) | [CR-002-DEC-1.md](CR-002-DEC-1.md) |
| CR-003-DEC-1 | G-STRUCT-1 closure, Decision D authorization | CLOSED; conditionally authorized | 2026-09-03T10:59:07+05:30 | [CR-003-DEC-1.md](CR-003-DEC-1.md) |
| CR-004-DEC-1 | Gap E disposition, RecoveryAuthorizer authorization | ACCEPTED_RESIDUAL_RISK; authorized | 2026-09-03T12:17:03+05:30 | [CR-004-DEC-1.md](CR-004-DEC-1.md) |
| CR-005-DEC-1 | route_entrypoint.py authorization (withheld) | NOT authorized — scheduler required first | 2026-09-03T15:20:03+05:30 | [CR-005-DEC-1.md](CR-005-DEC-1.md) |
| CR-006-DEC-1 | Scheduler + route_entrypoint.py authorization | Authorized, sequenced | 2026-09-03T15:50:03+05:30 | [CR-006-DEC-1.md](CR-006-DEC-1.md) |
| CR-007-DEC-1 | RecoveryAuthorizer wiring design v1 FAIL disposition | v2 authorized, mission_runner.py in scope | 2026-09-03T19:45:40+05:30 | [CR-007-DEC-1.md](CR-007-DEC-1.md) |
| CR-008-DEC-1 | RecoveryAuthorizer wiring v2 finding disposition | v3 required (Findings 1, 3); implementation NOT authorized | 2026-09-03T21:48:22+05:30 | [CR-008-DEC-1.md](CR-008-DEC-1.md) |
| CR-009-DEC-1 | RecoveryAuthorizer wiring v3 finding disposition | Implementation AUTHORIZED, corrections required | 2026-09-03T22:03:23+05:30 | [CR-009-DEC-1.md](CR-009-DEC-1.md) |
| CR-010-DEC-1 | Implementation-review finding disposition, production-commitment | NOT yet committed — delta review of the fix required | 2026-09-03T22:52:02+05:30 | [CR-010-DEC-1.md](CR-010-DEC-1.md) |
| CR-011-DEC-1 | RecoveryAuthorizer wiring production-commitment declaration | COMMITTED | 2026-09-03T23:01:45+05:30 | [CR-011-DEC-1.md](CR-011-DEC-1.md) |
| CR-012-DEC-1 | Stage 9b retroactive disposition + going-forward Council-review practice | Accepted with 3 named corrections; deployment-doc Council-first rule established | 2026-09-03T23:32:52+05:30 | [CR-012-DEC-1.md](CR-012-DEC-1.md) |
| CR-013-DEC-1 | Event-class taxonomy (A5_CONTRACT.md §7) authorship/ratification process | Process established; human principal is sole content authority; no content/checker implementation authorized | 2026-09-03T23:45:38+05:30 | [CR-013-DEC-1.md](CR-013-DEC-1.md) |
| CR-014-DEC-1 | Checker-contract design + 3-pass review disposition | Technical basis accepted; one fresh, uninvolved review required before implementation authorization | 2026-09-04T00:22:10+05:30 | [CR-014-DEC-1.md](CR-014-DEC-1.md) |
| CR-015-DEC-1 | Checker-contract implementation authorization | AUTHORIZED (code + tests only); Council-eligibility gate revised to non-binding | 2026-09-04T00:32:16+05:30 | [CR-015-DEC-1.md](CR-015-DEC-1.md) |
| CR-016-DEC-1 | Checker implementation production-commitment declaration | COMMITTED | 2026-09-04T01:08:34+05:30 | [CR-016-DEC-1.md](CR-016-DEC-1.md) |
| CR-017-DEC-1 | Reviewer-identity gap in CR-007–CR-011, CR-013–CR-016's evidentiary basis | Accepted as disclosed, not reopened; going-forward reviewer-identity requirement established | 2026-09-04T01:42:53+05:30 | [CR-017-DEC-1.md](CR-017-DEC-1.md) |
| CR-018-DEC-1 | New full-suite-only test failure (`test_a3_bounded_execution.py::test_directory_escape_scope_values_are_rejected_by_layer_one[sandbox-root]`) | Bounded read-only diagnostic authorized; no fix authorized | 2026-09-04T02:42:55+05:30 | [CR-018-DEC-1.md](CR-018-DEC-1.md) |
| CR-019-DEC-1 | Disposition of CR-018's diagnostic results | Accepted as documented OPEN/DISCLOSED test-harness finding; root cause unconfirmed; no code/test change authorized | 2026-09-04T03:09:52+05:30 | [CR-019-DEC-1.md](CR-019-DEC-1.md) |
| CR-020-DEC-1 | Instrumentation-only diagnostic authorization for the CR-018/019 finding (human principal selected this path) | Authorized as scoped: temporary, uncommitted logging in core/audit_log.py, core/campaign_state.py, and/or a scratch test copy; must be fully reverted; no fix authorized | 2026-09-04T18:33:49+05:30 | [CR-020-DEC-1.md](CR-020-DEC-1.md) |
| CR-021-DEC-1 | Root-cause findings from CR-020's diagnostic; correction authorization | Authorized: (1) fix `_outside_files` scan root in the failing test; (2) deterministic `rt.audit.close()` teardown at `build_throwaway_runtime` call sites. Test/harness-only; no production file. Conditions: 3x clean full-suite runs + independent review before commitment | 2026-09-04T18:40:38+05:30 | [CR-021-DEC-1.md](CR-021-DEC-1.md) |
| CR-022-DEC-1 | Production-commitment and closure declaration for the CR-018-021 finding | CLOSED. Correction production-committed: 8x clean full-suite runs, independent review (Fable-5, explicitly identified) PASS | 2026-09-04T19:12:51+05:30 | [CR-022-DEC-1.md](CR-022-DEC-1.md) |

**CR-018/019/020/021/022-DEC-1 disclosure (finding CLOSED)**: a fresh
frontier-reconstruction pass found a previously undocumented,
full-suite-only, reproducible test failure
(`tests/test_a3_bounded_execution.py::test_directory_escape_scope_values_are_rejected_by_layer_one[sandbox-root]`
-- `jarvis_audit.db-wal`/`-shm` files observed outside a sandbox under
test). `CR-019-DEC-1` initially recorded this OPEN/DISCLOSED with root
cause unconfirmed. The human principal authorized a bounded
instrumentation-only diagnostic (`CR-020-DEC-1`), which established the
mechanism via direct code reading (no repo file modified to diagnose
it): the failing test scanned `tmp_path.parent` (pytest's whole shared
base-temp directory, all sibling tests included) instead of its own
`tmp_path`, compounded by at least one `build_throwaway_runtime` call
site never closing its `AuditLog` connection (GC-dependent, not
deterministic, cleanup). `CR-021-DEC-1` authorized a narrow, five-file,
test/harness-only correction (no production file). `CR-022-DEC-1`
declares it **production-committed and CLOSED**: eight cumulative
clean, bare `pytest -q` full-suite runs (933 passed, identical each
time) and an independent review verdict of PASS by an explicitly
identified reviewer ("Fable-5, via Agent tool with model explicitly set
to fable" -- the first review in this campaign since `CR-017-DEC-1`'s
identity-disclosure requirement to name its reviewer unambiguously).
The hermetic baseline may now be described as green without
qualification.

**CR-017-DEC-1 disclosure**: `CR-007-DEC-1` through `CR-011-DEC-1` and
`CR-013-DEC-1` through `CR-016-DEC-1` each cite an "independent review,
fresh instance" whose reviewer/model identity is not stated in the
underlying artifact — unlike every review artifact in this campaign
before that point, which explicitly names "Fable-5". Fable-5
involvement in those nine decisions' underlying reviews is
**UNVERIFIED** (not confirmed, not disproven). `CR-017-DEC-1` accepted
this as a disclosed evidentiary-provenance limitation, comparable in
treatment to the CR-001–006 durability gap: the nine decisions remain
valid as committed, no re-review or rollback is required, and each
affected record now carries its own `REVIEWER_IDENTITY_DISCLOSURE`
section. Going forward, any review cited as Council evidence must
itself state and verify the reviewer's identity, or be presented to
Council explicitly as identity-unverified.

**CR-002-DEC-1 anomaly**: two distinct, complete, differently-worded
decision texts were found for this one decision ID during archival —
same substantive conclusion, different exact wording, ~1 minute apart
in `ISSUED_AT`. Both are preserved verbatim in that record. Not
resolved by this archival operation; requires human disambiguation.

**2026-11-28 owner disambiguation:** Text B is the operative historical
text of CR-002-DEC-1. The campaign quoted it in `HANDOVER.md` §54.3
and acted on it. Text A is preserved verbatim as the other recovered
original. Recorded by Claude under A3. Evidence:
`04-AUDIT-AND-VERIFICATION/decision-prep-2026-11-28/wave1-drafts/SHEETS-F8-F9-F10-B12-DRAFT.md` (branch `records/decision-prep-2026-11-28`), F9.
Decided by: Aditya (owner), 2026-11-28. Second-person check: pending (Javed).

## What this index is, and is not

This is a durability fix, not a re-authorization and not a new
governance layer. It converts session-scratchpad text (a non-versioned
OS temp location) and HANDOVER.md quotations into committed repository
files, preserving the original text exactly. It does not:

- prove the Council process that generated these decisions was
  genuinely independent or authentic (see each record's
  INDEPENDENCE_STATUS — UNVERIFIABLE_BY_COMMISSIONER throughout, since
  every decision here was requested and interpreted by the same Claude
  continuity that authored the evidence packets they responded to);
- validate the governing charter itself, which was never durably
  committed to this repository at any point (CHARTER_VALIDATION:
  UNVERIFIABLE — ORIGINAL CHARTER NOT DURABLY PRESENT, every record);
- reopen, reinterpret, or change the scope of any decision;
- authorize any new implementation, deployment, or wiring.
