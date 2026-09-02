# A4 Recovery-Admission Persistence — G0 Design, v5

**Status: DESIGN ONLY. Not implementation. Not implementation authorization.**
Closes `G1-review-v4.md`'s FAIL finding against `G0-design-v4.md`'s
reconciliation mechanism. `G0-design.md` through `G0-design-v4.md` are
preserved unmodified as the historical record; only Phase 2's collision
handling and Phase 0's collision handling change. Everything else v4
established (Phase 0's marker write, the reconciliation trigger and
grace-period logic, the compensating-failure semantics) is unchanged
and independently re-confirmed correct by `G1-review-v4.md` itself.

## 1. What `G1-review-v4.md` found, restated precisely

v4's Phase 2 retry loop, on discovering that a different actor
(reconciliation) already resolved this claim's marker, executed a bare
`return` — no exception, no state sync. Traced through the real code:
this let `begin_attempt()` return normally to its caller, which
`core/mission_runner.py` (lines 1196-1324) then treats as a green light
to actually dispatch the real recovery action, while
`self._reservation_token` — never synced — left `end_attempt()`'s
release logic silently no-opping, permanently leaking the real,
legitimately-held reservation lease, and `end_attempt(recovered=True)`
overwrote reconciliation's already-recorded FAILED verdict with an
apparent SUCCESS. Reproduced 19/20 trials; downstream consequence 3/3.

## 2. The fix — a resolved claim must abort its caller, not return silently

The root defect is treating "someone else already resolved this claim"
as equivalent to "nothing more to do." It is not: reconciliation has
already made a durable, shared decision about this specific attempt
(recorded it as FAILED, possibly opened the breaker). A caller that
discovers its own claim was reconciled out from under it must never be
allowed to proceed as if admission still holds — proceeding would let a
resurrected, merely-slow caller dispatch a real action *and* leave
reconciliation's already-committed FAILED record standing (or, per the
defect just fixed, overwritten) for the same logical attempt. The
correct behavior is symmetrical to every other admission refusal this
leg already produces: **raise, so the caller aborts before dispatch.**

```python
class ClaimReconciled(RecoveryInFlight):
    """Raised when this caller's own begin_attempt() claim was already
    resolved by a reconciler before Phase 2 could confirm it. Subclasses
    RecoveryInFlight deliberately -- to core/mission_runner.py's existing
    exception handling (core/mission_runner.py:1196-1204), this is
    exactly the same class of admission refusal 'recovery already in
    flight' already is; no new catch clause is required, and no change
    to any frozen file is needed for this exception to fail closed
    correctly."""


def begin_attempt(self) -> None:
    # Phase 0, Phase 1: unchanged from v4.
    ...
    for attempt in range(MAX_RETRIES):
        generation, working = self._read_fresh()
        if working._pending_claim is None or working._pending_claim.get("token") != marker_token:
            # v4: `return` here -- the defect. v5: raise, so this
            # caller's begin_attempt() NEVER returns normally once its
            # own claim has been resolved by someone else. self is never
            # synced to a half-claimed state; the caller aborts before
            # ever reaching dispatch or end_attempt() for this attempt.
            raise ClaimReconciled(
                f"recovery already in flight for {self.service}: this "
                f"attempt's own claim was reconciled by another actor "
                f"before it could be confirmed"
            )
        working._locked = True
        working._reservation_token = token
        working._reservation_store = self._reservation_store
        working.reservation_db_path = self.reservation_db_path
        working.lease_seconds = self.lease_seconds
        working.last_attempt_at = now
        working._attempts.append(now)
        working._pending_claim = None
        won = self._cs.transition(self._key, generation, "active", "active", working.to_dict())
        if won is not None:
            self.__dict__.update(working.__dict__)
            return
    if self._reservation_store is not None:
        self._reservation_store.release(self.service, token, self.clock())
    raise RetryExhausted(f"begin_attempt: exhausted {MAX_RETRIES} CAS retries for service={self.service!r}")
```

**Why this closes the finding completely, not partially**: `end_attempt()`
is never called for a claim whose `begin_attempt()` raised — this is
already the case throughout this leg's own design (`route_entrypoint.py`
only calls `end_attempt()` after a successful `begin_attempt()`, and
`core/mission_runner.py`'s GATE 5 sequence follows the identical
pattern) — so the lease-leak and verdict-overwrite consequences, both
downstream of `end_attempt()` running against an un-synced `self`,
cannot occur: there is no `self` state to be wrong about, because the
caller stops here.

**What happens to the real reservation lease this caller legitimately
holds, now that it aborts instead of proceeding?** It is not released by
this exception — releasing it would require the lease's owner token,
which (per `G0-design-v4.md` §4.2, unchanged) the marker never stores.
It expires on its own schedule, exactly as an already-reconciled crash
case already does. This is not a new limitation introduced by this fix
— it is the same, already-disclosed §4.2 limitation, now also covering
this case rather than a distinct one.

## 3. Cheap fix for the secondary, non-blocking finding (Phase 0 collision diagnostics)

`G1-review-v4.md` confirmed G-PHASE0-COLLISION-1 is already safe
(caught by `mission_runner.py`'s existing generic fail-closed handler)
— purely a diagnostic-precision regression. Closed narrowly, without
changing the safety-relevant control flow at all:

```python
    # Phase 0 (revised): distinguish "lost the marker-write CAS race"
    # from other RetryExhausted causes, so the resulting BLOCKED outcome
    # carries the same specific, audit-legible reason v3 already
    # produced for ordinary reservation contention, not a generic
    # "unexpected error."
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
```

This is a pure relabeling of an already-safe outcome — it changes
nothing about whether dispatch can occur, only what the resulting audit
reason says.

## 4. Grace-period sizing — named more precisely, still not resolved

`G1-review-v4.md`'s independent finding stands: `RECONCILIATION_
GRACE_SECONDS`'s sizing must account for both stores' `timeout=30.0`
SQLite busy-wait ceiling (`infrastructure/guards.py:92`,
`core/campaign_state.py:114`), not merely Phase 2's own bounded-retry
resolution time under benign contention. This document does not resolve
that measurement — it requires real, sustained I/O-contention testing
this review round did not perform, exactly as flagged. Restated here as
a named precondition for choosing a production value, not newly
discovered by this document.

## 5. What this revision explicitly does not claim

The fix in §2 is itself new, untested code, exactly as every prior fix
in this leg's history has been before its own review. It requires its
own independent adversarial pass — specifically re-attacking the exact
scenario that broke v4 (a genuinely alive, slow Phase 2 racing
reconciliation) against this new abort-instead-of-return behavior, plus
a full regression re-run of everything else `G1-review-v4.md` already
confirmed still works, since the collision-handling code path it touches
is shared by all of them.

## 6. What this revision does not do

Does not modify `infrastructure/guards.py`, `core/mission_runner.py`,
`core/route_entrypoint.py`, `core/bootstrap.py`, or
`core/campaign_state.py`. Does not implement anything. Does not
authorize implementation of anything in this campaign. Does not resolve
§4's grace-period measurement. **Requires its own independent
adversarial review before Council may reconsider G-STRUCT-1's
disposition.**

## 7. Updated unresolved-questions list

1. ~~G-RECONCILE-COLLISION-1~~ — **fixed here**, §2; requires its own G1
   pass, §5.
2. ~~G-PHASE0-COLLISION-1~~ — **closed (diagnostics only)**, §3.
3. `RECONCILIATION_GRACE_SECONDS`'s concrete value, accounting for the
   30s SQLite ceiling — still named, not chosen, §4.
4. `lease_seconds` reconsideration for reconciliation-capable guards —
   unchanged from `G0-design-v4.md` §4.2, still named, not decided.
5. G-LOCKED-RESET, G-CAS-CAPACITY — unchanged, already
   ACCEPTED_RESIDUAL_RISK per Council CR-001-DEC-1.
6. Carried forward unchanged: `consecutive_unhealthy`'s missing
   production writer.
