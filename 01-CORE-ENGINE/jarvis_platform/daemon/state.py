"""Visible internal state: what the daemon is doing and thinking. JSON snapshot API."""
from __future__ import annotations

import json
import os
import threading
import time
from collections import deque
from typing import Any, Callable, Deque, Dict, List, Optional


class DaemonState:
    def __init__(self, clock: Callable[[], float] = time.time, max_notices: int = 20) -> None:
        self.clock = clock
        self._lock = threading.RLock()
        self.phase = "created"
        self.current_mission: Optional[Dict[str, Any]] = None
        self.queue_counts: Dict[str, int] = {}
        self.queue_head: List[Dict[str, Any]] = []
        self.last_reflection: Optional[Dict[str, Any]] = None
        self.notices: Deque[Dict[str, Any]] = deque(maxlen=max_notices)
        self.thinking = ""
        self.halted = False
        self.recalled: List[str] = []
        self.greeting = ""
        self.last_tick_at: Optional[float] = None
        self.ticks = 0
        self.preflight_blockers: List[str] = []

    def set_phase(self, phase: str) -> None:
        with self._lock:
            self.phase = phase

    def set_current(self, mission: Optional[Dict[str, Any]]) -> None:
        with self._lock:
            self.current_mission = dict(mission) if mission else None
            self.thinking = f"working on: {mission['goal']}" if mission else "idle"

    def set_queue(self, counts: Dict[str, int], head: List[Dict[str, Any]]) -> None:
        with self._lock:
            self.queue_counts, self.queue_head = dict(counts), list(head)

    def set_reflection(self, summary: str) -> None:
        with self._lock:
            self.last_reflection = {"at": self.clock(), "summary": summary}

    def add_notice(self, notice: Dict[str, Any]) -> None:
        with self._lock:
            self.notices.append(dict(notice))

    def tick_done(self) -> None:
        with self._lock:
            self.ticks += 1
            self.last_tick_at = self.clock()

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "phase": self.phase, "halted": self.halted, "thinking": self.thinking,
                "greeting": self.greeting, "recalled": list(self.recalled),
                "current_mission": self.current_mission,
                "queue": {"counts": dict(self.queue_counts), "head": list(self.queue_head)},
                "last_reflection": self.last_reflection, "notices": list(self.notices),
                "ticks": self.ticks, "last_tick_at": self.last_tick_at,
                "preflight_blockers": list(self.preflight_blockers),
                "objection_log": getattr(self, "objection_log", "unknown"),
                "world": getattr(self, "world", None), "ambient": getattr(self, "ambient", None),
                # Phase 4 wiring: sandbox.engine_enforcement_report() summary (None until a daemon
                # start / api authorization ran the check). A rootful engine = ADVISORY host.
                "sandbox_engine": getattr(self, "sandbox_engine", None),
                "at": self.clock(),
            }

    def to_json(self) -> str:
        return json.dumps(self.snapshot(), sort_keys=True, default=str)

    def write(self, path: str) -> None:
        """Atomic snapshot file for out-of-process `status`."""
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(self.to_json())
        os.replace(tmp, path)
