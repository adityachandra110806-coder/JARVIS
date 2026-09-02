# A5 §6 Continuous-Cycle Driver — Implementation Record

**Authorization**: A5 §6 Continuous-Cycle Driver: IMPLEMENTATION AUTHORIZED.
A5 overall: PARTIALLY AUTHORIZED — §6 ONLY. A5 implementation: AUTHORIZED
FOR §6 ONLY. Does not extend to AUTHORITY-stage design, PLANNER-OUTCOME
mapping, the event-class taxonomy, recovery-admission persistence, F2
resolution beyond this module's own implementation obligations, M8, or
full A5 activation. Does not constitute approval for full A5 activation,
production readiness, or deployment.

**Branch**: `a5-s6-continuous-cycle-driver`, off `master` at `5ec2bc7`
(`a5-campaign: persist §6 execution-ownership G1 review as a committed
artifact`).

## 1. Files changed, and why

### A. New — `core/continuous_cycle.py`

The §6 continuous-cycle driver. Introduces no new execution-ownership
primitive: it is a repeated caller of two already-frozen,
already-independently-reviewed functions —
`core.coordinator.run_coordinator_cycle()` (AUTHORITY + atomic occupancy/
mission-identity publication) and `core.route_entrypoint.run_one_step()`
(the identical single `MissionRunner`-construction/execution call `/route`
itself uses). See the module's own docstring for the full architecture
rationale; it is not repeated here.

Public surface: `run_one_continuous_cycle()` (one bounded iteration) and
`run_continuous_cycle()` (the loop, bounded by an operator-supplied
`max_cycles` or a terminal `CycleOutcome`). Terminal outcomes: kill switch
/ preflight refusal, an `A5GateVerdict.STOPPED` verdict (Section 26), and
a malformed handoff. `core.safety.SystemHalted` (a kill-switch trip
occurring inside `MissionRunner.run_step()`'s own GATE 1, after this
driver's own preflight check already passed) is deliberately NOT caught
anywhere in this module — it propagates uncaught, exactly matching
`core.route_entrypoint.run_one_step()`'s own documented behavior, so a
caller cannot mistake a real halt for a soft, resumable `CycleResult`.

### B. Modified — `core/idempotency.py`

The authorized cold-open hardening (§4 of the authorization). See §2
below for the full account, including a mid-implementation correction.

### C. New — `tests/test_continuous_cycle.py` (13 tests)

Real `core.bootstrap.Runtime()`, real gate chain, real SQLite files, real
threads. Covers: preflight refusal before AUTHORITY (real, unmocked, on
this dev machine); NOT_PROCEED / STOPPED / NO_PLAN branches; the Tier-3
default denying a genuine coordinator-originated step through the full
real pipeline; repeated-cycle re-consumption of a still-active handoff;
release-then-republish; `max_cycles` bounding (both the exhausted and the
terminal-verdict cases); unbounded (`max_cycles=None`) termination via a
real preflight refusal; `SystemHalted` propagating uncaught out of
`run_continuous_cycle()`; the EXECUTE-collision property (I2, below); and
the crash/recovery boundary (I4, below).

### D. New — `tests/test_idempotency.py` (6 tests, 1 added mid-implementation)

Targets exactly the gap G1 found and this implementation fixed: cold-open
concurrency (many trials, both against a not-yet-existing and an
already-existing file), a bounded-retry regression test (a persistent
failure must still raise, not spin forever), and a sanity check that
`claim()`'s own atomicity is unaffected by the `__init__()` retry wrapper.

## 2. The cold-open fix — corrected twice during this implementation

The authorization described the expected fix as matching sibling modules'
`timeout=30.0`. Before writing that, I re-verified the original 7/10
finding directly against the real module (confirmed: reproducible). I
then implemented `timeout=30.0` alone and re-tested — **it did not work**:
11/15 lock errors, worse than the original 5.0s-default rate. `PRAGMA
journal_mode=WAL`'s exclusive mode-switch lock does not appear to fully
participate in `sqlite3`'s ordinary busy-handler retry on this platform;
a timeout value alone was not the fix, despite matching the sibling
modules' own pattern. This is exactly the class of "reuse an existing
pattern" claim this campaign's own discipline says must be verified, not
assumed — so it was verified, found insufficient, and not silently
shipped anyway.

The actual fix: a bounded retry (`_COLD_OPEN_MAX_ATTEMPTS = 6`,
exponential backoff with jitter) around the *entire* open-and-initialize
sequence — `connect()` → `PRAGMA journal_mode=WAL` → `executescript(SCHEMA)`
— re-verified at 0/15 lock errors.

**Second correction, found only under the full hermetic suite's real
system load, not in isolated testing**: `_migrate_lease_columns()`
(the additive `ALTER TABLE ADD COLUMN` migration) was originally called
*after* the retried block returned, unprotected. It has its own
pre-existing, independently racy check-then-act (`PRAGMA table_info` then
`ALTER TABLE ADD COLUMN`, no `IF NOT EXISTS` in SQLite). Before this
implementation, the earlier unprotected connect+WAL+schema race almost
always failed first, so this second, deeper race was never actually
reachable. Fixing the outer race let more threads survive far enough to
reach `_migrate_lease_columns()` concurrently, exposing
`sqlite3.OperationalError: duplicate column name: lease_token` under a
full-suite run (2/6 threads in one trial). Fixed by moving migration
inside the same retried block, as a `@staticmethod` operating on the
loop's own local connection before it is ever assigned to `self.conn`.
Re-verified at 0/20 lock/duplicate-column errors with 6 threads.

Both corrections are recorded here, not smoothed over: the first because
the authorized approach (`timeout=30.0` alone) genuinely did not work;
the second because it was a real, previously-latent bug this
implementation's own fix exposed, not one that existed independently of
it.

## 3. Tests executed

- `tests/test_continuous_cycle.py` + `tests/test_idempotency.py`: 19
  passed, every run.
- Full hermetic suite (`pytest -q`), run three times across this
  implementation:
  - Run 1 (before the migration-race fix): 2 failed (the migration race
    above, plus one test assertion — see §5), 812 passed, 2 skipped.
  - Run 2 (after both fixes): 1 failed —
    `tests/test_a3_bounded_execution.py::test_randomized_temp_name_polling_race_has_no_destructive_or_torn_result`,
    813 passed, 2 skipped. Investigated: passes cleanly in isolation
    (25/25); the failure trace implicates `core.executor`'s hardlink-race
    sandbox logic (`ExecutionOutcome.REJECTED: sandbox target inode has
    multiple hardlinks`), not `core.idempotency`. The same run's warnings
    also show `tests/test_a5_gate.py` independently hitting
    `sqlite3.OperationalError: database is locked` inside
    `core.campaign_state.CampaignStateStore.__init__()` — a module this
    implementation does not touch — under the identical heavy concurrent
    load. Conclusion: pre-existing, load-sensitive flakiness in this
    repository's own test suite, unrelated to this implementation. Not
    fixed here (out of the authorized production-file boundary; noted as
    a possible future, separately authorized hardening item for
    `campaign_state.py`'s own `__init__()`, matching this same
    implementation's pattern for `idempotency.py` — named, not acted on).
  - Run 3 (clean baseline): **814 passed, 2 skipped, 5 deselected, 0
    failed.** The same benign `test_a5_gate.py` warning recurs (still
    `campaign_state.py`, still unrelated, still not a failure).

## 4. Concurrency and cold-open evidence

Beyond the pytest suite: `_seed_low_tier_handoff()`-based collision test
(`test_concurrent_identical_mission_execution_collision`) independently
confirms, via a real fake-dispatcher invocation counter file (not a
status string alone), that exactly one real dispatch occurs no matter how
many threads race to consume an identical published mission. Cold-open
hardening independently re-verified outside pytest at 0/20 (6-thread) and
0/15 (4-thread, both cold and warm) trials.

## 5. Disclosed residual risks / notable non-bugs

- **Test assertion, not a program bug**: the EXECUTE-collision test's
  original assertion required every losing consumer to land on
  `ESCALATED`. Under the full suite's heavier system load, some losers
  instead observed `SKIPPED` (the winner had already completed by the
  time they reached `claim()`) — an equally safe, equally correct outcome
  per `IdempotencyLedger.claim()`'s own documented decision table. The
  assertion was relaxed to check the actually-required invariant (exactly
  one `dispatched`, everything else non-executing), not a specific status
  split that was never architecturally guaranteed.
- **`core.campaign_state.CampaignStateStore.__init__()`** shows the same
  *class* of concurrent-cold-open sensitivity `core.idempotency
  .IdempotencyLedger.__init__()` had, under sufficiently heavy load
  (observed twice in full-suite runs, in `tests/test_a5_gate.py`, a file
  this implementation does not touch). `campaign_state.py` already passes
  `timeout=30.0` (unlike `idempotency.py` before this fix), so it is
  likely a smaller-magnitude version of the same underlying WAL
  mode-switch behavior. Named as a possible future hardening item;
  **not** fixed here — outside the authorized production-file boundary
  (§4 of the authorization: only `core/idempotency.py`'s cold-open
  initialization).
- **Coordinator Tier-3 default**: confirmed again, live, via
  `test_consumed_denies_tier3_coordinator_step_without_approver`,
  operating through the full real pipeline (`run_coordinator_cycle()` →
  this driver → `run_one_step()`). Working as intended, not a defect.

## 6. Confirmations required by the authorization

- No CAS/self-transition mutex was introduced. `core.continuous_cycle`
  imports `core.campaign_state` only for type hints on parameters it
  passes through unmodified to `core.coordinator`; it never calls
  `CampaignStateStore.create()` or `.transition()` itself.
- No unrelated A5 blocker was treated as resolved. F2 remains open, per
  the authorization's own required language. The event-class taxonomy,
  campaign identity, and `A5_CONTRACT.md` §26's unmapped stop conditions
  are all untouched.
- Production files modified: exactly `core/idempotency.py` (authorized
  hardening) and the new `core/continuous_cycle.py` (authorized driver).
  No other production file was modified — confirmed via `git status`
  scoped to `campaigns/ HANDOVER.md A5_CONTRACT.md core/ security/
  infrastructure/ tests/ capabilities/` before every commit on this
  branch.
- `core.coordinator`, `core.route_entrypoint`, `core.mission_runner`,
  `core.a5_gate`, `core.autonomy`, `core.plan_safety`,
  `infrastructure/guards.py`, and `A5_CONTRACT.md` are all byte-identical
  to `master` — this implementation only ever calls their existing public
  functions.
- Decision D: unaffected, reconfirmed. `core.coordinator
  .translate_plan_to_steps()` (unmodified) never sets `service`, so no
  step this driver can produce ever reaches `RecoveryGuard`/
  `RecoveryExecutor` — verified directly, not assumed, both by source
  inspection and by this implementation's own tests never engaging that
  path.

## 7. What this record does not do

Does not authorize merge. Per the authorization's §13, this implementation
requires its own independent G1 review before any merge decision — a
self-review (this record) does not satisfy that requirement. Does not
change A5's overall authorization status, M8's status, or Decision D.
