"""
Recovery authorization and blast-radius limiting.  Sequence step 5 (C-3).

The ordering document recommends:

    "Allow autonomous recovery only for explicitly pre-authorized, tightly
     scoped services, with a hard blast-radius limit and mandatory audit
     logging. Everything else requires approval."

That is the right policy. It is also not yet a mechanism: "tightly scoped"
and "hard blast-radius limit" have no numbers, and without numbers the
implementation will pick its own — which is how the Tier-2 assumption got
made the first time.

This module makes it concrete and testable.

Blast radius is defined on four independent axes, because a restart storm
can be wide (many services), deep (one service repeatedly), untimed (during
a live demo), or fatal (the wrong service). Each needs its own bound:

  WIDTH   how many distinct services may be auto-recovered per window
  DEPTH   how many attempts per service per window  (delegated to guards.py)
  TIME    which hours autonomous recovery is permitted at all
  CLASS   which services may never be auto-recovered, at any level

CLASS is the one most easily forgotten and the most damaging. Auto-restarting
the database, the auth service, or the audit log itself destroys the evidence
needed to understand what happened. Those are on a permanent deny list that
the pre-authorization file cannot override.

Interaction with the rest of H0:
  * pre-authorization comes from JARVIS_AUTORECOVER_SERVICES, set in the
    root-owned daemon environment and parsed by core/bootstrap.py; it must stay
    beyond JARVIS's write access — otherwise "pre-authorized" means
    "authorized by whoever asked", which is JARVIS. (configs/services.yaml,
    named by earlier designs, does not exist; from_config() below has no
    production caller.)
  * anything not authorized here returns Tier 3, and AutonomyDial places
    Tier 3 outside every autonomy level's unattended set
  * every decision, allow or deny, is meant to be written to the audit log
    via record_authorization()
"""

from __future__ import annotations

import re
import time
import threading
from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Deque, Dict, Iterable, Optional, Set, Tuple


class RecoveryVerdict(str, Enum):
    AUTO_APPROVED = "auto_approved"       # Tier 2, may proceed unattended
    REQUIRES_APPROVAL = "requires_approval"  # Tier 3, human confirmation
    FORBIDDEN = "forbidden"               # never, at any tier


# Services that must never be auto-recovered regardless of configuration.
# Restarting these destroys or bypasses the machinery that would explain the
# incident. This set is code, not config, so it cannot be edited by anything
# that can write config.
PERMANENT_DENY: Set[str] = {
    "audit", "audit_log", "jarvis-audit",
    "auth", "authn", "authz", "identity",
    "postgres", "postgresql", "database", "db",
    "vault", "secrets",
    "jarvis", "jarvis-daemon",   # recovering itself is a loop, not a recovery
    # JV-GOV-305: the real unit names of audit, authentication and database
    # services (matched on the normalized base name, see _deny_base).
    "auditd", "systemd-journald", "journald",
    "sshd", "ssh", "polkit", "sssd",
    "mariadb", "mysql", "mysqld", "redis",
}

# Owner Decision 46 (2026-12-11): every JARVIS unit is permanently denied, not
# only the two names listed above. A unit whose base name is `jarvis` or starts
# with `jarvis-` (jarvis-platform, jarvis-interlock, jarvis-halt-alert@x, ...)
# is JARVIS itself; listing names one by one missed the unit of record.
_SELF_UNIT = "jarvis"


def _deny_base(name: str) -> str:
    """The deny-list base of a normalized name: it ends at the first `@`
    (template instance), `:` (qualifier) or `.` (unit-type suffix such as
    `.socket` or `.timer`)."""
    return re.split(r"[@:.]", name, maxsplit=1)[0]


def _is_self_unit(name: str) -> bool:
    """`name` is already normalized by RecoveryAuthorizer._norm (trimmed,
    lowercased, trailing `.service` removed). The base name ends at the first
    `@` (template instance), `:` (qualifier) or `.` (unit-type suffix)."""
    base = _deny_base(name)
    return base == _SELF_UNIT or base.startswith(_SELF_UNIT + "-")


@dataclass(frozen=True)
class Authorization:
    verdict: RecoveryVerdict
    risk_tier: int
    reason: str
    service: str

    @property
    def may_act_unattended(self) -> bool:
        return self.verdict is RecoveryVerdict.AUTO_APPROVED


@dataclass
class BlastRadius:
    max_distinct_services_per_window: int = 2   # WIDTH
    window_seconds: float = 3600.0
    allowed_hours: Optional[Tuple[int, int]] = None  # TIME; None = any hour
    max_total_recoveries_per_window: int = 4


@dataclass
class RecoveryAuthorizer:
    """One per deployment. Persist `_events` alongside the guard state."""

    pre_authorized: Set[str] = field(default_factory=set)
    radius: BlastRadius = field(default_factory=BlastRadius)
    clock: Callable[[], float] = time.time
    _events: Deque[Tuple[float, str]] = field(default_factory=deque)
    _budget_lock: object = field(default_factory=threading.RLock, init=False, repr=False, compare=False)

    @property
    def _pre_authorized_norm(self) -> Set[str]:
        return {self._norm(s) for s in self.pre_authorized}

    @classmethod
    def from_config(
        cls,
        services: Iterable[dict],
        radius: Optional[BlastRadius] = None,
        clock: Callable[[], float] = time.time,
    ) -> "RecoveryAuthorizer":
        """Build from configs/services.yaml-style entries.

        No production caller: production pre-authorization comes from
        JARVIS_AUTORECOVER_SERVICES via core/bootstrap.py.

        A service is pre-authorized only if it carries an explicit
        `auto_recover: true`. Absence is not consent — this is the canonical
        document's "scope over omniscience" applied to a config file.
        """
        allowed = {
            s["service"] for s in services
            if isinstance(s, dict) and s.get("service") and s.get("auto_recover") is True
        }
        return cls(pre_authorized=allowed, radius=radius or BlastRadius(), clock=clock)

    # ---------------------------------------------------------------- decide

    @staticmethod
    def _norm(service: str) -> str:
        name = (service or "").strip().lower()
        while name.endswith(".service"):
            name = name.removesuffix(".service")
        return name

    def authorize(self, service: str) -> Authorization:
        with self._budget_lock:
            return self._authorize(service)

    def _authorize(self, service: str) -> Authorization:
        now = self.clock()
        self._trim(now)
        # Normalize ONCE and compare everything against the normalized form.
        # Mixing raw and normalized names made authorize("Demo") deny a service
        # that record_recovery("Demo") had already counted as "demo".
        name = self._norm(service)

        if not name:
            return Authorization(RecoveryVerdict.FORBIDDEN, 3, "empty service name", service)

        # Check original spelling so suffix removal cannot hide bad separators.
        # Keep outer trimming; require nonempty ASCII name segments internally.
        if re.fullmatch(r"[A-Za-z0-9_:@-]+(?:\.[A-Za-z0-9_:@-]+)*", service.strip()) is None:
            return Authorization(RecoveryVerdict.FORBIDDEN, 3, "malformed service name", service)

        # Strip a systemd @instance suffix AND a :qualifier suffix (e.g.
        # "database:replica", "audit@copy") before comparing to the deny
        # list -- checking only "@" let a colon-qualified name (still
        # accepted by the malformed-name regex above) fall through to the
        # ordinary REQUIRES_APPROVAL path instead of being FORBIDDEN.
        # Decision 46: any `jarvis` / `jarvis-*` unit is denied the same way.
        # JV-GOV-305: the base also ends at a unit-type suffix, so
        # "postgresql.socket" and "auditd.service" match their bare names.
        if _deny_base(name) in PERMANENT_DENY or _is_self_unit(name):
            return Authorization(
                RecoveryVerdict.FORBIDDEN, 3,
                f"{name} is on the permanent deny list: auto-recovery would destroy "
                f"or bypass the evidence needed to diagnose the incident",
                service,
            )

        if name not in self._pre_authorized_norm:
            return Authorization(
                RecoveryVerdict.REQUIRES_APPROVAL, 3,
                f"{service} is not pre-authorized for autonomous recovery "
                f"(needs auto_recover: true in the operator-owned service config)",
                service,
            )

        if self.radius.allowed_hours is not None:
            hour = time.localtime(now).tm_hour
            lo, hi = self.radius.allowed_hours
            in_window = lo <= hour < hi if lo <= hi else (hour >= lo or hour < hi)
            if not in_window:
                return Authorization(
                    RecoveryVerdict.REQUIRES_APPROVAL, 3,
                    f"outside the autonomous recovery window {lo:02d}:00-{hi:02d}:00 "
                    f"(now {hour:02d}:00)",
                    service,
                )

        distinct = {self._norm(s) for _, s in self._events}
        if name not in distinct and len(distinct) >= self.radius.max_distinct_services_per_window:
            return Authorization(
                RecoveryVerdict.REQUIRES_APPROVAL, 3,
                f"blast radius: {len(distinct)} distinct services already recovered this "
                f"window (limit {self.radius.max_distinct_services_per_window}); a "
                f"multi-service failure is an incident, not a restart job",
                service,
            )

        if len(self._events) >= self.radius.max_total_recoveries_per_window:
            return Authorization(
                RecoveryVerdict.REQUIRES_APPROVAL, 3,
                f"blast radius: {len(self._events)} recoveries this window "
                f"(limit {self.radius.max_total_recoveries_per_window})",
                service,
            )

        return Authorization(
            RecoveryVerdict.AUTO_APPROVED, 2,
            "pre-authorized service, within blast radius", service,
        )

    def reserve_recovery(self, service: str, *, require_auto: bool = True) -> Authorization:
        """Atomically authorize and charge an attempt before dispatch.

        Reservations remain charged if subsequent work fails or the process
        dies. Human-approved recoveries may exceed the unattended limits, but
        never the permanent deny list. Completion must not charge again.
        """
        with self._budget_lock:
            authorization = self.authorize(service)
            if authorization.verdict is RecoveryVerdict.FORBIDDEN:
                return authorization
            if require_auto and authorization.verdict is not RecoveryVerdict.AUTO_APPROVED:
                return authorization
            self.record_recovery(service)
            return authorization

    def record_recovery(self, service: str) -> None:
        """Call on every attempt — including failed ones. A failed restart
        still consumed blast radius and still perturbed the system."""
        with self._budget_lock:
            now = self.clock()
            self._trim(now)
            self._events.append((now, self._norm(service)))

    def _trim(self, now: float) -> None:
        cutoff = now - self.radius.window_seconds
        while self._events and self._events[0][0] < cutoff:
            self._events.popleft()

    # ------------------------------------------------------------- reporting

    def state(self) -> Dict[str, object]:
        with self._budget_lock:
            return self._state()

    def _state(self) -> Dict[str, object]:
        now = self.clock()
        self._trim(now)
        return {
            "pre_authorized": sorted(self.pre_authorized),
            "recoveries_in_window": len(self._events),
            "distinct_services_in_window": sorted({s for _, s in self._events}),
            "width_limit": self.radius.max_distinct_services_per_window,
            "total_limit": self.radius.max_total_recoveries_per_window,
        }


DECISION_RECORD = """\
Part 7 Decisions Log — proposed entry (C-3)

  Decision: Autonomous service recovery is Tier 2 ONLY for services carrying an
  explicit `auto_recover: true` in the operator-owned service config, and only
  within a hard blast radius (default: 2 distinct services and 4 total
  recoveries per hour). Every other service, every service on the permanent
  deny list, and every attempt outside the blast radius is Tier 3 and requires
  explicit confirmation.

  Rationale: Canonical Part 5.6 places irreversible external actions at Tier 3
  and Safety Principle 2 forbids relaxing approval for convenience. A blanket
  Tier 2 for restarts would have contradicted both. A narrow, explicitly
  enumerated, radius-bounded exception preserves the guarantee for everything
  the operator has not individually signed off.

  Amends: Part 5.6 (adds the bounded exception), Part 4 Principle 2 (unchanged).
  Enforced by: core/recovery_authorization.py, tested in tests/test_h0.py.
  Depends on: configs/services.yaml being unwritable by JARVIS (ScopeGuard).
"""
