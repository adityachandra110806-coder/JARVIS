"""World Model: devices, environment and state entities, updated from bus events."""
from __future__ import annotations

import copy
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from jarvis_platform.bus.envelope import Envelope

KINDS = ("device", "environment", "state")
EVENT_TYPES = {f"world.{k}.updated": k for k in KINDS}
EVENT_REMOVED = "world.entity.removed"
GROUP = "world-model"


@dataclass
class Entity:
    kind: str
    id: str
    attrs: Dict[str, Any] = field(default_factory=dict)
    updated_at: float = 0.0
    last_event_id: str = ""


class WorldModel:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._e: Dict[tuple, Entity] = {}
        self._applied: set = set()
        self._bus = None
        self._group = GROUP

    def apply(self, env: Envelope) -> bool:
        """Apply one event; returns True if state changed. Duplicates (same event id) are ignored."""
        with self._lock:
            if env.id in self._applied:
                return False
            p = env.payload
            if env.type in EVENT_TYPES:
                kind, eid, attrs = EVENT_TYPES[env.type], p.get("entity_id"), p.get("attrs")
                if not eid or not isinstance(attrs, dict):
                    raise ValueError("world update needs entity_id and attrs object")
                ent = self._e.setdefault((kind, eid), Entity(kind, eid))
                ent.attrs.update(attrs)
                ent.updated_at, ent.last_event_id = env.ts, env.id
            elif env.type == EVENT_REMOVED:
                if p.get("kind") not in KINDS or not p.get("entity_id"):
                    raise ValueError("world removal needs kind and entity_id")
                self._e.pop((p.get("kind"), p.get("entity_id")), None)
            else:
                return False
            self._applied.add(env.id)
            return True

    def attach(self, bus, group: str = GROUP) -> None:
        bus.subscribe(group, "world.*")
        self._bus, self._group = bus, group

    def pump(self, count: int = 100) -> int:
        """Drain pending bus events into the model (failures retry/dead-letter via the bus)."""
        if self._bus is None:
            raise RuntimeError("WorldModel.pump() called before attach(bus)")
        return self._bus.process(self._group, self.apply, count)

    def get(self, kind: str, entity_id: str) -> Optional[Entity]:
        with self._lock:
            e = self._e.get((kind, entity_id))
            return copy.deepcopy(e) if e else None

    def query(self, kind: Optional[str] = None, **attrs: Any) -> List[Entity]:
        with self._lock:
            out = [copy.deepcopy(e) for e in self._e.values()
                   if (kind is None or e.kind == kind)
                   and all(e.attrs.get(k) == v for k, v in attrs.items())]
        return sorted(out, key=lambda e: (e.kind, e.id))

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {"taken_at": time.time(),
                    "entities": {k: {} for k in KINDS} | {
                        k: {e.id: copy.deepcopy(e.attrs) for e in self._e.values() if e.kind == k}
                        for k in KINDS}}