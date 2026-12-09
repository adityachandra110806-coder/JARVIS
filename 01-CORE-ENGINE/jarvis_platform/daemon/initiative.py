"""Initiative rules: raise notices unasked. Notices are proposals on the bus; they never act."""
from __future__ import annotations

import json
import os
import time
from collections import deque
from dataclasses import dataclass, asdict
from typing import Any, Callable, Deque, Dict, Iterable, List, Optional

from core.identity import EntityType, new_id
from jarvis_platform.bus.envelope import Envelope
from jarvis_platform.memory.base import MemoryStore, MemoryType
from .queue import MissionQueue, QState

NOTICE_EVENT = "initiative.notice"


@dataclass(frozen=True)
class Notice:
    kind: str        # deadline | stalled | anomaly | world_alert
    key: str         # dedupe key
    message: str
    severity: str = "info"   # info | warn | high
    proposal: str = ""       # suggested human action; never executed here


class InitiativeEngine:
    def __init__(self, *, bus: Any = None, memory: Optional[MemoryStore] = None,
                 queue: Optional[MissionQueue] = None, world: Any = None,
                 clock: Callable[[], float] = time.time,
                 deadline_window: float = 24 * 3600, stall_seconds: float = 900,
                 failure_rate: float = 0.5, min_samples: int = 4, window: int = 20,
                 cooldown: float = 3600, memory_namespaces: Iterable[str] = ("project", "scheduling"),
                 source: str = "initiative", state_path: Optional[str] = None) -> None:
        self.bus, self.memory, self.queue, self.world, self.clock = bus, memory, queue, world, clock
        self.deadline_window, self.stall_seconds = deadline_window, stall_seconds
        self.failure_rate, self.min_samples = failure_rate, min_samples
        self.cooldown, self.namespaces, self.source = cooldown, tuple(memory_namespaces), source
        self._outcomes: Deque[bool] = deque(maxlen=window)
        self._last_raised: Dict[str, float] = {}
        # Cooldowns are persisted (when a path is given) so a restart does not re-raise every notice.
        self.state_path: Optional[str] = None
        if state_path:
            self.attach_state(state_path)

    # ---- cooldown persistence (JSON file in the data dir; never fatal)
    def attach_state(self, path: str) -> None:
        """Load cooldowns from `path` and save them there from now on. Unreadable, corrupt or
        future-dated entries are dropped (the notice is then raised again: noisy, never silent)."""
        self.state_path = path
        now = self.clock()
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            items = data.get("last_raised", {}) if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return
        if not isinstance(items, dict):
            return
        for key, ts in items.items():
            if (isinstance(key, str) and isinstance(ts, (int, float)) and not isinstance(ts, bool)
                    and ts <= now and now - ts < self.cooldown):
                self._last_raised.setdefault(key, float(ts))

    def _save_state(self) -> None:
        if not self.state_path:
            return
        now = self.clock()
        live = {k: t for k, t in self._last_raised.items() if now - t < self.cooldown}
        tmp = self.state_path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"v": 1, "last_raised": live}, f, sort_keys=True)
            os.replace(tmp, self.state_path)
        except OSError:
            pass

    def record_outcome(self, ok: bool) -> None:
        self._outcomes.append(bool(ok))

    # rules (each returns a list of Notice; failures in a rule never propagate)
    def _deadlines(self) -> List[Notice]:
        out: List[Notice] = []
        if self.memory is None:
            return out
        now = self.clock()
        for ns in self.namespaces:
            for item in self.memory.search(MemoryType.PROJECT, ns, "deadline due", limit=50):
                try:
                    dl = float(item.metadata.get("deadline"))
                except (TypeError, ValueError):
                    continue
                left = dl - now
                if left <= self.deadline_window:
                    late = left < 0
                    out.append(Notice("deadline", f"deadline:{ns}:{item.key}",
                                      f"{item.key} is {'overdue' if late else 'due soon'}: {item.value}",
                                      "high" if late else "warn",
                                      "review this item and decide whether to queue a mission"))
        return out

    def _stalled(self) -> List[Notice]:
        out: List[Notice] = []
        if self.queue is None:
            return out
        now = self.clock()
        for it in self.queue.list(QState.RUNNING):
            if it.started_at is not None and now - it.started_at > self.stall_seconds:
                out.append(Notice("stalled", f"stalled:{it.id}",
                                  f"mission item {it.id} running for {int(now - it.started_at)}s: {it.goal}",
                                  "warn", "inspect the mission and cancel it if stuck"))
        for it in self.queue.list(QState.QUEUED):
            if now - it.created_at > self.stall_seconds * 4:
                out.append(Notice("stalled", f"waiting:{it.id}",
                                  f"queued item {it.id} waiting {int(now - it.created_at)}s: {it.goal}",
                                  "info", "check why the queue is not draining"))
        return out

    def _anomalies(self) -> List[Notice]:
        out: List[Notice] = []
        n = len(self._outcomes)
        if n >= self.min_samples:
            rate = self._outcomes.count(False) / n
            if rate >= self.failure_rate:
                out.append(Notice("anomaly", "failure-rate",
                                  f"{rate:.0%} of the last {n} missions failed", "high",
                                  "review recent failures before queueing more work"))
        if self.world is not None:
            for ent in self.world.query():
                if ent.attrs.get("alert"):
                    out.append(Notice("world_alert", f"world:{ent.kind}:{ent.id}",
                                      f"{ent.kind} {ent.id} reports alert: {ent.attrs.get('alert')}",
                                      "warn", "inspect the entity"))
        return out

    def check(self) -> List[Notice]:
        """Run all rules, dedupe by cooldown, publish new notices. Returns those raised."""
        now = self.clock()
        raised: List[Notice] = []
        for rule in (self._deadlines, self._stalled, self._anomalies):
            try:
                found = rule()
            except Exception:
                continue
            for n in found:
                last = self._last_raised.get(n.key)
                if last is not None and now - last < self.cooldown:
                    continue
                self._last_raised[n.key] = now
                raised.append(n)
                self._publish(n)
        if raised:
            self._save_state()
        return raised

    def _publish(self, n: Notice) -> None:
        if self.bus is None:
            return
        try:
            self.bus.publish(Envelope(type=NOTICE_EVENT, source=self.source,
                                      correlation_id=new_id(EntityType.CORRELATION),
                                      payload=asdict(n)).validate())
        except Exception:
            pass
