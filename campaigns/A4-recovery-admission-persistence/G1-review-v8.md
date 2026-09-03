# A4 Recovery-Admission Persistence — G1 Review, v8

**Reviewing: `G0-design-v8.md`'s `end_attempt()` bookkeeping-gating fix.**
**Status: PASS_WITH_DISCLOSED_GAPS.**

Built a faithful v8 implementation (`PersistentRecoveryGuard`,
composition/subclass around the real, unmodified
`infrastructure.guards.RecoveryGuard`/`RecoveryReservationStore` and
`core.campaign_state.CampaignStateStore`), attacked it with real
threads and real SQLite. Repository confirmed unmodified: `git diff
--stat` / `git status --porcelain` on all five protected files
(`infrastructure/guards.py`, `core/campaign_state.py`,
`core/mission_runner.py`, `core/route_entrypoint.py`,
`core/bootstrap.py`) return empty.

## 1. The specific v7 finding (`G-ENDATTEMPT-BOOKKEEPING-DIVERGENCE-1`) — CLOSED

**Harness validity check**: re-ran the exact forced-interleaving
harness against a faithful copy of v7's *original* buggy
`end_attempt()` — reproduced the divergence 4/4 forced trials,
confirming the harness actually discriminates the bug rather than
passing vacuously.

**Forced/hooked interleaving**: 4/4 trials, v8 correctly raises
`ClaimReconciled` and applies **zero** bookkeeping mutation whenever
the reconciler's CAS wins.

**Genuine, unforced real-thread scheduling**: the window was
calibrated empirically rather than assumed (2ms/12ms gave 0 genuine
contention; measured `reconcile_service()` costs ~13-25ms under real
concurrent load; a 40ms window gave ~20% genuine contention). **150
real-threaded trials, 21 genuine races where the reconciler actually
won against a live caller, 0/150 reproductions** of the divergence
signature `G1-review-v7.md` found 1/150 times against v7.

## 2. Full regression — PASS

| Regression item | Result |
|---|---|
| Four named crash boundaries | PASS — fresh caller admitted after each, no lockout |
| G-RECONCILE-COLLISION-1 shape (real threads) | 100 trials, 9 genuine collisions, 100% raised `ClaimReconciled`, 0 silent-admit |
| G-PHASE0-ORPHAN-1 shape (real threads) | 50 trials, 0 corruption of the genuine holder |
| G-MARKER-SLOT-CLOBBER-1 (real threads) | 150 trials (100 pairwise + 50 six-way), exactly 1 winner every time |
| `_terminate_own_claim` retry exhaustion | Exactly `MAX_RETRIES=8`, occupier untouched, reconciliation cleans up after |
| Owner-token/claim-id correlation (sustained load) | 4s, 5 workers + concurrent reconciler, 166 claim rows, 0 non-terminal at quiescence, 0 misattribution |

One test's initial run flagged an apparent anomaly with
`grace_seconds=0` (a reconciler can legitimately reclaim a lease
microseconds after admission, before real work starts) — investigated
and confirmed to be `G0-design-v7.md` §6's own already-disclosed
"narrowed, not removed" residual, now also confirmed to cover the
admission-to-work window, not only `end_attempt()`'s reporting window.
Not a new defect; the test assertion was corrected to check the
promised invariant rather than an unpromised one.

## 3. `mission_runner.py`/`route_entrypoint.py` propagation (`G0-design-v8.md` §3's open question) — answered, with a real gap

Live-confirmed with a real `core.bootstrap.Runtime`, real
`MissionRunner`, and a forced CAS-loss at the exact
`_close_recovery()` call site.

- `begin_attempt()`'s `ClaimReconciled` is caught by the existing
  `except RecoveryInFlight:` at its call site (a `RecoveryInFlight`
  subclass, per `G1-review-v5.md`) — never reaches dispatch. Safe by
  construction, as already established.
- `end_attempt()`'s `ClaimReconciled` has no specific handler at any
  of its 3 call sites. Live-confirmed: dispatch genuinely happened,
  the exception propagated completely uncaught out of `run_step()` —
  because `state["dispatched"]` is already `True`, `run_step()`'s
  generic `except Exception: if state["dispatched"]: raise`
  unconditionally re-raises. This is `mission_runner.py`'s own
  documented, deliberate discipline ("never claim a step didn't run
  when it may have"), not a hole in that module. Live-confirmed
  downstream effects are sound: ledger shows `COMPLETED` (no
  double-dispatch risk on resume), blast-radius `record_recovery()`
  still ran (via `_close_recovery`'s own `finally`), guard instance
  state cleanly reset, and `AuditLog.reconstruct()` correctly resolves
  to `UNKNOWN` ("intent recorded, no outcome") — never a false
  DENIED/FAILED claim.
- At `core/route_entrypoint.py`'s `main()`, only `SystemHalted` and
  `InvalidId` are caught (confirmed by direct source reading —
  unambiguous). `ClaimReconciled` is neither, so it would propagate to
  Python's default handler: an unhandled traceback, a non-contractual
  exit code, and no JSON printed at all — breaking
  `route_entrypoint.py`'s own documented "always printed" output
  guarantee (unlike `SystemHalted`, which prints a structured error
  and exit code 4).
- **Important caveat, narrowing this to a currently-dormant gap**:
  `route_entrypoint.py`'s `run_one_step()` has no `guard_provider`
  injection seam today — `MissionRunner` always falls back to the base
  `RecoveryGuard`, never `PersistentRecoveryGuard`. This exact failure
  mode cannot occur through the real CLI entrypoint *today*. It
  becomes live the moment this mechanism is actually wired into
  `route_entrypoint.py` — which has not happened; this entire leg
  remains design-and-review only. Must be addressed (e.g. an `except
  ClaimReconciled` alongside `SystemHalted` in `main()`) as part of
  that future integration, not assumed safe by symmetry with
  `begin_attempt()`.

## 4. v8's structural simplification — one real, new, disclosed finding

No discrepancy found between v7 and v8 for the
`self._reservation_store is None` case — both skip release and reset
state correctly.

**New finding**: v8 removed the enclosing `try`/`finally` v7 had
around bookkeeping. If the bookkeeping mutation itself raises (e.g. an
injected `clock` callable failing inside `_open(self.clock())`) after
`won is not None` but before the release/cleanup block, v8 leaves
`_locked=False` while the SQLite lease is **never released** and
`_reservation_token`/`_claim_id`/`_claim_resource_key` are **never
cleared** — a real lease leak. Side-by-side comparison against v7's
original nested `try`/`finally` (which does not leak in the identical
scenario) confirms this is v8-introduced, not inherited.

**Disposition**: satisfies this campaign's own established disclosure
bar (`G0-design-v6.md` §3: conservative-direction AND
anomaly-triggered, both required). Narrow precondition — the
bookkeeping/clock call must itself raise, which nothing in this leg's
normal operation does. Conservative direction — a stuck, unexpired
lease causes `RecoveryReservationStore.claim()`'s conditional UPSERT
to keep refusing new attempts, a spurious lockout (bounded by
`lease_seconds`), not a double-admission or a silent divergence.

## 5. Incidental, pre-existing finding (not a v8 regression)

`G0-design-v7.md` §3's `begin_attempt()` pseudocode —
`if not (self._reservation_store is not None and
self._reservation_store.claim(...))` — always evaluates `True` when
`self._reservation_store is None` (`not(False and X)` is always
`True`), so `begin_attempt()` unconditionally refuses in
store-less mode, unlike the base `RecoveryGuard.begin_attempt()`'s
real pattern. Confirmed live. v8 does not touch `begin_attempt()`, so
this is inherited unchanged from v7 — noted for completeness, not
attributable to this revision.

## Overall verdict

**PASS_WITH_DISCLOSED_GAPS.** The specific finding v8 targeted
(`G-ENDATTEMPT-BOOKKEEPING-DIVERGENCE-1`) is genuinely closed with
strong, real-concurrency evidence (150 real-threaded trials, 21
genuine races, 0 reproductions), and nothing from v4 through v7's
history regressed. Two real, disclosed gaps remain, neither
reproducing the original non-conservative hazard (silent
breaker/counter divergence) and both failing toward refusal/crash
rather than silent wrongness:

- `G-ENDATTEMPT-BOOKKEEPING-LEAK-1` (new, this review): a narrow,
  anomaly-triggered, conservative-direction lease leak if the
  bookkeeping mutation itself raises.
- `G-ROUTEENTRYPOINT-PROPAGATION-1` (new, this review, currently
  dormant): `end_attempt()`'s `ClaimReconciled` has no handler at
  `route_entrypoint.py`'s `main()`, which would break its "always
  prints JSON" guarantee -- inert today only because no injection
  seam yet wires `PersistentRecoveryGuard` into the real CLI
  entrypoint.

This is the first non-FAIL verdict on this gate's history (v4, v5,
v6, v7 all FAIL). Recommend this evidence, together with both new
disclosed gaps, be returned to Council for gap-disposition and
Decision-D-implementation-authorization consideration per
`CR-002-DEC-1`'s own conditions ("must pass ... before G-STRUCT-1 or
Decision D may close") -- not self-dispositioned here, matching this
campaign's established practice that gap disposition for a blocking
gate is a Council decision (`CR-001-DEC-1`'s own precedent for
G-LOCKED-RESET/G-CAS-CAPACITY).

## Test harness

All files outside the repository, nothing committed:
`persistent_recovery_guard.py` (implementation) and
`test_0_harness_sanity_v7_bug.py` through
`test_10_mission_runner_propagation.py` (attacks), under the session
scratchpad directory.
