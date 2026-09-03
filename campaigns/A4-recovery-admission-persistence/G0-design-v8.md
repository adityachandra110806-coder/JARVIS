# A4 Recovery-Admission Persistence — G0 Design, v8

**Status: DESIGN ONLY. Not implementation. Not implementation authorization.**

Closes `G1-review-v7.md`'s FAIL finding
(`G-ENDATTEMPT-BOOKKEEPING-DIVERGENCE-1`) against `G0-design-v7.md`'s
`end_attempt()`. This is a **narrow, local fix**, not a further
architectural attempt — `G1-review-v7.md` confirmed v7's core
per-claim-identity redesign (§2 of `G0-design-v7.md`), all four named
crash boundaries, and the owner-token/claim-id correlation invariant
all hold under real attack (~1,650 trials), and that neither of v4/v5's
previously-fixed defects regressed. Only `end_attempt()` changes here;
`G0-design-v7.md` §1-§3 and §5 (Phase 0/1/2, reconciliation) are
unchanged and unaffected. `G0-design.md` through `G0-design-v7.md` are
preserved unmodified as the historical record.

This is cycle 2 of the redesign track Council authorized in
`JARVIS-A5-CAMPAIGN-CR-002-DEC-1` (v7 was cycle 1) — within this
campaign's own charter §25 revision-budget (3 cycles before mandatory
re-escalation), not a fresh Council request.

## 1. What `G1-review-v7.md` found, restated precisely

`end_attempt()` (`G0-design-v7.md` §4) computes `won =
self._cs.transition(...)` exactly once — a single-shot CAS, no retry
loop — and gates only the **lease release** on `won is not None`. The
bookkeeping mutation (`self._locked`, `self.consecutive_failed_
recoveries`, `self.breaker`) runs inside the same `try` block but is
**not** gated on `won` at all — it executes regardless of whether this
call's own CAS actually won the row. When a reconciler wins that CAS
in the narrow window between `end_attempt()`'s `read()` and its own
`transition()` call, the row is correctly persisted as
`reconciled_crashed`, but the still-alive caller silently applies its
own possibly-stale belief about `recovered` to the guard's *durable*
counters/breaker anyway — state that governs future admission
decisions for this service, now disagreeing with the officially
recorded disposition for this exact attempt. Reproduced under genuine
OS thread scheduling: 1/150 real-threaded trials.

## 2. Fix — every effect of `end_attempt()` is gated on the same CAS result, not just the release

```python
def end_attempt(self, recovered: bool) -> None:
    claim_id = self._claim_id
    resource_key = self._claim_resource_key
    row = self._cs.read(resource_key)
    outcome = "succeeded" if recovered else "failed"

    if row is None or row.state == "terminal":
        # Already reconciled before this call even read the row --
        # unchanged from v7.
        self._locked = False
        self._reservation_token = None
        self._claim_id = None
        self._claim_resource_key = None
        raise ClaimReconciled(
            f"recovery already in flight for {self.service}: this "
            f"attempt's own claim was reconciled before it could report "
            f"its result"
        )

    won = self._cs.transition(resource_key, row.generation, "admitted", "terminal",
                               {**row.payload, "outcome": outcome})

    if won is None:
        # v8 fix: a reconciler won THIS EXACT CAS, in the window
        # between the read() above and this transition() call --
        # v7's own claim (G0-design-v7.md §6: "the loser of that
        # specific CAS is well-defined and detectable") must apply to
        # EVERY effect of this call, not only the lease release.
        # Treat identically to the already-terminal case just above:
        # this call's own belief about `recovered` must never be
        # applied to self.consecutive_failed_recoveries or self.breaker
        # once the durable disposition has been decided by someone
        # else. No new state is introduced here -- this is the same
        # abort-instead-of-diverge discipline G1-review-v4.md
        # originally established for begin_attempt(), now applied to
        # the one call site that was missing it.
        self._locked = False
        self._reservation_token = None
        self._claim_id = None
        self._claim_resource_key = None
        raise ClaimReconciled(
            f"recovery already in flight for {self.service}: this "
            f"attempt's own claim was reconciled before it could report "
            f"its result"
        )

    # This call's CAS won -- the durable disposition IS this call's
    # own `outcome`. Bookkeeping and release both proceed together,
    # both licensed by the same `won is not None` fact.
    self._locked = False
    if recovered:
        self.consecutive_failed_recoveries = 0
        self.consecutive_unhealthy = 0
        if self.breaker is BreakerState.HALF_OPEN:
            self.breaker = BreakerState.CLOSED
    else:
        self.consecutive_failed_recoveries += 1
        if self.breaker is BreakerState.HALF_OPEN:
            self._open(self.clock())
        elif self.consecutive_failed_recoveries >= self.policy.open_after_consecutive_failures:
            self._open(self.clock())
    try:
        if self._reservation_store is not None:
            self._reservation_store.release(self.service, claim_id, self.clock())
    finally:
        self._reservation_token = None
        self._claim_id = None
        self._claim_resource_key = None
```

**Why this closes the finding completely**: there is now exactly one
fact this method ever branches on — whether its own `transition()`
call won — and every effect (`_locked`, breaker/counter bookkeeping,
lease release, instance-state cleanup) is downstream of that one fact,
none of them independently gated as v7 had it. The `try`/`finally`
that v7 needed specifically to protect the lease release from running
after ungated bookkeeping is no longer necessary for that purpose (a
plain `finally` remains for instance-state cleanup, matching this
codebase's existing `RecoveryGuard.end_attempt()` convention of
clearing token state unconditionally after resolving it either way).

**What does not change**: the reproduction rate this closes was
already narrow (1/150 under a deliberately widened window) — this fix
does not change that the underlying live-caller-vs-reconciler race
itself is inherent (§6 of `G0-design-v7.md`, unchanged, still
disclosed not eliminated). It changes what happens when the race is
lost: from "silently diverge the durable guard state" to "raise,
matching the already-established pattern for every other
already-resolved-by-someone-else case in this leg's history."

## 3. Named, not yet verified — the next review's job

`ClaimReconciled` was originally introduced (`G0-design-v5.md`) as a
`begin_attempt()`-time exception, and `G1-review-v5.md` traced its
propagation through `core/mission_runner.py`'s existing exception
handling at the `begin_attempt()` call site specifically. This
document does not re-verify that the *same* exception, now also
raised from `end_attempt()` — called after dispatch, at a different
point in `core/mission_runner.py`'s GATE 5 sequence — propagates
safely there too. `core/mission_runner.py` is frozen and not modified
by this document; whether its `end_attempt()` call site has equivalent
handling, or needs it, is asserted nowhere here and must be traced
against the real source by the next independent review, exactly as
`G1-review-v5.md` did for the `begin_attempt()` case rather than
assumed identical by symmetry.

## 4. What this revision does not do

Does not modify `infrastructure/guards.py`, `core/campaign_state.py`,
`core/mission_runner.py`, `core/route_entrypoint.py`, or
`core/bootstrap.py`. Does not implement anything. Does not authorize
implementation of anything in this campaign. Does not resolve §3's
open question. **Requires its own independent adversarial review
(regression on `G0-design-v7.md`'s items 1-3 and 6-7, plus real
reproduction of this fix under the same real-thread race harness
`G1-review-v7.md` used) before Council may reconsider G-STRUCT-1's
disposition, per `CR-002-DEC-1`'s conditions.**

## 5. Updated unresolved-questions list

1. ~~`G-MARKER-SLOT-CLOBBER-1`~~ — closed by the v7 redesign,
   independently confirmed, `G1-review-v7.md`.
2. ~~`G-ENDATTEMPT-BOOKKEEPING-DIVERGENCE-1`~~ — **fixed here**, §2;
   requires its own G1 pass, §4.
3. `end_attempt()`'s `ClaimReconciled` propagation through
   `core/mission_runner.py` — named, not verified, §3.
4. `scan_prefix()`/`current_owner()` non-modifying implementation
   choice — unchanged from `G0-design-v7.md` §7 (external read-only
   helpers, per `G1-review-v7.md`'s disposition).
5. `RECONCILIATION_GRACE_SECONDS`'s concrete value — still named, not
   chosen, unchanged from every prior document on this gate.
6. `lease_seconds` reconsideration for reconciliation-capable guards —
   unchanged, still not decided.
7. G-LOCKED-RESET, G-CAS-CAPACITY — unaffected, ACCEPTED_RESIDUAL_RISK
   per Council `CR-001-DEC-1`, unchanged.
8. Carried forward unchanged: `consecutive_unhealthy`'s missing
   production writer.
