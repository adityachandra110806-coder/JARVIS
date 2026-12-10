"""World Model: devices, environment and state entities, updated from bus events."""
from __future__ import annotations

import copy
import json
import os
import re
import threading
import time
from collections import OrderedDict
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


MAX_APPLIED_IDS = 5000           # duplicate-event window (was an unbounded set)
STORE_VERSION = 1
# Attribute names that look like secrets are never written to the store file.
_SECRET_KEY = re.compile(r"(secret|token|passw|api[_-]?key|credential|cookie|auth|private[_-]?key)",
                         re.IGNORECASE)


def _is_secret_key(name: Any) -> bool:
    return bool(_SECRET_KEY.search(str(name)))


def _public_attrs(attrs: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in attrs.items() if not _is_secret_key(k)}


class WorldModel:
    def __init__(self, store_path: Optional[str] = None) -> None:
        """`store_path` (optional): JSON file the model loads at construction and saves to on
        `flush()` when something changed. A missing file is an empty world; an unreadable or
        corrupt one is NOT fatal: the model starts empty and `load_error` says why (the bad file is
        left in place, renamed `.corrupt`, so nothing is silently overwritten)."""
        self._lock = threading.RLock()
        self._e: Dict[tuple, Entity] = {}
        self._applied: "OrderedDict[str, None]" = OrderedDict()
        self._bus = None
        self._group = GROUP
        self.store_path = store_path
        self.load_error: Optional[str] = None
        self.save_error: Optional[str] = None
        self._dirty = False
        if store_path:
            self._load()

    # ---- persistence (JSON, atomic replace; secret-looking attribute names are dropped)
    def _load(self) -> None:
        path = self.store_path
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            self.load_error = f"{type(exc).__name__}: world store unreadable; starting empty"
            self._quarantine()
            return
        try:
            if not isinstance(data, dict) or data.get("v") != STORE_VERSION:
                raise ValueError("unknown store version")
            ents = data.get("entities", [])
            if not isinstance(ents, list):
                raise ValueError("entities is not a list")
            loaded: Dict[tuple, Entity] = {}
            for r in ents:
                if (not isinstance(r, dict) or r.get("kind") not in KINDS or not r.get("id")
                        or not isinstance(r.get("attrs"), dict)):
                    raise ValueError("bad entity record")
                loaded[(r["kind"], str(r["id"]))] = Entity(
                    r["kind"], str(r["id"]), _public_attrs(r["attrs"]),
                    float(r.get("updated_at") or 0.0), str(r.get("last_event_id") or ""))
            applied = [str(i) for i in data.get("applied", []) if isinstance(i, str)][-MAX_APPLIED_IDS:]
        except (ValueError, TypeError) as exc:
            self.load_error = f"{type(exc).__name__}: {exc}; starting empty"
            self._quarantine()
            return
        with self._lock:
            self._e = loaded
            self._applied = OrderedDict((i, None) for i in applied)

    def _quarantine(self) -> None:
        try:
            os.replace(self.store_path, self.store_path + ".corrupt")
        except OSError:
            pass

    def flush(self, force: bool = False) -> bool:
        """Write the store if anything changed since the last write. True when written. Never
        raises: a failed write keeps the model dirty and sets `save_error`."""
        if not self.store_path:
            return False
        with self._lock:
            if not (self._dirty or force):
                return False
            data = {"v": STORE_VERSION, "saved_at": time.time(),
                    "entities": [{"kind": e.kind, "id": e.id, "attrs": _public_attrs(e.attrs),
                                  "updated_at": e.updated_at, "last_event_id": e.last_event_id}
                                 for e in sorted(self._e.values(), key=lambda e: (e.kind, e.id))],
                    "applied": list(self._applied)}
            tmp = self.store_path + ".tmp"
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(data, f, sort_keys=True, default=str)
                os.replace(tmp, self.store_path)
            except (OSError, TypeError, ValueError) as exc:
                self.save_error = f"{type(exc).__name__}: world store not written"
                return False
            self._dirty, self.save_error = False, None
            return True

    def _mark_applied(self, event_id: str) -> None:
        self._applied[event_id] = None
        while len(self._applied) > MAX_APPLIED_IDS:
            self._applied.popitem(last=False)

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
            self._mark_applied(env.id)
            self._dirty = True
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