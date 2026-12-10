"""P7: no --no-strict bypass; ops modules wired at startup; API runs inside the daemon; RoleLLM adapter."""
import inspect
import json
import threading
import urllib.request

import pytest

from jarvis_platform import __main__ as M
from jarvis_platform.planner.providers import FakeProvider, ProviderError
from jarvis_platform.tier3.build import BuildPipeline, ProviderRoleLLM
from jarvis_platform.tier3.build.spec import validate_architecture, validate_files, validate_spec


# ---- item 1: fail-closed daemon startup
def test_no_strict_flag_is_refused(capsys):
    for cmd in ("daemon", "once", "api", "status"):
        assert M.main([cmd, "--no-strict"]) == 64
    out = capsys.readouterr().out
    assert "--no-strict was removed" in out


def test_unknown_flags_and_commands_refused():
    assert M.main(["daemon", "--bogus"]) == 64
    assert M.main(["status", "--api"]) == 64          # --api only belongs to `daemon`
    assert M.main(["nope"]) == 64


def test_build_daemon_has_no_strict_parameter_and_is_strict(env, monkeypatch):
    assert "strict_preflight" not in inspect.signature(M.build_daemon).parameters
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    d = M.build_daemon()
    assert d.strict_preflight is True


def test_daemon_refuses_preflight_blockers_by_default(env, monkeypatch):
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    d = M.build_daemon()
    d.rt.preflight = lambda: {"blockers": ["advisory only"]}
    from jarvis_platform.daemon import DaemonRefused
    with pytest.raises(DaemonRefused):
        d.start()


# ---- item 6: ops modules configured at startup
def test_ops_modules_configured_by_build_daemon(env, monkeypatch):
    from jarvis_platform.tier3.ops import communication, cto, infrastructure, learning
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    monkeypatch.setenv("JARVIS_OPS_SYSTEMD", "nginx, redis")
    for m, attr in ((learning, "_M"), (communication, "_A"), (infrastructure, "_A"), (cto, "_R")):
        setattr(m, attr, None)
    d = M.build_daemon()
    assert learning._M is not None and communication._A is not None
    assert infrastructure._A is not None and cto._R is not None
    assert infrastructure._A.monitor.systemd == ("nginx", "redis")
    assert infrastructure._A.provisioner is None       # nothing provisioned by default
    assert communication._A.email_sender is None       # no email backend invented
    for m in (learning, communication, infrastructure, cto):
        m.configure(None)


def test_ops_wiring_rejects_bad_service_names(env):
    from jarvis_platform.ops_wiring import configure_ops
    with pytest.raises(ValueError):
        configure_ops(memory=None, reflection=None, env={"JARVIS_OPS_SYSTEMD": "ok;rm -rf /"})


# ---- item 4: API inside the daemon process
def test_api_in_daemon_shares_bus_state_queue(env, monkeypatch):
    from jarvis_platform.api.server import start_api_in_daemon
    from jarvis_platform.bus import Envelope, new_correlation_id
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    d = M.build_daemon()
    srv = start_api_in_daemon(d, host="127.0.0.1", port=0)
    try:
        assert srv.ctx.bus is d.bus and srv.ctx.state is d.state and srv.ctx.queue is d.queue
        assert srv.ctx.engine is d.engine
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        hdr = {"X-Jarvis-Token": srv.ctx.token}
        with urllib.request.urlopen(urllib.request.Request(base + "/api/state", headers=hdr), timeout=5) as r:
            st = json.loads(r.read())
        assert st["queue"] == {"counts": {}, "head": []} or "counts" in st["queue"]
        # an event published by the DAEMON side reaches an SSE client of the in-process API
        req = urllib.request.Request(base + "/api/events", headers=hdr)
        with urllib.request.urlopen(req, timeout=10) as r:
            assert r.readline().startswith(b": connected")
            r.readline()
            d.bus.publish(Envelope(type="mission.created", source="daemon",
                                   correlation_id=new_correlation_id(), payload={"mission_id": "M"}))
            assert r.readline().decode().strip() == "event: mission.created"
            assert json.loads(r.readline().decode()[6:])["data"] == {"mission_id": "M"}
    finally:
        srv.shutdown()
        srv.server_close()


# ---- item 6: RoleLLM adapter over planner providers
class CompleteProvider:
    name = "scripted"

    def __init__(self):
        self.calls = []

    def complete(self, system, user):
        self.calls.append((system[:20], json.loads(user)))
        if "file layout" in system:
            return "```\n" + json.dumps({"files": [{"path": "app.py", "purpose": "x"},
                                                   {"path": "test_app.py", "purpose": "t"}]}) + "\n```"
        if "app spec" in system:
            return json.dumps({"name": "todo_app", "title": "Todo", "description": "d", "features": ["a"]})
        if "file layout" in system:
            return "```\n" + json.dumps({"files": [{"path": "app.py", "purpose": "x"},
                                                   {"path": "test_app.py", "purpose": "t"}]}) + "\n```"
        return json.dumps({"files": [{"path": "app.py", "content": "X=1\n"},
                                     {"path": "test_app.py", "content": "def test_x():\n    pass\n"}]})


def test_role_llm_adapter_outputs_validate():
    llm = ProviderRoleLLM(CompleteProvider())
    spec = validate_spec(llm.plan("a todo app", {"role": "requirements"}))
    arch = validate_architecture(llm.plan("a todo app", {"role": "architect", "spec": spec}))
    files = validate_files(llm.plan("a todo app", {"role": "engineer", "spec": spec, "architecture": arch,
                                                   "revision": 1, "failure": "boom"}),
                           [f["path"] for f in arch["files"]])
    assert len(files) == 2


def test_role_llm_refuses_unknown_role_non_json_and_fake_provider():
    llm = ProviderRoleLLM(CompleteProvider())
    with pytest.raises(ProviderError):
        llm.plan("g", {"role": "root"})
    bad = CompleteProvider()
    bad.complete = lambda s, u: "not json"
    with pytest.raises(ProviderError):
        ProviderRoleLLM(bad).plan("g", {"role": "requirements"})
    with pytest.raises(ProviderError):
        ProviderRoleLLM(FakeProvider())


def test_claude_and_ollama_providers_expose_complete():
    from jarvis_platform.planner.providers import ClaudeProvider, OllamaProvider
    assert callable(ClaudeProvider.complete) and callable(OllamaProvider.complete)