"""projects: autonomous project mode (goal -> tasks) through the Mission Engine."""
from __future__ import annotations

from typing import Callable, Optional

from ._common import ToolError, need

_engine_factory: Optional[Callable] = None


def configure(engine_factory: Optional[Callable] = None) -> None:
    global _engine_factory
    _engine_factory = engine_factory


def run(params: dict) -> dict:
    goal = need(params, "goal")
    if _engine_factory is None:
        raise ToolError("no Mission Engine configured for project mode")
    engine = _engine_factory()
    mid = engine.create(goal)
    plan_rec = engine.plan(mid, {"project": True})
    rec = engine.run(mid, {"project": True}) if params.get("execute", True) else plan_rec
    return {"ok": True, "mission_id": mid, "state": getattr(getattr(rec, "state", None), "value",
                                                            str(getattr(rec, "state", "")))}


TOOLS = [{"action": "project_run", "tier": 2, "scopes": ["mission.create"], "run": run,
          "description": "Turn a goal into a mission; its steps still pass every gate."}]
