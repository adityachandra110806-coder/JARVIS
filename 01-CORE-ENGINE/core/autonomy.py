"""
Autonomy dial.  v1.5-H0 item 1.2 (corrected).

Two corrections to the plan as written.

1. The plan's `autonomy_level (level TEXT PRIMARY KEY, ...)` table makes the
   level itself the primary key, so the table holds a *set* of levels rather
   than the current one. Two rows and there is no defined answer to "what
   level are we at". Fixed: single-row table keyed on a constant.

2. The plan gives JARVIS symmetric access to the level. Safety Principle 6 —
   "it proposes scope expansion; it never grants itself more access" — makes
   the operation asymmetric: JARVIS may *lower* autonomy freely and may never
   *raise* it. `request_raise()` records a proposal and returns False. Only an
   operator call with `operator=True` raises the level.

Fail-closed: any read error yields OBSERVE, the most restricted level.
"""

from __future__ import annotations

import sqlite3
import time
from enum import IntEnum

SCHEMA = """
CREATE TABLE IF NOT EXISTS autonomy_state (
    id      INTEGER PRIMARY KEY CHECK (id = 1),
    level   TEXT NOT NULL,
    set_at  REAL NOT NULL,
    set_by  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS autonomy_requests (
    requested_at  REAL NOT NULL,
    from_level    TEXT NOT NULL,
    to_level      TEXT NOT NULL,
    rationale     TEXT NOT NULL,
    granted       INTEGER NOT NULL DEFAULT 0
);
"""


class AutonomyLevel(IntEnum):
    OBSERVE = 0          # read-only; no tool execution at all
    PROPOSE = 1          # may plan; stops before any tool call
    APPROVE_TO_ACT = 2   # executes Tier 0/1; stops at Tier 2/3 for approval
    ACT_AND_REPORT = 3   # full autonomous execution within permission bounds

    @classmethod
    def parse(cls, name: str) -> "AutonomyLevel":
        try:
            return cls[name.strip().upper()]
        except (KeyError, AttributeError):
            return cls.OBSERVE  # fail closed


class AutonomyViolation(PermissionError):
    pass


# Highest risk tier (per canonical Part 5.6) executable without human approval.
# Tier 3 is never in this table: the canonical document says Tier 3 always
# requires explicit confirmation "regardless of trust history", so no autonomy
# level unlocks it. ACT_AND_REPORT stops at Tier 2.
_MAX_UNATTENDED_TIER = {
    AutonomyLevel.OBSERVE: -1,          # nothing, not even reads via tools
    AutonomyLevel.PROPOSE: -1,
    AutonomyLevel.APPROVE_TO_ACT: 1,
    AutonomyLevel.ACT_AND_REPORT: 2,
}


class AutonomyDial:
    def __init__(self, db_path: str = "jarvis_autonomy.db"):
        self.db_path = db_path
        self._broken = False
        try:
            conn = sqlite3.connect(db_path, isolation_level=None)
            conn.execute("PRAGMA synchronous=FULL")
            conn.executescript(SCHEMA)
            conn.close()
        except Exception:  # noqa: BLE001
            self._broken = True

    # ------------------------------------------------------------------- read

    def current(self) -> AutonomyLevel:
        if self._broken:
            return AutonomyLevel.OBSERVE
        try:
            conn = sqlite3.connect(self.db_path, isolation_level=None)
            row = conn.execute("SELECT level FROM autonomy_state WHERE id = 1").fetchone()
            conn.close()
        except Exception:  # noqa: BLE001
            return AutonomyLevel.OBSERVE
        if row is None:
            return AutonomyLevel.OBSERVE  # unset means most restricted, not most permissive
        return AutonomyLevel.parse(row[0])

    # ------------------------------------------------------------------ write

    def set_level(
        self, level: AutonomyLevel, by: str, operator: bool = False
    ) -> AutonomyLevel:
        """Lowering is always allowed. Raising requires operator=True."""
        # Check and write inside one transaction. Reading the current level,
        # then writing on a second connection, leaves a window in which two
        # callers both observe PROPOSE and both "lower" to different levels —
        # or worse, a raise slips through between the check and the write.
        conn = sqlite3.connect(self.db_path, isolation_level=None, timeout=30.0)
        conn.execute("PRAGMA synchronous=FULL")
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT level FROM autonomy_state WHERE id = 1").fetchone()
            current = AutonomyLevel.parse(row[0]) if row else AutonomyLevel.OBSERVE
            if level > current and not operator:
                conn.execute("ROLLBACK")
                raise AutonomyViolation(
                    f"refusing to raise autonomy {current.name} -> {level.name} "
                    f"without an operator. Use request_raise() to propose it."
                )
            if level == current and not operator:
                # JV-GOV-307: a no-op lower changes nothing, so it must not
                # overwrite the provenance (set_by/set_at) of the preceding
                # change, e.g. an operator raise.
                conn.execute("ROLLBACK")
                return current
            conn.execute(
                "INSERT INTO autonomy_state (id, level, set_at, set_by) VALUES (1,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET level=excluded.level, "
                "set_at=excluded.set_at, set_by=excluded.set_by",
                (level.name, time.time(), by),
            )
            conn.execute("COMMIT")
        finally:
            conn.close()
        return level

    def request_raise(self, to_level: AutonomyLevel, rationale: str) -> bool:
        """JARVIS proposing more autonomy. Always records; never grants."""
        conn = sqlite3.connect(self.db_path, isolation_level=None)
        conn.execute(
            "INSERT INTO autonomy_requests (requested_at, from_level, to_level, rationale, granted) "
            "VALUES (?,?,?,?,0)",
            (time.time(), self.current().name, to_level.name, rationale[:2000]),
        )
        conn.close()
        return False

    def pending_requests(self):
        conn = sqlite3.connect(self.db_path, isolation_level=None)
        rows = conn.execute(
            "SELECT requested_at, from_level, to_level, rationale FROM autonomy_requests "
            "WHERE granted = 0 ORDER BY requested_at"
        ).fetchall()
        conn.close()
        return rows

    # ------------------------------------------------------------------ gates

    def permits_planning(self) -> bool:
        return self.current() >= AutonomyLevel.PROPOSE

    def permits_execution(self, risk_tier: int) -> bool:
        """True only if this tier may run with no human in the loop."""
        return risk_tier <= _MAX_UNATTENDED_TIER[self.current()]

    def check_execution(self, risk_tier: int, action: str = "") -> None:
        # Read the level ONCE. This is on the dispatch hot path, and calling
        # permits_execution() here opened a second connection and re-read it,
        # which is both wasted work and a window in which the two reads could
        # disagree.
        level = self.current()
        if level == AutonomyLevel.OBSERVE:
            raise AutonomyViolation(f"blocked_by_autonomy: OBSERVE forbids tool calls ({action})")
        if level == AutonomyLevel.PROPOSE:
            raise AutonomyViolation(f"blocked_by_autonomy: PROPOSE stops before execution ({action})")
        if risk_tier > _MAX_UNATTENDED_TIER[level]:
            raise AutonomyViolation(
                f"tier {risk_tier} requires approval at autonomy {level.name} ({action})"
            )
