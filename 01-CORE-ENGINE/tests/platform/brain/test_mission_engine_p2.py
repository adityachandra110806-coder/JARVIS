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
