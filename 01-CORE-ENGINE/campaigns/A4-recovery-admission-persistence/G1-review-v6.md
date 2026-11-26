# A4 Recovery-Admission Persistence — G1 Review, v6

**Reviewing: `G0-design-v6.md`'s `_clear_own_marker()` cleanup fix.**
**Status: FAIL.**

Built a faithful implementation of v6's full mechanism, subclassing the
real, unmodified `infrastructure.guards.RecoveryGuard`, persisting
through the real, unmodified `core.campaign_state.CampaignStateStore`
and `RecoveryReservationStore`. Repository confirmed unmodified.

## What v6's targeted fix genuinely closes

The exact scenario `G1-review-v5.md` demonstrated (an ordinary, live
refusal orphaning a marker) is closed: 100/100 sequential trials, and
41/50 threaded trials show correct behavior (the other 9/50 exhibit a
*different*, newly-found defect below, not a recurrence of the fixed
one). `_clear_own_marker()` itself never raises under real forced
exhaustion (deterministic test: exactly 9 `transition()` calls, outcome
always `RecoveryInFlight`, never a cleanup exception) — matching the
design's own disclosed, not-overclaimed contract. Full 9-check
regression suite passes.

## The new, disqualifying finding

**`G-MARKER-SLOT-CLOBBER-1` (severe, new, structurally different from
every prior finding on this gate).** The `_pending_claim` marker is a
single, service-scoped slot. Phase 0 writes it gated only by
`CampaignStateStore`'s generation CAS ("has the row changed since I
last read it"), never by "does the existing marker belong to a
different, still-live claim." When two genuinely simultaneous callers
race for the same service: caller A's Phase 0 succeeds, A's Phase 1
legitimately wins the real reservation lease — then caller B's Phase 0
write lands *before A reaches Phase 2*, silently overwriting A's marker
with B's. B is then correctly, routinely refused at Phase 1 (A's real
lease is held) and — per v6's own fix — runs `_clear_own_marker()`,
which finds the *current* marker (now B's own, since it clobbered A's)
and correctly clears it. A then reaches Phase 2, finds the marker gone,
and — per v5's fix — raises `ClaimReconciled`, aborting as if
reconciled away, even though A never crashed and genuinely won the real
lease. A's real lease is never released (per v5's own design, no
`begin_attempt()` that raised is ever followed by `end_attempt()`), so
it leaks for the full `lease_seconds` (24h default). In the common
branch, the marker slot ends up empty after B's cleanup, so
reconciliation later finds **nothing to act on** — no phantom failure,
no breaker trip, no audit signal at all. A silent, full-length
admission lockout for a service with a live, legitimate,
successfully-admitted caller, indistinguishable in the audit trail from
an ordinary correct refusal.

This strikes the actual *winner* of a legitimate admission race, not a
refused or crashed caller — a genuinely new attack surface, not a
recurrence of `G-PHASE0-ORPHAN-1` or `G-RECONCILE-COLLISION-1`. It
predates v6 (Phase 0's blind-overwrite and Phase 2's collision check
are unchanged since `G0-design-v4.md`); no prior review surfaced it
because none tested two genuinely simultaneous `begin_attempt()`
callers under real concurrency.

**Real evidence**: deterministic, single-threaded, phase-by-phase
reproduction confirms the mechanism, not a scheduling artifact. Real-
thread reproduction (separate SQLite connections per caller, matching
real cross-process topology): 300 trials, 245/300 (81.7%) correct,
55/300 (18.3%) exhibit the exact signature (both callers refused while
a real lease is held by neither). A downstream check confirms zero
audit signal in the common case.

## Secondary, already-disclosed findings — independently re-confirmed with real numbers

**The residual crash window** (`G0-design-v6.md` §3, disclosed not
fixed) reproduces as expected, and its real timing was measured
directly for the first time: p99 3.164ms uncontended, p99 3.665ms under
16-thread contention — **868x narrower at p99 and 958x narrower at
max** than the original Phase-1-to-Phase-2 window this whole mechanism
was built to close (p99 3182ms under identical contention). The
design's "structurally far smaller" claim is confirmed with real
numbers, not merely plausible-sounding.

**`_clear_own_marker()`'s own exhaustion case** reverts exactly to the
already-disclosed `G-PHASE0-ORPHAN-1`-shaped outcome (confirmed via
forced exhaustion), matching the design's own "no worse than the crash
case" characterization — accurate, not understated.

## Overall verdict

**FAIL.** This is the third consecutive FAIL on this specific gate
(v4, v5, v6), each fix closing the finding it was built for while a
broader "attack the whole mechanism" pass finds something new and
structurally adjacent. This round's finding is qualitatively different
from the first two: it is not an ordering or collision-handling gap in
one code path, but a consequence of the core architectural choice — one
shared marker slot with no per-claim identity — being unable to
distinguish legitimate concurrent claims from each other at all. Recommend
this be escalated per this campaign's own revision-budget governance
rather than attempted as a fourth incremental patch.
