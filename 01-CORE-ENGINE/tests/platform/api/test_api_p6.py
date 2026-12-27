import json
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from core.audit_log import AuditLog
from core.autonomy import AutonomyDial, AutonomyLevel
from core.safety import KillSwitch
from jarvis_platform.api import ApiContext, load_or_create_token, make_server
from jarvis_platform.bus import Envelope, InMemoryBus, new_correlation_id

TOK = "t" * 43


class FakeExec:
    def __init__(self):
        self.seen = []

    def handle(self, m):
        self.seen.append(m)
        return SimpleNamespace(text="ok:" + m, mission_id="M1")


@pytest.fixture
def api(tmp_path, b6_binding):
    b6_binding(tmp_path / "s.db", tmp_path / "halt" / "HALT")  # TEST-ONLY emulated B6 binding; no-op without B6
    rt = SimpleNamespace(
        kill_switch=KillSwitch(str(tmp_path / "s.db"), str(tmp_path / "halt" / "HALT")),
        autonomy=AutonomyDial(str(tmp_path / "a.db")),
        audit=AuditLog(str(tmp_path / "au.db")))
    rt.autonomy.set_level(AutonomyLevel.APPROVE_TO_ACT, "t", operator=True)
    ctx = ApiContext(rt=rt, token=TOK, executive=FakeExec(), bus=InMemoryBus())
    srv = make_server(ctx, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    yield SimpleNamespace(ctx=ctx, rt=rt, base=base)
    srv.shutdown()
    srv.server_close()


def call(api, method, path, body=None, token=TOK, headers=None):
    h = dict(headers or {})
    if token:
        h["X-Jarvis-Token"] = token
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(api.base + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read() or b"{}"), r.headers
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}"), e.headers


def test_401_without_or_wrong_token(api):
    assert call(api, "GET", "/api/state", token=None)[0] == 401
    assert call(api, "GET", "/api/state", token="x")[0] == 401
    assert call(api, "GET", "/api/state")[0] == 200


def test_halt_trips_killswitch_no_unhalt(api):
    assert api.rt.kill_switch.status().halted is False
    assert call(api, "POST", "/api/halt")[0] == 200
    assert api.rt.kill_switch.status().halted is True
    assert call(api, "GET", "/api/state")[1]["halted"] is True
    assert call(api, "POST", "/api/unhalt")[0] == 404


def test_raise_is_403_lower_ok(api):
    assert call(api, "POST", "/api/autonomy", {"level": "ACT_AND_REPORT"})[0] == 403
    assert api.rt.autonomy.current() is AutonomyLevel.APPROVE_TO_ACT
    code, b, _ = call(api, "POST", "/api/autonomy", {"level": "OBSERVE"})
    assert code == 200 and b["level"] == "OBSERVE"
    assert call(api, "GET", "/api/autonomy")[1]["level"] == "OBSERVE"


def test_approvals_409_without_broker(api):
    code, b, _ = call(api, "POST", "/api/approvals/chal_x", {})
    assert code == 409 and b == {"error": "broker required"}
    assert call(api, "GET", "/api/approvals")[1]["approvals"] == []


def test_approval_post_with_broker_is_honest_501_never_fake_success(api):
    # Was: any broker reply came back as HTTP 200, so the UI's Approve/Deny looked like it worked
    # while {decision} was dropped. The broker has no decision verb (F-102 pending).
    seen = []
    api.ctx.approvals_forward = lambda cid, body: seen.append((cid, body)) or {"ok": True, "state": "pending"}
    for decision in ("approve", "deny"):
        code, b, _ = call(api, "POST", "/api/approvals/chal_x", {"decision": decision})
        assert code == 501
        assert "not supported yet (F-102 pending)" in b["error"]
        assert b["decision_recorded"] is False and b["state"] == "pending" and b["challenge_id"] == "chal_x"
    assert seen == [("chal_x", {}), ("chal_x", {})]   # the decision never reaches the broker hook
    api.ctx.approvals_forward = lambda cid, body: (_ for _ in ()).throw(OSError("socket gone"))
    code, b, _ = call(api, "POST", "/api/approvals/chal_x", {"decision": "approve"})
    assert code == 501 and "state" not in b


def test_chat_goes_through_executive(api):
    code, b, _ = call(api, "POST", "/api/chat", {"message": "build it"})
    assert code == 200 and b == {"reply": "ok:build it", "mission_id": "M1"}
    assert api.ctx.executive.seen == ["build it"]
    assert call(api, "POST", "/api/chat", {})[0] == 400


def test_audit_read(api):
    api.rt.audit.record_intent("c1", actor="x", tool="t", payload={})
    rows = call(api, "GET", "/api/audit?limit=5")[1]["rows"]
    assert rows and rows[0]["correlation_id"] == "c1"


def test_cors(api):
    _, _, h = call(api, "GET", "/api/state", headers={"Origin": "tauri://localhost"})
    assert h["Access-Control-Allow-Origin"] == "tauri://localhost"
    _, _, h = call(api, "GET", "/api/state", headers={"Origin": "https://evil.example"})
    assert h.get("Access-Control-Allow-Origin") is None
    req = urllib.request.Request(api.base + "/api/state", method="OPTIONS",
                                 headers={"Origin": "http://localhost:5173"})
    with urllib.request.urlopen(req, timeout=5) as r:
        assert r.status == 204
        assert r.headers["Access-Control-Allow-Origin"] == "http://localhost:5173"


def test_sse_delivers_bus_event(api):
    req = urllib.request.Request(api.base + "/api/events", headers={"X-Jarvis-Token": TOK})
    with urllib.request.urlopen(req, timeout=5) as r:
        assert r.readline().startswith(b": connected")
        r.readline()
        api.ctx.bus.publish(Envelope(type="mission.created", source="t",
                                     correlation_id=new_correlation_id(), payload={"a": 1}))
        lines = [r.readline().decode() for _ in range(2)]
    assert lines[0].strip() == "event: mission.created"
    assert json.loads(lines[1][len("data: "):])["data"] == {"a": 1}


def test_sse_requires_token(api):
    assert call(api, "GET", "/api/events", token=None)[0] == 401


def test_token_file_created_once(tmp_path):
    t1 = load_or_create_token(str(tmp_path))
    assert len(t1) >= 32 and load_or_create_token(str(tmp_path)) == t1
