"""fix1215 checkpoint-1 (Linux full suite at ebb173d: EMFILE, "Too many open files"): the budget
wiring must not keep the mission engine alive.

attach_budget() starts the guard's watchdog thread, which keeps the guard alive until the daemon
stops it; the guard keeps the hook (its BUDGET_EXCEEDED listener) and the hook keeps the call
meter. Since 7d5dfa8 (JV-PERF-608) the meter's cancellation check closed over the engine itself,
so every engine wired by attach_budget() and never stopped stayed alive for the life of the
process, and with it everything it holds open (MissionStore's SQLite connection and its WAL
descriptors). The check now holds only the engine's cancel set. Hermetic: no network, no sleep.
"""
import gc
import sqlite3
import weakref

from jarvis_platform.budget.hook import attach_budget
from jarvis_platform.budget.usage import set_active_meter

ROUNDS = 5


class _Engine:
    """The parts of MissionEngine the wiring touches, plus one open SQLite connection standing
    for MissionStore's."""

    def __init__(self, path):
        self._cancel = set()
        self.planner = None
        self.conn = sqlite3.connect(path)


def _mkdir(path):
    path.mkdir()
    return str(path)


def test_wired_engines_are_released_while_their_watchdogs_run(tmp_path):
    engines, guards = [], []
    try:
        for i in range(ROUNDS):
            engine = _Engine(str(tmp_path / f"m{i}.db"))
            hook = attach_budget(engine, None, _mkdir(tmp_path / f"d{i}"), env={},
                                 watchdog_interval_s=60.0)
            guards.append(hook.guard)
            engines.append(weakref.ref(engine))
            del engine, hook
        set_active_meter(None)   # the process-wide meter is a separate root, reset per test
        gc.collect()
        assert all(g._wd_thread is not None and g._wd_thread.is_alive() for g in guards)
        alive = [r for r in engines if r() is not None]
        assert alive == [], f"{len(alive)} of {ROUNDS} engines (and their open connections) leaked"
    finally:
        set_active_meter(None)
        for g in guards:
            g.close()


def test_meter_still_sees_a_cancel_made_after_wiring(tmp_path):
    engine = _Engine(str(tmp_path / "m.db"))
    hook = attach_budget(engine, None, _mkdir(tmp_path / "d"), env={}, watchdog_interval_s=60.0)
    try:
        checks = (hook.meter.cancelled, hook.cancelled_of(engine))
        assert [fn() for fn in checks] == [False, False]       # no current task
        hook._tl.task = "T"
        hook._mission_of["T"] = "mis_1"
        assert [fn() for fn in checks] == [False, False]
        engine._cancel.add("mis_1")
        assert [fn() for fn in checks] == [True, True]
    finally:
        set_active_meter(None)
        hook.guard.close()
        engine.conn.close()
