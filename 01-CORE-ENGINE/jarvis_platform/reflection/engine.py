"""Reflection Engine: outcomes -> lessons, restricted to core.plan_safety.ALLOWED_STRATEGIES.

Free text never reaches a prompt: outcomes are stored as (strategy enum, ok flag, numeric
facts); lessons are rendered by core.plan_safety.sanitize_lessons/render_lessons_block.
Strategy-set changes are logged with before/after and can be reverted.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Set

from core.plan_safety import (ALLOWED_STRATEGIES, RenderedLesson, render_lessons_block,
                              sanitize_lessons)


@dataclass(frozen=True)
class StrategyRule:
    """Duck-typed rule for sanitize_lessons (.strategy, .confidence)."""
    strategy: str
    confidence: float
    successes: int
    failures: int


class ReflectionEngine:
    def __init__(self, path: str = ":memory:", allowed: Optional[Set[str]] = None) -> None:
        self.allowed = frozenset(allowed if allowed is not None else ALLOWED_STRATEGIES)
        self._lock = threading.RLock()
        self._c = sqlite3.connect(path, check_same_thread=False)
        self._c.executescript("""
        CREATE TABLE IF NOT EXISTS outcomes (seq INTEGER PRIMARY KEY AUTOINCREMENT,
          mission_id TEXT NOT NULL, strategy TEXT NOT NULL, ok INTEGER NOT NULL, at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS strategy_log (id INTEGER PRIMARY KEY AUTOINCREMENT,
          before_json TEXT NOT NULL, after_json TEXT NOT NULL, reverted INTEGER NOT NULL DEFAULT 0,
          at REAL NOT NULL);
        """)
        self._c.commit()
        self.rejected = 0

    # --------------------------------------------------------- recording
    def record_outcome(self, mission_id: str, strategy: str, ok: bool) -> bool:
        """Record one outcome. A strategy outside the allowlist is refused (returns False)."""
        if not isinstance(strategy, str) or strategy not in self.allowed:
            self.rejected += 1
            return False
        with self._lock:
            self._c.execute("INSERT INTO outcomes (mission_id,strategy,ok,at) VALUES (?,?,?,?)",
                            (mission_id, strategy, 1 if ok else 0, time.time()))
            self._c.commit()
        return True

    # ----------------------------------------------------------- lessons
    def rules(self) -> List[StrategyRule]:
        with self._lock:
            rows = self._c.execute("SELECT strategy, SUM(ok), COUNT(*) FROM outcomes "
                                   "GROUP BY strategy ORDER BY strategy").fetchall()
        out = []
        for strat, s, n in rows:
            out.append(StrategyRule(strat, (s + 1) / (n + 2), int(s), int(n - s)))  # Laplace smoothing
        out.sort(key=lambda r: (-r.confidence, r.strategy))
        return out

    def lessons(self, limit: int = 5) -> List[RenderedLesson]:
        return sanitize_lessons(self.rules(), allowed=set(self.allowed), limit=limit)

    def lessons_block(self, limit: int = 5) -> str:
        return render_lessons_block(self.lessons(limit))

    # ------------------------------------------------- strategy changes
    def active_strategies(self) -> List[str]:
        with self._lock:
            r = self._c.execute("SELECT after_json FROM strategy_log WHERE reverted=0 "
                                "ORDER BY id DESC LIMIT 1").fetchone()
        return json.loads(r[0]) if r else []

    def set_strategies(self, strategies: Iterable[str]) -> int:
        new = sorted(set(strategies))
        bad = [s for s in new if s not in self.allowed]
        if bad:
            raise ValueError("strategy not in allowlist")
        before = self.active_strategies()
        with self._lock:
            cur = self._c.execute("INSERT INTO strategy_log (before_json,after_json,at) VALUES (?,?,?)",
                                  (json.dumps(before), json.dumps(new), time.time()))
            self._c.commit()
            return cur.lastrowid

    def revert(self, log_id: int) -> List[str]:
        """Undo a strategy change by logging a new change back to its 'before' state."""
        with self._lock:
            r = self._c.execute("SELECT before_json FROM strategy_log WHERE id=?", (log_id,)).fetchone()
            if r is None:
                raise KeyError(log_id)
            before = json.loads(r[0])
            current = self.active_strategies()
            self._c.execute("UPDATE strategy_log SET reverted=1 WHERE id=?", (log_id,))
            self._c.execute("INSERT INTO strategy_log (before_json,after_json,at) VALUES (?,?,?)",
                            (json.dumps(current), json.dumps(before), time.time()))
            self._c.commit()
        return before
    def change_log(self) -> List[Dict]:
        with self._lock:
            rows = self._c.execute("SELECT id,before_json,after_json,reverted FROM strategy_log "
                                   "ORDER BY id").fetchall()
        return [{"id": i, "before": json.loads(b), "after": json.loads(a), "reverted": bool(r)}
                for i, b, a, r in rows]
