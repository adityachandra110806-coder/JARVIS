import json
from types import SimpleNamespace

import pytest

from core.safety import SystemHalted
from jarvis_platform.bus import InMemoryBus
from jarvis_platform.daemon import (DaemonRefused, DaemonState, Identity, InitiativeEngine,
                                    JarvisDaemon, MissionQueue, QState)
from jarvis_platform.memory import SQLiteMemory
from jarvis_platform.memory.base import MemoryItem, MemoryType
from jarvis_platform.reflection import ReflectionEngine
from jarvis_platform.world import WorldModel
from tests.platform._provenance import ProvenanceAudit, seed


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class FakeRt:
    def __init__(self, blockers=()):
        self.halted = False
        self.blockers = list(blockers)
        self.kill_switch = self
        self.audit = ProvenanceAudit()   # JV-SEC-107: queue rows are checked against it

    def status(self):
        return SimpleNamespace(halted=self.halted, detail="")

    def preflight(self):
        return {"blockers": self.blockers}


class FakeEngine:
    def __init__(self, rt, outcomes=None):
        self.rt, self.outcomes, self.goals, self.n = rt, outcomes or {}, [], 0

    def create(self, goal):
        self.n += 1
        self.goals.append(goal)
        return f"mis_{self.n}"

    def run(self, mid):
        if self.rt.halted:
            return SimpleNamespace(state=SimpleNamespace(value="FAILED"), reason="halted by kill switch")
        ok = self.outcomes.get(mid, True)
        return SimpleNamespace(state=SimpleNamespace(value="DONE" if ok else "FAILED"),
                               reason="" if ok else "step failed")


def mk(tmp_path=None, **kw):
    clk = Clock()
    rt = kw.pop("rt", FakeRt())
    bus = InMemoryBus()
    bus.subscribe("t", "*.*")
    q = MissionQueue(clock=clk)
    mem = SQLiteMemory()
    init = InitiativeEngine(bus=bus, memory=mem, queue=q, world=WorldModel(), clock=clk)
    eng = FakeEngine(rt, kw.pop("outcomes", None))
    d = JarvisDaemon(rt=rt, engine=eng, queue=q, bus=bus, memory=mem,
                     reflection=ReflectionEngine(allowed={"a"}), initiative=init,
                     identity=Identity(mem, clock=clk), clock=clk, sleep=lambda s: None,
                     heartbeat_interval=10, initiative_interval=10, reflect_interval=50, **kw)
    return d, rt, q, bus, clk, mem, eng


def types(bus):
    return [x.envelope.type for x in bus.poll("t", 200)]


def test_queue_priority_fifo_and_states():
    q = MissionQueue()
    a, b, c = seed(q, "a", 1), seed(q, "b", 9), seed(q, "c", 9)
    assert [q.claim_next().id for _ in range(3)] == [b, c, a]
    assert q.claim_next() is None
    q.finish(a, QState.DONE)
    assert q.counts()["DONE"] == 1 and q.counts()["RUNNING"] == 2
    with pytest.raises(ValueError):
        q.finish(a, QState.RUNNING)


def test_queue_persistence_and_operator_requeue(tmp_path):
    p = str(tmp_path / "q.db")
    q = MissionQueue(p)
    i = seed(q, "x")
    q.claim_next()
    q2 = MissionQueue(p)
    assert q2.interrupt_running("restart") == 1
    with pytest.raises(PermissionError):
        q2.requeue(i)
    assert q2.requeue(i, operator=True) and q2.get(i).state is QState.QUEUED


def test_tick_runs_missions_in_order_one_per_tick():
    d, rt, q, bus, clk, mem, eng = mk()
    seed(q, "low", 1, audit=rt.audit)
    seed(q, "high", 9, audit=rt.audit)
    d.start()
    r = d.tick()
    assert len(r["ran"]) == 1 and eng.goals == ["high"]
    d.tick()
    assert eng.goals == ["high", "low"] and q.counts()["DONE"] == 2


def test_failed_mission_marked_and_reflected():
    d, rt, q, bus, clk, mem, eng = mk(outcomes={"mis_1": False})
    seed(q, "g", strategy="a", audit=rt.audit)
    seed(q, "bad strategy", strategy="zzz", audit=rt.audit)  # rejected by allowlist, must not crash
    d.start()
    d.tick()
    d.tick()
    assert q.counts()["FAILED"] == 1 and d.reflection.rejected == 1


def test_refuses_start_when_halted_and_when_blockers():
    rt = FakeRt()
    rt.halted = True
    d, *_ = mk(rt=rt)
    with pytest.raises(DaemonRefused):
        d.start()
    d2, *_ = mk(rt=FakeRt(blockers=["advisory"]))
    with pytest.raises(DaemonRefused):
        d2.start()
    # There is no non-strict mode (owner decision 2026-12-09): the constructor no longer accepts it.
    with pytest.raises(TypeError):
        mk(rt=FakeRt(blockers=["advisory"]), strict_preflight=False)
    assert d2.strict_preflight is True
    # An injected (test-only) preflight is enforced strictly too: its blockers refuse startup.
    d3, *_ = mk(rt=FakeRt(), preflight=lambda: {"blockers": ["injected blocker"]})
    with pytest.raises(DaemonRefused):
        d3.start()
    d4, *_ = mk(rt=FakeRt(blockers=["advisory"]), preflight=lambda: {"blockers": []})
    d4.start()
    assert d4.state.preflight_blockers == []


def test_halt_latches_no_restart_without_operator():
    d, rt, q, bus, clk, mem, eng = mk()
    seed(q, "one", audit=rt.audit)
    seed(q, "two", audit=rt.audit)
    d.start()
    rt.halted = True
    r = d.tick()
    assert r["halted"] and eng.goals == [] and d.state.halted
    rt.halted = False  # halt file removed: still no work
    r = d.tick()
    assert r["halted"] and eng.goals == []
    with pytest.raises(PermissionError):
        d.resume()
    d.resume(operator=True)
    assert d.tick()["ran"] and eng.goals == ["one"]
    assert "daemon.halted" in types(bus)


def test_halt_mid_mission_marks_interrupted():
    d, rt, q, bus, clk, mem, eng = mk()
    i = seed(q, "g", audit=rt.audit)
    d.start()
    orig = eng.run

    def halting(mid):
        rt.halted = True
        return orig(mid)
    eng.run = halting
    r = d.tick()
    assert r["halted"] and q.get(i).state is QState.INTERRUPTED


def test_startup_does_not_rerun_interrupted():
    d, rt, q, bus, clk, mem, eng = mk()
    i = seed(q, "g", audit=rt.audit)
    q.claim_next()  # simulated crash while RUNNING
    d.start()
    d.tick()
    assert eng.goals == [] and q.get(i).state is QState.INTERRUPTED


def test_heartbeat_and_state_snapshot(tmp_path):
    snap = tmp_path / "s.json"
    d, rt, q, bus, clk, mem, eng = mk(snapshot_path=str(snap))
    d.start()
    assert not d.tick()["heartbeat"]
    clk.t += 11
    assert d.tick()["heartbeat"]
    assert "daemon.heartbeat" in types(bus)
    data = json.loads(snap.read_text())
    assert data["phase"] == "running" and data["ticks"] == 2
    assert json.loads(d.state.to_json())["queue"]["counts"]["QUEUED"] == 0


def test_reflection_periodic():
    d, rt, q, bus, clk, mem, eng = mk()
    d.start()
    clk.t += 51
    assert d.tick()["reflected"]
    assert d.state.snapshot()["last_reflection"]["summary"]


def test_initiative_deadline_stalled_anomaly_world_and_dedupe():
    d, rt, q, bus, clk, mem, eng = mk()
    mem.put(MemoryItem(MemoryType.PROJECT, "project", "ship-report", "deadline due report",
                       metadata={"deadline": clk.t + 3600}))
    mem.put(MemoryItem(MemoryType.PROJECT, "project", "far", "deadline due later",
                       metadata={"deadline": clk.t + 10 * 86400}))
    i = seed(q, "slow", audit=rt.audit)
    q.claim_next()
    ini = d.initiative
    for _ in range(4):
        ini.record_outcome(False)
    clk.t += 2000
    notices = ini.check()
    kinds = {n.kind for n in notices}
    assert {"deadline", "stalled", "anomaly"} <= kinds
    assert not any("far" in n.key for n in notices)
    assert ini.check() == []  # cooldown dedupe
    assert types(bus).count("initiative.notice") == len(notices)
    assert q.get(i).state is QState.RUNNING  # notices never act


def test_initiative_notices_reach_state_through_tick():
    d, rt, q, bus, clk, mem, eng = mk()
    mem.put(MemoryItem(MemoryType.PROJECT, "scheduling", "x", "deadline due x",
                       metadata={"deadline": clk.t - 5}))
    d.start()
    clk.t += 11
    r = d.tick()
    assert r["notices"] and d.state.snapshot()["notices"][0]["severity"] == "high"


def test_identity_recall_and_persona():
    clk = Clock()
    mem = SQLiteMemory()
    mem.put(MemoryItem(MemoryType.EPISODIC, "executive", "k1", "mission: tidy the reports"))
    ident = Identity(mem, clock=clk)
    assert ident.name == "JARVIS"
    assert ident.recall() == ["mission: tidy the reports"]
    assert "tidy the reports" in ident.greeting()
    d, *_ = mk()
    d.start()
    assert d.state.greeting.startswith("At your service")


def test_run_loop_stops_on_request_and_writes_session():
    d, rt, q, bus, clk, mem, eng = mk()
    seed(q, "a", audit=rt.audit)
    calls = {"n": 0}

    def sleep(s):
        calls["n"] += 1
        if calls["n"] >= 3:
            d.request_stop()
    d.sleep = sleep
    d.run(install_signals=False)
    assert d.state.phase == "stopped" and "daemon.stopped" in types(bus)
    assert calls["n"] == 3


def test_run_loop_exits_on_halt():
    d, rt, q, bus, clk, mem, eng = mk()
    rt.halted = False

    def sleep(s):
        rt.halted = True
    d.sleep = sleep
    d.run(install_signals=False)
    # the halt stays visible after the loop ends (it used to be overwritten by "stopped")
    assert d.state.halted and d.state.phase == "halted"


def test_kill_switch_read_error_fails_closed():
    d, rt, q, bus, clk, mem, eng = mk()
    d.start()
    rt.status = lambda: (_ for _ in ()).throw(OSError("x"))
    assert d.tick()["halted"]


def test_main_status_and_usage(tmp_path, monkeypatch, capsys):
    from jarvis_platform.__main__ import main
    monkeypatch.setenv("JARVIS_DATA", str(tmp_path))
    assert main(["status"]) == 1
    (tmp_path / "daemon_state.json").write_text('{"phase": "running"}')
    assert main(["status"]) == 0
    assert main(["bogus"]) == 64
