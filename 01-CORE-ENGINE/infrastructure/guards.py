"""
Recovery guards for the JARVIS Phase 3 infrastructure monitor.

The Phase 3 design recovers on a single failed health check and bounds
retries with a per-service max_recovery_attempts. That leaves four ways to
cause an outage rather than fix one:

1. A flapping probe restarts a service that was fine two seconds later.
2. A BROKEN probe (command not found, permission denied, timeout) is
   indistinguishable from an unhealthy service, so JARVIS restarts a
   perfectly healthy service because someone renamed a binary.
3. max_recovery_attempts scoped per incident resets when the incident
   "ends", so restart -> brief healthy blip -> restart is unbounded over
   a day even though each incident is bounded.
4. Two daemon ticks overlap and issue concurrent restarts.

This module is the gate that must return ALLOW before any restart command
reaches the Trust Engine. Pure stdlib, with an injectable clock and a small
SQLite lease used only for cross-runner recovery admission.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Deque, Dict, Optional, Tuple
from collections import deque


DEFAULT_LEASE_SECONDS = 24 * 60 * 60

_RESERVATION_SCHEMA = """
CREATE TABLE IF NOT EXISTS recovery_reservation (
    service          TEXT PRIMARY KEY,
    owner_token      TEXT,
    lease_expires_at REAL NOT NULL,
    updated_at       REAL NOT NULL
);
"""


class ProbeOutcome(str, Enum):
    HEALTHY = "healthy"
    UNHEALTHY = "unhealthy"
    PROBE_ERROR = "probe_error"  # we do not know the service state


class Verdict(str, Enum):
    ALLOW = "allow"
    DENY = "deny"


class BreakerState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


@dataclass(frozen=True)
class Decision:
    verdict: Verdict
    reason: str
    breaker: BreakerState

    @property
    def allowed(self) -> bool:
        return self.verdict is Verdict.ALLOW


class RecoveryInFlight(RuntimeError):
    """The atomic recovery reservation is held by another attempt."""


class RecoveryAdmissionUnavailable(RecoveryInFlight):
    """The reservation store stayed busy/locked past the busy timeout.

    A typed non-admission: the claim did not win, so callers treat it exactly
    like any other refusal.  It is never a win and is never retried here.  If
    the failure struck an ambiguous point, any lease that was possibly written
    simply expires on its own (fail-closed: the service waits; there is never
    a second winner).
    """


class RecoveryStoreUnavailable(sqlite3.OperationalError):
    """Store setup stayed busy/locked past its deadline: no store, no guard.

    Subclasses ``sqlite3.OperationalError`` so callers that already handled
    the untyped setup error keep doing so; construction fails closed.
    """


class RecoveryReleaseUnavailable(RecoveryStoreUnavailable):
    """``release()`` stayed busy/locked past its bounded retry window.

    The caller's own lease was not released; it stays held until its
    ``lease_expires_at`` passes (fail-closed: the service waits).  No other
    owner's lease is ever touched.
    """


# SQLite primary result codes treated as contention, and nothing else.
_CONTENTION_CODES = frozenset({sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED})


def _is_contention(exc: sqlite3.OperationalError) -> bool:
    code = getattr(exc, "sqlite_errorcode", None)
    return code is not None and (code & 0xFF) in _CONTENTION_CODES


class RecoveryReservationStore:
    """Dedicated SQLite lease store for recovery admission only.

    Each operation uses its own connection, so instances and OS processes
    coordinate through SQLite rather than through Python object identity.
    The conditional UPSERT, run inside ``BEGIN IMMEDIATE``, is the single
    admission boundary.

    Setup is contention-safe.  When several fresh processes open the same new
    file at once, SQLite returns SQLITE_BUSY from ``PRAGMA journal_mode=WAL``
    within milliseconds without running the busy handler (reproduced for fix
    10, CI run 47880292139).  The idempotent setup is therefore retried on
    contention only, bounded by the busy timeout; the DDL runs under
    ``BEGIN IMMEDIATE`` so the busy handler applies to it.  The deadline is
    checked after each failed attempt, and one attempt can itself block for up
    to the connection's busy timeout, so setup can take up to about twice the
    busy timeout before RecoveryStoreUnavailable is raised.  The schema must
    stay a single SQL statement (it runs via ``execute``, not ``executescript``).
    """

    # Busy timeout in seconds (unchanged at 30); also bounds the setup retry
    # (worst case about 2x, see the class docstring).
    busy_timeout_seconds: float = 30.0

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        deadline = time.monotonic() + self.busy_timeout_seconds
        delay = 0.005
        while True:
            try:
                self._setup_once()
                return
            except sqlite3.OperationalError as exc:
                if not _is_contention(exc):
                    raise
                if time.monotonic() >= deadline:
                    raise RecoveryStoreUnavailable(
                        f"recovery reservation store {db_path!r} stayed busy for "
                        f"{self.busy_timeout_seconds:g}s during setup: {exc}"
                    ) from exc
            time.sleep(delay)
            delay = min(delay * 2, 0.25)

    def _setup_once(self) -> None:
        with closing(self._connect()) as conn:
            # Idempotent; must run outside a transaction.
            conn.execute("PRAGMA journal_mode=WAL").fetchone()
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(_RESERVATION_SCHEMA)
            conn.execute("COMMIT")
            # Any failure before COMMIT: close() rolls the transaction back.

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(
            self.db_path, isolation_level=None, timeout=self.busy_timeout_seconds
        )

    def claim(
        self, service: str, owner_token: str, now: float, lease_seconds: float
    ) -> bool:
        """Return True only for the one caller whose UPSERT won.

        Contention past the busy timeout raises ``RecoveryAdmissionUnavailable``
        (a ``RecoveryInFlight``): a clean loss, never a win, never retried.
        """
        try:
            with closing(self._connect()) as conn:
                conn.execute("BEGIN IMMEDIATE")
                cursor = conn.execute(
                    """INSERT INTO recovery_reservation
                       (service, owner_token, lease_expires_at, updated_at)
                       VALUES (?, ?, ?, ?)
                       ON CONFLICT(service) DO UPDATE SET
                         owner_token=excluded.owner_token,
                         lease_expires_at=excluded.lease_expires_at,
                         updated_at=excluded.updated_at
                       WHERE recovery_reservation.lease_expires_at <= excluded.updated_at
                       RETURNING owner_token""",
                    (service, owner_token, now + lease_seconds, now),
                )
                row = cursor.fetchone()
                cursor.close()
                conn.execute("COMMIT")
                # Any failure before COMMIT: close() rolls back; no lease.
        except sqlite3.OperationalError as exc:
            if not _is_contention(exc):
                raise
            raise RecoveryAdmissionUnavailable(
                f"recovery admission for {service} unavailable: reservation "
                f"store stayed busy past {self.busy_timeout_seconds:g}s: {exc}"
            ) from exc
        return row is not None and row[0] == owner_token

    def active(self, service: str, now: float) -> bool:
        """Return True while an unexpired lease exists for ``service``.

        Contention past the busy timeout raises ``RecoveryAdmissionUnavailable``
        (callers treat it as in flight; fail closed).  No retry loop, but one
        call can still block for up to about twice the busy timeout (the
        connection's own busy handler plus the read).  Other errors pass
        through unchanged.
        """
        try:
            with closing(self._connect()) as conn, conn:
                row = conn.execute(
                    "SELECT lease_expires_at FROM recovery_reservation WHERE service = ?",
                    (service,),
                ).fetchone()
        except sqlite3.OperationalError as exc:
            if not _is_contention(exc):
                raise
            raise RecoveryAdmissionUnavailable(
                f"recovery admission for {service} unavailable: reservation "
                f"store stayed busy past {self.busy_timeout_seconds:g}s: {exc}"
            ) from exc
        return row is not None and row[0] > now

    def release(self, service: str, owner_token: str, now: float) -> None:
        """Release the lease held under ``owner_token`` (and only that lease).

        The UPDATE is owner-scoped and idempotent, so it is retried on
        contention only (SQLITE_BUSY/LOCKED), with the same deadline/backoff
        shape as setup, bounded by ``busy_timeout_seconds`` (one attempt can
        itself block for the busy timeout, so up to about twice that).  On the
        deadline it raises ``RecoveryReleaseUnavailable`` (a
        ``RecoveryStoreUnavailable``); it never swallows the failure and never
        touches another owner's lease.  Non-contention errors pass through
        unchanged.  If it raises, both ``end_attempt()`` methods still clear
        their in-memory token (try/finally); the lease then simply stays held
        until it expires.  For ``PersistentRecoveryGuard`` the claim row is
        already terminal by then, so the reconciliation sweep does not release
        that lease early either.
        """
        deadline = time.monotonic() + self.busy_timeout_seconds
        delay = 0.005
        while True:
            try:
                with closing(self._connect()) as conn, conn:
                    conn.execute(
                        """UPDATE recovery_reservation
                           SET owner_token=NULL, lease_expires_at=0, updated_at=?
                           WHERE service=? AND owner_token=?""",
                        (now, service, owner_token),
                    )
                return
            except sqlite3.OperationalError as exc:
                if not _is_contention(exc):
                    raise
                if time.monotonic() >= deadline:
                    raise RecoveryReleaseUnavailable(
                        f"recovery reservation release for {service} unavailable: "
                        f"store stayed busy for {self.busy_timeout_seconds:g}s; "
                        f"the lease stays held until it expires: {exc}"
                    ) from exc
            time.sleep(delay)
            delay = min(delay * 2, 0.25)


def classify_probe(
    return_code: Optional[int],
    timed_out: bool = False,
    stderr: str = "",
    healthy_codes: Tuple[int, ...] = (0,),
) -> ProbeOutcome:
    """Separate 'service is down' from 'we could not tell'.

    127 = command not found, 126 = not executable, timeout = probe hung.
    None of those are evidence about the service.
    """
    if timed_out or return_code is None:
        return ProbeOutcome.PROBE_ERROR
    if return_code in (126, 127):
        return ProbeOutcome.PROBE_ERROR
    low = stderr.lower()
    for marker in ("command not found", "permission denied", "no such file or directory"):
        if marker in low:
            return ProbeOutcome.PROBE_ERROR
    return ProbeOutcome.HEALTHY if return_code in healthy_codes else ProbeOutcome.UNHEALTHY


@dataclass
class GuardPolicy:
    consecutive_unhealthy_required: int = 3   # debounce: no restart on one bad probe
    cooldown_seconds: float = 120.0           # min gap between recovery attempts
    window_seconds: float = 3600.0            # rolling budget window
    max_attempts_per_window: int = 3
    open_after_consecutive_failures: int = 3  # failed recoveries -> breaker opens
    half_open_after_seconds: float = 1800.0
    require_dependencies_healthy: bool = True


@dataclass
class RecoveryGuard:
    """One instance per registered service. Persist via to_dict()/from_dict()."""

    service: str
    policy: GuardPolicy = field(default_factory=GuardPolicy)
    clock: Callable[[], float] = time.time
    reservation_db_path: Optional[str] = field(default=None, repr=False, compare=False)
    lease_seconds: float = field(default=DEFAULT_LEASE_SECONDS, repr=False, compare=False)

    consecutive_unhealthy: int = 0
    consecutive_failed_recoveries: int = 0
    last_attempt_at: float = 0.0
    breaker: BreakerState = BreakerState.CLOSED
    breaker_opened_at: float = 0.0
    _attempts: Deque[float] = field(default_factory=deque)
    _locked: bool = False
    _reservation_store: Optional[RecoveryReservationStore] = field(
        default=None, init=False, repr=False, compare=False
    )
    _reservation_token: Optional[str] = field(
        default=None, init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        if self.lease_seconds <= 0:
            raise ValueError("recovery reservation lease_seconds must be positive")
        if self.reservation_db_path is not None:
            self._reservation_store = RecoveryReservationStore(self.reservation_db_path)

    def use_reservation_store(self, db_path: str) -> None:
        """Attach the shared store used by MissionRunner-created guards."""
        if self.reservation_db_path == db_path and self._reservation_store is not None:
            return
        self.reservation_db_path = db_path
        self._reservation_store = RecoveryReservationStore(db_path)

    # ------------------------------------------------------------- observing

    def observe(self, outcome: ProbeOutcome) -> None:
        if outcome is ProbeOutcome.UNHEALTHY:
            self.consecutive_unhealthy += 1
        elif outcome is ProbeOutcome.HEALTHY:
            self.consecutive_unhealthy = 0
            self.consecutive_failed_recoveries = 0
        # PROBE_ERROR deliberately changes nothing: it is not evidence.

    # -------------------------------------------------------------- deciding

    def may_recover(self, dependencies_healthy: bool = True) -> Decision:
        """Decide whether a recovery may start now.

        Store contention (``RecoveryAdmissionUnavailable`` from ``active()``)
        returns DENY "recovery admission store unavailable".  Any other store
        error is NOT converted: it propagates to the caller, which also fails
        closed (no recovery is admitted).  Never returns ALLOW on an error.
        """
        now = self.clock()
        self._refresh_breaker(now)

        if self._locked:
            return Decision(Verdict.DENY, "recovery already in flight", self.breaker)

        if self._reservation_store is not None:
            try:
                in_flight = self._reservation_store.active(self.service, now)
            except RecoveryAdmissionUnavailable:
                # Fail closed: an unreadable admission store counts as in flight.
                return Decision(
                    Verdict.DENY, "recovery admission store unavailable", self.breaker
                )
            if in_flight:
                return Decision(Verdict.DENY, "recovery already in flight", self.breaker)

        if self.breaker is BreakerState.OPEN:
            return Decision(
                Verdict.DENY,
                "circuit breaker open; escalate to operator",
                self.breaker,
            )

        if self.consecutive_unhealthy < self.policy.consecutive_unhealthy_required:
            return Decision(
                Verdict.DENY,
                f"debounce: {self.consecutive_unhealthy}/"
                f"{self.policy.consecutive_unhealthy_required} consecutive unhealthy",
                self.breaker,
            )

        if self.policy.require_dependencies_healthy and not dependencies_healthy:
            return Decision(Verdict.DENY, "upstream dependency unhealthy", self.breaker)

        if self.last_attempt_at and (now - self.last_attempt_at) < self.policy.cooldown_seconds:
            remaining = self.policy.cooldown_seconds - (now - self.last_attempt_at)
            return Decision(Verdict.DENY, f"cooldown {remaining:.0f}s remaining", self.breaker)

        self._trim_window(now)
        if len(self._attempts) >= self.policy.max_attempts_per_window:
            return Decision(
                Verdict.DENY,
                f"rolling budget exhausted "
                f"({self.policy.max_attempts_per_window}/{self.policy.window_seconds:.0f}s)",
                self.breaker,
            )

        return Decision(Verdict.ALLOW, "recovery permitted", self.breaker)

    # ------------------------------------------------------------- attempting

    def begin_attempt(self) -> None:
        if self._locked:
            raise RecoveryInFlight(f"recovery already in flight for {self.service}")
        now = self.clock()
        token = uuid.uuid4().hex
        if self._reservation_store is not None and not self._reservation_store.claim(
            self.service, token, now, self.lease_seconds
        ):
            raise RecoveryInFlight(f"recovery already in flight for {self.service}")
        self._reservation_token = token if self._reservation_store is not None else None
        self._locked = True
        self.last_attempt_at = now
        self._attempts.append(now)

    def end_attempt(self, recovered: bool) -> None:
        """Call with the result of the POST-restart health check, not the restart command."""
        token = self._reservation_token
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
                elif (
                    self.consecutive_failed_recoveries
                    >= self.policy.open_after_consecutive_failures
                ):
                    self._open(self.clock())
        finally:
            try:
                if self._reservation_store is not None and token is not None:
                    self._reservation_store.release(self.service, token, self.clock())
            finally:
                self._reservation_token = None

    def reset_breaker(self) -> None:
        """Operator action only. Do not call this from the daemon."""
        self.breaker = BreakerState.CLOSED
        self.breaker_opened_at = 0.0
        self.consecutive_failed_recoveries = 0

    # --------------------------------------------------------------- internal

    def _open(self, now: float) -> None:
        self.breaker = BreakerState.OPEN
        self.breaker_opened_at = now

    def _refresh_breaker(self, now: float) -> None:
        if (
            self.breaker is BreakerState.OPEN
            and self.policy.half_open_after_seconds > 0
            and (now - self.breaker_opened_at) >= self.policy.half_open_after_seconds
        ):
            self.breaker = BreakerState.HALF_OPEN

    def _trim_window(self, now: float) -> None:
        cutoff = now - self.policy.window_seconds
        while self._attempts and self._attempts[0] < cutoff:
            self._attempts.popleft()

    # ---------------------------------------------------------- serialization

    def to_dict(self) -> Dict:
        return {
            "service": self.service,
            "policy": vars(self.policy).copy(),
            "consecutive_unhealthy": self.consecutive_unhealthy,
            "consecutive_failed_recoveries": self.consecutive_failed_recoveries,
            "last_attempt_at": self.last_attempt_at,
            "breaker": self.breaker.value,
            "breaker_opened_at": self.breaker_opened_at,
            "attempts": list(self._attempts),
        }

    @classmethod
    def from_dict(cls, d: Dict, clock: Callable[[], float] = time.time) -> "RecoveryGuard":
        g = cls(service=d["service"], policy=GuardPolicy(**d.get("policy", {})), clock=clock)
        g.consecutive_unhealthy = d.get("consecutive_unhealthy", 0)
        g.consecutive_failed_recoveries = d.get("consecutive_failed_recoveries", 0)
        g.last_attempt_at = d.get("last_attempt_at", 0.0)
        g.breaker = BreakerState(d.get("breaker", "closed"))
        g.breaker_opened_at = d.get("breaker_opened_at", 0.0)
        g._attempts = deque(d.get("attempts", []))
        return g


def recovery_evidence_arm(
    outcome_before: ProbeOutcome,
    outcome_after: ProbeOutcome,
    seconds_between: float,
    self_heal_grace_seconds: float = 10.0,
) -> Optional[bool]:
    """Decide whether a recovery result is admissible evidence for learning.

    Returns True (strategy worked), False (it did not), or None (do not
    record). None matters: if the service came back within the grace window
    it may simply have self-healed, and crediting restart_service for that
    is exactly the confidence-inflation bug from Phase 2.
    """
    if outcome_before is ProbeOutcome.PROBE_ERROR or outcome_after is ProbeOutcome.PROBE_ERROR:
        return None
    if outcome_after is ProbeOutcome.HEALTHY and seconds_between < self_heal_grace_seconds:
        return None
    return outcome_after is ProbeOutcome.HEALTHY
