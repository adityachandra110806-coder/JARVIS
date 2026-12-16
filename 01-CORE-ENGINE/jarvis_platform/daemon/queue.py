"""Durable mission queue (SQLite). Higher priority first, then FIFO.

JV-SEC-107 (COUNCIL-fix1215-w6b item 3): every row carries the correlation id of the audited
submit authorization that created it (`submit_corr`, unique per row). The daemon checks that
authorization against the row's immutable fields (`submit_binding`) before it creates a mission
(jarvis_platform.daemon.intake.submit_provenance_refusal). The queue DB lives in its own
directory, owner-only (0700) on POSIX (`prepare_queue_db`)."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import stat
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
    # JV-SEC-107: correlation id of the audited submit authorization ("" = none: refused at claim)
    submit_corr: str = ""

    @property
    def budget(self) -> Dict[str, Any]:
        """The stored budget as a dict; {} when none was given or the text is not a JSON object."""
        try:
            v = json.loads(self.budget_json) if self.budget_json else {}
        except ValueError:
            return {}
        return v if isinstance(v, dict) else {}


_COLS = ("id,goal,priority,state,mission_id,reason,strategy,created_at,started_at,finished_at,"
         "repo,budget_json,actor,submit_corr")
# Columns added after the first release: (name, DDL). Added to an existing DB by _migrate().
_ADDED_COLS = (("repo", "TEXT NOT NULL DEFAULT ''"), ("budget_json", "TEXT NOT NULL DEFAULT ''"),
               ("actor", "TEXT NOT NULL DEFAULT ''"), ("submit_corr", "TEXT NOT NULL DEFAULT ''"))

def stored_submission(goal: Any, priority: Any = 5, strategy: Any = "", repo: Any = "",
                      budget: Any = None, actor: Any = "") -> Dict[str, Any]:
    """The submission fields exactly as a queue row stores them (validated). enqueue() writes
    these values and submit_binding() hashes them, so both always agree."""
    if not isinstance(goal, str) or not goal.strip():
        raise ValueError("goal required")
    if not isinstance(repo, str) or not isinstance(actor, str) or not isinstance(strategy, str):
        raise ValueError("repo, actor and strategy must be text")
    if budget is not None and not isinstance(budget, dict):
        raise ValueError("budget must be a dict")
    return {"goal": goal.strip(), "priority": int(priority), "strategy": strategy, "repo": repo,
            "budget_json": json.dumps(budget, sort_keys=True) if budget else "",
            "actor": actor[:200]}


def submit_binding(corr: str, fields: Dict[str, Any]) -> str:
    """SHA-256 over the submit correlation id and the immutable submission fields of one queue
    row (goal, priority, strategy, repo, budget_json, actor). The submit audit row carries it."""
    doc = {"v": 1, "corr": corr, "goal": fields["goal"], "priority": int(fields["priority"]),
           "strategy": fields["strategy"], "repo": fields["repo"],
           "budget_json": fields["budget_json"], "actor": fields["actor"]}
    raw = json.dumps(doc, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("ascii")).hexdigest()


def item_binding(item: "QueueItem") -> str:
    """submit_binding() recomputed from what the queue row holds now."""
    return submit_binding(item.submit_corr, {
        "goal": item.goal, "priority": item.priority, "strategy": item.strategy,
        "repo": item.repo, "budget_json": item.budget_json, "actor": item.actor})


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
            # JV-SEC-107: one submit authorization belongs to exactly one queue row
            self._c.execute("CREATE UNIQUE INDEX IF NOT EXISTS q_submit_corr ON queue(submit_corr) "
                            "WHERE submit_corr != ''")
            self._c.commit()

    def close(self) -> None:
        with self._lock:
            self._c.close()

    @staticmethod
    def _item(r) -> QueueItem:
        return QueueItem(r[0], r[1], r[2], QState(r[3]), r[4], r[5], r[6], r[7], r[8], r[9],
                         r[10] or "", r[11] or "", r[12] or "", r[13] or "")

    def enqueue(self, goal: str, priority: int = 5, strategy: str = "", *, repo: str = "",
                budget: Optional[Dict[str, Any]] = None, actor: str = "",
                submit_corr: str = "") -> int:
        """Queue one task. repo/budget/actor are stored as given: callers that take them from a
        person (CLI, API) validate them first (jarvis_platform.daemon.intake).

        JV-SEC-107: `submit_corr` (required) is the correlation id of the audit row that
        authorized this submission; intake.submit_task() is the one production writer. A row
        without it is refused here, and the daemon refuses any row whose authorization does not
        match its fields."""
        fields = stored_submission(goal, priority, strategy, repo, budget, actor)
        if (not isinstance(submit_corr, str) or not submit_corr or len(submit_corr) > 100
                or "\x00" in submit_corr):
            raise ValueError("submit_corr required: queue rows come from an audited submission "
                             "(jarvis_platform.daemon.intake.submit_task)")
        with self._lock:
            cur = self._c.execute(
                "INSERT INTO queue (goal,priority,state,strategy,created_at,repo,budget_json,actor,"
                "submit_corr) VALUES (?,?,?,?,?,?,?,?,?)",
                (fields["goal"], fields["priority"], QState.QUEUED.value, fields["strategy"],
                 self.clock(), fields["repo"], fields["budget_json"], fields["actor"], submit_corr))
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
