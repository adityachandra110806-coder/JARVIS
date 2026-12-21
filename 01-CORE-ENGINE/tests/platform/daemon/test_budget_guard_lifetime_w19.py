"""Council w19 item 31: the daemon owns its budget guard's lifetime.

Before the fix build_daemon() discarded the MissionBudgetHook that attach_budget() returned and
JarvisDaemon.stop() never closed the guard, so every stopped daemon left a live "budget-watchdog"
thread and an open SQLite connection to platform_budget.db behind (EMFILE in long test/sim
processes). Now build_daemon() hands the hook to the daemon and stop() closes the guard,
idempotently, after the run loop has quiesced; a mission still running on another thread defers
the close until its finish() has written the final budget record.

Hermetic: real BudgetGuard / MissionBudgetHook / MissionEngine / JarvisDaemon / kernel AuditLog,
stub planner and runner (no model call, no tool)."""
import sqlite3
import threading
from types import SimpleNamespace

import pytest

from core.audit_log import AuditLog
from core.mission_runner import StepStatus
from jarvis_platform import __main__ as M
from jarvis_platform.budget import read_budget_record
from jarvis_platform.budget.guard import DB_FILE, FINISHED
from jarvis_platform.budget.hook import attach_budget
from jarvis_platform.budget.usage import set_active_meter
from jarvis_platform.bus import InMemoryBus
from jarvis_platform.daemon import JarvisDaemon, MissionQueue
from jarvis_platform.mission import MissionEngine, MissionStore


def _watchdog_alive(guard):
    t = guard._wd_thread
    return t is not None and t.is_alive()


def _connection_closed(guard):
    try:
        guard._c.execute("SELECT 1")
    except sqlite3.ProgrammingError:
        return True
    return False


class Rt:
    """Fake kill switch + preflight around a REAL kernel AuditLog (daemon and engine side)."""

    def __init__(self, tmp_path):
        self.kill_switch = self
        self.audit = AuditLog(str(tmp_path / "audit.db"))
        self.data = str(tmp_path)

    def status(self):
        return SimpleNamespace(halted=False, detail="")

    def assert_running(self, *_a, **_k):
        return None

    def preflight(self):
        return {"blockers": []}


class Planner:
    def plan(self, goal, ctx):
        return {"steps": [{"step_id": "a", "action": "x"}]}


class Runner:
    def __init__(self, in_step=None, release=None):
        self.in_step, self.release = in_step, release

    def run_step(self, step, index=0):
        if self.in_step is not None:
            self.in_step.set()
            assert self.release.wait(10.0), "test never released the step"
        return SimpleNamespace(step_id=f"s{index}", status=StepStatus.DISPATCHED, reason="ok")


def _daemon(tmp_path, runner):
    rt = Rt(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    engine = MissionEngine(rt=rt, planner=Planner(), runner_factory=lambda mid: runner,
                           store=MissionStore(), bus=InMemoryBus())
    hook = attach_budget(engine, rt, str(data), env={}, watchdog_interval_s=60.0)
    d = JarvisDaemon(rt=rt, engine=engine, queue=MissionQueue(), bus=InMemoryBus(),
                     sleep=lambda s: None, preflight=rt.preflight, budget_hook=hook)
    return d, hook, str(data / DB_FILE)


def test_build_daemon_keeps_the_hook_and_stop_closes_its_guard(tmp_path, monkeypatch, b6_binding):
    app, data = tmp_path / "app", tmp_path / "data"
    (app / "workspace").mkdir(parents=True)
    data.mkdir()
    (tmp_path / "halt").mkdir()
    for k, v in {"JARVIS_HOME": tmp_path, "JARVIS_APP": app, "JARVIS_WORKSPACE": app / "workspace",
                 "JARVIS_DATA": data, "JARVIS_HALT_FILE": tmp_path / "halt" / "HALT",
                 "JARVIS_SAFETY_DB": data / "jarvis_safety.db",
                 "JARVIS_AUTONOMY_DB": data / "jarvis_autonomy.db",
                 "JARVIS_AUDIT_DB": data / "jarvis_audit.db"}.items():
        monkeypatch.setenv(k, str(v))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    b6_binding(data / "jarvis_safety.db", tmp_path / "halt" / "HALT")  # TEST-ONLY; no-op without B6
    d = M.build_daemon(dispatcher=lambda step: None)
    guard = d.engine.budget.guard            # the guard attach_budget() wired into the engine
    try:
        assert _watchdog_alive(guard) and not _connection_closed(guard)
        d.stop()
        assert not _watchdog_alive(guard), "budget-watchdog thread outlived stop()"
        assert _connection_closed(guard), "guard connection left open by stop()"
        d.stop()                                 # a repeated stop is safe
        assert not _watchdog_alive(guard) and _connection_closed(guard)
        assert getattr(d, "budget_hook", None) is d.engine.budget   # the hook is retained
    finally:
        set_active_meter(None)
        guard.close()


def test_run_once_closes_the_guard_after_the_final_budget_write(tmp_path):
    d, hook, db = _daemon(tmp_path, Runner())
    guard = hook.guard
    try:
        d.queue.enqueue("g")
        res = d.run_once()                       # start, one tick, stop (in its finally)
        assert [r["outcome"] for r in res["ran"]] == ["DONE"]
        mid = res["ran"][0]["mission_id"]
        assert not _watchdog_alive(guard) and _connection_closed(guard)
        d.stop()                                 # repeated stop: no error, still closed
        assert hook.last_close_error == ""
        rec = read_budget_record(mid, db)        # a fresh read of the durable record
        assert rec["found"] and rec["state"] == FINISHED and rec["steps"] == 1
    finally:
        set_active_meter(None)
        guard.close()


def test_stop_during_a_running_mission_waits_for_its_finish(tmp_path):
    in_step, release = threading.Event(), threading.Event()
    d, hook, db = _daemon(tmp_path, Runner(in_step, release))
    guard = hook.guard
    out = {}
    try:
        d.start()
        d.queue.enqueue("g")
        t = threading.Thread(target=lambda: out.setdefault("res", d.tick()), daemon=True)
        t.start()
        assert in_step.wait(10.0)
        d.stop()                                 # from another thread, while the step runs
        # the mission is still running: its budget row is RUNNING and the guard stays open
        assert _watchdog_alive(guard) and not _connection_closed(guard)
        d.stop()                                 # repeated stop while deferred: still safe
        assert _watchdog_alive(guard) and not _connection_closed(guard)
        release.set()
        t.join(10.0)
        assert not t.is_alive()
        assert [r["outcome"] for r in out["res"]["ran"]] == ["DONE"]
        mid = out["res"]["ran"][0]["mission_id"]
        # the run's finish() landed first, then the deferred close
        assert not _watchdog_alive(guard) and _connection_closed(guard)
        rec = read_budget_record(mid, db)
        assert rec["found"] and rec["state"] == FINISHED and rec["steps"] == 1
        d.stop()
        assert hook.last_close_error == ""
    finally:
        release.set()
        set_active_meter(None)
        guard.close()
