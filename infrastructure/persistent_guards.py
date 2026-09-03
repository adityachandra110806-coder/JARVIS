"""
Persistent, crash-recoverable admission tracking for `RecoveryGuard`
(`infrastructure/guards.py`) -- the G-STRUCT-1 reconciliation mechanism.

Implements `campaigns/A4-recovery-admission-persistence/G0-design-v8.md`
exactly, as independently reviewed (`G1-review-v8.md`,
PASS_WITH_DISCLOSED_GAPS) and authorized for implementation by Council
Decision `JARVIS-A5-CAMPAIGN-CR-003-DEC-1`. Does not modify
`infrastructure/guards.py` or `core/campaign_state.py` -- both are used
exactly as they already exist, unmodified.

Why this exists (restated from the design history, `campaigns/
A4-recovery-admission-persistence/G0-design.md` through `G0-design-v8.md`):
`RecoveryGuard.begin_attempt()`/`end_attempt()` hold the real cross-process
admission lease (`RecoveryReservationStore`) only in memory
(`self._reservation_token`) between the two calls. A crash between them
leaves the lease held with no way to release it early and no way to
reconcile the guard's own counters/breaker against what actually happened.
Four prior mechanisms (a single shared marker slot, v4 through v6) were
each independently reviewed and each found a new, structurally adjacent
defect in turn -- see that directory's full history. Council ordered a
structural redesign (`CR-002-DEC-1`): give every admission attempt its
own durable, immutable claim identity instead of writing to one shared
slot. v7 implemented that; v8 closed the one narrow finding v7's review
produced. This module is that design, verbatim.

Every `begin_attempt()` call creates its own `CampaignStateStore` row,
keyed by a fresh `claim_id` that is never reused -- two simultaneous
callers for the same service get two independent rows that cannot ever
collide or overwrite each other. The `RecoveryReservationStore` lease's
`owner_token` IS the claim's own `claim_id`, so lease ownership and claim
identity are durably correlated rather than inferred. See the design
document for the full safety argument; this module does not repeat it.

**Known, Council-accepted residual (`G-ENDATTEMPT-BOOKKEEPING-LEAK-1`,
ACCEPTED_RESIDUAL_RISK per `CR-003-DEC-1`)**: if the bookkeeping
mutation inside `end_attempt()` itself raises (nothing in normal
operation does this) -- strictly before the release/cleanup
`try`/`finally` below is reached -- the real reservation lease is not
released and instance state is not cleared. Narrow (requires
bookkeeping itself to fail) and conservative-direction (produces a
bounded spurious lockout, never a double-admission or a silent
divergence). A `release()` call that itself raises is a *different*,
narrower case: the `try`/`finally` still clears instance state even
then, so only the underlying SQLite lease may remain unreleased (already
covered by `reconcile_service()`'s own bounded recovery path, since the
claim row is already durably `"terminal"` by this point) -- not a
second, separate instance-state leak. Disclosed here exactly as
reviewed, not silently patched beyond what was reviewed and accepted.

**Known, Council-required-OPEN gap (`G-ROUTEENTRYPOINT-PROPAGATION-1`,
per `CR-003-DEC-1`)**: `end_attempt()` can raise `ClaimReconciled` after
the real recovery action has already dispatched. `core/mission_runner.py`
propagates this safely (verified, `G1-review-v8.md` §3). The real,
unmodified `core/route_entrypoint.py`'s `main()` has no handler for it and
no `guard_provider` injection seam to reach this class at all today --
this module is NOT wired into the real CLI entrypoint, and per Council's
explicit condition, must not be until that gap is separately closed.
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from typing import List, Optional

from core.campaign_state import CampaignStateStore, ResourceRecord
from infrastructure.guards import (
    BreakerState,
    RecoveryGuard,
    RecoveryInFlight,
    RecoveryReservationStore,
)

MAX_RETRIES = 8


class ClaimReconciled(RecoveryInFlight):
    """Raised when this caller's own claim was already resolved by a
    reconciler (crash-shaped race) before this call could confirm
    admission or report its result. Subclasses `RecoveryInFlight`
    deliberately -- to `core/mission_runner.py`'s existing exception
    handling at the `begin_attempt()` call site, this is exactly the
    same class of admission refusal `RecoveryInFlight` already is; no
    new catch clause is required there. `end_attempt()` can also raise
    this -- see this module's docstring for the `core/route_entrypoint.py`
    caveat."""


def _claim_resource_key(service: str, claim_id: str) -> str:
    return f"recovery_claim:{service}:{claim_id}"


def _like_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("_", "\\_").replace("%", "\\%")


def _scan_claim_rows(db_path: str, service: str) -> List[ResourceRecord]:
    """Read-only helper, external to `CampaignStateStore` (which exposes
    no prefix scan) -- the §7-disclosed non-modifying path chosen and
    independently reviewed in `G1-review-v7.md`. Opens its own
    connection, mirroring `CampaignStateStore.read()`'s own query shape
    exactly; never writes."""
    prefix = _claim_resource_key(service, "")
    conn = sqlite3.connect(db_path, isolation_level=None, timeout=30.0)
    try:
        rows = conn.execute(
            "SELECT resource_key, state, state_payload, generation, updated_at "
            "FROM resource_state WHERE resource_key LIKE ? ESCAPE '\\'",
            (_like_escape(prefix) + "%",),
        ).fetchall()
    finally:
        conn.close()
    result = []
    for resource_key, state, payload_raw, generation, updated_at in rows:
        payload = json.loads(payload_raw) if payload_raw else {}
        result.append(ResourceRecord(resource_key, state, payload, generation, updated_at))
    return result


def _current_owner(reservation_db_path: str, service: str, now: float) -> Optional[str]:
    """Read-only helper, external to `RecoveryReservationStore` (which
    exposes only a boolean `active()`) -- mirrors
    `RecoveryReservationStore.active()`'s own query shape exactly
    (`infrastructure/guards.py`, unmodified); never writes."""
    conn = sqlite3.connect(reservation_db_path, isolation_level=None, timeout=30.0)
    try:
        row = conn.execute(
            "SELECT owner_token, lease_expires_at FROM recovery_reservation WHERE service = ?",
            (service,),
        ).fetchone()
    finally:
        conn.close()
    if row is None or row[1] <= now:
        return None
    return row[0]


@dataclass
class PersistentRecoveryGuard(RecoveryGuard):
    """`RecoveryGuard` plus durable, per-claim admission tracking. When
    `campaign_state_db_path` is not attached, behaves identically to the
    base `RecoveryGuard` (falls back to `super()`), matching the same
    optional-persistence convention `reservation_db_path` already uses on
    the base class."""

    campaign_state_db_path: Optional[str] = field(default=None, repr=False, compare=False)
    _cs: Optional[CampaignStateStore] = field(default=None, init=False, repr=False, compare=False)
    _claim_id: Optional[str] = field(default=None, init=False, repr=False, compare=False)
    _claim_resource_key: Optional[str] = field(default=None, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.campaign_state_db_path is not None:
            self._cs = CampaignStateStore(self.campaign_state_db_path)

    def use_campaign_state(self, db_path: str) -> None:
        """Attach the shared store used by MissionRunner-created guards,
        mirroring `RecoveryGuard.use_reservation_store()` exactly."""
        if self.campaign_state_db_path == db_path and self._cs is not None:
            return
        self.campaign_state_db_path = db_path
        self._cs = CampaignStateStore(db_path)

    # ------------------------------------------------------------- attempting

    def begin_attempt(self) -> None:
        if self._cs is None:
            super().begin_attempt()
            return
        if self._locked:
            raise RecoveryInFlight(f"recovery already in flight for {self.service}")
        now = self.clock()
        claim_id = uuid.uuid4().hex
        resource_key = _claim_resource_key(self.service, claim_id)

        # Phase 0: durable claim record, own row -- cannot collide with
        # any other claim (fresh UUID key). No retry loop: create() has
        # nothing to lose a race against.
        self._cs.create(
            resource_key, "pending",
            {"service": self.service, "claim_id": claim_id, "claimed_at": now, "outcome": None},
        )

        # Phase 1: the real admission boundary, unchanged from the base
        # class -- claim_id now doubles as the lease's owner_token.
        if self._reservation_store is None or not self._reservation_store.claim(
            self.service, claim_id, now, self.lease_seconds
        ):
            # Ordinary, live refusal. Only this claim's own row is ever
            # touched here -- structurally cannot affect whichever OTHER
            # claim_id actually holds the lease.
            self._terminate_own_claim(resource_key, "refused")
            raise RecoveryInFlight(f"recovery already in flight for {self.service}")

        # Phase 2: confirm admission durably before returning control to
        # the caller, so a crash after this point is distinguishable (by
        # reconciliation) from a crash before it.
        won = self._cs.transition(
            resource_key, 0, "pending", "admitted",
            {"service": self.service, "claim_id": claim_id, "claimed_at": now, "outcome": None},
        )
        if won is None:
            # Only a concurrent reconciler could have touched this row
            # between Phase 0 and here -- no other caller ever can, this
            # resource_key is unique to this claim. Abort, don't proceed.
            raise ClaimReconciled(
                f"recovery already in flight for {self.service}: this "
                f"attempt's own claim was reconciled before it could be "
                f"confirmed"
            )

        self._locked = True
        self._reservation_token = claim_id
        self._claim_id = claim_id
        self._claim_resource_key = resource_key
        self.last_attempt_at = now
        self._attempts.append(now)

    def _terminate_own_claim(self, resource_key: str, outcome: str) -> None:
        """Best-effort. Only ever called with a resource_key this exact
        call created in this exact invocation. Failure here must not
        become this caller's failure -- the caller's own real refusal is
        what must propagate."""
        for _attempt in range(MAX_RETRIES):
            row = self._cs.read(resource_key)
            if row is None or row.state == "terminal":
                return
            won = self._cs.transition(
                resource_key, row.generation, row.state, "terminal",
                {**row.payload, "outcome": outcome},
            )
            if won is not None:
                return
        # Exhausted -- fall through silently. A row stuck at "pending"
        # with no lease held under its claim_id is exactly what
        # reconcile_service()'s abandoned-claim path already handles.

    def end_attempt(self, recovered: bool) -> None:
        if self._cs is None or self._claim_id is None:
            super().end_attempt(recovered)
            return

        claim_id = self._claim_id
        resource_key = self._claim_resource_key
        row = self._cs.read(resource_key)
        outcome = "succeeded" if recovered else "failed"

        if row is None or row.state == "terminal":
            # Already reconciled before this call even read the row.
            self._locked = False
            self._reservation_token = None
            self._claim_id = None
            self._claim_resource_key = None
            raise ClaimReconciled(
                f"recovery already in flight for {self.service}: this "
                f"attempt's own claim was reconciled before it could "
                f"report its result"
            )

        won = self._cs.transition(
            resource_key, row.generation, "admitted", "terminal",
            {**row.payload, "outcome": outcome},
        )

        if won is None:
            # A reconciler won this exact CAS in the window between the
            # read() above and this transition() call. Every effect of
            # this call is gated on the same fact, not only the release
            # -- this caller's own belief about `recovered` must never be
            # applied to durable counters/breaker once the disposition
            # has been decided by someone else.
            self._locked = False
            self._reservation_token = None
            self._claim_id = None
            self._claim_resource_key = None
            raise ClaimReconciled(
                f"recovery already in flight for {self.service}: this "
                f"attempt's own claim was reconciled before it could "
                f"report its result"
            )

        # This call's CAS won -- the durable disposition IS this call's
        # own `outcome`. Bookkeeping proceeds first; release and instance-
        # state cleanup are wrapped in try/finally per G0-design-v8.md
        # §2's literal code, matching infrastructure/guards.py's own
        # RecoveryGuard.end_attempt() convention of clearing token state
        # unconditionally after resolving it either way
        # (infrastructure/guards.py:294-299, unmodified). NOTE: per this
        # module's docstring, if the bookkeeping mutation itself raises
        # (nothing in normal operation does) -- BEFORE this try/finally
        # is reached -- the lease is not released and instance state is
        # not cleared -- ACCEPTED_RESIDUAL_RISK, `CR-003-DEC-1`,
        # disclosed not silently hardened beyond what was reviewed. The
        # try/finally below exists so that a failure in release() itself
        # (e.g. a transient store I/O error) still clears instance state,
        # rather than compounding the leak with stale in-memory claim
        # identity as well.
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


def reconcile_service(
    cs: CampaignStateStore,
    reservation_store: RecoveryReservationStore,
    campaign_state_db_path: str,
    reservation_db_path: str,
    service: str,
    now: float,
    grace_seconds: float,
) -> None:
    """Acts only on claims it can prove are stale, using the same
    durable claim_id/owner_token correlation `begin_attempt()`/
    `end_attempt()` rely on. Never touches a claim whose lease_owner
    does not match its own claim_id -- that claim, by construction, has
    no real resource to release and no real outcome to compensate for.
    """
    for row in _scan_claim_rows(campaign_state_db_path, service):
        if row.state == "terminal":
            continue
        if (now - row.payload["claimed_at"]) < grace_seconds:
            continue  # too young to distinguish "slow" from "crashed"

        claim_id = row.payload["claim_id"]
        lease_owner = _current_owner(reservation_db_path, service, now)

        if lease_owner != claim_id:
            # This claim never held the lease under its own identity --
            # nothing to release, nothing to compensate for.
            cs.transition(
                row.resource_key, row.generation, row.state, "terminal",
                {**row.payload, "outcome": "abandoned_before_admission"},
            )
            continue

        # lease_owner == claim_id: this claim genuinely holds (or held)
        # the real lease. Past grace, treat as crashed -- actively
        # release the lease using the exact durably-correlated token and
        # terminate the claim so end_attempt() (if the caller is in fact
        # still alive and merely slow) observes state == "terminal" and
        # raises rather than silently diverging.
        won = cs.transition(
            row.resource_key, row.generation, row.state, "terminal",
            {**row.payload, "outcome": "reconciled_crashed"},
        )
        if won is not None:
            reservation_store.release(service, claim_id, now)
        # If won is None, a concurrent end_attempt() already won this
        # exact CAS and will release using the same claim_id itself;
        # reconciliation must not also attempt a release here.
