"""Durable mission queue (SQLite). Higher priority first, then FIFO."""
from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import dataclass
from enum import Enum
from typing import Callable, List, Optional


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


_COLS = "id,goal,priority,state,mission_id,reason,strategy,created_at,started_at,finished_at"


class MissionQueue:
    def __init__(self, path: str = ":memory:", clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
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

    @staticmethod
    def _item(r) -> QueueItem:
        return QueueItem(r[0], r[1], r[2], QState(r[3]), r[4], r[5], r[6], r[7], r[8], r[9])

    def enqueue(self, goal: str, priority: int = 5, strategy: str = "") -> int:
        if not isinstance(goal, str) or not goal.strip():
            raise ValueError("goal required")
        with self._lock:
            cur = self._c.execute(
                "INSERT INTO queue (goal,priority,state,strategy,created_at) VALUES (?,?,?,?,?)",
                (goal.strip(), int(priority), QState.QUEUED.value, strategy, self.clock()))
            self._c.commit()
            return int(cur.lastrowid)

    def get(self, item_id: int) -> Optional[QueueItem]:
        with self._lock:
            r = self._c.execute(f"SELECT {_COLS} FROM queue WHERE id=?", (item_id,)).fetchone()
        return self._item(r) if r else None

    def claim_next(self) -> Optional[QueueItem]:
        """Atomically move the best QUEUED item to RUNNING."""
        with self._lock:
            r = self._c.execute(
                f"SELECT {_COLS} FROM queue WHERE state=? ORDER BY priority DESC, id ASC LIMIT 1",
                (QState.QUEUED.value,)).fetchone()
            if not r:
                return None
            self._c.execute("UPDATE queue SET state=?, started_at=? WHERE id=?",
                            (QState.RUNNING.value, self.clock(), r[0]))
            self._c.commit()
        return self.get(r[0])

    def set_mission(self, item_id: int, mission_id: str) -> None:
        with self._lock:
            self._c.execute("UPDATE queue SET mission_id=? WHERE id=?", (mission_id, item_id))
            self._c.commit()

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
                                  (QState.INTERRUPTED.value, reason, self.clock(), QState.RUNNING.value))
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
