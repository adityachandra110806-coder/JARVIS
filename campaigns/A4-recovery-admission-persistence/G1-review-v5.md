# A4 Recovery-Admission Persistence — G1 Review, v5

**Reviewing: `G0-design-v5.md`'s `ClaimReconciled` collision fix.**
**Status: FAIL.**

Commissioned to re-attack the exact scenario that broke v4, verify safe
propagation through real `mission_runner.py` exception handling, and
run a full regression sweep. Built a faithful implementation of v5's
full mechanism (all of v4's, with Phase 2's collision branch raising
`ClaimReconciled` instead of returning, and Phase 0's collision branch
raising a specific `RecoveryInFlight`), subclassing the real,
unmodified `infrastructure.guards.RecoveryGuard`, persisting through
the real, unmodified `core.campaign_state.CampaignStateStore` and
`RecoveryReservationStore`, wired through a real `core.bootstrap.Runtime`
and `core.mission_runner.MissionRunner`. Repository confirmed
unmodified.

## What v5's targeted fix genuinely closes

**`G-RECONCILE-COLLISION-1` is confirmed closed.** A caller whose claim
is reconciled while genuinely alive now always raises `ClaimReconciled`
before it can return normally — 20/20 hand-timed trials, 20/20 real-
threaded trials via the actual unmodified `begin_attempt()`. `self` is
never left half-synced (verified: `_locked`/`_reservation_token` stay
at their pre-call values in 100% of trials). `end_attempt()` is never
reachable for that attempt. The real reservation lease's fate matches
the design's own disclosure exactly — still leaked until natural
expiry, neither silently worse nor silently better than claimed.
Propagation through the real `mission_runner.py` call site confirmed
safe: `ClaimReconciled` (as a `RecoveryInFlight` subclass) produces the
same `BLOCKED`/zero-dispatch outcome the existing exception class
already does, via the existing specific handler, with a correctly
distinct audit reason from the separately-confirmed-safe generic
`RetryExhausted` path. Full regression re-run (8 scenarios: both crash
boundaries, the exhaustion-release fallback, both original lost-update
races, same-process staleness, 40-thread `observe()` contention, the
reconciler-vs-reconciler collision) — all pass, across three repeated
runs.

## The new, disqualifying finding

**`G-PHASE0-ORPHAN-1` (severe, new, previously undisclosed).** Phase 0
(the durable marker write) runs unconditionally *before* Phase 1's
admission check, for every `begin_attempt()` call — including one Phase
1 is about to correctly and routinely refuse because a *different*,
genuinely-still-in-flight (never crashed) attempt already legitimately
holds the lease. That ordinary, correct refusal never reaches Phase 2
(the only place a marker is cleared), so the refused caller's own
freshly-written marker is left durably orphaned. Once it goes stale,
reconciliation finds it, sees the *other* caller's real lease still
active, and applies the "hard case" compensating-failure semantics —
incrementing `consecutive_failed_recoveries` (and potentially opening
the breaker) for an attempt that never failed and may still be
succeeding. This directly contradicts `G0-design-v4.md` §3's own
inline safety claim ("no real admission was ever granted" when Phase 1
raises) — false for exactly the realistic, common case, since Phase 1
raises *precisely because* another caller's real lease is held.
Reproduced directly: a real holder's lease active, a real second
caller's ordinary refusal, an orphaned marker, and — after the grace
period — a phantom failure recorded against the real, still-in-flight
holder. A follow-up run shows this can double-count a single genuine
failure (phantom + real = 2, not 1), letting the breaker trip earlier
than the operator-configured policy intends.

## Secondary, minor finding

**`G-RESERVATION-DB-PATH-RESET`**: `reservation_db_path` (an ordinary
field, not `init=False`, unlike `_reservation_store`/
`_reservation_token`) is silently reset to `None` on every sync, the
same class of issue `G1-review-v3.md` already flagged for `_locked`.
Currently inconsequential in the real wiring (`_guard_for()` calls
`use_reservation_store()` exactly once, before any mutating call ever
runs), named for completeness.

## Overall verdict

**FAIL.** v5's own targeted fix is real and correctly verified. But the
review this campaign commissions for every revision is not scoped to
"does the named fix work" alone — it is scoped to attacking the whole
mechanism, and this pass found a new, severe, undisclosed defect one
level upstream of what v5 touched. Not ready to close G-STRUCT-1. Fix
direction: a marker must not be allowed to outlive an ordinary,
non-crash Phase-1 refusal — the refused caller, still alive, should
clean up its own marker before propagating the refusal, closing the
demonstrated case; a crash strictly within the narrow Phase-0-to-Phase-1
window (no I/O in that gap) is a materially different, narrower residual
that must be named explicitly, not silently assumed solved by the same
fix.
