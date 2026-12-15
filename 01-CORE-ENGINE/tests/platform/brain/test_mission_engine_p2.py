import pytest

from core.decision_ledger import DecisionLedger, DecisionState
from core.mission_runner import StepStatus
from jarvis_platform.bus import InMemoryBus
from jarvis_platform.mission import MissionEngine, MissionState, MissionStore, MissionError

from conftest import FakePlanner, FakeRt, FakeRunner, step


def mk(plans, runner, retries=2, **kw):
    rt = kw.pop("rt", FakeRt())
    bus = InMemoryBus()
    bus.subscribe("t", "mission.*")
    eng = MissionEngine(rt=rt, planner=FakePlanner(plans), runner_factory=lambda m: runner,
                        bus=bus, max_retries=retries, **kw)
    return eng, bus


def events(bus):
    return [d.envelope.type for d in bus.poll("t", 100)]


def test_happy_path_and_events():
    r = FakeRunner()
    eng, bus = mk([{"steps": [step(), step()]}], r)
    mid = eng.create("do things")
    rec = eng.run(mid)
    assert rec.state is MissionState.DONE and len(r.calls) == 2
    ev = events(bus)
    assert ev[0] == "mission.created" and "mission.planned" in ev and ev[-1] == "mission.done"
    assert [s[2] for s in eng.store.steps(mid)] == ["dispatched", "dispatched"]


def test_persistence_roundtrip(tmp_path):
    p = str(tmp_path / "m.db")
    eng, _ = mk([{"steps": [step()]}], FakeRunner(), store=MissionStore(p))
    mid = eng.create("g")
    eng.run(mid)
    again = MissionStore(p).get(mid)
    assert again.state is MissionState.DONE and again.goal == "g" and again.plan["steps"]


def test_bad_plan_fails_mission():
    eng, _ = mk([{"steps": []}], FakeRunner())
    rec = eng.run(eng.create("g"))
    assert rec.state is MissionState.FAILED and "planning failed" in rec.reason


def test_revision_bounded():
    r = FakeRunner(script={i: StepStatus.FAILED for i in range(1, 20)})
    eng, _ = mk([{"steps": [step()]}], r, retries=2)
    mid = eng.create("g")
    rec = eng.run(mid)
    assert rec.state is MissionState.FAILED and rec.retries == 2
    assert len(r.calls) == 3
    assert eng.planner.contexts[-1]["revision"] == 2


def test_revision_recovers():
    r = FakeRunner(script={1: StepStatus.FAILED})
    eng, _ = mk([{"steps": [step()]}, {"steps": [step("write_file")]}], r)
    rec = eng.run(eng.create("g"))
    assert rec.state is MissionState.DONE and rec.retries == 1
    assert r.calls[1][1]["step_id"].startswith("rev1-")


def test_denied_is_final_no_revision():
    r = FakeRunner(script={1: StepStatus.DENIED})
    eng, _ = mk([{"steps": [step()]}], r, retries=5)
    rec = eng.run(eng.create("g"))
    assert rec.state is MissionState.FAILED and rec.retries == 0 and len(r.calls) == 1


def test_kill_switch_before_every_step():
    rt = FakeRt()
    r = FakeRunner(on_call=lambda n: setattr(rt, "halted", True) if n == 1 else None)
    eng, _ = mk([{"steps": [step(), step(), step()]}], r, rt=rt)
    rec = eng.run(eng.create("g"))
    assert rec.state is MissionState.FAILED and "kill switch" in rec.reason and len(r.calls) == 1


def test_cancel_before_run_and_illegal_transition():
    eng, _ = mk([{"steps": [step()]}], FakeRunner())
    mid = eng.create("g")
    eng.cancel(mid)
    assert eng.store.get(mid).state is MissionState.CANCELLED
    assert eng.run(mid).state is MissionState.CANCELLED
    with pytest.raises(MissionError):
        eng._move(mid, MissionState.RUNNING)


def test_cancel_mid_run():
    holder = {}
    r = FakeRunner(on_call=lambda n: holder["e"].cancel(holder["m"]) if n == 1 else None)
    eng, _ = mk([{"steps": [step(), step()]}], r)
    holder["e"] = eng
    holder["m"] = eng.create("g")
    assert eng.run(holder["m"]).state is MissionState.CANCELLED and len(r.calls) == 1


def test_ledger_records(tmp_path):
    led = DecisionLedger(str(tmp_path / "led.db"))
    eng, _ = mk([{"steps": [step()]}], FakeRunner(), ledger=led)
    mid = eng.create("g")
    eng.run(mid)
    recs = led.reconstruct()
    assert len(recs) == 2 and all(x.state is DecisionState.COMMITTED for x in recs)
    assert {x.decision_id for x in recs} == {f"{mid}:plan", f"{mid}:final"}
    led.close()


def test_branching_uses_next_index():
    r = FakeRunner()
    plan = {"steps": [step(on_success=2), step(), step()]}
    # step 1 is unreachable under strict budget -> plan rejected
    eng, _ = mk([plan], r)
    assert eng.run(eng.create("g")).state is MissionState.FAILED


# ------------------------------------------------------------------ JV-REL-103 (fix1215 W1 item 4)
# HALT and cancellation are checked before the first plan, before worktree setup and immediately
# before revision planning; the provider boundary itself refuses after a HALT (fail closed).
def test_no_provider_call_when_already_halted():
    rt = FakeRt()
    rt.halted = True
    r = FakeRunner()
    eng, _ = mk([{"steps": [step()]}], r, rt=rt)
    rec = eng.run(eng.create("g"))
    assert rec.state is MissionState.FAILED and rec.reason == "halted by kill switch"
    assert eng.planner.contexts == [] and r.calls == []


def test_no_provider_call_when_the_kill_switch_cannot_be_read():
    rt = FakeRt()
    rt.assert_running = lambda ctx="": (_ for _ in ()).throw(OSError("safety db unreadable"))
    eng, _ = mk([{"steps": [step()]}], FakeRunner(), rt=rt)
    rec = eng.run(eng.create("g"))
    assert rec.state is MissionState.FAILED and rec.reason == "halted by kill switch"
    assert eng.planner.contexts == []


def test_no_provider_call_when_cancelled_before_planning():
    eng, _ = mk([{"steps": [step()]}], FakeRunner())
    mid = eng.create("g")
    eng._cancel.add(mid)                      # cancelled, state still CREATED
    rec = eng.plan(mid)
    assert rec.state is MissionState.CANCELLED and rec.reason == "cancelled by operator"
    assert eng.planner.contexts == []
    eng2, _ = mk([{"steps": [step()]}], FakeRunner())
    mid2 = eng2.create("g")
    eng2.cancel(mid2)                         # the public path: terminal at once
    assert eng2.run(mid2).state is MissionState.CANCELLED and eng2.planner.contexts == []


def test_no_revision_model_call_after_halt():
    rt = FakeRt()
    r = FakeRunner(script={1: StepStatus.FAILED},
                   on_call=lambda n: setattr(rt, "halted", True) if n == 1 else None)
    eng, _ = mk([{"steps": [step()]}, {"steps": [step("write_file")]}], r, rt=rt, retries=2)
    mid = eng.create("g")
    rec = eng.run(mid)
    assert rec.state is MissionState.FAILED and rec.reason == "halted by kill switch"
    assert len(eng.planner.contexts) == 1                       # the first plan only
    assert not any("revision" in c for c in eng.planner.contexts)
    assert len(r.calls) == 1 and rec.retries == 0


def test_no_revision_model_call_after_cancel_and_cancellation_stays_terminal():
    holder = {}
    r = FakeRunner(script={1: StepStatus.FAILED},
                   on_call=lambda n: holder["e"].cancel(holder["m"]) if n == 1 else None)
    eng, _ = mk([{"steps": [step()]}, {"steps": [step("write_file")]}], r, retries=2)
    holder["e"], holder["m"] = eng, eng.create("g")
    rec = eng.run(holder["m"])
    assert rec.state is MissionState.CANCELLED and rec.reason == "cancelled by operator"
    assert not any("revision" in c for c in eng.planner.contexts) and len(r.calls) == 1


def test_revision_still_runs_when_not_halted():
    r = FakeRunner(script={1: StepStatus.FAILED})
    eng, _ = mk([{"steps": [step()]}, {"steps": [step("write_file")]}], r)
    rec = eng.run(eng.create("g"))
    assert rec.state is MissionState.DONE and rec.retries == 1
    assert [("revision" in c) for c in eng.planner.contexts] == [False, True]


def _scope_spy(monkeypatch):
    import contextlib
    from jarvis_platform.workspace import isolation
    entered = []

    @contextlib.contextmanager
    def spy(context, mid, **kw):
        entered.append(mid)
        yield None
    monkeypatch.setattr(isolation, "task_scope", spy)
    return entered


def test_task_scope_not_entered_when_halted(monkeypatch):
    entered = _scope_spy(monkeypatch)
    rt = FakeRt()
    eng, _ = mk([{"steps": [step()]}], FakeRunner(), rt=rt)
    mid = eng.create("g")
    eng.plan(mid)                              # PLANNED while running
    rt.halted = True
    rec = eng.run(mid, {"task": {"id": "t1", "repo": "C:/nowhere"}})
    assert rec.state is MissionState.FAILED and rec.reason == "halted by kill switch"
    assert entered == []                       # no worktree setup was started


def test_task_scope_not_entered_when_cancelled_but_entered_when_running(monkeypatch):
    entered = _scope_spy(monkeypatch)
    eng, _ = mk([{"steps": [step()]}], FakeRunner())
    mid = eng.create("g")
    eng._cancel.add(mid)
    assert eng.run(mid).state is MissionState.CANCELLED and entered == []
    eng2, _ = mk([{"steps": [step()]}], FakeRunner())
    mid2 = eng2.create("g")
    assert eng2.run(mid2).state is MissionState.DONE and entered == [mid2]


class _CountingProvider:
    name, model = "counting", "m1"

    def __init__(self):
        self.calls, self.last_usage = [], None

    def plan(self, goal, context=None):
        self.calls.append(("plan", goal))
        return {"steps": [step()]}

    def complete(self, system, user):
        self.calls.append(("complete", user))
        return "ok"


def test_halt_checked_provider_refuses_every_call_after_halt_and_fails_closed():
    from core.safety import SystemHalted
    from jarvis_platform.planner.providers import HaltCheckedProvider, ProviderError
    rt, inner = FakeRt(), _CountingProvider()
    p = HaltCheckedProvider(inner, rt.kill_switch)
    assert p.plan("g", {})["steps"] and p.complete("s", "u") == "ok" and len(inner.calls) == 2
    assert p.name == "counting" and p.model == "m1"
    p.last_usage = {"input_tokens": 1}                     # the meter's write reaches the provider
    assert inner.last_usage == {"input_tokens": 1} and p.last_usage == {"input_tokens": 1}
    rt.halted = True
    for call in (lambda: p.plan("g", {}), lambda: p.complete("s", "u")):
        with pytest.raises(SystemHalted):
            call()
    assert len(inner.calls) == 2
    rt.halted = False
    rt.assert_running = lambda ctx="": (_ for _ in ()).throw(OSError("unreadable"))
    p2 = HaltCheckedProvider(inner, rt)
    with pytest.raises(SystemHalted, match="unreadable"):
        p2.plan("g", {})
    assert len(inner.calls) == 2
    with pytest.raises(ProviderError):
        HaltCheckedProvider(inner, None)
    with pytest.raises(AttributeError):
        p._kill_switch = FakeRt()                           # the handle cannot be swapped


def test_halt_at_the_provider_boundary_is_recorded_as_a_halted_failure():
    """A HALT that lands between the engine's own check and the model call is refused by the
    provider boundary; the mission records a halted failure, not "planning failed"."""
    from jarvis_platform.planner.providers import HaltCheckedProvider
    rt, inner = FakeRt(), _CountingProvider()

    class LateHalt:
        def __init__(self):
            self.n = 0

        def assert_running(self, ctx=""):
            self.n += 1
            if self.n >= 2:                                 # running for the engine, halted after
                rt.halted = True
            rt.assert_running(ctx)
    ks = LateHalt()
    provider = HaltCheckedProvider(inner, ks)

    class Rt:
        kill_switch = ks
    eng = MissionEngine(rt=Rt(), planner=provider, runner_factory=lambda m: FakeRunner())
    rec = eng.run(eng.create("g"))
    assert rec.state is MissionState.FAILED and rec.reason == "halted by kill switch"
    assert inner.calls == []
