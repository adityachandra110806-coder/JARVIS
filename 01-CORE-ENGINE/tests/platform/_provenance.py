"""TEST-ONLY JV-SEC-107 helpers: queue rows with an audited submit authorization.

Production rows come only from jarvis_platform.daemon.intake.submit_task (CLI `submit`,
POST /api/tasks), which writes the submit audit row and stores its correlation id. Tests that need
a queued row use `seed()`, which goes through that same function. `ProvenanceAudit` is a recording
in-memory double of the kernel AuditLog: the same write call and the same audit_log columns the
daemon's provenance check reads. Pass the daemon runtime's audit as `audit=` when a daemon will
claim the row; omit it for queue-only tests (a throwaway audit then holds the authorization).
"""
from __future__ import annotations

import sqlite3
import threading
from typing import Any, Dict, List, Optional

from jarvis_platform.daemon import intake


class ProvenanceAudit:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(":memory:", check_same_thread=False)
        self._conn.execute(
            "CREATE TABLE audit_log (seq INTEGER PRIMARY KEY AUTOINCREMENT, correlation_id TEXT, "
            "phase TEXT, actor TEXT, tool TEXT, decision TEXT, reason TEXT)")

    @property
    def conn(self) -> sqlite3.Connection:
        return self._conn

    def record_authorization(self, correlation_id: str, decision: str, reason: str,
                             risk_tier: Optional[int] = None, actor: str = "trust_engine") -> str:
        with self._lock:
            self._conn.execute(
                "INSERT INTO audit_log (correlation_id, phase, actor, decision, reason) "
                "VALUES (?,?,?,?,?)", (correlation_id, "authorization", actor, decision, reason))
            self._conn.commit()
        return correlation_id

    def rows(self) -> List[tuple]:
        with self._lock:
            return self._conn.execute(
                "SELECT correlation_id, phase, actor, decision, reason FROM audit_log "
                "ORDER BY seq").fetchall()


def seed(queue: Any, goal: str, priority: int = 5, strategy: str = "", *, audit: Any = None,
         repo: str = "", budget: Optional[Dict[str, Any]] = None, actor: str = "test") -> int:
    """One queue row through intake.submit_task (an audited submission)."""
    return intake.submit_task(queue, audit if audit is not None else ProvenanceAudit(), goal=goal,
                              repo=repo, budget=budget or {}, actor=actor, priority=priority,
                              strategy=strategy)
