# A4 Recovery-Admission Persistence — G0 Design, v4

**Status: DESIGN ONLY. Not implementation. Not implementation authorization.**
Responds to Council Decision `JARVIS-A5-CAMPAIGN-CR-001-DEC-1`: G-STRUCT-1
(no reconciliation across the reservation-lease authority and the
durable-counter authority) is OPEN and blocks Decision D. This document
proposes a bounded reconciliation mechanism per the Council's own named
options ("an atomic boundary... a defined fencing mechanism... a defined
reconciliation mechanism"). `G0-design.md` through `G0-design-v3.md` are
preserved unmodified as the historical record; G-LOCKED-RESET and
G-CAS-CAPACITY are unaffected and unchanged (Council already accepted
both as residual risk).

## 1. Why true cross-store atomicity is not the chosen path, stated honestly

`RecoveryReservationStore` and `CampaignStateStore` are each constructed
against their own `db_path` (`infrastructure/guards.py`'s
`RecoveryGuard.__post_init__`; `core/campaign_state.py`'s
`CampaignStateStore.__init__`) — two independent SQLite connections
today, with nothing in either module's design requiring, or forbidding,
them to ever point at the same file. Forcing genuine single-transaction
atomicity across them would require either (a) both stores sharing one
connection — a real change to how both classes are constructed and
wired, more invasive than this leg has needed anywhere else, and not
something this design proposes without its own separate authorization —
or (b) SQLite's `ATTACH DATABASE`, which does not provide true
cross-database atomic commit guarantees without additional care this
campaign has no evidence-backed way to verify quickly. Given Council's
own text named reconciliation as an equally valid option, and given this
leg's whole history has favored the smallest mechanism that actually
closes a gap over the most architecturally elegant one, this document
proposes **deterministic reconciliation**, not atomicity.

## 2. Reframing the actual crash window

`G0-design-v3.md`'s own fallback already closes the *retry-exhaustion*
case: if Phase 2's bounded CAS retry (`MAX_RETRIES=8`) exhausts, the
design already releases the lease before raising `RetryExhausted` — no
gap there, confirmed by two independent reviews. **The genuinely open
window is a hard process crash strictly between Phase 1's lease claim
succeeding and Phase 2 either completing or exhausting its own retries**
— i.e., no live process remains to run the existing exhaustion-release
fallback at all. This is the only window this document needs to close.

## 3. Mechanism — a durable claim marker inside the same store Phase 2 already uses

`begin_attempt()`'s two phases are extended to three, all still using
only `RecoveryReservationStore` (unmodified) and `CampaignStateStore`
(unmodified, reused exactly as `G0-design-v2.md`/`v3.md` already reuse
it — no new store, no new schema beyond one additional field in the
same JSON payload `to_dict()` already produces):

```python
RECONCILIATION_GRACE_SECONDS = 30.0  # see §5 for how this bound is derived;
                                      # an explicit, disclosed, tunable value,
                                      # not invented as a hidden default

def begin_attempt(self) -> None:
    # Phase 0 (new): write a PENDING claim marker via CampaignStateStore's
    # existing CAS write -- cheap, in-process, fast (no dependency on the
    # real-world recovery action's own duration). This is the SAME kind
    # of atomic single-statement write Gap A's fix and Phase 2 already
    # use; nothing new about the underlying primitive.
    generation, working = self._read_fresh()
    marker_token = uuid.uuid4().hex
    working._pending_claim = {"token": marker_token, "claimed_at": self.clock()}
    won = self._cs.transition(self._key, generation, "active", "active", working.to_dict())
    if won is None:
        raise RetryExhausted(f"begin_attempt: could not record claim marker for service={self.service!r}")
    self.__dict__.update(working.__dict__)

    # Phase 1 (unchanged from v3): claim the reservation lease. If this
    # raises, the marker written above is orphaned with NO lease held --
    # reconciliation (§4) treats that case as trivially safe to clear,
    # since no real admission was ever granted.
    if self._locked:
        raise RecoveryInFlight(f"recovery already in flight for {self.service}")
    now = self.clock()
    token = uuid.uuid4().hex
    if self._reservation_store is not None and not self._reservation_store.claim(
        self.service, token, now, self.lease_seconds
    ):
        raise RecoveryInFlight(f"recovery already in flight for {self.service}")

    # Phase 2 (unchanged from v3, one addition): persist last_attempt_at/
    # _attempts AND, in the SAME write, clear the marker to CONFIRMED.
    for attempt in range(MAX_RETRIES):
        generation, working = self._read_fresh()
        # If a DIFFERENT actor already resolved THIS claim's marker
        # (reconciled it as failed, per §4) while we were retrying, our
        # own work is redundant -- stop rather than double-write. This
        # is the collision-safety argument in §4.3, restated at the
        # write site.
        if working._pending_claim is None or working._pending_claim.get("token") != marker_token:
            return  # already reconciled by someone else; nothing more to do
        working._locked = True
        working._reservation_token = token
        working._reservation_store = self._reservation_store
        working.reservation_db_path = self.reservation_db_path
        working.lease_seconds = self.lease_seconds
        working.last_attempt_at = now
        working._attempts.append(now)
        working._pending_claim = None  # CONFIRMED -- the marker's whole job is done
        won = self._cs.transition(self._key, generation, "active", "active", working.to_dict())
        if won is not None:
            self.__dict__.update(working.__dict__)
            return
    if self._reservation_store is not None:
        self._reservation_store.release(self.service, token, self.clock())
    raise RetryExhausted(f"begin_attempt: exhausted {MAX_RETRIES} CAS retries for service={self.service!r}")
```

## 4. Reconciliation — triggered lazily, no new scheduler

### 4.1 Where it runs

At the top of `may_recover()` and `begin_attempt()` (both already
overridden by this leg's design; no new call site, no new background
thread or cron job — matching this repository's own precedent against
inventing competing persistence/scheduling mechanisms):

```python
def _reconcile_if_needed(self) -> None:
    generation, working = self._read_fresh()
    marker = working._pending_claim
    if marker is None:
        self.__dict__.update(working.__dict__)
        return
    age = self.clock() - marker["claimed_at"]
    if age < RECONCILIATION_GRACE_SECONDS:
        self.__dict__.update(working.__dict__)
        return  # too recent to distinguish from a still-live, still-retrying Phase 2

    lease_active = (
        self._reservation_store is not None
        and self._reservation_store.active(self.service, self.clock())
    )
    if not lease_active:
        # Phase 1 never ran, or already released cleanly (v3's own
        # exhaustion fallback, or a genuine v3-style completion that
        # simply hasn't cleared this stale marker yet -- either way, no
        # real admission is outstanding). Safe to just clear the marker.
        working._pending_claim = None
        self._cs.transition(self._key, generation, "active", "active", working.to_dict())
        self.__dict__.update(working.__dict__)
        return

    # The hard case (§2): lease held, marker stale, no live process left
    # to have run Phase 2 or its own exhaustion fallback. Conservative
    # compensation, never assumed success (matching this repository's
    # own UNKNOWN-never-collapses-to-SUCCESS discipline): treat as a
    # FAILED attempt, at the ORIGINAL claim time (so cooldown/window math
    # reflects when the real attempt actually happened, not when it was
    # noticed), let the existing, unmodified breaker-open logic decide
    # the rest.
    working._locked = False
    working._pending_claim = None
    working.last_attempt_at = marker["claimed_at"]
    working._attempts.append(marker["claimed_at"])
    working.consecutive_failed_recoveries += 1
    if working.breaker is BreakerState.HALF_OPEN or (
        working.consecutive_failed_recoveries >= working.policy.open_after_consecutive_failures
    ):
        working._open(self.clock())
    won = self._cs.transition(self._key, generation, "active", "active", working.to_dict())
    if won is not None:
        self.__dict__.update(working.__dict__)
        if self._reservation_store is not None:
            # Release using the marker's own claim time as the lookup
            # basis is not needed -- release() only requires the
            # service+token pair, and the ORIGINAL token is not
            # recoverable from the marker (only claimed_at is stored,
            # deliberately -- see §4.2). Release happens by lease
            # expiry instead; see §4.2 for why this is still bounded.
            pass
    # A lost CAS race here means a concurrent caller already reconciled
    # (or the original claimant finally completed) -- re-read on the
    # caller's own next cycle; no infinite loop, no silent retry-forever.
```

### 4.2 Why the marker does not store the reservation token, and what that costs

The marker stores only `{token, claimed_at}` where `token` identifies
the *marker itself* (for the collision check in §3's Phase 2), not the
*reservation lease's* token — `RecoveryReservationStore.release()`
requires the exact lease `owner_token` to release a specific lease
(`infrastructure/guards.py:122-129`), and that token exists only in
Phase 1's local variable, never persisted anywhere (persisting it would
mean writing lease-authority state into the counter-authority store,
re-introducing exactly the cross-authority coupling this document tries
to avoid, for a marginal gain). **Consequence, disclosed rather than
hidden**: reconciliation cannot actively release the orphaned lease —
it can only correctly account for the failed attempt and let the lease
expire on its own schedule. This means `lease_seconds` (currently
defaulting to `DEFAULT_LEASE_SECONDS = 86400`, 24h) still governs how
long a *second* concurrent claim attempt for the same service is denied
after a crash, even though the *counter bookkeeping* is now correctly
reconciled within `RECONCILIATION_GRACE_SECONDS`. **This document
recommends `lease_seconds` be reconsidered as a separately-tunable,
disclosed value for guards using this reconciliation mechanism** — e.g.
bounded to a small multiple of a real recovery action's expected
maximum duration, not the current 24h default inherited from the base
class's original design intent (a different, coarser problem) — but
does not pick that number here, matching this campaign's own
established discipline against inventing undelegated policy values.

### 4.3 Collision safety — restated as its own claim, not assumed

Two actors can legitimately observe the same stale marker at once (e.g.
concurrent calls to `may_recover()` from two different steps). Both
race to reconcile via `CampaignStateStore.transition()` — by that
primitive's own already-independently-reviewed CAS guarantee, exactly
one wins; the loser's write fails, and per this design's own
`_reconcile_if_needed()`, the loser simply does not retry the
reconciliation write (no loop, no re-attempt) — the next caller that
needs a decision will re-read fresh state and see the already-reconciled
result. Separately, if the *original, crashed-looking* claimant is
actually still alive and finally completes Phase 2 *after* someone else
already reconciled it: Phase 2's own loop (§3) checks the marker's
token identity on every retry iteration and returns without writing the
instant it finds the marker already cleared or replaced — it never
overwrites a reconciliation that already ran.

## 5. Sizing `RECONCILIATION_GRACE_SECONDS`

Must exceed Phase 2's own worst-case bounded-retry resolution time with
real margin, or a legitimately slow (not crashed) Phase 2 gets wrongly
reconciled. This document does not claim a specific number is correct —
that requires the same real-contention measurement this leg's own prior
review already produced for `MAX_RETRIES=8`'s exhaustion behavior. The
value shown in §3 (30 seconds) is illustrative only, marked here as
requiring empirical justification in the review this design itself
calls for, not asserted as final.

## 6. Minimum safety properties, derived not asserted

- **Bounded lockout for counter bookkeeping**: a crashed claim is
  reconciled (counted as failed, breaker logic applied) within
  `RECONCILIATION_GRACE_SECONDS` of the next relevant call, not 24
  hours — directly answers Council's "indefinite... conflicts with
  unattended continuous-operation purpose" objection for the
  bookkeeping half of the problem.
- **Never assumes success**: reconciliation only ever records a FAILED
  attempt, matching this repository's UNKNOWN-never-collapses-to-SUCCESS
  discipline; it can trigger the breaker to OPEN (escalate to an
  operator), never AUTO_APPROVE anything.
- **No new persistence primitive**: reuses `CampaignStateStore`'s
  existing CAS write, already independently verified error-free across
  tens of thousands of calls in this leg's own review history.
- **No new background process**: triggers only from existing call
  sites already exercised by real `MissionRunner` usage.

## 7. What this design explicitly does not close

The reservation lease itself (§4.2) is not actively released by
reconciliation — a second concurrent claim attempt for the same service
remains denied until the lease naturally expires, unless `lease_seconds`
is separately reconsidered (named, not decided, §4.2). This document
proposes reconciling the *counter/bookkeeping* authority's half of
G-STRUCT-1 deterministically; it narrows, but does not eliminate, the
operational consequence on the *reservation* authority's side.

## 8. What this revision does not do

Does not modify `infrastructure/guards.py`, `core/mission_runner.py`,
`core/route_entrypoint.py`, `core/bootstrap.py`, or
`core/campaign_state.py`. Does not implement anything. Does not
authorize implementation of anything in this campaign. Does not pick a
final `RECONCILIATION_GRACE_SECONDS` value or a revised `lease_seconds`
policy — both named as required, not resolved. **Requires its own
independent adversarial review — testing crashes at each inter-store
boundary and re-running the previously-passing lease-release, durable-
counter, stale-read, and contention scenarios, per Council's own stated
condition — before Council may reconsider G-STRUCT-1's disposition.**

## 9. Updated unresolved-questions list

1. ~~G-STRUCT-1 (no reconciliation mechanism)~~ — **mechanism proposed
   here**, §3-§4; requires its own G1 pass and real grace-period
   measurement, §5, §8.
2. `RECONCILIATION_GRACE_SECONDS`'s concrete value — named, not chosen,
   §5.
3. `lease_seconds` reconsideration for reconciliation-capable guards —
   named, not decided, §4.2.
4. G-LOCKED-RESET, G-CAS-CAPACITY — unchanged, already
   ACCEPTED_RESIDUAL_RISK per Council CR-001-DEC-1, not this document's
   concern.
5. Carried forward unchanged: `consecutive_unhealthy`'s missing
   production writer; §0.2 (already resolved in the sibling campaign).
