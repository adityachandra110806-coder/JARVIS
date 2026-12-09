"""One end-to-end test with a REAL MissionRunner on temporary DBs and a counting dispatcher."""
from core.mission_runner import MissionRunner, ledger_path
from core.idempotency import IdempotencyLedger
from jarvis_platform.agents import SoftwareEngineeringAgent
from jarvis_platform.mission import MissionEngine, MissionState

from conftest import FakePlanner, step


class Counting:
    def __init__(self):
        self.calls = []

    def __call__(self, st):
        self.calls.append(st)
        return "ok"


def engine_for(rt, disp, plan):
    led = IdempotencyLedger(ledger_path(rt))
    return MissionEngine(rt=rt, planner=FakePlanner([plan]),
                         runner_factory=lambda mid: MissionRunner(rt, mid, disp, ledger=led))


def test_real_runner_executes_mission(rt):
    d = Counting()
    eng = engine_for(rt, d, {"steps": [step(step_id="a"), step(step_id="b")]})
    rec = eng.run(eng.create("read two things"))
    assert rec.state is MissionState.DONE and len(d.calls) == 2


def test_real_runner_halt_blocks_dispatch(rt, env):
    d = Counting()
    eng = engine_for(rt, d, {"steps": [step(step_id="a")]})
    env.halt_file.write_text("")
    rec = eng.run(eng.create("g"))
    assert rec.state is MissionState.FAILED and "kill switch" in rec.reason and d.calls == []


def test_real_runner_tier3_denied_without_approver(rt):
    d = Counting()
    eng = engine_for(rt, d, {"steps": [step("run_python", risk_tier=3, side_effect_free=False,
                                             step_id="x")]})
    rec = eng.run(eng.create("g"))
    assert rec.state is MissionState.FAILED and d.calls == [] and rec.retries == 0


def test_agent_through_real_runner(rt):
    d = Counting()
    led = IdempotencyLedger(ledger_path(rt))
    runner = MissionRunner(rt, "mis_AGENTTEST1", d, ledger=led)
    res = SoftwareEngineeringAgent(runner).handle({"kind": "read_code", "path": "x.py"})
    assert res.ok and len(d.calls) == 1
