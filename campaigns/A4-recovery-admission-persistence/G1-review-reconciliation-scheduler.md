# A4 Recovery-Admission Persistence — G1 Review, Reconciliation Scheduler

**Reviewing: `G0-design-reconciliation-scheduler.md`'s sweep + heartbeat mechanism.**
**Status: FAIL.**

Independent, fresh Fable-5 instance, no recommendation supplied. Fact-
checked the design's central architectural claim against real source,
built a private prototype of both proposed mechanisms, attacked them
with real threads and real SQLite.

## The `continuous_cycle.py` claim — confirmed accurate

`core/continuous_cycle.py`'s docstring statement that it "does not
engage `infrastructure/guards.py`'s `RecoveryGuard`" was confirmed
directly against `core/coordinator.py:162-218`, which documents
`service` as deliberately omitted so coordinator-originated steps never
reach `RecoveryExecutor`. The design's citation is honest -- no
existing mechanism in this repository provides periodicity for
recovery-admission reconciliation.

## The two disqualifying findings

**(a) The proposed `may_recover()` heartbeat gate is advisory, not a
hard gate -- the design's central "structurally impossible" claim is
false against the real code it targets.** Traced the real call site in
`core/mission_runner.py:994-1023, 1189-1204`: `guard.may_recover()`'s
`decision.allowed` is used *only* to build a reason string appended to
`approval_reasons` -- nothing ever checks `decision.allowed` again
before `guard.begin_attempt()` at line 1198. If an approver is
configured (the normal operating mode for Tier-3 `/route` recovery), a
human sees "recovery guard denied: reconciliation sweep heartbeat
missing or stale..." and can still approve it, and execution proceeds
-- this applies even to a pre-authorized (Tier-2) service, since `if
not decision.allowed:` alone triggers the approval prompt regardless
of tier. `G0-design-reconciliation-scheduler.md` §3.2's claim ("STRUCTURALLY
IMPOSSIBLE... to ever admit a recovery without the sweep already
alive") holds only in the narrower case where no approver is wired in
at all -- not in the general case Council's own sequencing condition
was written to cover.

**(b) `RecoveryAuthorizer.pre_authorized` is not a complete service
list -- the sweep as designed would silently skip real claims.**
`_guard_for(service)` and `guard.begin_attempt()` are reachable for
*any* non-`FORBIDDEN` service, including a `REQUIRES_APPROVAL`
(Tier-3, non-pre-authorized) service a human approves once. That
service gets a real, durable claim row and reservation lease entirely
outside `rt.recovery.pre_authorized`. `core/reconciliation_sweep.py`,
as designed to sweep only `pre_authorized`, would never reconcile a
crash on such a claim -- exactly the unbounded-lockout failure mode
this whole mechanism exists to eliminate. §3.1's "complete by
construction, not merely a convenient subset" is false against the
current, real `core/mission_runner.py` GATE 5 -- not a hypothetical
future gap, as §7's hedge implies, but a present one.

Both findings share a root cause: the design reasoned about
`RecoveryAuthorizer.authorize()` and `PersistentRecoveryGuard.may_recover()`
in isolation and never traced their real caller,
`MissionRunner.run_step()` GATE 5, all the way through -- the exact
"verified, not assumed" discipline the document repeatedly claims for
itself elsewhere in its own text.

## Prototype attack results (real threads, real SQLite)

- **Fail-closed bootstrap**: PASS as coded. No heartbeat row -> DENY
  across multiple services; fresh heartbeat -> delegates to base;
  stale (>900s) -> DENY; boundary behaves exactly as written. (The
  mechanism itself is sound -- the problem is that `DENY` from
  `may_recover()` doesn't actually block anything, per finding (a).)
- **Heartbeat race, steady state**: PASS. 8 writers + 4 readers, 2s
  real hammering, 3428 write attempts / 61752 reads, 0 errors, 0
  corrupt reads -- the design's "lost CAS is harmless" claim confirmed.
- **Heartbeat race, cold start (new finding, not named in the design)**:
  8 threads racing the literal first-ever heartbeat write on a
  nonexistent DB -- 7/8 raised uncaught `sqlite3.OperationalError:
  database is locked` during `CampaignStateStore.__init__`'s WAL-mode
  setup. Not fatal (fails safe: heartbeat stays unwritten, admission
  stays denied), but this is the exact cold-start SQLite hazard
  `G1-review-implementation.md` (the RecoveryGuard leg's own
  implementation review) already had to work around ("schema
  pre-warming... stores constructed once in the main thread before
  workers start") -- the design does not mention it, despite this same
  leg having already discovered and documented this exact class of
  issue for a structurally identical store.
- **"No new race surface" claim**: PASS, and strengthened beyond the
  design's own citation. The design cites `G1-review-v8.md`/
  `G1-review-implementation.md` as already covering "a reconciler races
  a live claimant" -- true, but neither of those reviews tested more
  than one concurrent reconciler thread, which a periodic sweep
  introduces as a real possibility (a slow pass overlapping the next
  scheduled tick). This review ran 4 live callers against 3
  simultaneous `reconcile_service()` callers -- 30 admissions, 16
  genuine reconciler-wins, 0 unexpected exceptions, 0 stuck claims at
  quiescence. Closes this specific gap in the design's own citation
  and confirms it holds.
- **Timing bound**: holds comfortably in the normal case (a 25-service
  sweep pass: 21-84ms, ~0.03% of the 300s interval), but the design's
  arithmetic does not budget for its own sequential per-service loop
  under contention -- at 10/25 services each hitting the shared 30s
  SQLite busy-timeout in one pass, cumulative pass duration
  approaches the sweep interval itself, meaning the next scheduled
  tick could be starved and effective staleness could exceed the
  claimed ~6.5-minute bound. Disclosed as an unbudgeted degraded-mode
  gap, not a normal-mode failure.

## Per-service-failure/heartbeat tradeoff

Right general direction (decoupling the global heartbeat from
per-service success avoids an availability cascade), but the design's
own resolution -- naming it as "a real open question for the next
review" -- understates it for a safety-critical system: a
permanently-misconfigured service's reconciliation failure has no
signal beyond an unread stdout JSON line, with no proposed alerting
integration. Compounds finding (b): a non-swept service failing
silently forever is a real, standing hazard, not a footnote.

## Frozen/protected files

`git diff --stat` and `git status --porcelain` against all nine
protected files (`core/route_entrypoint.py`, `core/mission_runner.py`,
`core/campaign_state.py`, `infrastructure/guards.py`,
`infrastructure/persistent_guards.py`, `core/recovery_authorization.py`,
`core/persistent_recovery_authorizer.py`, `core/bootstrap.py`,
`core/continuous_cycle.py`) return empty.

## Overall verdict

**FAIL.** The mechanics the design invented (heartbeat CAS, sweep
loop, `reconcile_service()` reuse) survive real adversarial attack
cleanly on their own terms. But its two load-bearing safety claims --
structural fail-closedness and service-list completeness -- are false
against the real, unmodified `core/mission_runner.py` GATE 5 the
mechanism will actually run inside, discoverable by tracing the same
call sites the design cites but does not follow all the way through.
This requires a revision, not a redesign from scratch: the underlying
sweep/heartbeat architecture is sound; what needs to change is (1)
where the heartbeat check is enforced (a hard gate inside
`begin_attempt()`, not an advisory signal inside `may_recover()`) and
(2) how the sweep determines which services to reconcile (derived from
real claim rows that exist, not from a pre-authorization list that
does not capture every service that can acquire a real claim).

## Test harness

All files outside the repository, nothing committed: `sweep_proto.py`,
`test1_failclosed.py`, `test2b_heartbeat_race_full.py`,
`test3_reconcile_race.py`, `test4_timing.py`, under the session
scratchpad directory.
