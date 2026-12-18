"""WorldFeed: turns REAL platform signals into world.* events and keeps the World Model current.

Sources (only where real data exists today):
  * mission.* bus events (Mission Engine state changes)   -> state entity "missions"
  * schedule.fired / schedule.due / schedule.error events -> state entity "scheduler"
  * the daemon's own tick health (phase, halted, queue counts, scheduler error) -> state entities
    "daemon" and "scheduler"

Entities carrying a non-empty `alert` attribute make InitiativeEngine raise a `world_alert`
notice. Alerts set here (all from real conditions, cleared when the condition clears):
  * scheduler: the scheduler's check_due() failed (or had row errors) on the latest tick
  * missions:  the latest mission ended waiting for an approval no approver can give (F-102)

There are NO device/environment sensors wired: no smart-home hub, no sensors. Those kinds stay
empty until a real source publishes them. Work per step is bounded (`max_per_step` translated
events and `max_per_step` applied events); the model is saved only when it changed.
"""
from __future__ import annotations

import os
from typing import Any, Dict, Optional

from core.identity import EntityType, new_id
from jarvis_platform.bus.envelope import Envelope

from .model import WorldModel

FEED_GROUP = "world-feed"
STORE_FILE = "world_state.json"
_MISSION_STATES = ("created", "planned", "running", "revising", "done", "failed", "cancelled")
_NO_APPROVER_MARK = "no approver configured"   # = mission.engine.NO_APPROVER_MARK (pinned below)


class WorldFeed:
    def __init__(self, bus: Any, world: WorldModel, *, source: str = "world-feed",
                 max_per_step: int = 100) -> None:
        self.bus, self.world, self.source = bus, world, source
        self.max_per_step = max(1, int(max_per_step))
        self._published: Dict[str, Dict[str, Any]] = {}   # entity id -> last attrs we published
        self._attached = False
        self.last_step: Dict[str, Any] = {}

    def attach(self) -> "WorldFeed":
        if not self._attached:
            self.bus.subscribe(FEED_GROUP, "mission.*")
            self.bus.subscribe(FEED_GROUP, "schedule.*")
            self._attached = True
        # Seed change detection from the loaded (persisted) model so a restart does not republish.
        for ent in self.world.query("state"):
            self._published.setdefault(ent.id, dict(ent.attrs))
        return self

    # ---- publishing
    def _update(self, entity_id: str, attrs: Dict[str, Any]) -> bool:
        """Publish world.state.updated for `entity_id` with only the attrs that changed."""
        last = self._published.setdefault(entity_id, {})
        changed = {k: v for k, v in attrs.items() if last.get(k, object()) != v}
        if not changed:
            return False
        try:
            self.bus.publish(Envelope(type="world.state.updated", source=self.source,
                                      correlation_id=new_id(EntityType.CORRELATION),
                                      payload={"entity_id": entity_id, "attrs": changed}).validate())
        except Exception:
            return False
        last.update(changed)
        return True

    # ---- translation of existing bus events
    def _translate(self, env: Envelope) -> None:
        t, p = env.type, env.payload if isinstance(env.payload, dict) else {}
        if t.startswith("mission."):
            state = t.split(".", 1)[1]
            if state not in _MISSION_STATES:
                return   # mission.step etc.: not a state change
            reason = str(p.get("reason") or "")[:200]
            mid = str(p.get("mission_id") or "")
            attrs = {"last_mission_id": mid, "last_state": state, "last_reason": reason}
            if state in ("done", "failed", "cancelled"):
                attrs["alert"] = (f"mission {mid} is waiting for an approval no approver can give "
                                  "(F-102 pending)" if state == "failed" and _NO_APPROVER_MARK in reason
                                  else "")
            self._update("missions", attrs)
        elif t == "schedule.fired":
            self._update("scheduler", {"last_fired_id": str(p.get("id") or ""),
                                       "last_fired_at": env.ts})
        elif t == "schedule.due":
            items = p.get("items")
            self._update("scheduler", {"last_due_count": len(items) if isinstance(items, list) else 0})
        elif t == "schedule.error":
            self._update("scheduler", {"last_error": str(p.get("error") or "")[:200]})

    def _drain(self) -> int:
        n = 0
        for d in self.bus.poll(FEED_GROUP, self.max_per_step):
            try:
                self._translate(d.envelope)
                self.bus.ack(d)
            except Exception as exc:
                self.bus.nack(d, f"{type(exc).__name__}")
            n += 1
        return n

    # ---- the per-tick step
    def step(self, health: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Translate pending source events, record daemon health, pump the model, save if changed.
        Never raises (a world failure must not kill the daemon tick); errors are reported."""
        out: Dict[str, Any] = {"translated": 0, "applied": 0, "saved": False}
        try:
            out["translated"] = self._drain()
            if health:
                self._update("daemon", {"phase": health.get("phase"),
                                        "halted": bool(health.get("halted")),
                                        "queue": dict(health.get("queue") or {})})
                if health.get("has_scheduler"):
                    err = health.get("scheduler_error") or ""
                    self._update("scheduler", {"status": "error" if err else "ok",
                                               "alert": (f"scheduler error: {err}"[:300] if err else "")})
            out["applied"] = self.world.pump(self.max_per_step)
            out["saved"] = self.world.flush()
        except Exception as exc:
            out["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        self.last_step = out
        return out

    def status(self) -> Dict[str, Any]:
        return {"entities": len(self.world.query()),
                "store": os.path.basename(self.world.store_path or "") or None,
                "load_error": self.world.load_error, "save_error": self.world.save_error,
                "sensors": "none wired (no device/environment source)"}


def build_world_feed(data_dir: str, bus: Any, max_per_step: int = 100) -> WorldFeed:
    """Production wiring: persistent WorldModel in `data_dir`, attached to `bus`, with its feed."""
    world = WorldModel(store_path=os.path.join(data_dir, STORE_FILE))
    world.attach(bus)
    return WorldFeed(bus, world, max_per_step=max_per_step).attach()
