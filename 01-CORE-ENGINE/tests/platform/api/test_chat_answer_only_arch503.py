"""JV-ARCH-503 (Council fix1215 W3 item 24, option (a); W10 item 3(ii)): production chat is
answer-only. Through /api/chat on the context that build_api_context() builds (the standalone
`api` command and `daemon --api`), a mission request creates ZERO missions, makes ZERO planner
calls and ZERO tool calls (MissionRunner.run_step), and the reply points to task intake. Ordinary
answers still work. Chat missions exist only for trusted test wiring that builds its own
ExecutiveAgent with chat_missions=True; nothing a client sends and no environment variable turns
them on.

The preflight pass below is SIMULATED (Runtime.preflight patched to report no blockers): a
developer host cannot produce a real pass. The planner is the offline FakeProvider."""
import json
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from core.mission_runner import MissionRunner
from jarvis_platform import __main__ as M
from jarvis_platform.api import server as S
from jarvis_platform.executive import ExecutiveAgent
from jarvis_platform.memory import SQLiteMemory
from jarvis_platform.mission import MissionEngine

MISSION_MSG = "deploy the thing"          # an imperative action verb: classified as a mission
ANSWER_MSG = "hello there?"
# the fixed part of the answer-only reply (executive/agent.py CHAT_MISSION_REFUSED); spelled out
# here so this file also collects, and fails test by test, on the unfixed code
CHAT_MISSION_REFUSED = "I do not start work from chat."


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
    for k in ("JARVIS_APPROVAL_SOCKET", "JARVIS_APPROVAL_OPERATOR_SOCKET", "JARVIS_API_BIND_LAN"):
        monkeypatch.delenv(k, raising=False)
    # SIMULATED preflight pass, so the mission gate is open and only JV-ARCH-503 is under test
    monkeypatch.setattr("core.bootstrap.Runtime.preflight", lambda self: {"blockers": []})
    return SimpleNamespace(tmp=tmp_path, data=data)


@pytest.fixture
def counts(monkeypatch):
    """Counts every mission creation, mission run, planner call and tool call in this process."""
    n = SimpleNamespace(create=0, run=0, plan=0, tool=0)

    def counted(cls, name, field):
        real = getattr(cls, name)

        def wrapper(self, *a, **kw):
            setattr(n, field, getattr(n, field) + 1)
            return real(self, *a, **kw)
        monkeypatch.setattr(cls, name, wrapper)
    counted(MissionEngine, "create", "create")
    counted(MissionEngine, "run", "run")
    counted(MissionEngine, "plan", "plan")
    counted(MissionRunner, "run_step", "tool")
    return n


def serve(ctx):
    srv = S.make_server(ctx, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def call(base, token, path, body, headers=None):
    h = {"X-Jarvis-Token": token}
    h.update(headers or {})
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST", headers=h)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def standalone():
    d, ctx, refusal = S.standalone_context()
    assert refusal is None and d.mission_refusal() is None      # the mission gate is OPEN
    srv, base = serve(ctx)
    return d, srv, base, ctx.token


def in_daemon():
    d = M.build_daemon()
    srv = S.start_api_in_daemon(d, host="127.0.0.1", port=0)
    d.start()
    assert d.mission_refusal() is None                          # the mission gate is OPEN
    return d, srv, f"http://127.0.0.1:{srv.server_address[1]}", srv.ctx.token


def nothing_ran(d, counts):
    assert d.engine.store.list() == []                          # zero missions in the store
    assert (counts.create, counts.run, counts.plan, counts.tool) == (0, 0, 0, 0)


@pytest.mark.parametrize("build", [standalone, in_daemon])
def test_production_chat_default_creates_zero_missions_and_makes_zero_tool_calls(env, counts, build):
    d, srv, base, tok = build()
    try:
        code, b = call(base, tok, "/api/chat", {"message": MISSION_MSG})
        assert code == 200
        assert "mission_id" not in b
        assert b["mission_refused"] is True and b["submit_task"] == "POST /api/tasks"
        assert CHAT_MISSION_REFUSED in b["reply"] and "POST /api/tasks" in b["reply"]
        nothing_ran(d, counts)
    finally:
        srv.shutdown()
        srv.server_close()
        d.request_stop()


@pytest.mark.parametrize("build", [standalone, in_daemon])
def test_ordinary_answers_still_work(env, counts, build):
    d, srv, base, tok = build()
    try:
        code, b = call(base, tok, "/api/chat", {"message": ANSWER_MSG})
        assert code == 200 and isinstance(b["reply"], str) and b["reply"]
        assert "mission_refused" not in b and "mission_id" not in b
        assert CHAT_MISSION_REFUSED not in b["reply"]
        nothing_ran(d, counts)
    finally:
        srv.shutdown()
        srv.server_close()
        d.request_stop()


def test_no_client_controlled_or_environment_enablement(env, counts, monkeypatch):
    for k in ("JARVIS_CHAT_MISSIONS", "JARVIS_API_CHAT_MISSIONS", "CHAT_MISSIONS"):
        monkeypatch.setenv(k, "1")
    d, srv, base, tok = standalone()
    try:
        for path, body, headers in (
                ("/api/chat", {"message": MISSION_MSG, "chat_missions": True}, None),
                ("/api/chat", {"message": MISSION_MSG, "mode": "mission", "mission": True}, None),
                ("/api/chat?chat_missions=1", {"message": MISSION_MSG}, None),
                ("/api/chat", {"message": MISSION_MSG}, {"X-Jarvis-Chat-Missions": "1"})):
            code, b = call(base, tok, path, body, headers)
            assert code == 200 and b["mission_refused"] is True and "mission_id" not in b
        nothing_ran(d, counts)
    finally:
        srv.shutdown()
        srv.server_close()


def test_production_wiring_builds_an_answer_only_executive(env):
    d = M.build_daemon()
    assert S.build_api_context(d).executive.chat_missions is False
    from jarvis_platform.batch2_wiring import configure_voice_and_self_improve
    st = configure_voice_and_self_improve(engine=d.engine, memory=d.memory, reflection=d.reflection,
                                          importable=lambda name: True)
    assert st["voice_executive"].chat_missions is False        # the voice executive: same default


def test_executive_default_refuses_a_mission_decision_without_touching_the_engine(env, counts):
    d = M.build_daemon()
    ex = ExecutiveAgent(engine=d.engine, memory=SQLiteMemory())
    r = ex.handle(MISSION_MSG)
    assert r.mode == "answer" and r.mission_refused is True and r.mission_id is None
    assert CHAT_MISSION_REFUSED in r.text
    nothing_ran(d, counts)
    a = ex.handle(ANSWER_MSG)
    assert a.mode == "answer" and a.mission_refused is False


@pytest.mark.parametrize("value", [1, "true", "yes", object()])
def test_only_the_literal_true_enables_chat_missions(env, counts, value):
    d = M.build_daemon()
    ex = ExecutiveAgent(engine=d.engine, memory=SQLiteMemory(), chat_missions=value)
    assert ex.chat_missions is False and ex.handle(MISSION_MSG).mission_refused is True
    nothing_ran(d, counts)


def test_trusted_test_wiring_can_enable_chat_missions(env, counts):
    """The override: a hand-built context whose ExecutiveAgent was constructed with
    chat_missions=True (test wiring only) still creates and runs a mission through /api/chat."""
    d = M.build_daemon()
    d.authorize_missions()
    ex = ExecutiveAgent(engine=d.engine, memory=d.memory, chat_missions=True)
    ctx = S.ApiContext(rt=d.rt, token="t" * 43, engine=d.engine, executive=ex,
                       mission_gate=d.mission_refusal)
    srv, base = serve(ctx)
    try:
        code, b = call(base, ctx.token, "/api/chat", {"message": MISSION_MSG})
        assert code == 200 and b.get("mission_id") and "mission_refused" not in b
        assert d.engine.store.list() == [b["mission_id"]]
        assert counts.create == 1 and counts.run == 1
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.xfail(strict=True, reason="JV-ARCH-503: pins the OLD production default (a chat "
                   "message classified as a mission created and ran a mission with no task); "
                   "production chat is now answer-only")
def test_old_default_chat_mission_pin_arch503(env):
    d = M.build_daemon()
    assert ExecutiveAgent(engine=d.engine, memory=SQLiteMemory()).handle(MISSION_MSG).mission_id is not None
