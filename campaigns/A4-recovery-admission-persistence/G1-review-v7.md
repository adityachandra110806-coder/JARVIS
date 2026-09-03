# A4 Recovery-Admission Persistence — G1 Review, v7

**Reviewing: `G0-design-v7.md`'s per-claim-identity redesign, per Council
Decision `JARVIS-A5-CAMPAIGN-CR-002-DEC-1`.**
**Status: FAIL.**

Built a faithful implementation of v7's `PersistentRecoveryGuard`
mechanism (composition/subclass around the real, unmodified
`infrastructure.guards.RecoveryGuard`, driving the real, unmodified
`core.campaign_state.CampaignStateStore` and the real, unmodified
`RecoveryReservationStore` inside `guards.py`). Attacked it with real
threads and real SQLite across ~1,650 real-concurrency trials plus 4
explicit crash-boundary reproductions. Repository confirmed unmodified
(`git diff --stat` on all five protected files returns empty).

## §7 open-question disposition

Design §7 left `scan_prefix()`/`current_owner()` unresolved (neither
exists on the frozen classes today) and offered two non-modifying
paths. The reviewer chose the **read-only external-helper variant**
(`_scan_claim_rows`, `_current_owner` — free functions outside both
frozen classes, opening independent connections, mirroring
`CampaignStateStore.read()`'s and `RecoveryReservationStore.active()`'s
own query shapes exactly) over the shared open-claims-index variant,
since the index variant would need its own CAS-protected shared row —
new contended machinery that exists only for test scaffolding, not
part of what v7 actually claims. Disclosed choice; per the design's
own §7, it does not affect the safety argument either way.

## What v7's redesign genuinely closes

**`G-MARKER-SLOT-CLOBBER-1` (the defect that killed v6) is completely
closed.** 400 real-threaded trials (300 pairwise + 100 six-way
contention, separate SQLite connections per caller, matching real
cross-process topology): exactly one winner every time, 0 clobbers, 0
duplicate resource keys, 0 lease misattributions. The core
architectural claim — per-claim identity via a fresh `claim_id` row,
the reservation lease's `owner_token` literally being the `claim_id` —
holds under real attack, not just by construction.

**All four named crash boundaries behave exactly as claimed.** Before
Phase 0 (nothing persisted, fresh caller unaffected); between Phase
0/1 (`abandoned_before_admission`, lease never claimed so nothing to
release); between Phase 1/2 (`reconciled_crashed`, lease actively
released); after Phase 2 before `end_attempt()` (`reconciled_crashed`,
lease actively released). In every case a fresh caller was admitted
afterward — no permanent lockout in any of the four.

**The central owner-token/claim-id correlation claim holds.** 800
samples over 6 seconds of sustained heavy concurrent load (5 workers,
up to 40 cycles each, randomly simulated crashes, concurrent
reconciler running throughout): 34 raw snapshot anomalies, all
confirmed as artifacts of the sampler's own non-atomic two-store read,
never a token belonging to no claim this service ever had — 0 genuine
violations. Final quiescent state clean.

**Neither of the two previously-fixed defects on this gate regressed,
with real numbers.** G-RECONCILE-COLLISION-1 shape (a live
Phase-1-to-Phase-2 caller racing a reconciler): 100 real-threaded
trials, 89 genuine collisions actually reproduced, 100% correctly
raised `ClaimReconciled`, 0 silent-admit recurrences.
G-PHASE0-ORPHAN-1 shape (an ordinary refusal must never phantom-fail a
different, genuinely-succeeding holder): 50 trials, 0 misattributions.

**`_terminate_own_claim()`'s retry exhaustion behaves exactly as
claimed.** Forced exhaustion confirms exactly `MAX_RETRIES=8`
attempts, silent give-up, no lease ever leaked, an unrelated
occupier's lease untouched throughout, and reconciliation later cleans
up the orphaned row correctly.

## The new, disqualifying finding

**`G-ENDATTEMPT-BOOKKEEPING-DIVERGENCE-1` (new, structurally distinct
from every prior finding on this gate).** `end_attempt()`'s design
(§4) computes `won = self._cs.transition(...)` once and gates only the
*lease release* on `won is not None` — the surrounding `try` block
that mutates `self._locked`, `self.consecutive_failed_recoveries`, and
`self.breaker` runs **unconditionally**, regardless of whether this
call's own CAS actually won. `end_attempt()` contains no retry loop at
all (unlike `_terminate_own_claim()`'s bounded retry, or v3-v5's Phase
2 retry loop) — a single-shot transition. When a reconciler wins that
one CAS attempt in the narrow window between `end_attempt()`'s
`read()` and its own `transition()` call, the row is correctly
persisted as `reconciled_crashed`, but the still-alive caller's
`end_attempt()` returns normally (never raises) and still applies its
own belief about `recovered` to the guard's durable counters/breaker
(`RecoveryGuard.to_dict()`/`from_dict()` is this module's own
documented persistence mechanism governing *future* admission
decisions) — now silently disagreeing with the officially-recorded
disposition. Design §6's claim that "the loser of that specific CAS is
well-defined and detectable" is true only for the release decision; it
is not true for the bookkeeping.

**Real evidence**: reproduced deterministically twice (a hook-forced
interleaving, and a forced single-attempt CAS loss), then confirmed
under genuine OS thread scheduling with no synchronization hook: 1/150
real-threaded trials (0.67%) hit the exact signature —
`end_attempt()` returned normally, the persisted disposition was
`reconciled_crashed`, and the in-memory failure counter still
incremented 0→1. Calibration showed `reconcile_service()` takes
~22-33ms end-to-end on this machine; the reproduction used a
deliberately widened window (a 2ms inserted sleep) to make the race
tractable to hit in 150 trials — the natural, un-widened window is
almost certainly narrower, but real threads hit it without any forced
ordering, which is the bar this campaign holds itself to.

**Why this does not qualify as a disclosable-not-fixed residual**
under this campaign's own established bar (`G0-design-v6.md` §3:
conservative-direction AND anomaly-triggered, both required): in the
sub-case where the caller's real outcome was `recovered=True` but
reconciliation declared it crashed, the silent counter reset /
breaker-close is **non-conservative** — it can loosen the breaker
based on racy, non-durably-confirmed information, directly
contradicting the officially-recorded `reconciled_crashed`
disposition for the same attempt. Lease integrity itself is never
corrupted by this finding — 0/150 dangling or double-claimed leases
across all real-thread trials in this review. This is specifically a
guard-state divergence, not a lease-safety bug, but it is still a
safety-relevant divergence: it can affect whether the breaker opens or
stays closed for subsequent recovery decisions on this service.

## Overall verdict

**FAIL.** This is the fourth consecutive FAIL on this gate overall
(v4, v5, v6, v7), and the first cycle of the redesign track Council
authorized (`CR-002-DEC-1`). Unlike v4/v5/v6's three findings — each a
consequence of the shared-marker-slot architecture itself, which is
why Council ordered a structural redesign rather than a fifth
incremental patch on v6 — this finding is a narrow, local gating bug
in one method of an otherwise-validated architecture: v7's core
per-claim-identity mechanism, the crash-boundary handling, and the
owner-token/claim-id correlation invariant all hold under real attack.
The fix does not require another redesign: gate the bookkeeping
mutation in `end_attempt()` on `won is not None` the same way the
lease release already is (or re-`read()` after a lost CAS and honor
`state == "terminal"` by raising `ClaimReconciled` instead of applying
local counters). Recommend a targeted v8 addressing this specific gap,
with its own independent review re-confirming items 1-3 and 6-7 above
still hold (regression) plus real reproduction of this fix under the
same real-thread race harness -- not a fifth architectural attempt.

## Test harness

All files outside the repository, nothing committed:
`persistent_recovery_guard.py` (implementation) and
`test_1_concurrent_begin.py`, `test_1b_multiway_begin.py`,
`test_2_crash_boundaries.py`, `test_3_live_vs_reconciler.py`,
`test_3b_real_thread_race.py`, `test_4_retry_exhaustion.py`,
`test_6_owner_correlation.py`, `test_7_regression.py` (attacks), under
the session scratchpad directory.
