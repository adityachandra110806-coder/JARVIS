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

**`G-ROUTEENTRYPOINT-PROPAGATION-1`: CLOSED.** `end_attempt()` can raise
`ClaimReconciled` after the real recovery action has already
dispatched. `core/mission_runner.py` propagates this safely (verified,
`G1-review-v8.md` §3, re-confirmed for the live wiring below). As of
Council Decision `JARVIS-A5-CAMPAIGN-CR-006-DEC-1` and the
`core/route_entrypoint.py` implementation it authorized (commit
`bd89b06`), this module IS wired into the real CLI entrypoint --
`build_guard_provider()` there constructs `PersistentRecoveryGuard`
instances, and `main()` has a dedicated `except ClaimReconciled`
handler (exit code 6, a `{"error": ..., "reconciled": true}` JSON
payload) preserving that module's documented "always prints JSON"
contract. Independently re-verified end-to-end via real
`python -m core.route_entrypoint` subprocess calls
(`G1-review-route-entrypoint-implementation.md`).

Reconciliation scheduler (`ReconciliationSweepStale`, the heartbeat
mechanism, `_scan_pending_claims()`) implements
`campaigns/A4-recovery-admission-persistence/G0-design-reconciliation-scheduler-v2.md`
exactly, as independently reviewed (`G1-review-reconciliation-scheduler-v2.md`,
PASS_WITH_DISCLOSED_GAPS) and authorized for implementation by Council
Decision `JARVIS-A5-CAMPAIGN-CR-006-DEC-1`. `begin_attempt()`'s new
heartbeat check is a hard gate -- it raises `ReconciliationSweepStale`
(a `RecoveryInFlight` subclass) unconditionally, before Phase 0, when
there is no evidence a `core/reconciliation_sweep.py` pass has run
recently. This is enforced in `begin_attempt()`, not `may_recover()`,
specifically because `core/mission_runner.py`'s real GATE 5 sequence
only uses `may_recover()`'s verdict as an advisory reason for the
approval flow -- a human approver can approve past an advisory DENY,
but cannot approve past an exception `begin_attempt()` raises, since
`begin_attempt()` runs unconditionally after the approval flow
completes (`G1-review-reconciliation-scheduler.md`'s finding against
the first, FAILED version of this mechanism; `G1-review-reconciliation-scheduler-v2.md`
independently confirmed the fix with a real `MissionRunner`/`Runtime`
gate-sequence test using an always-approving human, including a
negative control proving the test methodology could actually catch the
original bug).

**Known, Council-accepted residuals for the scheduler
(`CR-006-DEC-1`)**: a sequential sweep pass under heavy per-service
contention can, in a degraded case, take long enough to push real
staleness past the nominal ~6.5-minute bound (`SWEEP_INTERVAL_SECONDS`
+ `RECONCILIATION_GRACE_SECONDS`) -- disclosed, conservative-direction
only (widens the lockout window, never permits unsafe admission).
Observability beyond the per-service JSON result and a consecutive-
failure counter (`core/reconciliation_sweep.py`) is deferred to
deployment/operationalization, not designed here.
"""

from __future__ import annotations

import json
import math
import random
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from core.campaign_state import CampaignStateStore, ResourceRecord
from infrastructure.guards import (
    BreakerState,
    RecoveryAdmissionUnavailable,
    RecoveryGuard,
    RecoveryInFlight,
    RecoveryReservationStore,
)

MAX_RETRIES = 8

# Reconciliation scheduler constants -- see G0-design-reconciliation-
# scheduler-v2.md for the sizing rationale (real headroom above SQLite's
# own 30s busy-wait ceiling for grace; a sweep interval frequent enough
# to bound lockout meaningfully; a staleness bound that tolerates one
# missed sweep tick without an immediate fail-closed cascade).
RECONCILIATION_GRACE_SECONDS = 90.0
SWEEP_INTERVAL_SECONDS = 300.0
SWEEP_STALENESS_BOUND_SECONDS = 3 * SWEEP_INTERVAL_SECONDS  # 900.0
# Inclusive wall-clock tolerance for a future sweep heartbeat (CP-09).
SWEEP_FUTURE_TOLERANCE_SECONDS = 5.0
_HEARTBEAT_RESOURCE_KEY = "recovery_sweep_heartbeat"
_COLD_OPEN_MAX_ATTEMPTS = 6  # matches core/idempotency.py's own established pattern

# Shared filename, imported by core/reconciliation_sweep.py and (per the
# sequenced authorization, CR-006-DEC-1) the future route_entrypoint.py
# guard_provider -- both must point at the same claim-state db file.
RECOVERY_CLAIM_STATE_FILENAME = "jarvis_recovery_claims.db"


def _open_campaign_state_with_retry(db_path: str, max_attempts: int = _COLD_OPEN_MAX_ATTEMPTS) -> CampaignStateStore:
    """Bounded retry around fresh `CampaignStateStore` construction,
    reusing `core/idempotency.py`'s `IdempotencyLedger._open_with_retry()`
    pattern by name, not reinventing it -- concurrent first-time SQLite
    schema creation against a not-yet-existing db file can raise a real
    `sqlite3.OperationalError('database is locked')`, independently
    rediscovered twice this campaign (the RecoveryGuard leg's own test
    suite, and again in the RecoveryAuthorizer leg's), and a third time
    against this exact heartbeat mechanism
    (`G1-review-reconciliation-scheduler.md`). Named up front here
    rather than left for a fourth rediscovery."""
    last_exc: Optional[sqlite3.OperationalError] = None
    for attempt in range(max_attempts):
        try:
            return CampaignStateStore(db_path)
        except sqlite3.OperationalError as exc:
            last_exc = exc
            time.sleep(0.05 * (2 ** attempt) + random.uniform(0, 0.02))
    raise last_exc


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


class ReconciliationSweepStale(RecoveryInFlight):
    """Raised by `begin_attempt()` when there is no evidence a
    `core/reconciliation_sweep.py` pass has run recently (missing or
    stale heartbeat). Subclasses `RecoveryInFlight` deliberately --
    identical propagation/handling to every other admission refusal in
    this class, per `core/mission_runner.py`'s existing exception
    handling. This check is enforced here, in `begin_attempt()`, and
    NOT in `may_recover()` -- `may_recover()`'s verdict is only
    advisory (it feeds the approval-prompt reason string), and a human
    approver can approve past an advisory DENY; `begin_attempt()` runs
    unconditionally after the approval flow completes, so raising here
    cannot be bypassed by any approval decision
    (`G1-review-reconciliation-scheduler.md`'s finding against the
    first version of this mechanism; independently confirmed fixed by
    `G1-review-reconciliation-scheduler-v2.md`'s real `MissionRunner`/
    `Runtime` gate-sequence test with an always-approving human, plus a
    negative control proving the test methodology could actually catch
    the original bug)."""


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
        # F-124: SQLite LIKE can match service names with different ASCII case.
        if not resource_key.startswith(prefix):
            continue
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
            self._cs = _open_campaign_state_with_retry(self.campaign_state_db_path)

    def use_campaign_state(self, db_path: str) -> None:
        """Attach the shared store used by MissionRunner-created guards,
        mirroring `RecoveryGuard.use_reservation_store()` exactly."""
        if self.campaign_state_db_path == db_path and self._cs is not None:
            return
        self.campaign_state_db_path = db_path
        self._cs = _open_campaign_state_with_retry(db_path)

    def close(self) -> None:
        """Close the durable campaign-state connection opened by
        `__post_init__()`/`use_campaign_state()`, if any. `MissionRunner`
        caches one guard per service for its own lifetime
        (`_guard_for()`) and never closes it itself, previously relying
        on garbage collection to reclaim this connection once the
        runner (and therefore the guard) became unreachable -- a real
        cost in a long-lived process that constructs many `MissionRunner`
        instances (`core/continuous_cycle.py`'s driver loop, via
        `core/route_entrypoint.py`'s `run_one_step()`). Idempotent."""
        if self._cs is not None:
            self._cs.close()
            self._cs = None

    # ------------------------------------------------------------- attempting

    def begin_attempt(self) -> None:
        if self._cs is None:
            super().begin_attempt()
            return
        # Hard gate, enforced unconditionally, before Phase 0 and before
        # the _locked check below -- deliberately the very first thing
        # this method does. See ReconciliationSweepStale's own docstring
        # for why this lives here (a hard raise) rather than in
        # may_recover() (an advisory Decision a human approver could
        # approve past).
        now = self.clock()
        heartbeat_row = self._cs.read(_HEARTBEAT_RESOURCE_KEY)
        if not _heartbeat_admissible(now, heartbeat_row):
            raise ReconciliationSweepStale(
                f"recovery admission for {self.service} refused: "
                f"reconciliation sweep heartbeat missing, stale, future-dated "
                f"beyond {SWEEP_FUTURE_TOLERANCE_SECONDS:g}s, or malformed "
                f"(no evidence reconciliation is running)"
            )
        if self._locked:
            raise RecoveryInFlight(f"recovery already in flight for {self.service}")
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
        try:
            admitted = self._reservation_store is not None and self._reservation_store.claim(
                self.service, claim_id, now, self.lease_seconds
            )
        except RecoveryAdmissionUnavailable:
            # Typed non-admission (store stayed busy). Close this claim's own
            # row as refused, but only after confirming the lease is not held
            # under this claim_id; if that read (or the close) fails, or the
            # lease IS ours, the row stays "pending" for the sweep. The same
            # typed exception always propagates. Any other (raw/unknown)
            # error is not caught here: the row stays "pending".
            try:
                if _current_owner(self._reservation_store.db_path, self.service, now) != claim_id:
                    self._terminate_own_claim(resource_key, "refused")
            except Exception:
                pass
            raise
        if not admitted:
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


def _finite_timestamp(value) -> float | None:
    """Return a finite numeric timestamp, or None for a malformed value."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (OverflowError, ValueError, TypeError):
        # float(10**400), for example, raises OverflowError.
        return None
    return number if math.isfinite(number) else None


def _heartbeat_admissible(now, heartbeat_row) -> bool:
    """Check the inclusive wall-clock window without admitting malformed values."""
    if heartbeat_row is None:
        return False
    payload = heartbeat_row.payload
    if not isinstance(payload, dict):
        return False
    current = _finite_timestamp(now)
    last = _finite_timestamp(payload.get("last_swept_at"))
    if current is None or last is None:
        return False
    age = current - last
    return (
        math.isfinite(age)
        and -SWEEP_FUTURE_TOLERANCE_SECONDS <= age <= SWEEP_STALENESS_BOUND_SECONDS
    )


def write_heartbeat(cs: CampaignStateStore, now: float) -> None:
    """Called by `core/reconciliation_sweep.py` at the end of every
    completed pass, REGARDLESS of individual per-service reconciliation
    outcomes -- deliberate, not an oversight. If heartbeat freshness
    were instead gated on every service succeeding, one persistently-
    failing service would make the heartbeat go stale forever and DENY
    admission for every OTHER, healthy service too -- an availability
    cascade this design explicitly avoids. This proves only 'the sweep
    process itself is alive and completing full passes on schedule',
    which is exactly and only what `begin_attempt()`'s hard gate needs
    to know; per-service reconciliation failures are the sweep's own
    concern (its persistent-failure counter), not this gate's."""
    row = cs.read(_HEARTBEAT_RESOURCE_KEY)
    if row is None:
        cs.create(_HEARTBEAT_RESOURCE_KEY, "active", {"last_swept_at": now})
        return
    won = cs.transition(_HEARTBEAT_RESOURCE_KEY, row.generation, "active", "active",
                         {"last_swept_at": now})
    if won is None:
        # Lost the CAS race to a concurrent sweep process's own write --
        # harmless, no retry needed. Either write proves the sweep is
        # alive at approximately `now`, which is all this exists to
        # prove; this is read-mostly liveness evidence, not an
        # exactly-once ledger.
        pass


def _scan_all_pending_claim_services(campaign_state_db_path: str) -> Set[str]:
    """Complete by construction: every real claim, however the caller
    was admitted (pre-authorized Tier-2, or a one-time Tier-3 human
    approval), gets its own durable row under the `recovery_claim:`
    prefix. Scanning that prefix directly -- rather than any registry
    of which services are ALLOWED to have claims -- cannot miss a
    service that has a real, non-terminal claim, regardless of how it
    was admitted (`G1-review-reconciliation-scheduler.md`'s finding
    against sourcing this list from `RecoveryAuthorizer.pre_authorized`
    instead; independently confirmed fixed by
    `G1-review-reconciliation-scheduler-v2.md`).

    Compatibility helper, fail-closed (Council w19 item 14): it returns
    the pending service set only when EVERY pending claim row parses. If
    `_scan_pending_claims()` reports any malformed row -- including an
    empty or NULL payload -- it raises `MalformedClaimError` instead of
    returning an incomplete set that silently drops that claim. The
    production sweep (`core/reconciliation_sweep.py`) does not call this
    helper: it calls `_scan_pending_claims()` directly, keeps malformed
    rows blocking, withholds their release and still writes its heartbeat
    (JV-REL-855)."""
    services, _withheld, malformed = _scan_pending_claims(campaign_state_db_path)
    if malformed:
        raise MalformedClaimError(
            f"malformed pending claim row(s) {malformed!r}: "
            f"pending service set is incomplete")
    return services


class MalformedClaimError(Exception):
    """A pending claim row could not be parsed; release stays withheld."""


def _scan_pending_claims(
    campaign_state_db_path: str,
) -> Tuple[Set[str], Dict[str, str], List[str]]:
    """JV-REL-855: (services, withheld, malformed_keys). A malformed pending
    claim row (unparseable payload, no string `service`, or a `service` that
    does not own the row's key) no longer aborts the whole sweep before its
    heartbeat: it is reported in `malformed_keys` and stays blocking -- it is
    never counted as free and its lease is never released on its account.
    `withheld` maps every service whose release must be withheld this pass to
    the reason: the service(s) whose key prefix the malformed row carries, or
    EVERY pending service when the affected service cannot be determined."""
    conn = sqlite3.connect(campaign_state_db_path, isolation_level=None, timeout=30.0)
    try:
        rows = conn.execute(
            "SELECT resource_key, state_payload FROM resource_state "
            "WHERE resource_key LIKE 'recovery\\_claim:%' ESCAPE '\\' AND state != 'terminal'"
        ).fetchall()
    finally:
        conn.close()
    services: Set[str] = set()
    malformed: List[str] = []
    for resource_key, payload_raw in rows:
        try:
            service = json.loads(payload_raw)["service"]
            if (type(service) is not str or not service or type(resource_key) is not str
                    or not resource_key.startswith(_claim_resource_key(service, ""))):
                raise ValueError("claim service does not own its key")
        except Exception:  # noqa: BLE001 - any malformed row is reported, never skipped
            malformed.append(str(resource_key))
            continue
        services.add(service)
    withheld: Dict[str, str] = {}
    for key in malformed:
        owners = [s for s in services if key.startswith(_claim_resource_key(s, ""))]
        if owners:
            for service in owners:
                withheld[service] = f"malformed claim row {key!r}: release withheld"
        else:
            for service in services:
                withheld.setdefault(
                    service, f"malformed claim row {key!r} of undetermined service: "
                             f"release withheld")
    return services, withheld, malformed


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
