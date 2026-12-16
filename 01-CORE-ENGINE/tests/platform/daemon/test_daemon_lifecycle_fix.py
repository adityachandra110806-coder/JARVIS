"""Audit 2026-12-10 fixes (P3 issues 6d, 9, 13): daemon lifecycle events reach the kernel AuditLog,
exit codes tell refusal / halt / config error apart, `status` is non-zero for a daemon that is not
running, and initiative cooldowns survive a restart."""
import json
import os
from types import SimpleNamespace

import pytest

from core.audit_log import AuditLog
from tests.platform._provenance import seed
from jarvis_platform import __main__ as M
from jarvis_platform.bus import InMemoryBus
from jarvis_platform.daemon import DaemonRefused, InitiativeEngine, JarvisDaemon, MissionQueue, QState
from jarvis_platform.daemon.daemon import COOLDOWN_FILE, DaemonHaltedAtStart
from jarvis_platform.memory import SQLiteMemory
from jarvis_platform.memory.base import MemoryItem, MemoryType


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


class Rt:
    """Fake kill switch + preflight around a REAL kernel AuditLog."""
    def __init__(self, tmp_path, blockers=()):
        self.halted, self.blockers = False, list(blockers)
        self.kill_switch = self
        self.audit = AuditLog(str(tmp_path / "audit.db"))
        self.data = str(tmp_path)

    def status(self):
        return SimpleNamespace(halted=self.halted, detail="")

    def preflight(self):
        return {"blockers": self.blockers}


class Engine:
    def __init__(self):
        self.goals = []

    def create(self, goal):
        self.goals.append(goal)
        return f"mis_{len(self.goals)}"

    def run(self, mid):
        return SimpleNamespace(state=SimpleNamespace(value="DONE"), reason="")


def mk(tmp_path, rt=None, **kw):
    rt = rt or Rt(tmp_path)
    d = JarvisDaemon(rt=rt, engine=Engine(), queue=MissionQueue(), bus=InMemoryBus(),
                     sleep=lambda s: None, **kw)
    return d, rt


def rows(rt):
    return rt.audit.conn.execute(
        "SELECT phase, actor, tool, decision, reason FROM audit_log ORDER BY seq").fetchall()


# ------------------------------------------------------------ lifecycle -> AuditLog
def test_start_halt_stop_are_written_to_the_audit_log(tmp_path):
    d, rt = mk(tmp_path)
    seed(d.queue, "left running by a crash")
    d.queue.claim_next()
    d.start()
    rt.halted = True
    assert d.tick()["halted"]
    d.stop()
    got = rows(rt)
    assert [(r[3], r[4].split(":")[0]) for r in got] == [
        ("allow", "daemon.started"), ("info", "daemon.recovered"), ("deny", "daemon.halted"),
        ("info", "daemon.stopped")]
    # Lifecycle rows never look like a tool about to run: AUTHORIZATION phase only, no tool.
    assert {r[0] for r in got} == {"authorization"} and {r[1] for r in got} == {"daemon"}
    assert all(r[2] is None for r in got)
    assert rt.audit.verify_chain()["intact"] is True
    assert d.state.phase == "halted"            # not overwritten by "stopped"


def test_preflight_refusal_and_halted_start_are_audited(tmp_path):
    d, rt = mk(tmp_path, rt=Rt(tmp_path, blockers=["kill switch is advisory: x"]))
    with pytest.raises(DaemonRefused) as e:
        d.start()
    assert not isinstance(e.value, DaemonHaltedAtStart)
    assert rows(rt)[-1][3:] == ("deny", "daemon.refused: preflight blockers: kill switch is advisory: x")
    (tmp_path / "h").mkdir()
    rt2 = Rt(tmp_path / "h")
    rt2.halted = True
    d2, _ = mk(tmp_path / "h", rt=rt2)
    with pytest.raises(DaemonHaltedAtStart):
        d2.start()
    assert [r[4] for r in rows(rt2)][-1] == "daemon.refused: kill switch is halted"


def test_start_is_refused_when_the_audit_log_cannot_be_written(tmp_path):
    rt = Rt(tmp_path)

    class Broken:
        def record_authorization(self, *a, **k):
            raise OSError("read-only file system")
    rt.audit = Broken()
    d, _ = mk(tmp_path, rt=rt)
    with pytest.raises(DaemonRefused, match="audit log not writable"):
        d.start()
    assert d.mission_refusal() is not None and d.state.phase == "refused"


def test_mission_refusal_states(tmp_path):
    d, rt = mk(tmp_path)
    assert "strict preflight has not passed" in d.mission_refusal()
    d.start()
    assert d.mission_refusal() is None
    rt.halted = True
    assert d.mission_refusal().startswith("halted")
    rt.halted = False
    d.stop()
    assert d.mission_refusal() == "daemon stopped"
    d2, _ = mk(tmp_path, rt=Rt(tmp_path, blockers=["b1"]))
    with pytest.raises(DaemonRefused):
        d2.authorize_missions()
    assert d2.mission_refusal() == "preflight refused: b1"
    rt.status = lambda: (_ for _ in ()).throw(OSError("x"))       # unreadable kill switch = halted
    d3, _ = mk(tmp_path, rt=rt)
    assert d3.mission_refusal().startswith("halted")


def test_hold_on_halt_keeps_looping_but_runs_nothing(tmp_path):
    d, rt = mk(tmp_path)
    n = {"sleeps": 0}

    def sleep(_s):
        n["sleeps"] += 1
        rt.halted = True
        if n["sleeps"] == 2:
            seed(d.queue, "queued after the halt")
        if n["sleeps"] >= 6:
            d.request_stop()
    d.sleep = sleep
    d.run(install_signals=False, hold_on_halt=True)
    assert n["sleeps"] == 6 and d.engine.goals == []
    assert d.queue.counts()[QState.QUEUED.value] == 1 and d.state.phase == "halted"


# ------------------------------------------------------------ exit codes
@pytest.fixture
def env(tmp_path, monkeypatch, b6_binding):
    app = tmp_path / "app"
    (app / "workspace").mkdir(parents=True)
    data = tmp_path / "data"
    data.mkdir()
    (tmp_path / "halt").mkdir()
    for k, v in {"JARVIS_HOME": tmp_path, "JARVIS_APP": app, "JARVIS_WORKSPACE": app / "workspace",
                 "JARVIS_DATA": data, "JARVIS_HALT_FILE": tmp_path / "halt" / "HALT",
                 "JARVIS_SAFETY_DB": data / "jarvis_safety.db",
                 "JARVIS_AUTONOMY_DB": data / "jarvis_autonomy.db",
                 "JARVIS_AUDIT_DB": data / "jarvis_audit.db"}.items():
        monkeypatch.setenv(k, str(v))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    b6_binding(data / "jarvis_safety.db", tmp_path / "halt" / "HALT")  # TEST-ONLY; no-op without B6
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    return SimpleNamespace(tmp=tmp_path, data=data)


@pytest.mark.parametrize("snapshot,code", [
    ('{"phase": "running", "halted": false}', 0),
    ('{"phase": "api-only"}', 0),
    ('{"phase": "refused", "preflight_blockers": ["x"]}', 2),      # was 0
    ('{"phase": "halted", "halted": true}', 3),
    ('{"phase": "stopped", "halted": true}', 3),
    ('{"phase": "stopped"}', 1),
    ('{"phase": "created"}', 1),
    ('not json', 1), ('[1]', 1), ('{}', 1),
])
def test_status_exit_code(tmp_path, monkeypatch, capsys, snapshot, code):
    monkeypatch.setenv("JARVIS_DATA", str(tmp_path))
    (tmp_path / "daemon_state.json").write_text(snapshot)
    assert M.main(["status"]) == code
    assert snapshot in capsys.readouterr().out                      # the snapshot is still printed


@pytest.mark.parametrize("cmd", [["daemon"], ["daemon", "--api"], ["once"], ["api"]])
@pytest.mark.parametrize("value", ["deterministic", "", "Claude3"])
def test_unknown_planner_provider_is_a_clear_config_error(env, monkeypatch, capsys, cmd, value):
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", value)
    monkeypatch.setattr(M, "build_daemon", lambda: pytest.fail("must not build anything"))
    assert M.main(cmd) == M.EXIT_CONFIG == 78
    out = capsys.readouterr().out
    assert "config error: JARVIS_PLANNER_PROVIDER" in out and "claude, fake, ollama" in out
    assert (repr(value) if value else "unset") in out


def test_once_exit_codes_refused_vs_halted_and_refusal_is_audited(env, capsys):
    # Real Runtime.preflight, unpatched: this host is ADVISORY, so the daemon refuses.
    assert M.main(["once"]) == M.EXIT_REFUSED == 2
    assert capsys.readouterr().out.startswith("refused: preflight blockers: ")
    assert M.main(["status"]) == 2                                   # snapshot says refused
    capsys.readouterr()
    open(os.environ["JARVIS_HALT_FILE"], "w").close()
    assert M.main(["once"]) == M.EXIT_HALTED == 3
    assert "kill switch is halted" in capsys.readouterr().out
    assert M.main(["status"]) == 3
    audit = AuditLog(os.environ["JARVIS_AUDIT_DB"])
    reasons = [r[0] for r in audit.conn.execute("SELECT reason FROM audit_log ORDER BY seq")]
    assert any(r.startswith("daemon.refused: preflight blockers: ") for r in reasons)
    assert "daemon.refused: kill switch is halted" in reasons
    assert audit.verify_chain()["intact"] is True


# ------------------------------------------------------------ initiative cooldowns
def _memory_with_deadline(clk):
    mem = SQLiteMemory()
    mem.put(MemoryItem(MemoryType.PROJECT, "project", "ship-report", "deadline due report",
                       metadata={"deadline": clk.t + 600}))
    return mem


def test_cooldown_survives_restart(tmp_path):
    clk = Clock()
    mem = _memory_with_deadline(clk)
    path = str(tmp_path / "cooldowns.json")
    first = InitiativeEngine(memory=mem, clock=clk, state_path=path)
    assert [n.key for n in first.check()] == ["deadline:project:ship-report"]
    assert json.load(open(path))["last_raised"] == {"deadline:project:ship-report": 1000.0}
    clk.t += 60
    # "restart": a new engine. Without persistence this raised the same notice again.
    assert InitiativeEngine(memory=mem, clock=clk).check() != []          # the old behaviour, no file
    second = InitiativeEngine(memory=mem, clock=clk, state_path=path)
    assert second.check() == []
    clk.t += 3600                                                          # cooldown over
    third = InitiativeEngine(memory=mem, clock=clk, state_path=path)
    assert [n.key for n in third.check()] == ["deadline:project:ship-report"]


@pytest.mark.parametrize("content", ["not json", "[]", '{"last_raised": 5}',
                                     '{"last_raised": {"deadline:project:ship-report": "soon"}}',
                                     '{"last_raised": {"deadline:project:ship-report": 99999999999}}',
                                     '{"last_raised": {"deadline:project:ship-report": true}}'])
def test_bad_cooldown_file_is_ignored_notice_is_raised(tmp_path, content):
    clk = Clock()
    path = tmp_path / "cooldowns.json"
    path.write_text(content)
    eng = InitiativeEngine(memory=_memory_with_deadline(clk), clock=clk, state_path=str(path))
    assert len(eng.check()) == 1                 # noisy, never silently suppressed
    assert json.loads(path.read_text())["v"] == 1


def test_daemon_keeps_cooldowns_in_the_data_dir(tmp_path):
    clk = Clock()
    mem = _memory_with_deadline(clk)

    def boot():
        ini = InitiativeEngine(memory=mem, clock=clk)
        d, rt = mk(tmp_path, initiative=ini, clock=clk, initiative_interval=10)
        d.start()
        clk.t += 11
        return d.tick()["notices"]
    assert boot() == ["deadline:project:ship-report"]
    assert os.path.isfile(os.path.join(str(tmp_path), COOLDOWN_FILE))
    assert boot() == []                          # second daemon, same data dir, inside the cooldown
