# A4 Recovery-Admission Persistence — G0 Design, v3

**Status: DESIGN ONLY. Not implementation. Not implementation authorization.**
A revision closing `G1-review-v2.md`'s three findings against
`G0-design-v2.md`'s `PersistentRecoveryGuard` mechanism.
`G0-design.md` and `G0-design-v2.md` are preserved unmodified as the
historical record. Everything in `G0-design-v2.md` not addressed below
(the module location, `build_guard_provider()`'s general shape, the
disclosed `consecutive_unhealthy` scoping) is unchanged.

## 1. What `G1-review-v2.md` found, restated precisely

`G0-design-v2.md`'s override reconstructs a "fresh" working guard via
`RecoveryGuard.from_dict()`/`RecoveryGuard()` and calls the base class's
real mutation logic against it via `super()`. This is correct for the
fields `to_dict()`/`from_dict()` actually serialize (confirmed:
`service`, `policy`, `consecutive_unhealthy`, `consecutive_failed_
recoveries`, `last_attempt_at`, `breaker`, `breaker_opened_at`,
`attempts` -- `infrastructure/guards.py:328-349`). It silently discards
everything else `RecoveryGuard` (frozen, unmodified) carries:
`reservation_db_path`, `_reservation_store`, `_reservation_token`,
`_locked` -- none of which `to_dict()` serializes, by original design
(they are per-process, per-attempt bookkeeping, not meant to survive
restart). `begin_attempt()` (`infrastructure/guards.py:261-273`) is the
only method that writes `_reservation_token`/`_locked`/`last_attempt_at`/
`_attempts` -- it was never overridden, so none of its effects ever
reach persistence, and the reservation fields it establishes are lost
the instant `end_attempt()`'s override re-derives a "fresh" object that
never had them.

## 2. Fix for Finding 1 (24-hour lease leak) — carry reservation state across re-derivation

`end_attempt()`'s override is revised to explicitly copy `self`'s
current, non-serialized reservation-bookkeeping fields onto the freshly-
derived working object, immediately after construction and before
calling the base class's real logic:

```python
def end_attempt(self, recovered: bool) -> None:
    for attempt in range(MAX_RETRIES):
        generation, working = self._read_fresh()  # CampaignStateStore.read() -> from_dict()
        working._locked = self._locked
        working._reservation_store = self._reservation_store
        working._reservation_token = self._reservation_token
        working.reservation_db_path = self.reservation_db_path
        working.lease_seconds = self.lease_seconds
        RecoveryGuard.end_attempt(working, recovered)  # unbound base method, real logic
        won = self._cs.transition(self._key, generation, "active", "active", working.to_dict())
        if won is not None:
            self.__dict__.update(working.__dict__)  # sync self -- see §4
            return
    raise RetryExhausted(f"end_attempt: exhausted {MAX_RETRIES} CAS retries for service={self.service!r}")
```

**Why this is safe to retry, addressed explicitly** (a question the
prior design left unexamined): `RecoveryReservationStore.release()`
(`infrastructure/guards.py:122-129`) is a plain `UPDATE ... WHERE
service=? AND owner_token=?`, gated on the token matching. The first
call in the loop actually clears the lease; if the CAS write then loses
the race and the loop retries, the second call to
`RecoveryGuard.end_attempt(working, recovered)` re-runs the release with
the *same* `working._reservation_token` (copied fresh from `self`,
which is not mutated until final success) against a row that's already
cleared -- the `UPDATE` matches zero rows and no-ops. Release is
idempotent; retrying it is harmless.

## 3. Fix for Finding 2 (lost cooldown/window state) — override `begin_attempt()`, but not by full delegation

`begin_attempt()` cannot use the same "delegate to the base method
inside a CAS retry loop" pattern `observe()`/`end_attempt()` use,
because its reservation-claim side effect is **not** safely repeatable:
`RecoveryGuard.begin_attempt()` (`infrastructure/guards.py:261-273`)
mints a fresh `uuid.uuid4().hex` token on every call and claims the
lease with it. If a retry re-ran the full method, it would mint a
*second* token and attempt a *second* claim while the *first* claim
(from the earlier, already-successful attempt) is still held --
`RecoveryReservationStore.claim()`'s own `WHERE lease_expires_at <=
excluded.updated_at` guard would then correctly refuse the second claim
attempt as "already held" (by the caller's own orphaned first attempt),
incorrectly raising `RecoveryInFlight` for a recovery this same call
already legitimately started.

This design therefore splits `begin_attempt()` into two phases with
different idempotency properties, rather than forcing one retry loop
to cover both:

```python
def begin_attempt(self) -> None:
    # Phase 1: the reservation-lease claim. A separate persistence
    # mechanism (its own SQLite table, infrastructure/guards.py's
    # RecoveryReservationStore) with its own contract. Claimed exactly
    # once -- never retried -- because retrying would mint a new token
    # and orphan the lease this call already holds. Uses the real,
    # unmodified base-class fields/logic directly (self, not a copy):
    # this part never touches CampaignStateStore, so there is no CAS
    # race to retry around in the first place.
    if self._locked:
        raise RecoveryInFlight(f"recovery already in flight for {self.service}")
    now = self.clock()
    token = uuid.uuid4().hex
    if self._reservation_store is not None and not self._reservation_store.claim(
        self.service, token, now, self.lease_seconds
    ):
        raise RecoveryInFlight(f"recovery already in flight for {self.service}")

    # Phase 2: persist last_attempt_at/_attempts via the same fresh-
    # read/re-derive/CAS-write/bounded-retry pattern already
    # established (and independently confirmed, G1-review-v2.md) for
    # observe()/end_attempt(). Safely repeatable: this phase only
    # mutates CampaignStateStore-backed counters, never the reservation
    # lease, which Phase 1 already settled.
    for attempt in range(MAX_RETRIES):
        generation, working = self._read_fresh()
        working._locked = True
        working._reservation_token = token
        working._reservation_store = self._reservation_store
        working.reservation_db_path = self.reservation_db_path
        working.lease_seconds = self.lease_seconds
        # Mirrors begin_attempt()'s own last two lines exactly
        # (infrastructure/guards.py:272-273) against the freshly-read
        # state, rather than re-invoking the whole base method (which
        # would re-attempt the already-settled claim above). This is a
        # narrow, disclosed exception to "always delegate to super(),
        # never duplicate frozen logic" -- two lines, not a decision
        # tree, and the duplication is unavoidable given Phase 1/Phase
        # 2's genuinely different idempotency requirements, not a
        # convenience. Any future change to begin_attempt()'s own last
        # two lines in infrastructure/guards.py would need this design
        # updated in lockstep -- named as a real maintenance-coupling
        # cost, not hidden.
        working.last_attempt_at = now
        working._attempts.append(now)
        won = self._cs.transition(self._key, generation, "active", "active", working.to_dict())
        if won is not None:
            self.__dict__.update(working.__dict__)
            return
    # Retry exhausted: the lease IS held (Phase 1 succeeded), but the
    # durable counters could not be persisted. Release rather than
    # leave the lease orphaned, then fail closed -- never silently
    # proceed with an unpersisted attempt.
    if self._reservation_store is not None:
        self._reservation_store.release(self.service, token, self.clock())
    raise RetryExhausted(f"begin_attempt: exhausted {MAX_RETRIES} CAS retries for service={self.service!r}")
```

## 4. Fix for Findings 3 + 4 (staleness / the unresolved `super()` ambiguity) — sync `self` once, after success, never during retry

`G1-review-v2.md`'s Finding 4 named a real fork `G0-design-v2.md` never
acknowledged: work on a copy (this design's approach, all three methods)
or mutate `self` directly. This document resolves it explicitly, with a
third option neither prior document considered, closing Finding 3 as a
side effect: **work on a private copy for the duration of the CAS retry
loop (no shared-state exposure while retrying, no thread-safety
question to reason about), then, exactly once, on the winning attempt
only, synchronize `self`'s own fields from that copy** --
`self.__dict__.update(working.__dict__)`, shown in §2 and §3 above,
added identically to `observe()`'s already-existing override (carried
forward from `G0-design-v2.md`, unchanged in mechanism, this sync added
for consistency across all three methods).

This directly closes Finding 3's demonstrated symptom: a memoized guard
reused across multiple steps in one `MissionRunner.run()` invocation now
reflects its own most recent successful mutation immediately, without
needing a separate read.

**What this does not close, named explicitly rather than assumed
away**: cross-*process* staleness in `may_recover()` (a different
process's concurrent write is not reflected in this process's `self`
until this process itself next calls `observe()`/`begin_attempt()`/
`end_attempt()`). `may_recover()` is read-only and performs no CAS
write, so it cannot use the same pattern directly. `RecoveryAuthorizer`'s
already-independently-reviewed `authorize()` fix
(`campaigns/A4-recovery-authorizer-persistence/G0-design-v6.md`,
`G1-review-v6.md`: PASS) established a working precedent for exactly
this shape of problem -- refresh from durable state immediately before
a read-only decision. This design applies the same pattern here:

```python
def may_recover(self, dependencies_healthy: bool = True) -> Decision:
    _, fresh = self._read_fresh()
    self.__dict__.update(fresh.__dict__)  # never mutate `working` here --
                                            # there is no CAS write to retry
                                            # around; a plain refresh-then-
                                            # decide, matching the sibling
                                            # campaign's own reviewed pattern
    return RecoveryGuard.may_recover(self, dependencies_healthy)
```

**This specific addition is named as new, not inherited from
`G0-design-v2.md`, and explicitly NOT assumed correct merely because a
structurally similar pattern was reviewed and passed in the sibling
`RecoveryAuthorizer` campaign.** That campaign needed four rounds before
a superficially-reasonable pattern actually held up under adversarial
testing; reusing its shape here is not evidence this instance is
correct, only that the shape is worth trying. It requires its own
adversarial attack in the next review, not a pass by analogy.

## 5. What this revision does not do

Does not modify `infrastructure/guards.py`, `core/mission_runner.py`,
`core/route_entrypoint.py`, `core/bootstrap.py`, or
`core/campaign_state.py`. Does not implement anything. Does not
authorize implementation of anything in this campaign. Does not resolve
`consecutive_unhealthy`'s missing production writer (`G0-design-v2.md`
§3, unchanged, still out of scope). Does not resolve §0.2
(`RecoveryAuthorizer`/`BlastRadius` -- already separately closed in its
own campaign, unrelated to this document). **Requires its own
independent G1-equivalent review before Council may treat this leg as
closed** -- this campaign's sibling sub-thread needed four rounds before
a design held up; this is only the second attempt on this leg and should
receive no more trust than the first got.

## 6. Updated unresolved-questions list

1. ~~Gap 1/2 (naive `save_guard()` lost updates)~~ -- closed,
   `G0-design-v2.md` §1, independently confirmed (`G1-review-v2.md`).
2. ~~Reservation-lease leak (Finding 1)~~ -- **fixed here**, §2; requires
   its own G1 pass, §5.
3. ~~Missing `last_attempt_at`/`_attempts` persistence (Finding 2)~~ --
   **fixed here**, §3, via a `begin_attempt()` override split into a
   non-retryable claim phase and a retryable persistence phase; requires
   its own G1 pass, §5.
4. ~~Same-process staleness (Finding 3) / unresolved `super()` fork
   (Finding 4)~~ -- **resolved here**, §4, via copy-during-retry-then-
   sync-once-on-success; requires its own G1 pass, §5.
5. **New in this revision, untested**: `may_recover()`'s refresh-before-
   decide addition, §4 -- named as new, explicitly not assumed correct
   by analogy to the sibling campaign's similar pattern.
6. `consecutive_unhealthy`'s missing production writer -- unchanged,
   still named, still out of scope.
7. §0.2 (`RecoveryAuthorizer`/`BlastRadius`) -- already resolved in its
   own, separate campaign; not this document's concern.
