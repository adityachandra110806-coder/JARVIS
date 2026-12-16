"""projects: autonomous project mode (goal -> tasks) through the Mission Engine.

Phase 4 (Decisions 39/45; WP-04 routing API): project_run starts no process itself; its
sub-mission's steps do, each through the kernel gates and the tools' own run_cmd. When a task
workspace is active (workspace.isolation) AND trusted wiring registered it with the sandbox
routing, the sub-mission runs inside `routing.active_task(<task id>)`, so its code / test runs
belong to that task: they go through the container sandbox, or are refused when no engine is
usable (never the host). The result says which case applied (`sandbox_routing`). Otherwise the
sub-mission runs as before and is labelled "best-effort, NOT a security sandbox".
What the label does NOT claim: only code / test runs that have a container form are routed
(code_run, code_fix_loop, the approved pytest, app_test, app_run); every other tool of the
sub-mission is app-level confined as before."""
from __future__ import annotations

import contextlib
from typing import Any, Callable, Dict, Optional, Tuple

from ._common import ToolError, need

_engine_factory: Optional[Callable] = None
BEST_EFFORT = "best-effort, NOT a security sandbox"


def configure(engine_factory: Optional[Callable] = None) -> None:
    global _engine_factory
    _engine_factory = engine_factory


def _sandbox_scope() -> Tuple[Any, Dict[str, Any]]:
    """(context manager for the sub-mission, result fields). FAIL CLOSED on the sandbox side: a
    registered task workspace keeps its routing (refusing without an engine); nothing here can
    turn the routing off."""
    off = {"sandbox_routing": "off", "containment": BEST_EFFORT}
    try:
        from jarvis_platform.workspace import isolation
        ws = isolation.active_workspace()
    except Exception:
        ws = None
    if ws is None:
        return contextlib.nullcontext(), dict(off, sandbox_note="no task workspace is active")
    from .. import sandbox
    from ..sandbox import routing
    hit = routing.task_for_path(ws.path)
    if hit is None:
        return contextlib.nullcontext(), dict(
            off, sandbox_note="the active task workspace is not registered with the sandbox routing")
    task_id = hit[0]
    try:
        engine_ok = sandbox.get_runner() is not None
    except Exception:
        engine_ok = False
    info = {"sandbox_task": task_id,
            "sandbox_routing": "on" if engine_ok else "refusing",
            "containment": (f"code/test runs inside the task workspace: {sandbox.SANDBOX_LABEL}"
                            if engine_ok else
                            "code/test runs inside the task workspace are REFUSED (no usable "
                            "sandbox engine); nothing falls back to the host")
                           + f"; every other tool: {BEST_EFFORT}"}
    return routing.active_task(task_id), info


def run(params: dict) -> dict:
    goal = need(params, "goal")
    if _engine_factory is None:
        raise ToolError("no Mission Engine configured for project mode")
    engine = _engine_factory()
    scope, info = _sandbox_scope()
    with scope:
        mid = engine.create(goal)
        plan_rec = engine.plan(mid, {"project": True})
        execute = bool(params.get("execute", True))
        rec = engine.run(mid, {"project": True}) if execute else plan_rec
    state = getattr(getattr(rec, "state", None), "value", str(getattr(rec, "state", "")))
    # JV-BUG-409: `ok` follows the sub-mission. Execution asked for: only DONE is ok. Plan only
    # (execute=False): only PLANNED is ok. A failed / cancelled / unknown state is never ok.
    want = "done" if execute else "planned"
    out = {"ok": str(state).strip().lower() == want, "mission_id": mid, "state": state}
    out.update(info)
    return out


TOOLS = [{"action": "project_run", "tier": 2, "scopes": ["mission.create"], "run": run,
          "description": "Turn a goal into a mission; its steps still pass every gate. Inside an "
                         "active task workspace its code/test runs go through the container "
                         "sandbox or are refused."}]
