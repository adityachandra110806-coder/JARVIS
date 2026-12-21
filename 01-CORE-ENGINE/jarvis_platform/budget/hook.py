"""Mission Engine <-> BudgetGuard glue (roadmap WP-06).

MissionEngine.run() hands the whole run to MissionBudgetHook.run(); the engine loop calls
check(mid, "step") before each step, check(mid, "retry") before each re-plan and check(mid, "final")
before it may report DONE. When a limit is hit the mission ends FAILED with reason
"BUDGET_EXCEEDED:<limit>", one audit row is written, and the task's process trees and sandbox
containers are killed through jarvis_platform.daemon.procs.kill_task(<task key>) when that module
exists. The task key is the one key of jarvis_platform.task_wiring (queue task id, else mission id).

The budget record is authoritative: a mission whose budget row is BUDGET_EXCEEDED never ends DONE,
even when the watchdog fired during the last step and that step still succeeded. The final mission
reason always starts with reason_for(<the row's exceeded_limit>), so a report can take the limit
from the budget row (guard.read_budget_record) and it will agree with the mission reason. A guard
that fails inside the loop (e.g. its store breaks) ends the mission FAILED with
"budget guard error: <type>": no further step runs and the mission is not left RUNNING.

The budget is fixed when the run begins, from context["task"]["budget"] (the operator's task row) or
the environment defaults, clamped to the configured maxima. Plans, steps and model output are never
consulted.
"""
from __future__ import annotations

import importlib
import os
import threading
from typing import Any, Callable, Dict, Mapping, Optional

from .guard import DB_FILE, BudgetExceeded, BudgetGuard, budget_for_task, reason_for
from .usage import CallMeter, MeteredProvider, PriceTable, set_active_meter


class BudgetGuardError(RuntimeError):
    """The guard itself failed at a loop boundary (not a limit). The mission is stopped (fail closed)."""

    def __init__(self, type_name: str) -> None:
        self.type_name = type_name
        super().__init__(f"budget guard error: {type_name}")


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
        self.last_ledger_error = ""
        self.kills: Dict[str, Any] = {}         # task id -> kill_task result (None = no registry)
        # Council w19 item 31: close() is honoured only once no top-level run is in flight, so the
        # last run's finish() (its final budget write) always lands before the guard closes.
        self._active = 0                        # top-level run() calls in flight (under _lock)
        self._close_requested = False
        self.closed = False
        self.last_close_error = ""
        guard.add_listener(self._on_exceeded)

    # ---- which task is running on this thread (read by MeteredProvider)
    def current_task(self) -> Optional[str]:
        return getattr(self._tl, "task", None)

    def cancelled_of(self, engine: Any) -> Callable[[], bool]:
        """() -> True when the mission whose task is current on the calling thread was cancelled
        on `engine` (JV-PERF-608: the meter reads it before a retry attempt). No current task or
        no known mission = False.

        fix1215 checkpoint-1 (fd leak): the check holds the engine's cancel SET, never the engine.
        The guard's watchdog thread keeps guard -> hook -> meter -> this closure alive until the
        daemon stops; holding the engine here kept every wired engine (and its open MissionStore
        SQLite connection) alive for the life of the process. MissionEngine creates `_cancel`
        once in __init__ and only mutates it, so the captured set sees every later cancel."""
        cancel_set = getattr(engine, "_cancel", ())

        def cancelled() -> bool:
            tid = self.current_task()
            if not tid:
                return False
            with self._lock:
                mid = self._mission_of.get(tid)
            return mid is not None and mid in cancel_set
        return cancelled

    @staticmethod
    def task_id_for(mid: str, context: Any) -> str:
        """The budget row's key: the ONE task key shared with isolation, procs and the sandbox
        (jarvis_platform.task_wiring.task_key): the queue task id when the daemon supplied one
        (context["task"]["id"]), else the mission id. An id that is present but unusable raises
        (begin() then refuses the run: no budget record = no run)."""
        from jarvis_platform.task_wiring import task_key
        return task_key(mid, context)

    def begin(self, mid: str, context: Any) -> str:
        task = context.get("task") if isinstance(context, Mapping) else None
        tid = self.task_id_for(mid, context)
        owner = task.get("created_at") if isinstance(task, Mapping) else None
        # review N3: the queue row's created_at names the row's owner (None = not a queue task)
        self.guard.start(tid, budget_for_task(task, self.env),
                         owner=repr(float(owner)) if isinstance(owner, (int, float))
                         and not isinstance(owner, bool) else None)
        self.guard.bind_mission(tid, mid)
        with self._lock:
            self._task_of[mid], self._mission_of[tid] = tid, mid
        return tid

    def check(self, mid: str, kind: str) -> None:
        """The engine's hook call: before each step ("step"), each re-plan ("retry") and before
        DONE ("final", counts nothing). Raises BudgetExceeded (a limit) or BudgetGuardError (the
        guard itself failed); either way the engine runs nothing further."""
        try:
            self.guard.check(self._task_of.get(mid, mid), kind)
        except BudgetExceeded:
            raise
        except Exception as exc:
            raise BudgetGuardError(type(exc).__name__) from exc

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
        # Phase 4 wiring: ONE key. The process registry, the sandbox containers and this budget
        # row are all keyed by `task_id` (task_wiring.task_key), so one kill_task(task_id) stops
        # the task's process trees and containers. (Before the keys were unified this tried the
        # task id and the mission id.)
        try:
            self.kills[task_id] = self._kill(task_id)
        except Exception as exc:
            self.kills[task_id] = f"kill failed: {type(exc).__name__}"

    def _stop(self, engine: Any, mid: str, limit: str) -> Any:
        """End the mission as FAILED "BUDGET_EXCEEDED:<limit>". The budget record wins over
        whatever the engine recorded: a generic failure is renamed, and a DONE is turned into
        FAILED (the limit was hit while the final step ran)."""
        from jarvis_platform.mission.engine import TERMINAL, MissionState
        rec = engine.store.get(mid)
        reason = reason_for(limit)
        if rec.state not in TERMINAL:
            return engine._finish(mid, MissionState.FAILED, reason)   # writes the ledger final record
        if rec.reason.startswith(reason):
            return rec
        if rec.state is MissionState.FAILED:
            # the engine already recorded a generic failure (e.g. "planning failed: BudgetExceeded",
            # or a step killed by the watchdog): name the real cause first, keep the old text.
            new_reason = f"{reason} (engine reason: {rec.reason})"[:500]
            engine.store.update(mid, reason=new_reason)
        elif rec.state is MissionState.DONE:
            # The limit latched after the engine's last check (while the final record was being
            # written). The engine's transition table has no DONE -> FAILED; this is the one place
            # that overrides it, because the budget record is authoritative.
            new_reason = f"{reason} (hit during the final step; engine reason: {rec.reason})"[:500]
            engine.store.update(mid, state=MissionState.FAILED, reason=new_reason)
            engine._emit(rec.correlation_id, "mission.failed",
                         {"mission_id": mid, "from": rec.state.value, "reason": new_reason})
        else:   # CANCELLED by the operator: left as it is
            return rec
        engine._emit(rec.correlation_id, "mission.budget_exceeded", {"mission_id": mid, "limit": limit})
        # The engine's "<mid>:final" ledger record carries the old state/reason; add the correction
        # so the ledger and the mission row tell the same story (review finding 6).
        try:
            engine._ledger(f"{mid}:budget", {
                "mission_id": mid, "state": MissionState.FAILED.value, "reason": new_reason,
                "limit": limit, "task_id": self._task_of.get(mid, mid),
                "supersedes": f"{mid}:final", "engine_state": rec.state.value,
                "engine_reason": rec.reason})
        except Exception as exc:   # the mission row is already corrected; keep the gap visible
            self.last_ledger_error = type(exc).__name__
        return engine.store.get(mid)

    def _guard_error(self, engine: Any, mid: str, exc: BudgetGuardError) -> Any:
        from jarvis_platform.mission.engine import TERMINAL, MissionState
        rec = engine.store.get(mid)
        if rec is not None and rec.state not in TERMINAL:
            return engine._finish(mid, MissionState.FAILED,
                                  f"budget guard error: {exc.type_name}; mission stopped (fail closed)")
        return rec

    def run(self, engine: Any, mid: str, context: Any, inner: Callable[[str, Any], Any]) -> Any:
        """Run one mission under its budget. `inner` is the engine's own run loop."""
        from jarvis_platform.mission.engine import TERMINAL, MissionState
        rec0 = engine.store.get(mid)
        if rec0 is None or rec0.state in TERMINAL:
            return inner(mid, context)   # nothing will run; the engine reports it as before
        parent = self.current_task()
        if parent is not None:
            # REVIEW-safety N1: a NESTED mission (project_run inside a running mission) runs under
            # the enclosing task's budget row: same counters, same wall clock, same kill key. No
            # new row is begun and the parent's clock is not stopped here.
            with self._lock:
                self._task_of[mid] = parent
            try:
                return inner(mid, context)
            except BudgetExceeded as exc:
                return self._stop(engine, mid, exc.limit)
            except BudgetGuardError as exc:
                return self._guard_error(engine, mid, exc)
            finally:
                with self._lock:
                    self._task_of.pop(mid, None)
        with self._lock:
            self._active += 1
        try:
            return self._run_top(engine, mid, context, inner)
        finally:
            # after _run_top's own finally (the task's finish()): a deferred close() happens now
            with self._lock:
                self._active -= 1
                close_now = self._close_requested and self._active == 0 and not self.closed
                if close_now:
                    self.closed = True
            if close_now:
                self._close_guard()

    def _run_top(self, engine: Any, mid: str, context: Any, inner: Callable[[str, Any], Any]) -> Any:
        """A top-level (non-nested) run: begin the task's budget row, run, settle the record."""
        from jarvis_platform.mission.engine import MissionState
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
            except BudgetGuardError as exc:
                return self._guard_error(engine, mid, exc)
            # Stop the task's clock BEFORE reading the record: after finish() the watchdog can no
            # longer latch this task, so what is read here is the record's final word.
            self._finish_clock(tid)
            try:
                limit = self.guard.exceeded(tid)
            except Exception as exc:
                # The run is over and the record cannot be read: nothing more can run. A mission
                # that is somehow still open is closed FAILED; a terminal one keeps its outcome.
                return self._guard_error(engine, mid, BudgetGuardError(type(exc).__name__))
            return self._stop(engine, mid, limit) if limit else rec
        finally:
            self._tl.task = prev
            self._finish_clock(tid)
            with self._lock:   # no unbounded growth in a long-running daemon (review NIT 10)
                self._task_of.pop(mid, None)
                if self._mission_of.get(tid) == mid:
                    self._mission_of.pop(tid, None)

    def _finish_clock(self, tid: str) -> None:
        try:
            self.guard.finish(tid)
        except Exception:
            pass

    # ---- lifetime (Council w19 item 31)
    def close(self) -> bool:
        """Close the guard: stop its watchdog thread and close its SQLite connection. Idempotent.
        A run still in flight keeps the guard open; the close then happens when the last one
        returns, after its finish(), so the final budget write is never dropped. True = the guard
        is closed (now or earlier); False = the close is deferred to the end of the run in flight."""
        with self._lock:
            self._close_requested = True
            if self.closed:
                return True
            if self._active:
                return False
            self.closed = True
        self._close_guard()
        return True

    def _close_guard(self) -> None:
        try:
            self.guard.close()
        except Exception as exc:   # kept visible; a closed or broken guard fails closed anyway
            self.last_close_error = type(exc).__name__


def attach_budget(engine: Any, rt: Any, data: str, *, env: Optional[Mapping[str, str]] = None,
                  watchdog_interval_s: float = 1.0) -> MissionBudgetHook:
    """build_daemon()'s one wiring call: a durable guard in the data dir, the engine hook, the
    metered planner provider, the process-wide call meter (read by the vision tool's direct Claude
    call and by the tier-3 ProviderRoleLLM), and the wall-clock watchdog thread."""
    guard = BudgetGuard(os.path.join(data, DB_FILE))
    hook = MissionBudgetHook(guard, rt=rt, env=env)
    prices = PriceTable.from_env(env)
    # JV-REL-103: the runtime's kill switch is asked at the metered boundary before every model
    # call (planner provider, vision tool, tier-3 roles). A runtime with no kill switch (test
    # doubles only; core.bootstrap.Runtime always has one) gets no halt check at the meter.
    kill_switch = getattr(rt, "kill_switch", None)
    planner = getattr(engine, "planner", None)
    if planner is not None and getattr(planner, "provider", None) is not None \
            and not isinstance(planner.provider, MeteredProvider):
        planner.provider = MeteredProvider(planner.provider, guard, hook.current_task, prices,
                                           kill_switch, hook.cancelled_of(engine))
    hook.meter = CallMeter(guard, hook.current_task, prices, kill_switch,
                           hook.cancelled_of(engine))
    set_active_meter(hook.meter)
    engine.budget = hook
    guard.start_watchdog(watchdog_interval_s)
    return hook
