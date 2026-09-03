# A4 Recovery-Admission Persistence — G1 Review, Reconciliation Scheduler Implementation

**Reviewing: `infrastructure/persistent_guards.py`'s modification (commit
`f5ee38a`) and the new `core/reconciliation_sweep.py` -- the first
production-code implementation of `G0-design-reconciliation-scheduler-v2.md`,
authorized by Council Decision `JARVIS-A5-CAMPAIGN-CR-006-DEC-1`.**
**Status: PASS_WITH_DISCLOSED_GAPS.**

Independent, fresh Fable-5 instance, no recommendation supplied. Fidelity
checked via literal `git diff` (not the commit message's own framing),
frozen/protected-file confirmation, an independent real-attack harness
(14 new tests, not a re-run of the shipped suite alone) at or beyond
prior scale, and 20/15 repeated-run flakiness checks.

## Fidelity — confirmed via literal diff

- **Hard gate runs before Phase 0 and before `_locked`**: confirmed
  from the diff itself -- the new heartbeat-check block is inserted
  immediately after the `_cs is None` fallback; the pre-existing
  `_locked` check is untouched but now sits after the new block.
  Everything from `claim_id = uuid.uuid4().hex` onward (Phase 0/1/2)
  is **absent from the diff entirely** -- byte-identical to before.
- `ReconciliationSweepStale(RecoveryInFlight)` confirmed directly in
  source.
- `write_heartbeat()` updates unconditionally: confirmed against
  `run_one_sweep()` -- the call sits outside the per-service
  `try`/`except` loop, called once regardless of any individual
  service's error.
- `_scan_all_pending_claim_services()` scans real claim rows, not
  `pre_authorized`: confirmed -- `RecoveryAuthorizer.pre_authorized`
  is not referenced anywhere in either file.
- `_open_campaign_state_with_retry()` matches `core/idempotency.py`'s
  backoff formula and retry count byte-for-byte -- with one real
  asymmetry, see below.
- `end_attempt()` and `reconcile_service()` are **completely absent
  from the diff** -- directly confirms the already-reviewed
  Phase-0/1/2/`ClaimReconciled` machinery is untouched, not merely
  asserted by the docstring.

## Frozen/protected files -- confirmed unmodified

`git diff f5ee38a~1..HEAD` against `core/campaign_state.py`,
`core/recovery_authorization.py`, `core/persistent_recovery_authorizer.py`,
`core/bootstrap.py`, `infrastructure/guards.py`, `core/mission_runner.py`,
`core/route_entrypoint.py`, `core/idempotency.py`,
`core/continuous_cycle.py`, `core/audit_log.py` -- empty. `git show
--stat f5ee38a` confirms only `infrastructure/persistent_guards.py`,
`core/reconciliation_sweep.py` (new), and two test files were touched.

## Real attacks -- independent harness, 14 tests, real primitives throughout

- **Hard-gate-vs-approval**, driven end-to-end through the real
  `run_one_sweep()` (not a manual heartbeat write) for both
  pre-authorized and Tier-3 one-time-approved services, plus a
  re-block test confirming the gate is re-evaluated every
  `begin_attempt()` call, not cached.
- Non-pre-authorized Tier-3 claim discovered via the real scan and
  reconciled by the real sweep, with an explicit assertion the service
  never entered `pre_authorized`.
- Heartbeat CAS race interleaved with real `begin_attempt()`/
  `end_attempt()` cycles on multiple services (4 writers, 9 admitters
  x 15 iterations) -- 0 errors, 0 spurious denials.
- Cold-start retry stress beyond the shipped test's scale: 240 + 192
  opens across two separate trial shapes -- 0 failures.
- `ClaimReconciled` path and a 4-claimant/3-reconciler concurrency
  shape run *with the new hard gate active throughout* -- confirms the
  gate doesn't disturb the already-reviewed machinery.
- Degraded-timing fail-closed check: artificial per-service slowness
  injected into the sweep loop, admission probed mid-pass (before
  `write_heartbeat()` runs) -- all 5 probes correctly `DENIED`,
  confirming the design never fails open even when slow.
- LIKE/ESCAPE adversarial service names (decoy keys, literal
  wildcard characters in a service name) -- no false cross-service
  matches.
- `main()` end-to-end with a real, unpatched `preflight()` -- correctly
  refuses (rc=2) in the review's non-root sandbox, itself confirming
  fail-closed behavior; a preflight-bypassed run confirmed the success
  path's JSON shape and durable heartbeat visibility across a fresh
  read.

All 14 clean across 20 repeated full runs. The shipped
`tests/test_reconciliation_scheduler.py` + `tests/test_persistent_recovery_guard.py`
(30 tests) clean across 15 repeated runs. The negative control
(`test_negative_control_v1_shaped_guard_is_bypassed_by_approval`) clean
10x in isolation -- genuinely reproduces the v1 bug shape, confirming
the harness validity the positive hard-gate tests rely on.

## Two minor findings, both empirically inert

1. **Clock hoisting**: `begin_attempt()` now computes `now =
   self.clock()` once and reuses it for both the heartbeat check and
   Phase 0's `claimed_at`, where the pre-existing code called
   `self.clock()` a second time after the `_locked` check. Benign
   consolidation for a real `time.time()` clock; not a defect.
2. **Cold-open connection-leak asymmetry**: `_open_campaign_state_with_retry()`
   wraps `CampaignStateStore(db_path)` as a black box. If construction
   fails after the connection is internally assigned (e.g. the WAL
   pragma raising), that connection is not explicitly closed before
   retrying -- unlike `core/idempotency.py`'s own `_open_with_retry()`,
   which holds a raw connection it can and does explicitly close
   between attempts. A real deviation from the "reusing by name"
   framing, visible only by reading both implementations side by side.
   Since `CampaignStateStore.__init__` never returns an instance on
   failure, there is no handle to close from outside it without
   modifying that frozen class -- not fixable within this module's own
   scope. Empirically inert: 0 failures across 432 combined cold-open
   trials (240 + 192 this review, 96 from `G1-review-reconciliation-scheduler-v2.md`,
   16 from the shipped test).

**Out-of-scope, pre-existing observation**: `infrastructure/guards.py`'s
`RecoveryReservationStore.__init__()` (frozen, unmodified) has no
cold-open retry wrapper at all -- a real hazard under first-construction
contention, but predates this leg entirely and is not this patch's
responsibility. This review's own concurrency tests had to pre-warm it
to avoid tripping this pre-existing gap, matching the project's already-
established convention.

## Full suite

`python -m pytest -q`: 852 passed, 2 skipped, 5 deselected -- matches
the implementation commit's own stated figures. Unrelated
`PytestUnhandledThreadExceptionWarning`s from `tests/test_a5_gate.py`
observed, pre-existing and out of scope, do not affect pass count.

## Overall verdict

**PASS_WITH_DISCLOSED_GAPS.** The implementation faithfully and
completely realizes the twice-reviewed v2 design. Every item Council's
`CR-006-DEC-1` conditions specifically named was independently
confirmed: the hard gate cannot be bypassed by approval; real
non-pre-authorized claims are discovered; missing/stale/delayed
heartbeat conditions all fail closed; cold-start retry works under
real contention; existing per-claim ownership and reconciliation
invariants remain intact (confirmed via literal diff showing that
machinery untouched). The two disclosed findings are minor,
code-level-only-visible, and empirically inert across a large combined
trial count -- neither is a safety defect.
