import pytest

from core.mission_runner import MissionRunner, StepStatus
from core.objection import ObjectionCategory, ObjectionLog
from jarvis_platform.agents import ResearchAgent, SoftwareEngineeringAgent, register_agents
from jarvis_platform.executive import Decision, ExecutiveAgent, heuristic_classifier, load_persona
from jarvis_platform.memory import MemoryType, SQLiteMemory
from jarvis_platform.mission import MissionEngine, MissionState, ObjectionHook
from jarvis_platform.registry import Registry, RegistryError

from conftest import FakePlanner, FakeRt, FakeRunner, step


def make_exec(plan_steps=None, runner=None, classifier=None, hook=None, status=None):
    runner = runner or FakeRunner()
    eng = MissionEngine(rt=FakeRt(), planner=FakePlanner([{"steps": plan_steps or [step()]}]),
                        runner_factory=lambda m: runner, objections=hook)
    mem = SQLiteMemory()
    # JV-ARCH-503: these tests exercise the mission path, so they use the trusted test override
    ex = ExecutiveAgent(engine=eng, memory=mem, classifier=classifier,
                        answerer=lambda m, p, h: f"{p['name']} says hi", on_status=status,
                        chat_missions=True)
    return ex, runner, mem


def test_persona_loads_and_falls_back(tmp_path):
    assert load_persona()["name"] == "JARVIS"
    assert load_persona(str(tmp_path / "nope.json"))["name"] == "JARVIS"


def test_heuristic():
    assert heuristic_classifier("what time is it?", []).kind == "answer"
    assert heuristic_classifier("deploy the service", []).kind == "mission"


def test_quick_answer_vs_mission_and_memory():
    seen = []
    ex, runner, mem = make_exec(status=seen.append)
    r1 = ex.handle("how are you?")
    assert r1.mode == "answer" and runner.calls == []
    r2 = ex.handle("build the report")
    assert r2.mode == "mission" and r2.mission_state == "done" and len(runner.calls) == 1
    assert "running mission " + r2.mission_id in seen and ex.status() == "idle"
    assert mem.get(MemoryType.EPISODIC, "executive", f"mission-{r2.mission_id}")
    assert len(mem.search(MemoryType.WORKING, "executive", "turn", 10)) >= 3


def test_classifier_injected_and_failure_falls_back():
    ex, runner, _ = make_exec(classifier=lambda m, h: Decision("mission", goal="g"))
    assert ex.handle("hello").mode == "mission"
    def boom(m, h): raise RuntimeError
    ex2, _, _ = make_exec(classifier=boom)
    assert ex2.handle("hello?").mode == "answer"


def test_objection_recorded_but_operator_not_overridden(tmp_path):
    log = ObjectionLog(str(tmp_path / "obj"))
    hook = ObjectionHook(log)
    dec = Decision("mission", goal="g", objection=(ObjectionCategory.SAFETY_RISK, "risky"))
    ex, runner, _ = make_exec(classifier=lambda m, h: dec, hook=hook)
    r = ex.handle("do the risky thing")
    assert r.objection_recorded and r.mission_state == "done" and len(runner.calls) == 1
    assert len(log.history(mission_id=r.mission_id)) == 1


def test_objection_hook_never_raises():
    assert ObjectionHook(None).record("bad", "bad", ObjectionCategory.SAFETY_RISK, "x").sequence is None


def test_agents_use_runner_and_register():
    runner = FakeRunner()
    swe = SoftwareEngineeringAgent(runner)
    res = swe.handle({"kind": "write_code", "path": "a.py", "content": "x=1"})
    assert res.ok and runner.calls[0][1]["action"] == "write_file"
    assert not swe.handle({"kind": "nope"}).ok
    with pytest.raises(ValueError):
        swe._act("rm_rf", {}, "x")
    ra = ResearchAgent(runner)
    assert ra.handle({"kind": "fetch", "url": "http://x"}).ok
    reg = Registry()
    register_agents(reg, [SoftwareEngineeringAgent, ResearchAgent])
    snap = reg.snapshot()
    assert snap.get("agent", "software_engineering").risk_tier == 3
    assert snap.tier("run_python") == 3 and snap.by_capability("research.fetch")


def test_agent_failure_reported():
    runner = FakeRunner(script={1: StepStatus.DENIED})
    assert not SoftwareEngineeringAgent(runner).handle({"kind": "read_code", "path": "p"}).ok


def test_registry_tier_floor_enforced():
    class Low(SoftwareEngineeringAgent):
        name = "low"
        tool_tiers = {"run_python": 1}
    with pytest.raises(RegistryError):
        register_agents(Registry(), [Low])
