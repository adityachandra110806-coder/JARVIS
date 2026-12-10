"""Mission Engine <-> BudgetGuard glue (roadmap WP-06).

MissionEngine.run() hands the whole run to MissionBudgetHook.run(); the engine loop calls
check(mid, "step") before each step and check(mid, "retry") before each re-plan. When a limit is hit
the mission ends FAILED with reason "BUDGET_EXCEEDED:<limit>", one audit row is written, and the
task's processes are killed through jarvis_platform.daemon.procs.kill_task when that module exists.

The budget is fixed when the run begins, from context["task"]["budget"] (the operator's task row) or
the environment defaults, clamped to the configured maxima. Plans, steps and model output are never
consulted.
"""
from __future__ import annotations

import importlib
import os
import threading
from typing import Any, Callable, Dict, Mapping, Optional

from .guard import (DB_FILE, EXCEEDED, BudgetExceeded, BudgetGuard, budget_for_task, reason_for)
from .usage import MeteredProvider, PriceTable


def kill_task_via_procs(task_id: str) -> Optional[int]:
    """WP-05's process registry, when it is in the tree. None = not available (nothing was killed)."""
    try:
        procs = importlib.import_module("jarvis_platform.daemon.procs")
    except ImportError:
        return None
    return int(procs.kill_task(task_id))


class MissionBudgetHook:
    def __init__(self, guard: BudgetGuard, *, rt: Any = None, env: Optional[Mapping[str, str]] = None,
                 kill: Optional[Callable[[str], Optional[int]]] = None) -> None:
        self.guard, self.rt, self.env = guard, rt, env
        self._kill = kill or kill_task_via_procs
        self._tl = threading.local()
        self._lock = threading.Lock()
        self._task_of: Dict[str, str] = {}      # mission id -> task id (this process)
        self._mission_of: Dict[str, str] = {}   # task id -> mission id
        self.last_audit_error = ""
        self.kills: Dict[str, Any] = {}         # task id -> kill_task result (None = no registry)
        guard.add_listener(self._on_exceeded)

    # ---- which task is running on this thread (read by MeteredProvider)
    def current_task(self) -> Optional[str]:
        return getattr(self._tl, "task", None)

    @staticmethod
    def task_id_for(mid: str, context: Any) -> str:
        """The queue task id when the daemon supplied one (context["task"]["id"]), else the mission id."""
        task = context.get("task") if isinstance(context, Mapping) else None
        tid = task.get("id") if isinstance(task, Mapping) else None
        if isinstance(tid, bool) or not isinstance(tid, (int, str)) or str(tid).strip() == "":
            return mid
        return str(tid)

    def begin(self, mid: str, context: Any) -> str:
        task = context.get("task") if isinstance(context, Mapping) else None
        tid = self.task_id_for(mid, context)
        self.guard.start(tid, budget_for_task(task, self.env))
        with self._lock:
            self._task_of[mid], self._mission_of[tid] = tid, mid
        return tid

    def check(self, mid: str, kind: str) -> None:
        """The engine's ONE hook call: before each step ("step") and each re-plan ("retry")."""
        self.guard.check(self._task_of.get(mid, mid), kind)

    # ---- BUDGET_EXCEEDED side effects (once per task; from a check or from the watchdog thread)
    def _on_exceeded(self, task_id: str, limit: str) -> None:
        mid = self._mission_of.get(task_id, "")
        audit = getattr(self.rt, "audit", None)
        if audit is not None:
            try:
                from core.identity import EntityType, new_id
                audit.record_authorization(
                    new_id(EntityType.CORRELATION), "deny",
                    f"budget.exceeded: task={task_id} mission={mid or '-'} limit={limit}; "
                    f"task stopped ({reason_for(limit)})"[:500], actor="budget_guard")
            except Exception as exc:   # the task is stopped regardless; the gap stays visible
                self.last_audit_error = type(exc).__name__
        results = []
        for target in dict.fromkeys([task_id, mid]):   # the registry may key on either id
            if not target:
                continue
            try:
                results.append(self._kill(target))
            except Exception as exc:
                results.append(f"kill failed: {type(exc).__name__}")
        counts = [r for r in results if isinstance(r, int)]
        errors = [r for r in results if isinstance(r, str)]
        self.kills[task_id] = errors[0] if errors else (sum(counts) if counts else None)

    def _stop(self, engine: Any, mid: str, limit: str) -> Any:
        from jarvis_platform.mission.engine import TERMINAL, MissionState
        rec = engine.store.get(mid)
        reason = reason_for(limit)
        if rec.state not in TERMINAL:
            return engine._finish(mid, MissionState.FAILED, reason)
        if rec.state is MissionState.FAILED and not rec.reason.startswith(EXCEEDED):
            # the engine already recorded a generic failure (e.g. "planning failed: BudgetExceeded",
            # or a step killed by the watchdog): name the real cause first, keep the old text.
            engine.store.update(mid, reason=f"{reason} (engine reason: {rec.reason})"[:500])
            engine._emit(rec.correlation_id, "mission.budget_exceeded",
                         {"mission_id": mid, "limit": limit})
        return engine.store.get(mid)

    def run(self, engine: Any, mid: str, context: Any, inner: Callable[[str, Any], Any]) -> Any:
        """Run one mission under its budget. `inner` is the engine's own run loop."""
        from jarvis_platform.mission.engine import TERMINAL, MissionState
        rec0 = engine.store.get(mid)
        if rec0 is None or rec0.state in TERMINAL:
            return inner(mid, context)   # nothing will run; the engine reports it as before
        try:
            tid = self.begin(mid, context)
        except Exception as exc:   # no budget record = no run (fail closed)
            return engine._finish(mid, MissionState.FAILED,
                                  f"budget guard unavailable: {type(exc).__name__}; mission not run")
        prev = self.current_task()
        self._tl.task = tid
        try:
            try:
                rec = inner(mid, context)
            except BudgetExceeded as exc:
                return self._stop(engine, mid, exc.limit)
            limit = self.guard.exceeded(tid)
            return self._stop(engine, mid, limit) if limit else rec
        finally:
            self._tl.task = prev
            try:
                self.guard.finish(tid)
            except Exception:
                pass


def attach_budget(engine: Any, rt: Any, data: str, *, env: Optional[Mapping[str, str]] = None,
                  watchdog_interval_s: float = 1.0) -> MissionBudgetHook:
    """build_daemon()'s one wiring call: a durable guard in the data dir, the engine hook, the
    metered planner provider, and the wall-clock watchdog thread."""
    guard = BudgetGuard(os.path.join(data, DB_FILE))
    hook = MissionBudgetHook(guard, rt=rt, env=env)
    planner = getattr(engine, "planner", None)
    if planner is not None and getattr(planner, "provider", None) is not None \
            and not isinstance(planner.provider, MeteredProvider):
        planner.provider = MeteredProvider(planner.provider, guard, hook.current_task,
                                           PriceTable.from_env(env))
    engine.budget = hook
    guard.start_watchdog(watchdog_interval_s)
    return hook
