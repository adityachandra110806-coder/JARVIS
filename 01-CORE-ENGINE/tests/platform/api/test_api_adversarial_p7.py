"""P7 integration adversarial pass: API auth / halt / autonomy / approvals / static, and the
ToolDispatcher tier floor + unknown action."""
import json
import os
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from core.audit_log import AuditLog
from core.autonomy import AutonomyDial, AutonomyLevel
from core.safety import KillSwitch
from jarvis_platform.api import ApiContext, make_server
from jarvis_platform.api.server import ApiServer
from jarvis_platform.bus import InMemoryBus
from jarvis_platform.tools.dispatcher import ToolDispatcher, ToolRefused

TOK = "k" * 43


def _rt(tmp_path, b6_binding, level=AutonomyLevel.APPROVE_TO_ACT):
    b6_binding(tmp_path / "s.db", tmp_path / "halt" / "HALT")  # TEST-ONLY emulated B6 binding; no-op without B6
    rt = SimpleNamespace(
        kill_switch=KillSwitch(str(tmp_path / "s.db"), str(tmp_path / "halt" / "HALT")),
        autonomy=AutonomyDial(str(tmp_path / "a.db")),
        audit=AuditLog(str(tmp_path / "au.db")))
    rt.autonomy.set_level(level, "t", operator=True)
    return rt


def _serve(ctx):
    srv = make_server(ctx, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def call(base, method, path, body=None, token=TOK, raw=None):
    h = {}
    if token is not None:
        h["X-Jarvis-Token"] = token
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(base + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


@pytest.fixture
def api(tmp_path, b6_binding):
    rt = _rt(tmp_path, b6_binding)
    static = tmp_path / "phone"
    static.mkdir()
    (static / "index.html").write_text("<p>ok</p>")
    ctx = ApiContext(rt=rt, token=TOK, bus=InMemoryBus(), static_dir=str(static))
    srv, base = _serve(ctx)
    yield SimpleNamespace(rt=rt, base=base, ctx=ctx)
    srv.shutdown()
    srv.server_close()


@pytest.mark.parametrize("weak", ["", "short", None])
def test_weak_or_empty_configured_token_fails_closed(tmp_path, weak, b6_binding):
    # BUG (fixed): ctx.token == "" let a request with NO token header through (compare_digest("", "")).
    ctx = ApiContext(rt=_rt(tmp_path, b6_binding), token=weak, bus=InMemoryBus())
    srv, base = _serve(ctx)
    try:
        assert call(base, "GET", "/api/state", token=None)[0] == 401
        assert call(base, "GET", "/api/state", token="")[0] == 401
        assert call(base, "POST", "/api/halt", token=weak if isinstance(weak, str) else None)[0] == 401
        assert ctx.rt.kill_switch.status().halted is False
    finally:
        srv.shutdown()
        srv.server_close()


def test_token_prefix_or_case_variant_rejected(api):
    assert call(api.base, "GET", "/api/state", token=TOK[:-1])[0] == 401
    assert call(api.base, "GET", "/api/state", token=TOK + "k")[0] == 401
    assert call(api.base, "GET", "/api/state", token=TOK.upper())[0] == 401


def test_unauthenticated_halt_and_autonomy_have_no_effect(api):
    assert call(api.base, "POST", "/api/halt", token=None)[0] == 401
    assert api.rt.kill_switch.status().halted is False
    assert call(api.base, "POST", "/api/autonomy", {"level": "OBSERVE"}, token=None)[0] == 401
    assert api.rt.autonomy.current() is AutonomyLevel.APPROVE_TO_ACT


def test_halt_works_even_with_malformed_body(api):
    assert call(api.base, "POST", "/api/halt", raw=b"{not json")[0] == 200
    assert api.rt.kill_switch.status().halted is True


@pytest.mark.parametrize("level", ["ACT_AND_REPORT", "act_and_report", " ACT_AND_REPORT ", 3, "3", None,
                                   ["ACT_AND_REPORT"], "APPROVE_TO_ACT\x00"])
def test_autonomy_raise_variants_never_raise(api, level):
    code, _ = call(api.base, "POST", "/api/autonomy", {"level": level})
    assert code in (400, 403)
    assert api.rt.autonomy.current() is AutonomyLevel.APPROVE_TO_ACT


def test_autonomy_same_level_and_lower_ok_raise_after_lower_refused(api):
    assert call(api.base, "POST", "/api/autonomy", {"level": "APPROVE_TO_ACT"})[0] == 200
    assert call(api.base, "POST", "/api/autonomy", {"level": "PROPOSE"})[0] == 200
    assert call(api.base, "POST", "/api/autonomy", {"level": "APPROVE_TO_ACT"})[0] == 403
    assert api.rt.autonomy.current() is AutonomyLevel.PROPOSE


def test_autonomy_while_halted_can_still_lower(api):
    api.rt.kill_switch.trip("t")
    assert call(api.base, "POST", "/api/autonomy", {"level": "OBSERVE"})[0] == 200
    assert call(api.base, "POST", "/api/autonomy", {"level": "PROPOSE"})[0] == 403


def test_no_approval_path_without_broker_and_bad_ids(api):
    assert call(api.base, "POST", "/api/approvals/abc", {"decision": "approve"})[0] == 409
    assert call(api.base, "POST", "/api/approvals/..%2F..", {"decision": "approve"})[0] == 404
    assert call(api.base, "GET", "/api/approvals")[1] == {"approvals": [], "broker": False}


def test_approval_forward_never_receives_unauthenticated_requests(tmp_path, b6_binding):
    seen = []
    ctx = ApiContext(rt=_rt(tmp_path, b6_binding), token=TOK, bus=InMemoryBus(),
                     approvals_forward=lambda cid, body: seen.append(cid) or {"ok": True})
    srv, base = _serve(ctx)
    try:
        assert call(base, "POST", "/api/approvals/c1", {"decision": "approve"}, token=None)[0] == 401
        assert seen == []
    finally:
        srv.shutdown()
        srv.server_close()


def test_oversized_body_refused(api):
    """JV-MNT-1206: the exact result. The server answers an over-limit Content-Length with
    400 {"error": "message required"} and closes, WITHOUT reading the body. The client sends the
    headers only (an unread body would let the OS reset the connection before the reply is read)
    and announces a body that would be a VALID chat message: if the size limit were gone, the
    server would wait for it (timeout) or answer 503 "executive unavailable", never this 400."""
    import socket
    from jarvis_platform.api import server as S
    msg = b'{"message": "hello"' + b" " * (S.MAX_BODY + 10) + b"}"
    host, port = api.base.rsplit("/", 1)[1].split(":")
    with socket.create_connection((host, int(port)), timeout=5) as s:
        s.sendall(b"POST /api/chat HTTP/1.1\r\nHost: " + host.encode() + b"\r\n"
                  b"X-Jarvis-Token: " + TOK.encode() + b"\r\nContent-Type: application/json\r\n"
                  b"Content-Length: " + str(len(msg)).encode() + b"\r\nConnection: close\r\n\r\n")
        reply = b""
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            reply += chunk
    head, _, body = reply.partition(b"\r\n\r\n")
    assert head.split(b"\r\n")[0].split(b" ", 1)[1] == b"400 Bad Request", reply[:300]
    assert json.loads(body) == {"error": "message required"}
    assert api.rt.kill_switch.status().halted is False


def test_static_traversal_and_other_drive_are_404(api):
    with urllib.request.urlopen(api.base + "/phone/", timeout=5) as r:
        assert r.status == 200
    for p in ("/phone/../../etc/passwd", "/phone/..%2F..%2Fsecret", "/phone/C:/Windows/win.ini",
              "/phone/Z:/x", "/phone//etc/passwd"):
        try:
            with urllib.request.urlopen(api.base + p, timeout=5) as r:
                code = r.status
        except urllib.error.HTTPError as e:
            code = e.code
        assert code == 404, p


def test_windows_port_hijack_guard():
    assert ApiServer.allow_reuse_address is (os.name != "nt")


# ------------------------------------------------------------------- dispatcher
def _disp(calls):
    def run(args):
        calls.append(args)
        return {"ok": True}
    return ToolDispatcher([
        {"action": "p7_read", "tier": 0, "scopes": [], "run": run, "description": "r"},
        {"action": "p7_danger", "tier": 2, "scopes": [], "run": run, "description": "d"}])


@pytest.mark.parametrize("step", [
    {"action": "p7_unknown"}, {"action": None}, {"action": 5}, {"action": ["p7_read"]}, {},
    {"action": "P7_READ"}, {"action": "p7_read "}, "p7_read", None])
def test_unknown_or_malformed_action_refused(step):
    calls = []
    with pytest.raises(ToolRefused):
        _disp(calls)(step)
    assert calls == []


@pytest.mark.parametrize("tier", [0, 1])
def test_tier_floor_refuses_understated_tier(tier):
    calls = []
    with pytest.raises(ToolRefused):
        _disp(calls)({"action": "p7_danger", "risk_tier": tier})
    assert calls == []


def test_tier_floor_allows_equal_or_higher_and_args_must_be_dict():
    calls = []
    d = _disp(calls)
    assert d({"action": "p7_danger", "risk_tier": 2})["ok"]
    assert d({"action": "p7_danger", "risk_tier": 3})["ok"]
    with pytest.raises(ToolRefused):
        d({"action": "p7_read", "args": ["x"]})
    with pytest.raises(ToolRefused):
        d.recovery("restart", "nginx")


def test_code_write_parses_only_and_refuses_bad_source(tmp_path):
    from jarvis_platform.tools import code
    from jarvis_platform.tools._common import ToolError
    marker = tmp_path / "ran"
    src = f"open({str(marker)!r}, 'w').write('x')\n"
    assert code.write({"source": src})["ok"]
    assert not marker.exists()                      # parse only, never executed
    for bad in ("def (:", "x = 1\x00", "(" * 200000):
        with pytest.raises(ToolError):
            code.write({"source": bad})


def test_tool_cannot_mutate_callers_args():
    calls = []
    d = _disp(calls)
    args = {"a": 1}
    d({"action": "p7_read", "args": args})
    calls[0]["a"] = 2
    assert args == {"a": 1}
