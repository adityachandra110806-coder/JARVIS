# A4 Recovery-Admission Persistence — G0 Design, v6

**Status: DESIGN ONLY. Not implementation. Not implementation authorization.**
Closes `G1-review-v5.md`'s FAIL finding (`G-PHASE0-ORPHAN-1`) against
`G0-design-v5.md`. `G0-design.md` through `G0-design-v5.md` are
preserved unmodified as the historical record; `G-RECONCILE-COLLISION-1`
(v5's own fix) is unaffected and independently re-confirmed correct by
`G1-review-v5.md` itself — unchanged here.

## 1. What `G1-review-v5.md` found, restated precisely

Phase 0 (the durable pending-claim marker write) runs *before* Phase
1's admission check (the reservation-lease claim), for every
`begin_attempt()` call. When Phase 1 correctly and routinely refuses —
because a *different*, genuinely-still-in-flight, never-crashed caller
already legitimately holds the lease — the refusing caller's own
just-written marker is never cleared (only Phase 2 clears a marker, and
a refused caller never reaches Phase 2). Reconciliation later finds
this orphaned marker, sees *a* lease active (the genuine holder's,
unrelated to the marker), and misattributes a phantom failure to that
genuine, still-succeeding attempt. `G0-design-v4.md` §3's own inline
justification for writing the marker first — "if this raises, the
marker written above is orphaned with NO lease held" — is simply false
for this case: Phase 1 raises *because* a lease *is* held, just not by
this caller.

## 2. Fix — a caller that is itself refused must clean up its own marker

The caller is still alive when an ordinary (non-crash) Phase 1 refusal
occurs — it is running the very code that receives `RecoveryInFlight`
from `RecoveryReservationStore.claim()`. Nothing prevents it from
clearing its own, just-written marker before propagating that refusal:

```python
def begin_attempt(self) -> None:
    # Phase 0: unchanged from v4/v5 -- write the durable pending-claim
    # marker before attempting admission, so the FULL crash window
    # (including a crash before Phase 1 ever runs) remains covered.
    generation, working = self._read_fresh()
    marker_token = uuid.uuid4().hex
    working._pending_claim = {"token": marker_token, "claimed_at": self.clock()}
    won = self._cs.transition(self._key, generation, "active", "active", working.to_dict())
    if won is None:
        raise RecoveryInFlight(
            f"recovery already in flight for {self.service}: lost the "
            f"claim-marker race to a concurrent begin_attempt()"
        )
    self.__dict__.update(working.__dict__)

    # Phase 1 (revised): on an ORDINARY, live refusal -- this process is
    # still running, still holds no lease, and knows definitively that
    # IT was not admitted -- clear its own marker before propagating,
    # so reconciliation can never find it and misattribute a phantom
    # failure to whichever OTHER caller actually holds the real lease.
    if self._locked:
        self._clear_own_marker(marker_token)
        raise RecoveryInFlight(f"recovery already in flight for {self.service}")
    now = self.clock()
    token = uuid.uuid4().hex
    if self._reservation_store is not None and not self._reservation_store.claim(
        self.service, token, now, self.lease_seconds
    ):
        self._clear_own_marker(marker_token)
        raise RecoveryInFlight(f"recovery already in flight for {self.service}")

    # Phase 2: unchanged from v4/v5.
    ...


def _clear_own_marker(self, marker_token: str) -> None:
    """Best-effort cleanup, retried up to MAX_RETRIES like every other
    CAS write in this leg -- but its FAILURE must never become this
    caller's failure. If clearing loses every retry (e.g. a third,
    concurrent writer keeps winning), this method gives up silently:
    the marker is left for reconciliation to find later, which is
    exactly v4/v5's own already-reviewed, already-correct handling for
    a marker whose owner cannot be reached synchronously -- no worse
    than the crash case this whole mechanism already exists to cover.
    This method must never raise; the caller's own real refusal
    (RecoveryInFlight) is what must propagate, not a cleanup failure."""
    for attempt in range(MAX_RETRIES):
        generation, working = self._read_fresh()
        if working._pending_claim is None or working._pending_claim.get("token") != marker_token:
            return  # already cleared or superseded -- nothing to do
        working._pending_claim = None
        won = self._cs.transition(self._key, generation, "active", "active", working.to_dict())
        if won is not None:
            return
    # Exhausted -- fall through silently, per this method's own contract above.
```

**Why this closes the demonstrated defect completely**: `G1-review-v5.md`'s
own reproduction was an *ordinary, live* refusal — Actor B's process did
not crash; it received a normal `RecoveryInFlight` and kept running.
That is exactly the case `_clear_own_marker()` now handles
synchronously, in the same call, before the exception ever leaves
`begin_attempt()`. No new marker can survive an ordinary refusal.

## 3. What this fix does not close — named explicitly, not assumed

**A crash strictly between Phase 0's write succeeding and Phase 1's
check running** (the `if self._locked:` line through the
`self._reservation_store.claim(...)` call) still leaves an orphaned
marker with no cleanup, because the crashed caller never reaches either
the success path or the now-added cleanup path. This is a real,
narrower residual, not eliminated by this document. Two properties
distinguish it from the defect just fixed, both required for a
disclosed-not-fixed disposition under this campaign's own established
bar (conservative-direction AND anomaly-triggered, not either alone):

- **Anomaly-triggered, not routine**: unlike the fixed defect (an
  ordinary, expected, non-crash concurrent collision — exactly what the
  reservation store exists to arbitrate, and therefore common), this
  requires a genuine process crash landing inside a specific window.
- **Narrow**: the window contains one in-process boolean check and one
  `RecoveryReservationStore.claim()` call — no CAS retry loop, no
  external I/O beyond that single claim call. It is structurally far
  smaller than the Phase-1-to-Phase-2 window `G0-design-v4.md` was
  originally built to cover, which could span a full bounded-retry CAS
  loop.

**This document does not claim the residual window is safe merely
because it is narrow** — the same mistake this campaign has already
been corrected on once (`campaigns/A5-continuous-cycle/`) and does not
repeat here by assertion. Whether this residual is disclosable or
requires its own further fix is left for the next independent review to
determine with real evidence (timing measurement of the actual window,
and an attempt to trigger it under real contention), not decided by
this document's own characterization.

## 4. What this revision explicitly does not claim

`_clear_own_marker()` is new, untested code. It requires its own
adversarial pass: does its own bounded retry ever interact badly with a
concurrent reconciler attempting to resolve the same marker at the same
time (a new three-way race: the original claimant retrying its Phase 2
write, a reconciler, and this cleanup path, all touching the same
marker)? Does silently giving up after `MAX_RETRIES` genuinely never
propagate as this caller's own failure, verified by real exhaustion
under real contention, not merely read from the code? Does the
residual window named in §3 actually behave as claimed under a real,
timed crash simulation?

## 5. What this revision does not do

Does not modify `infrastructure/guards.py`, `core/mission_runner.py`,
`core/route_entrypoint.py`, `core/bootstrap.py`, or
`core/campaign_state.py`. Does not implement anything. Does not
authorize implementation of anything in this campaign. Does not resolve
§3's residual window or §4's `RECONCILIATION_GRACE_SECONDS` sizing
question (carried forward unchanged from `G0-design-v4.md`/`v5.md`).
**Requires its own independent adversarial review before Council may
reconsider G-STRUCT-1's disposition.**

## 6. Updated unresolved-questions list

1. ~~G-RECONCILE-COLLISION-1~~ — fixed in `G0-design-v5.md`,
   independently re-confirmed, `G1-review-v5.md`.
2. ~~G-PHASE0-ORPHAN-1 (ordinary, live refusal case)~~ — **fixed here**,
   §2; requires its own G1 pass, §5.
3. **New, named**: the narrower crash-in-the-Phase0-to-Phase1-window
   residual, §3 — not fixed, not yet characterized by real evidence,
   requires the next review's own measurement.
4. `RECONCILIATION_GRACE_SECONDS`'s concrete value, accounting for the
   30s SQLite ceiling — still named, not chosen.
5. `lease_seconds` reconsideration for reconciliation-capable guards —
   still named, not decided.
6. G-LOCKED-RESET, G-CAS-CAPACITY, G-RESERVATION-DB-PATH-RESET —
   unchanged, non-blocking, already dispositioned or inconsequential in
   the real wiring.
7. Carried forward unchanged: `consecutive_unhealthy`'s missing
   production writer.
