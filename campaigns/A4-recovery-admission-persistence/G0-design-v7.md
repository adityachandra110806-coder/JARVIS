# A4 Recovery-Admission Persistence — G0 Design, v7 (REDESIGN)

**Status: DESIGN ONLY. Not implementation. Not implementation authorization.**

**Authority for this document**: Council Decision Record
`JARVIS-A5-CAMPAIGN-CR-002-DEC-1` (Option A — Redesign), issued after
three consecutive independently-reviewed FAILs on this gate
(`G0-design-v4.md`/`v5.md`/`v6.md`). Per that decision's explicit
scoping, this document does **not** attempt a fourth incremental patch
to v6's single, service-scoped marker slot. `G0-design.md` through
`G0-design-v6.md` and their `G1-review*.md` counterparts are preserved
unmodified as the historical record of why that approach is retired.
Everything outside G-STRUCT-1's reconciliation mechanism itself
(`may_recover()`'s admission checks, the breaker/cooldown/window
logic, `RecoveryReservationStore`'s conditional-UPSERT lease, the
sibling RecoveryAuthorizer/BlastRadius leg) is unchanged and out of
scope here.

## 1. Why v4/v5/v6 could not be patched further — restated from Council's rationale

Every prior revision operated on **one shared, service-scoped slot**
(`_pending_claim` on the service's own `RecoveryGuard` row). A shared
slot has no way to represent "two legitimate claims exist for this
service right now" — writing to it is inherently a last-writer-wins
operation between unrelated claims. v4 fixed how a *collision* was
handled after the fact; v5 fixed how a *live refusal* cleaned up after
itself; v6 fixed how a *refused* caller's own write was distinguished
from *no write*. None of the three could fix the underlying problem,
because the underlying problem is that the slot has no claimant
identity to distinguish "my write" from "someone else's write" in the
first place. `G-MARKER-SLOT-CLOBBER-1` is what happens when two
legitimate claimants both believe the slot is theirs.

## 2. Redesign — durable, immutable, per-claim identity

**Every `begin_attempt()` call gets its own row, not a shared one.**

```python
def _claim_resource_key(service: str, claim_id: str) -> str:
    return f"recovery_claim:{service}:{claim_id}"
```

`claim_id = uuid.uuid4().hex`, generated fresh at the start of every
`begin_attempt()` call — never reused across retries, never reused
across calls. `CampaignStateStore.create()` is an `INSERT ... ON
CONFLICT DO NOTHING`; because `claim_id` is freshly random, the
`ON CONFLICT` branch is unreachable in practice (this is not "very
unlikely to collide" hand-waving — it is the identical guarantee
`core/campaign_registration.py`'s `campaign_id`-keyed rows and every
other UUID-keyed identity in this codebase already rely on). **This
alone removes the entire class of bug this leg has been fighting for
three rounds**: there is no CAS race to win at Phase 0, because there
is no shared row to race for. Two simultaneous callers for the same
service get two independent rows that cannot ever collide, overwrite,
or be mistaken for each other.

The claim record is the single source of truth correlating identity,
lease ownership, and disposition:

```python
{
    "service": service,
    "claim_id": claim_id,
    "claimed_at": <float>,
    "outcome": None,  # set only on the terminal transition, §4
}
```

States (three, matching this store's own established convention —
`core/campaign_registration.py` uses the identical shape):
`"pending"` → `"admitted"` → `"terminal"`. The literal string
`"terminal"` is required by `core/campaign_state.py`'s own `transition()`
guard 2 (`state != 'terminal'`) to make a claim's final disposition
permanently unwritable by anyone, including a reconciler that shows up
late — the actual disposition (`succeeded` / `failed` / `refused` /
`reconciled_crashed` / `abandoned_before_admission`) lives in
`payload["outcome"]`, never in the `state` column, exactly like
`campaign_registration.py`'s `phase` field inside a `"registered"` row.

### 2.1 — The reservation lease's owner token IS the claim_id

This is the second structural change, and the one that makes
reconciliation safe rather than merely disclosed-unsafe. Every prior
version generated a *separate* random `token` for
`RecoveryReservationStore.claim()`, related to the marker only by
having been written in the same function call — nothing durable ever
recorded which claim a given lease belonged to. Here, `claim_id` itself
is the reservation store's `owner_token`:

```python
if self._reservation_store is not None and not self._reservation_store.claim(
    self.service, claim_id, now, self.lease_seconds
):
    ...  # Phase 1 refusal, §3
```

`RecoveryReservationStore` itself is **unchanged** — `claim()`,
`active()`, `release()` already take an arbitrary `owner_token` string
and already gate `release()` on an exact owner-token match
(`infrastructure/guards.py:122-129`). Using `claim_id` as that token
requires no change to that class at all. The consequence: at any
instant, `RecoveryReservationStore`'s `owner_token` column for a
service and that service's currently-`admitted` claim record's
`claim_id` are either identical (this claim genuinely holds the real
lease) or the claim record is not the lease's current holder (refused,
superseded, or reconciled away) — there is no third possibility, and
no separate in-memory-only value (`self._reservation_token`, which
every prior version relied on and which a crash always destroys) is
required to know which claim owns which lease. **The correlation is
durable, not reconstructed from memory.**

## 3. `begin_attempt()` — full sequence

```python
def begin_attempt(self) -> None:
    if self._locked:
        raise RecoveryInFlight(f"recovery already in flight for {self.service}")
    now = self.clock()
    claim_id = uuid.uuid4().hex
    resource_key = _claim_resource_key(self.service, claim_id)

    # Phase 0: durable claim record, own row, cannot collide with any
    # other claim (see §2). No retry loop -- create() on a fresh UUID
    # key has nothing to lose a race against.
    self._cs.create(resource_key, "pending",
                     {"service": self.service, "claim_id": claim_id,
                      "claimed_at": now, "outcome": None})

    # Phase 1: the real admission boundary -- unchanged mechanism,
    # claim_id now doubles as the lease's owner_token (§2.1).
    if not (self._reservation_store is not None and self._reservation_store.claim(
        self.service, claim_id, now, self.lease_seconds
    )):
        # Ordinary, live refusal. This claim's own row, and only this
        # claim's own row, is ever touched here -- structurally cannot
        # affect whichever OTHER claim_id actually holds the lease,
        # because that claim's resource_key is a different string.
        self._terminate_own_claim(resource_key, "refused")
        raise RecoveryInFlight(f"recovery already in flight for {self.service}")

    # Phase 2: confirm admission durably before returning control to
    # the caller, so a crash after this point is distinguishable (by
    # reconciliation, §5) from a crash before it.
    gen0 = 0  # create() always starts a fresh row at generation 0
    won = self._cs.transition(resource_key, gen0, "pending", "admitted",
                               {"service": self.service, "claim_id": claim_id,
                                "claimed_at": now, "outcome": None})
    if won is None:
        # Only a concurrent reconciler could have touched this row
        # between Phase 0 and here (no other caller ever can -- this
        # resource_key is unique to this claim). If reconciliation beat
        # us here, it already recorded a disposition and, per §5,
        # already released the lease using this exact claim_id. This
        # caller must abort, not proceed -- the same "raise, don't
        # return" lesson G1-review-v4.md established, now applied to a
        # row no other legitimate claim could ever also be touching.
        raise ClaimReconciled(
            f"recovery already in flight for {self.service}: this "
            f"attempt's own claim was reconciled before it could be "
            f"confirmed"
        )

    self._locked = True
    self._reservation_token = claim_id
    self._claim_resource_key = resource_key
    self._claim_id = claim_id
    self.last_attempt_at = now
    self._attempts.append(now)


def _terminate_own_claim(self, resource_key: str, outcome: str) -> None:
    """Best-effort. Only ever called with a resource_key this exact
    call created in this exact invocation -- never another claim's key,
    never the shared-slot pattern v4-v6 used. Failure here must not
    become this caller's failure: the caller's own real refusal is what
    must propagate. A row left at 'pending' after this gives up is safe
    to leave for reconciliation (§5) precisely because it is still
    correlated by claim_id to nothing -- Phase 1 already failed, so no
    lease was ever claimed under this claim_id, so there is nothing for
    reconciliation to misattribute."""
    for attempt in range(MAX_RETRIES):
        row = self._cs.read(resource_key)
        if row is None or row.state == "terminal":
            return
        won = self._cs.transition(resource_key, row.generation, row.state, "terminal",
                                   {**row.payload, "outcome": outcome})
        if won is not None:
            return
    # Exhausted -- see docstring. Reconciliation's §5 abandoned-claim
    # path already handles a claim stuck at "pending" with no lease.
```

**Note what no longer exists**: v4's/v5's/v6's `MAX_RETRIES` CAS retry
loop around the marker write itself (their Phase 0) is gone. It existed
only because those designs made every caller compete for one shared
row; a per-claim row has nothing to compete against at creation time.
The only retry loop left (`_terminate_own_claim`) is a single claim
racing, at most, a reconciler for its own row — never another claim.

## 4. `end_attempt()` — ownership-conditional, never blind

```python
def end_attempt(self, recovered: bool) -> None:
    claim_id = self._claim_id
    resource_key = self._claim_resource_key
    row = self._cs.read(resource_key)
    outcome = "succeeded" if recovered else "failed"

    if row is None or row.state == "terminal":
        # Reconciliation already terminated this claim (crash-shaped
        # race, §5) while this caller was actually still alive and
        # slow. This caller's real result cannot be trusted to overwrite
        # a disposition reconciliation already committed and (per §5)
        # already acted on -- raise rather than silently diverge from
        # the durable record. This is the one residual this redesign
        # discloses, not eliminates -- see §6.
        self._locked = False
        self._reservation_token = None
        raise ClaimReconciled(
            f"recovery already in flight for {self.service}: this "
            f"attempt's own claim was reconciled before it could report "
            f"its result"
        )

    won = self._cs.transition(resource_key, row.generation, "admitted", "terminal",
                               {**row.payload, "outcome": outcome})
    try:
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
    finally:
        try:
            if self._reservation_store is not None and won is not None:
                # Only release if THIS transition won -- i.e. this
                # claim_id's own row confirms it, not a guess. If `won`
                # is None here (lost the CAS to a reconciler that landed
                # between the read above and this transition), the
                # reconciler's own §5 release (keyed on the same
                # claim_id) already ran or will run -- this call must
                # not release with a token it can no longer prove it
                # still legitimately owns the disposition for.
                self._reservation_store.release(self.service, claim_id, self.clock())
        finally:
            self._reservation_token = None
            self._claim_id = None
            self._claim_resource_key = None
```

**Why the release is still safe even when `won` is unexpectedly
`None`** (named for completeness, not relied upon as the primary
guarantee above): `RecoveryReservationStore.release()`'s own `WHERE
service=? AND owner_token=?` clause (`infrastructure/guards.py:126-129`,
unmodified) already makes a release with a token that no longer owns
the row a harmless zero-row update. The `won is not None` guard above
is belt-and-suspenders, not the only thing standing between this
design and a double-release bug.

## 5. Reconciliation — acts only on claims it can prove are stale, using the same durable identity

```python
def reconcile_service(cs: CampaignStateStore, reservation_store: RecoveryReservationStore,
                       service: str, now: float, grace_seconds: float) -> None:
    for row in cs.scan_prefix(f"recovery_claim:{service}:"):  # see §7, open question
        if row.state == "terminal":
            continue
        if (now - row.payload["claimed_at"]) < grace_seconds:
            continue  # too young to distinguish "slow" from "crashed"

        claim_id = row.payload["claim_id"]
        lease_owner = reservation_store.current_owner(service)  # see §7, open question

        if lease_owner != claim_id:
            # This claim never held the lease under its own identity --
            # either Phase 1 never ran (crash in the Phase-0-to-Phase-1
            # gap), or it did and lost, or a later claim now legitimately
            # holds it instead. In every one of these cases, correlated
            # by claim_id, THIS claim has no real resource to release
            # and no real outcome to compensate for -- unlike every
            # prior version, this is now a proven fact, not an inference
            # from an uncorrelated shared slot.
            cs.transition(row.resource_key, row.generation, row.state, "terminal",
                           {**row.payload, "outcome": "abandoned_before_admission"})
            continue

        # lease_owner == claim_id: this claim genuinely holds (or held)
        # the real lease. Past grace, treat as crashed -- name the
        # compensating disposition, actively release the lease using
        # the exact durably-correlated token, and terminate the claim
        # so end_attempt() (if the caller is in fact still alive and
        # merely slow) observes state=="terminal" and raises rather
        # than silently diverging (§4, §6).
        won = cs.transition(row.resource_key, row.generation, row.state, "terminal",
                             {**row.payload, "outcome": "reconciled_crashed"})
        if won is not None:
            reservation_store.release(service, claim_id, now)
        # If won is None, a concurrent end_attempt() already won this
        # exact CAS -- it will release using the same claim_id itself;
        # reconciliation must not also release (would target whatever
        # NEW claim now legitimately owns the row, since release() is
        # keyed by service+token, and a stale reconciler releasing an
        # old token is already a safe no-op per §4's note -- but
        # skipping the call entirely when won is None avoids relying on
        # that no-op and keeps the intent explicit).
```

**What this closes, correlated to Council's scoping (§2.1 of
`council_request_2.md`'s decision), item by item**:

- *"every admission claim has durable, immutable claimant identity"*
  — `claim_id`, one row per claim, never reused, never deleted
  (`core/campaign_state.py`'s own `BEFORE DELETE` trigger, unmodified).
- *"all mutation, cleanup, reconciliation, and lease-release operations
  are ownership-conditional"* — every write in §3/§4/§5 either targets
  a `resource_key` derived from the acting claim's own `claim_id`, or
  (reconciliation only) first proves `lease_owner == claim_id` before
  touching the lease at all.
- *"a service-level active lease must never be attributed to an
  uncorrelated claim"* — the lease's `owner_token` and the claim's
  `claim_id` are the same value by construction (§2.1); there is no
  step anywhere that infers ownership rather than reading it.
- *"one claimant must never overwrite or clear another claimant's
  state"* — structurally impossible: distinct claims have distinct
  `resource_key`s, and `CampaignStateStore.transition()` is scoped to
  exactly one key.
- *"every acquired lease must have a demonstrable release or bounded
  recovery path"* — reconciliation now actively `release()`s a
  crashed claim's lease using the exact correlated token, bounded by
  `grace_seconds` plus one reconciliation-cycle period, rather than
  relying solely on `lease_seconds` (24h default) natural expiry as
  every prior version did.

## 6. What this redesign discloses, not claims to have eliminated

**The live-but-slow-caller-vs-reconciler race is narrowed, not
removed.** If a genuinely alive caller's `end_attempt()` has not run by
`grace_seconds`, reconciliation cannot distinguish it from a crash —
this is an inherent limit of any mechanism without a distributed
liveness protocol, named as such in every prior document on this gate
and not newly discovered here. What changes: (a) the two parties now
race over exactly one shared row (the claim's own), never accidentally
touch an unrelated claim's row, and the loser of that specific CAS is
well-defined and detectable (§4's `won is None` / `row.state ==
"terminal"` checks) — versus v4-v6, where the "loser" of an equivalent
race sometimes wasn't the two parties actually contending, because the
row itself had no reliable notion of who was contending; (b) the real
lease is actively released within a bounded window by reconciliation
rather than left to expire — a materially different (smaller,
bounded, demonstrable) residual than any prior version's, per Council's
own stated concern about "24-hour default lock-leak consequence."

**A resurrected claimant's true outcome can still be overridden by a
premature compensating disposition** if `grace_seconds` is set too
small relative to real recovery-action duration — this is a policy
sizing question (§7), not a mechanism defect, and was already an
open, named, not-yet-resolved question (`RECONCILIATION_GRACE_
SECONDS`) carried forward from `G0-design-v4.md` through `v6.md`
unchanged.

## 7. Open questions this document does not resolve

1. **`scan_prefix()`** and **`current_owner()`** as used in §5 are not
   yet real methods on `CampaignStateStore` / `RecoveryReservationStore`
   — both classes are frozen (not to be modified without separate
   authorization) and today expose no way to (a) enumerate rows by key
   prefix or (b) read a lease's current `owner_token` without an
   `active()`-style narrowing to boolean. Two non-modifying paths exist:
   maintain a separate, explicit per-service durable index of open
   `claim_id`s (itself a `CampaignStateStore` row, e.g.
   `recovery_open_claims:{service}` holding a JSON list, updated
   alongside Phase 0/terminal transitions) so reconciliation never
   needs a prefix scan; or add narrowly-scoped new methods to those two
   classes as part of implementation (which — being additive,
   backward-compatible reads — may not require the same scrutiny as
   modifying existing method bodies, but that determination belongs to
   implementation-phase review, not this document). **This document
   does not choose between these — both satisfy the ownership-
   conditional requirement identically; the choice affects only how
   reconciliation finds candidate rows, not the safety argument in
   §2-§6, which holds either way.**
2. `RECONCILIATION_GRACE_SECONDS`'s concrete value — still named, not
   chosen, unchanged from every prior document on this gate.
3. `lease_seconds` reconsideration for reconciliation-capable guards —
   unchanged, still named, still not decided.
4. G-LOCKED-RESET, G-CAS-CAPACITY — unaffected by this redesign,
   ACCEPTED_RESIDUAL_RISK per Council `CR-001-DEC-1`, unchanged.
5. Carried forward unchanged: `consecutive_unhealthy`'s missing
   production writer.
6. This document has not measured real timing for any of the windows
   it names, nor run any real concurrent trial — exactly the standard
   this leg's own prior documents hold themselves to before claiming a
   fix works; **left entirely for the next independent review, which
   Council's own conditions (`CR-002-DEC-1`) require before G-STRUCT-1
   or Decision D may close.**

## 8. What this revision does not do

Does not modify `infrastructure/guards.py`, `core/campaign_state.py`,
`core/mission_runner.py`, `core/route_entrypoint.py`, or
`core/bootstrap.py`. Does not implement anything. Does not authorize
implementation of anything in this campaign. Does not resolve any of
§7's open questions. **Requires its own independent adversarial review
— attacking simultaneous same-service claims, every persistence-
boundary crash point named in §3-§5, live claimant/reconciler races,
retry exhaustion, and the full historical regression suite — before
Council may reconsider G-STRUCT-1's disposition, per `CR-002-DEC-1`'s
explicit conditions.**
