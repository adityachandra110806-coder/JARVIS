# A4 Recovery-Admission Persistence — G1 Review, Reconciliation Scheduler v2

**Reviewing: `G0-design-reconciliation-scheduler-v2.md`'s fixes for both
of `G1-review-reconciliation-scheduler.md`'s FAIL findings.**
**Status: PASS_WITH_DISCLOSED_GAPS.**

Independent, fresh Fable-5 instance, no recommendation supplied.
Both findings attacked with real `MissionRunner`/`Runtime` gate-
sequence integration tests, including negative controls proving the
test harness genuinely reproduces the original bugs, not merely
asserting a fix.

## Finding (a) — CLOSED, confirmed with a real gate-sequence integration test

Built a faithful `PersistentRecoveryGuardV2` whose `begin_attempt()` is
v2's exact proposed code (the new heartbeat guard clause, then
`super().begin_attempt()` -- the real, unmodified, already-shipped
Phase 0/1/2 logic, not a reimplementation). Driven through a real
`MissionRunner`/`Runtime`, `guard_provider`-injected, with an approver
that **always returns `True`**:

- Missing heartbeat + pre-authorized Tier-2 service: `may_recover()`
  DENYs, the human approves anyway, `begin_attempt()` still raises
  `ReconciliationSweepStale` -> `StepStatus.BLOCKED`, dispatcher never
  called.
- Same for a stale (>900s) heartbeat, and for a Tier-3,
  non-pre-authorized service that always requires GATE-4 approval --
  the exact shape finding (a) originally described.
- Fresh-heartbeat control: dispatch proceeds normally, guard state
  clears exactly as before -- confirms the new check is a pure
  early-exit, not a restructuring of the already-reviewed logic.

**Negative control, proving the harness is meaningful, not a blind
spot**: a `_V1OnlyGuard` (v1's shape -- advisory `may_recover()` check
only, `begin_attempt()` falls straight through to the real base class)
run through the identical harness -- the dispatcher **is** reached
despite the always-approving human. This confirms the test harness
genuinely reproduces `G1-review-reconciliation-scheduler.md`'s original
bypass; the PASS on v2's actual code is real evidence, not an artifact
of a harness that couldn't have caught the bug either way.

## Finding (b) — CLOSED, confirmed with a real non-pre-authorized claim

Copied `_scan_all_pending_claim_services()` verbatim. A Tier-3 service
approved once via a real `MissionRunner` run (confirmed never added to
`rt.recovery.pre_authorized`) produces a real claim row the scan finds
while `pending`/`admitted` (a crash simulated by calling
`begin_attempt()` without `end_attempt()`); terminal-only services are
correctly excluded, matching `reconcile_service()`'s own existing
logic; multiple simultaneous services are all found. SQL LIKE/ESCAPE
semantics verified directly against real SQLite:
`'recovery\_claim:%' ESCAPE '\'` matches the real `recovery_claim:`
prefix and correctly rejects a decoy key with the underscore swapped
for another character -- confirming the escape genuinely prevents the
wildcard-`_` false-match an unescaped pattern would produce.

## Cold-start fix — confirmed effective

`_open_campaign_state_with_retry()` (verbatim) eliminated the race at
16 and 40 threads, across 8 repeated trials (96 total open attempts, 0
errors). A same-harness negative control without the retry reproduced
`sqlite3.OperationalError: database is locked` (needed up to 15 trials
at 16 threads -- confirms the race is real but flaky on this machine,
consistent with, not contradicting, `G1-review-reconciliation-scheduler.md`'s
own 7/8).

## v1's already-sound findings — still hold

Spot-checked through `PersistentRecoveryGuardV2`: begin/end roundtrip
and the `_cs is None` base-class fallback unaffected; heartbeat CAS
race under real concurrent writers/readers still harmless; the
N-concurrent-reconciler-vs-live-claimant scenario (4 claimants x 3
reconcilers) still safe. Nothing v2 changed disturbed these.

## New-problem search

Confirmed, statically and behaviorally, that `core/mission_runner.py`
has exactly one `except RecoveryInFlight` clause with no
`isinstance`/`type` branching on the caught exception --
`ReconciliationSweepStale` and the already-shipped `ClaimReconciled`
are handled identically, as v2 claims. One minor, non-blocking
observation: in the "advisory DENY -> human approves -> hard gate
blocks anyway" sequence, the audit trail legitimately shows
APPROVAL=approve then AUTHORIZATION=deny with two accurate but
non-identical "heartbeat" reason strings -- the same shape this
system already produces for any pre-existing reservation collision
discovered only at `begin_attempt()`, not introduced by v2, and
`reconstruct()` correctly resolves to `DENIED` regardless. Worth a
documentation note for auditors reading only the APPROVAL row in
isolation; not a safety defect.

## Frozen/protected files

`git diff`/`git status` on all eight protected/target files
(`infrastructure/persistent_guards.py`, `core/mission_runner.py`,
`core/campaign_state.py`, `core/idempotency.py`,
`infrastructure/guards.py`, `core/audit_log.py`, `core/bootstrap.py`,
`core/recovery_authorization.py`) empty.

## Overall verdict

**PASS_WITH_DISCLOSED_GAPS.** The two things this review round was
specifically tasked with attacking -- the advisory-gate bypass and the
incomplete service-list scan -- are cleanly closed, with real
integration-level evidence and negative controls proving the test
methodology itself is sound, not merely the code under test. Qualified
rather than a clean PASS because v2 itself still carries residuals it
already discloses as unresolved (the sequential-sweep timing-bound
degraded case, the observability gap beyond a persistent-failure
counter) plus the minor audit-reason-wording nicety noted above --
real, disclosed, not newly discovered contradictions of v2's own
claims.

## Test harness

All files outside the repository, nothing committed: `proto_v2.py`,
`conftest.py`, `test_a_hard_gate.py`, `test_b_scan.py`,
`test_c_coldstart.py`, `test_d_regression.py`, `test_e_newproblem.py`,
under the session scratchpad directory. 49/49 prototype tests passed.
