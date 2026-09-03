# A4 Recovery-Admission Persistence — G1 Review, route_entrypoint.py Implementation

**Reviewing: `core/route_entrypoint.py`'s modification (commit `bd89b06`)
-- this campaign's first-ever change to one of its five originally-
frozen files, authorized by Council Decision
`JARVIS-A5-CAMPAIGN-CR-006-DEC-1`.**
**Status: PASS.**

Independent, fresh Fable-5 instance, no recommendation supplied.
Reviewed with real code execution throughout -- real `Runtime`/
`MissionRunner`/`PersistentRecoveryGuard`, a real
`python -m core.reconciliation_sweep` subprocess pass, real
`python -m core.route_entrypoint` subprocess calls with real captured
stdout/exit codes, and a real crash-shaped concurrency race via the
real fake-`systemctl` subprocess injection point this leg's own test
suite already established -- not re-implemented gate logic.

## Fidelity vs. `G0-design-route-entrypoint-propagation.md`

`build_guard_provider()` and the `except ClaimReconciled` clause are
line-for-line what the design and its own prior review specified: exit
code 6, JSON shape exactly `{"error": ..., "reconciled": true}`, no
`halted` key. `ClaimReconciled`'s MRO (`ClaimReconciled ->
RecoveryInFlight -> RuntimeError`) shares no ancestor with
`SystemHalted` or `InvalidId` -- confirmed by direct `issubclass()`
check, not assumed -- so the new clause's ordering relative to the
existing handlers in `main()` is irrelevant to correctness.

## Frozen-file confirmation

`git diff` across the full span from before this leg's implementation
work began through `HEAD` shows exactly three files touched in total:
`core/route_entrypoint.py`, `tests/test_route_entrypoint.py`, and
`HANDOVER.md`. Individually diffed and confirmed zero changes to
`core/mission_runner.py`, `core/campaign_state.py`,
`infrastructure/guards.py`, `infrastructure/persistent_guards.py`
(module code -- the docstring-only accuracy fix in this same session
is separate and non-functional), `core/recovery_authorization.py`,
`core/reconciliation_sweep.py`, `core/bootstrap.py`, `core/safety.py`,
`core/autonomy.py`, `security/scope_guard.py`, `core/audit_log.py`.
Working tree clean.

## The five Council-required scenarios -- 11/11 real checks, all PASS

- **Missing heartbeat**, both a pre-authorized (Tier-2) and a
  Tier-3-approved service: both refused pre-dispatch, `status=blocked`,
  reason citing the missing/stale heartbeat -- via `begin_attempt()`'s
  existing `RecoveryInFlight`-family path, never reaching exit 6.
- **Stale heartbeat**: identical refusal.
- **Fresh heartbeat**: a real `core.reconciliation_sweep.run_one_sweep()`
  pass run first, then real dispatch through `run_one_step()` succeeds
  (`status=dispatched`, real `RecoveryExecutor` result shape).
- **`ClaimReconciled` exit-code/JSON**: forced a real post-dispatch race
  (a concurrent `CampaignStateStore` connection, injected via the real
  `systemctl is-active` subprocess call) -> the real, unmodified
  `main()` exits **6**, stdout is exactly
  `{"error": "...reconciled during dispatch: ...", "reconciled": true}`,
  key set `{"error","reconciled"}` only. The same real `main()` on the
  ordinary happy path exits 0 with no `reconciled` key -- additive-
  only confirmed, not asserted.
- **Crash-and-resume**: a real `PersistentRecoveryGuard.begin_attempt()`
  with no `end_attempt()` (simulated crash) -> a real `run_one_sweep()`
  actively releases the lease -> a subsequent, fresh
  `route_entrypoint`-driven `run_one_step()` for the same service
  dispatches successfully. No permanent lockout.
- **Non-recovery routes unchanged**: real `python -m core.route_entrypoint`
  subprocess calls (both Tier-0 and Tier-3 non-recovery steps) exit 2
  with the same preflight-refusal JSON shape as before, matching the
  pre-existing suite's own subprocess tests. Structurally confirmed by
  source: `mission_runner.py`'s `_guard_for()` is only called `if
  service:` -- `build_guard_provider()`'s closure is provably never
  invoked for a service-less step.

## Subtle-bug hunt

`build_guard_provider(rt)` is constructed fresh inside `run_one_step()`,
itself called fresh per CLI process invocation -- no caching or
cross-step state leakage, confirmed against `MissionRunner.__init__`'s
per-instance `self._guards` cache, which only lives for one process's
one `MissionRunner`. No import shadowing, no MRO surprises, no
variable collisions in the diff.

**One genuine but minor, non-functional finding**: `infrastructure/
persistent_guards.py`'s own module docstring (out of scope for this
specific design, unmodified by commit `bd89b06`) still said "this
module is NOT wired into the real CLI entrypoint" -- stale as of this
commit. Fixed in this same session (docstring-only, no behavior
change, re-verified via import + targeted test run) immediately after
this finding was reported.

## Test suite

Full suite: 852 passed, 2 skipped, 5 deselected, 0 failures (233s).
`tests/test_route_entrypoint.py` run 15/15 times: 22/22 passed every
run, no flakiness.

## Overall verdict

**PASS.** `core/route_entrypoint.py`'s first-ever modification in this
campaign's history is a faithful, correct, additive-only
implementation of the twice-reviewed design. Every scenario Council's
own `CR-006-DEC-1` conditions specifically named was confirmed with
real, end-to-end evidence -- including real subprocess-level exit-code
and JSON verification, the strongest evidence this leg's methodology
has used anywhere in its history. **The RecoveryGuard leg of Decision
D is now fully production-committed and reachable from the real CLI
entrypoint, gated by its own reconciliation-sweep hard gate.**
