"""Durable mission queue (SQLite). Higher priority first, then FIFO."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Dict, List, Optional


class QState(str, Enum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    DONE = "DONE"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    INTERRUPTED = "INTERRUPTED"  # was RUNNING at a halt/crash; only an operator requeues it


@dataclass
class QueueItem:
    id: int
    goal: str
    priority: int
    state: QState
    mission_id: str
    reason: str
    strategy: str
    created_at: float
    started_at: Optional[float]
    finished_at: Optional[float]
    # Task intake (WP-02): where the task works, its budget limits as JSON text, who submitted it.
    # Empty strings for rows written before these columns existed or by an internal enqueue().
    repo: str = ""
    budget_json: str = ""
    actor: str = ""

    @property
    def budget(self) -> Dict[str, Any]:
        """The stored budget as a dict; {} when none was given or the text is not a JSON object."""
        try:
            v = json.loads(self.budget_json) if self.budget_json else {}
        except ValueError:
            return {}
        return v if isinstance(v, dict) else {}


_COLS = ("id,goal,priority,state,mission_id,reason,strategy,created_at,started_at,finished_at,"
         "repo,budget_json,actor")
# Columns added after the first release: (name, DDL). Added to an existing DB by _migrate().
_ADDED_COLS = (("repo", "TEXT NOT NULL DEFAULT ''"), ("budget_json", "TEXT NOT NULL DEFAULT ''"),
               ("actor", "TEXT NOT NULL DEFAULT ''"))


class MissionQueue:
    def __init__(self, path: str = ":memory:", clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        # The path as given (JV-REL-1053 R-1: the queue-owning daemon locks this file's directory).
        self.path = path
        self._lock = threading.RLock()
        self._c = sqlite3.connect(path, check_same_thread=False)
        self._c.executescript("""
        CREATE TABLE IF NOT EXISTS queue (
          id INTEGER PRIMARY KEY AUTOINCREMENT, goal TEXT NOT NULL, priority INTEGER NOT NULL,
          state TEXT NOT NULL, mission_id TEXT NOT NULL DEFAULT '', reason TEXT NOT NULL DEFAULT '',
          strategy TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL,
          started_at REAL, finished_at REAL);
        CREATE INDEX IF NOT EXISTS q_pick ON queue(state, priority DESC, id);
        """)
        self._c.commit()
        self._migrate()

    def _columns(self) -> set:
        return {r[1] for r in self._c.execute("PRAGMA table_info(queue)").fetchall()}

    def _migrate(self) -> None:
        """Add the task-intake columns to a queue DB created before they existed. Existing rows keep
        their data and read back with empty repo/budget/actor. Runs on every open; safe when two
        processes (daemon + CLI) open the same old DB at the same time."""
        with self._lock:
            for name, ddl in _ADDED_COLS:
                if name in self._columns():
                    continue
                try:
                    self._c.execute(f"ALTER TABLE queue ADD COLUMN {name} {ddl}")
                    self._c.commit()
                except sqlite3.OperationalError:
                    # another process added it between the check and the ALTER: fine if it is there
                    if name not in self._columns():
                        raise

    def close(self) -> None:
        with self._lock:
            self._c.close()

    @staticmethod
    def _item(r) -> QueueItem:
        return QueueItem(r[0], r[1], r[2], QState(r[3]), r[4], r[5], r[6], r[7], r[8], r[9],
                         r[10] or "", r[11] or "", r[12] or "")

    def enqueue(self, goal: str, priority: int = 5, strategy: str = "", *, repo: str = "",
                budget: Optional[Dict[str, Any]] = None, actor: str = "") -> int:
        """Queue one task. repo/budget/actor are stored as given: callers that take them from a
        person (CLI, API) validate them first (jarvis_platform.daemon.intake)."""
        if not isinstance(goal, str) or not goal.strip():
            raise ValueError("goal required")
        if not isinstance(repo, str) or not isinstance(actor, str):
            raise ValueError("repo and actor must be text")
        if budget is not None and not isinstance(budget, dict):
            raise ValueError("budget must be a dict")
        budget_json = json.dumps(budget, sort_keys=True) if budget else ""
        with self._lock:
            cur = self._c.execute(
                "INSERT INTO queue (goal,priority,state,strategy,created_at,repo,budget_json,actor) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (goal.strip(), int(priority), QState.QUEUED.value, strategy, self.clock(),
                 repo, budget_json, actor[:200]))
            self._c.commit()
            return int(cur.lastrowid)

    def get(self, item_id: int) -> Optional[QueueItem]:
        with self._lock:
            r = self._c.execute(f"SELECT {_COLS} FROM queue WHERE id=?", (item_id,)).fetchone()
        return self._item(r) if r else None

    def claim_next(self) -> Optional[QueueItem]:
        """Atomically move the best QUEUED item to RUNNING.

        The UPDATE is conditional on the row still being QUEUED: the CLI/API (another process or
        thread) may cancel a task between the SELECT and the UPDATE, and a cancelled task must
        never be claimed. A lost race just picks the next QUEUED row."""
        with self._lock:
            while True:
                r = self._c.execute(
                    "SELECT id FROM queue WHERE state=? ORDER BY priority DESC, id ASC LIMIT 1",
                    (QState.QUEUED.value,)).fetchone()
                if not r:
                    return None
                cur = self._c.execute(
                    "UPDATE queue SET state=?, started_at=? WHERE id=? AND state=?",
                    (QState.RUNNING.value, self.clock(), r[0], QState.QUEUED.value))
                self._c.commit()
                if cur.rowcount > 0:
                    break
        return self.get(r[0])

    def set_mission(self, item_id: int, mission_id: str) -> None:
        with self._lock:
            self._c.execute("UPDATE queue SET mission_id=? WHERE id=?", (mission_id, item_id))
            self._c.commit()

    def mission_ids(self) -> List[str]:
        """Every mission id this queue's rows name (JV-REL-1053: the queue owner's missions)."""
        with self._lock:
            return [r[0] for r in self._c.execute(
                "SELECT mission_id FROM queue WHERE mission_id != '' ORDER BY id").fetchall()]

    def finish(self, item_id: int, state: QState, reason: str = "") -> None:
        if state in (QState.QUEUED, QState.RUNNING):
            raise ValueError("finish needs a terminal state")
        with self._lock:
            self._c.execute("UPDATE queue SET state=?, reason=?, finished_at=? WHERE id=?",
                            (state.value, reason[:500], self.clock(), item_id))
            self._c.commit()

    def cancel(self, item_id: int) -> bool:
        with self._lock:
            cur = self._c.execute("UPDATE queue SET state=?, finished_at=? WHERE id=? AND state=?",
                                  (QState.CANCELLED.value, self.clock(), item_id, QState.QUEUED.value))
            self._c.commit()
            return cur.rowcount > 0

    def interrupt_running(self, reason: str) -> int:
        """Startup/halt recovery: RUNNING items are NOT re-run; they become INTERRUPTED."""
        with self._lock:
            cur = self._c.execute("UPDATE queue SET state=?, reason=?, finished_at=? WHERE state=?",
                                  (QState.INTERRUPTED.value, str(reason)[:500], self.clock(),
                                   QState.RUNNING.value))   # capped like finish() (review N8)
            self._c.commit()
            return cur.rowcount

    def requeue(self, item_id: int, operator: bool = False) -> bool:
        """Put an INTERRUPTED/FAILED item back. Requires operator=True."""
        if operator is not True:
            raise PermissionError("requeue requires operator=True")
        with self._lock:
            cur = self._c.execute(
                "UPDATE queue SET state=?, reason='', started_at=NULL, finished_at=NULL "
                "WHERE id=? AND state IN (?,?)",
                (QState.QUEUED.value, item_id, QState.INTERRUPTED.value, QState.FAILED.value))
            self._c.commit()
            return cur.rowcount > 0

    def list(self, state: Optional[QState] = None, limit: int = 100) -> List[QueueItem]:
        q, a = f"SELECT {_COLS} FROM queue", []
        if state is not None:
            q += " WHERE state=?"
            a.append(state.value)
        q += " ORDER BY priority DESC, id ASC LIMIT ?"
        a.append(limit)
        with self._lock:
            return [self._item(r) for r in self._c.execute(q, a).fetchall()]

    def counts(self) -> dict:
        with self._lock:
            rows = self._c.execute("SELECT state, COUNT(*) FROM queue GROUP BY state").fetchall()
        out = {s.value: 0 for s in QState}
        out.update({k: v for k, v in rows})
        return out
