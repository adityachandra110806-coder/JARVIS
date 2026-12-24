from types import SimpleNamespace

from core.mission_runner import StepStatus
from jarvis_platform.mission import MissionEngine, MissionStore
from jarvis_platform.reflection import ReflectionEngine
from jarvis_platform.tools.batch2.scheduling import Scheduler
from jarvis_platform.bus import InMemoryBus
from tests.platform.daemon.test_daemon_p3 import mk


def test_tick_publishes_due_items():
    sched = Scheduler(clock=lambda: 1000.0)
    sched.add("reminder", "stand up", due=900.0)
    d, rt, q, bus, clk, mem, eng = mk(scheduler=sched)
    d.start()
    res = d.tick()
    assert [x["text"] for x in res["due"]] == ["stand up"]
    assert d.tick()["due"] == []  # never double fires


def test_tick_without_scheduler_unchanged():
    d, *_ = mk()
    d.start()
    assert d.tick()["due"] == []


def test_halted_tick_does_not_check_due():
    sched = Scheduler(clock=lambda: 1000.0)
    sched.add("reminder", "x", due=1.0)
    d, rt, *_ = mk(scheduler=sched)
    d.start()
    rt.halted = True
    assert d.tick()["halted"] is True
    assert sched.list("pending")


class Runner:
    def __init__(self, status):
        self.status = status

    def run_step(self, step, index=0):
        return SimpleNamespace(step_id=f"s{index}", status=self.status, reason="r")


class Planner:
    def plan(self, goal, ctx):
        return {"steps": [{"step_id": "a", "action": "x", "strategy": "restart_service"},
                          {"step_id": "b", "action": "y", "strategy": "NOT ALLOWED"},
                          {"step_id": "c", "action": "z"}]}


def _engine(status, refl):
    rt = SimpleNamespace(kill_switch=SimpleNamespace(assert_running=lambda *_: None))
    return MissionEngine(rt=rt, planner=Planner(), runner_factory=lambda m: Runner(status),
                         store=MissionStore(), bus=InMemoryBus(), reflection=refl)


def test_engine_feeds_reflection_allowlisted_only():
    refl = ReflectionEngine()
    eng = _engine(StepStatus.DISPATCHED, refl)
    mid = eng.create("g")
    eng.run(mid)
    rules = refl.rules()
    assert [(r.strategy, r.successes) for r in rules] == [("restart_service", 1)]
    assert refl.rejected == 1


def test_engine_records_failure():
    refl = ReflectionEngine()
    eng = _engine(StepStatus.DENIED, refl)
    eng.run(eng.create("g"))
    assert refl.rules()[0].failures == 1


def test_production_dispatcher_has_ops_tools(tmp_path):
    from jarvis_platform.__main__ import production_dispatcher
    d = production_dispatcher()
    for a in ("learning.apply", "comm.send_email", "infra.heal", "cto.report", "whatsapp.send"):
        assert a in d.actions
    assert d.tier("infra.heal") == 3