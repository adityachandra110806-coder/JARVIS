"""Audit 2026-12-10 fixes (P3 issue 1, P6 issues 1/3/4/6): the API never runs a mission without the
strict preflight; a halt keeps the API up; approval verbs go to the socket that serves them; a
failed broker LIST is reported, not shown as an empty list.

"Real preflight" below means core.bootstrap.Runtime.preflight() UNPATCHED. On a developer host
(Windows, or Linux without root-owned governance files) it reports blockers, which is the case
the bypass let through. A passing preflight cannot be produced on such a host, so those tests
patch Runtime.preflight to return no blockers (SIMULATED pass) and say so."""
import json
import os
import threading
import time
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from jarvis_platform import __main__ as M
from jarvis_platform.api import server as S
from jarvis_platform.daemon import MissionQueue, QState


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
    return SimpleNamespace(tmp=tmp_path, data=data)


def serve(ctx):
    srv = S.make_server(ctx, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def call(base, token, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
    req = urllib.request.Request(base + path, data=data, method=method, headers={"X-Jarvis-Token": token})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def audit_rows(rt):
    return rt.audit.conn.execute("SELECT phase, actor, decision, reason FROM audit_log ORDER BY seq").fetchall()


# ------------------------------------------------------------ standalone `api` (the bypass)
def test_standalone_api_runs_real_preflight_and_refuses_chat_on_this_host(env):
    d, ctx, refusal = S.standalone_context()          # real Runtime.preflight, nothing patched
    assert refusal and refusal.startswith("preflight blockers: ")
    assert d.mission_refusal().startswith("preflight refused: ")
    srv, base = serve(ctx)
    try:
        code, b = call(base, ctx.token, "POST", "/api/chat", {"message": "run the checks"})
        assert code == 503 and b["error"].startswith("missions unavailable: preflight refused: ")
        # a plain question is refused too: the route can start missions, so it is closed as a whole
        assert call(base, ctx.token, "POST", "/api/chat", {"message": "hello there?"})[0] == 503
        assert d.engine.store.list() == []            # no mission was created, the planner never ran
        code, st = call(base, ctx.token, "GET", "/api/state")
        assert code == 200 and st["daemon"] == "refused" and st["preflight_blockers"]
        assert st["missions_blocked"].startswith("preflight refused: ")
        assert call(base, ctx.token, "GET", "/api/audit?limit=5")[0] == 200
        assert call(base, ctx.token, "POST", "/api/halt")[0] == 200      # halt always works
        assert call(base, ctx.token, "GET", "/api/state")[1]["halted"] is True
    finally:
        srv.shutdown()
        srv.server_close()
    rows = audit_rows(d.rt)
    assert any(r[0] == "authorization" and r[1] == "daemon" and r[2] == "deny"
               and r[3].startswith("daemon.refused: preflight blockers: ") for r in rows)
    assert not os.path.exists(os.path.join(str(env.data), "daemon_state.json"))


def test_standalone_api_allows_chat_only_after_preflight_passes(env, monkeypatch):
    # SIMULATED pass: the kernel preflight is patched to report no blockers.
    monkeypatch.setattr("core.bootstrap.Runtime.preflight", lambda self: {"blockers": []})
    # A daemon in another process owns this queue: its RUNNING item must not be touched.
    q = MissionQueue(os.path.join(str(env.data), "platform_queue.db"))
    q.enqueue("owned by the real daemon")
    q.claim_next()
    d, ctx, refusal = S.standalone_context()
    assert refusal is None and d.mission_refusal() is None
    assert d.queue.counts()[QState.RUNNING.value] == 1          # no crash recovery from the api process
    assert not os.path.exists(os.path.join(str(env.data), "daemon_state.json"))
    srv, base = serve(ctx)
    try:
        code, b = call(base, ctx.token, "POST", "/api/chat", {"message": "hello there?"})
        assert code == 200 and "reply" in b
        st = call(base, ctx.token, "GET", "/api/state")[1]
        assert st["daemon"] == "api-only" and st["missions_blocked"] is None
        # halt -> chat refused, and it stays refused for the life of the process
        assert call(base, ctx.token, "POST", "/api/halt")[0] == 200
        code, b = call(base, ctx.token, "POST", "/api/chat", {"message": "hello there?"})
        assert code == 503 and "halted" in b["error"]
    finally:
        srv.shutdown()
        srv.server_close()
    assert any(r[2] == "allow" and r[3].startswith("daemon.api_authorized") for r in audit_rows(d.rt))


def test_standalone_api_refuses_when_already_halted(env, monkeypatch):
    monkeypatch.setattr("core.bootstrap.Runtime.preflight", lambda self: {"blockers": []})
    open(os.environ["JARVIS_HALT_FILE"], "w").close()
    q = MissionQueue(os.path.join(str(env.data), "platform_queue.db"))
    q.enqueue("owned by the real daemon")
    q.claim_next()
    d, ctx, refusal = S.standalone_context()
    assert refusal and "halted" in refusal and d.mission_refusal().startswith("halted")
    assert d.queue.counts()[QState.RUNNING.value] == 1     # the api process never edits queue rows


def test_halt_seen_once_stays_refused_until_restart(env, monkeypatch):
    monkeypatch.setattr("core.bootstrap.Runtime.preflight", lambda self: {"blockers": []})
    d, ctx, _ = S.standalone_context()
    answers = iter(["halted by kill switch; operator action required", None, None])
    d.mission_refusal = lambda: next(answers)
    assert ctx.mission_gate().startswith("halted by kill switch")
    assert ctx.mission_gate().startswith("halted earlier in this process")   # halt cleared: still no
    assert ctx.mission_gate().startswith("halted earlier in this process")


def test_mission_gate_error_fails_closed(env):
    d, ctx, _ = S.standalone_context()
    ctx.mission_gate = lambda: (_ for _ in ()).throw(RuntimeError("x"))
    srv, base = serve(ctx)
    try:
        code, b = call(base, ctx.token, "POST", "/api/chat", {"message": "hello there?"})
        assert code == 503 and "mission gate failed" in b["error"]
    finally:
        srv.shutdown()
        srv.server_close()


# ------------------------------------------------------------ `daemon --api`
def test_daemon_api_window_before_preflight_is_closed(env):
    d = M.build_daemon()
    srv = S.start_api_in_daemon(d, host="127.0.0.1", port=0)     # API is up BEFORE d.start()
    base, tok = f"http://127.0.0.1:{srv.server_address[1]}", srv.ctx.token
    try:
        code, b = call(base, tok, "POST", "/api/chat", {"message": "run the checks"})
        assert code == 503 and "strict preflight has not passed" in b["error"]
        assert d.engine.store.list() == []
        d._preflight = lambda: {"blockers": []}                  # SIMULATED pass (in-process DI hook)
        d.start()
        assert call(base, tok, "POST", "/api/chat", {"message": "hello there?"})[0] == 200
    finally:
        srv.shutdown()
        srv.server_close()


def test_halt_in_daemon_api_mode_keeps_api_serving_and_runs_nothing(env):
    d = M.build_daemon()
    d._preflight = lambda: {"blockers": []}                      # SIMULATED pass
    d.poll_interval = 0.02
    srv = S.start_api_in_daemon(d, host="127.0.0.1", port=0)
    base, tok = f"http://127.0.0.1:{srv.server_address[1]}", srv.ctx.token
    t = threading.Thread(target=lambda: d.run(install_signals=False, hold_on_halt=True), daemon=True)
    t.start()
    try:
        for _ in range(200):
            if call(base, tok, "GET", "/api/state")[1]["daemon"] == "running":
                break
            time.sleep(0.02)
        assert call(base, tok, "POST", "/api/halt")[0] == 200
        for _ in range(200):
            st = call(base, tok, "GET", "/api/state")[1]
            if st["daemon"] == "halted":
                break
            time.sleep(0.02)
        assert st["daemon"] == "halted" and st["halted"] is True and "halted" in st["missions_blocked"]
        qid = d.queue.enqueue("must not run while halted")
        ticks = d.state.ticks
        for _ in range(200):
            if d.state.ticks >= ticks + 5:
                break
            time.sleep(0.02)
        assert t.is_alive()                                       # the loop idles, the API is still up
        assert d.queue.get(qid).state is QState.QUEUED and d.engine.store.list() == []
        assert call(base, tok, "POST", "/api/chat", {"message": "run the checks"})[0] == 503
        assert call(base, tok, "GET", "/api/audit?limit=5")[0] == 200
    finally:
        d.request_stop()
        t.join(5)
        srv.shutdown()
        srv.server_close()
    assert not t.is_alive() and d.state.phase == "halted"
    reasons = [r[3] for r in audit_rows(d.rt)]
    assert any(x.startswith("daemon.started") for x in reasons)
    assert any(x.startswith("daemon.halted") for x in reasons)
    assert any(x.startswith("daemon.stopped") for x in reasons)


def test_main_daemon_api_holds_on_halt_and_plain_daemon_does_not(env, monkeypatch):
    seen = []

    class D:
        def run(self, **kw):
            seen.append(kw)
    fake_srv = SimpleNamespace(shutdown=lambda: None, server_close=lambda: None)
    monkeypatch.setattr(M, "build_daemon", lambda: D())
    monkeypatch.setattr(S, "start_api_in_daemon", lambda d: fake_srv)
    assert M.main(["daemon", "--api"]) == 0 and M.main(["daemon"]) == 0
    assert seen == [{"hold_on_halt": True}, {"hold_on_halt": False}]


# ------------------------------------------------------------ approval broker routing
def _broker(tmp_path):
    """Two BrokerServer front-ends over one store, as deployed: request socket and operator socket.
    The transports call BrokerServer.handle directly (no AF_UNIX needed, so this runs on Windows)."""
    from jarvis_platform.approval.decide import Enrollment
    from jarvis_platform.approval.server import OPERATOR_VERBS, REQUEST_VERBS, BrokerServer
    from jarvis_platform.approval.store import DecisionStore
    st = DecisionStore(str(tmp_path / "b.db"), clock=lambda: 1000.0, boot_id=lambda: "boot1",
                       epoch=lambda: "e1")
    enr = Enrollment({1001: ("op", 1)}, {"op": 1})
    # the API process (uid 1234) is a different account from the broker, so it must be admitted explicitly:
    # since the P5 audit fix the broker admits only its own uid by default (approval/server.py)
    kw = dict(enrollment=enr, halt_present=lambda: False, supported=True, allowed_peer_uids=[1234])
    req = BrokerServer(st, "unused-req", verbs=REQUEST_VERBS, **kw)
    op = BrokerServer(st, "unused-op", verbs=OPERATOR_VERBS, **kw)
    body = {"v": 1, "kind": "route-approval", "gate": "G4", "mission_id": "mis_1", "index": 0,
            "step_id": "s1", "step": {"action": "deploy", "args": {"a": 1}},
            "route_digest": "r" * 16, "approval_content_sha256": "ab" * 32,
            "effective_risk_tier": 3, "reasons": ["tier 3", "needs approval"],
            "dispatch": {"executable": "codex", "model": "m", "sandbox_mode": "ro", "timeout_seconds": 60}}
    cid, _digest = st.propose(body, 1234)
    return (lambda r: (req.handle(r, 1234), 1234)), (lambda r: (op.handle(r, 1234), 1234)), cid


def test_list_goes_to_operator_socket_status_to_request_socket(tmp_path):
    req_tr, op_tr, cid = _broker(tmp_path)
    lst, status = S.make_approval_hooks(req_tr, op_tr)
    items = lst()
    assert len(items) == 1
    it = items[0]
    assert it["id"] == it["challenge_id"] == cid
    assert it["action"] == "deploy" and it["tier"] == 3 and it["mission_id"] == "mis_1"
    assert it["reason"] == "tier 3; needs approval"
    assert status(cid, {})["state"] == "pending"


def test_old_single_socket_wiring_is_reported_not_silently_empty(tmp_path):
    req_tr, op_tr, cid = _broker(tmp_path)
    # The old code sent LIST to the request socket: the broker answers "verb not served here".
    lst, _ = S.make_approval_hooks(req_tr, req_tr)
    with pytest.raises(S.BrokerUnavailable):
        lst()
    _, status = S.make_approval_hooks(op_tr, op_tr)             # and STATUS to the operator socket
    with pytest.raises(S.BrokerUnavailable):
        status(cid, {})
    assert S.make_approval_hooks(None, None) == (None, None)


def test_api_reports_broker_unavailable_instead_of_empty_list(tmp_path, b6_binding):
    from core.audit_log import AuditLog
    from core.autonomy import AutonomyDial
    from core.safety import KillSwitch
    # JV-REL-1201: without the emulated binding this KillSwitch set the process latch for every
    # later test in the process.
    (tmp_path / "halt").mkdir()
    b6_binding(tmp_path / "s.db", tmp_path / "halt" / "HALT")   # TEST-ONLY emulated B6 binding
    req_tr, op_tr, cid = _broker(tmp_path)
    rt = SimpleNamespace(kill_switch=KillSwitch(str(tmp_path / "s.db"), str(tmp_path / "halt" / "HALT")),
                         autonomy=AutonomyDial(str(tmp_path / "a.db")), audit=AuditLog(str(tmp_path / "au.db")))
    bad_list, _ = S.make_approval_hooks(req_tr, req_tr)
    good_list, status = S.make_approval_hooks(req_tr, op_tr)
    ctx = S.ApiContext(rt=rt, token="t" * 43, approvals_list=bad_list, approvals_forward=status)
    srv, base = serve(ctx)
    try:
        code, b = call(base, ctx.token, "GET", "/api/approvals")
        assert code == 200 and b["broker"] is False and b["approvals"] == []
        assert b["error"] == "approval broker unavailable: BrokerUnavailable"
        ctx.approvals_list = good_list
        code, b = call(base, ctx.token, "GET", "/api/approvals")
        assert b["broker"] is True and b["approvals"][0]["action"] == "deploy" and b["approvals"][0]["tier"] == 3
        assert "error" not in b
        code, b = call(base, ctx.token, "POST", f"/api/approvals/{cid}", {"decision": "approve"})
        assert code == 501 and b["state"] == "pending" and b["decision_recorded"] is False
        assert status(cid, {})["state"] == "pending"            # nothing was decided
    finally:
        srv.shutdown()
        srv.server_close()


def test_enrich_pending_ignores_unparseable_text():
    base = {"challenge_id": "chal_" + "0" * 32, "gate": "G4"}
    assert S.enrich_pending(base, None) == dict(base, id=base["challenge_id"])
    out = S.enrich_pending(base, "step: {not json\ngate: G4  tier: x\nreason[0]: nope")
    assert "action" not in out and "tier" not in out and "reason" not in out


def test_default_hooks_read_two_socket_settings(monkeypatch):
    from jarvis_platform.approval import client
    made = []
    monkeypatch.setattr(client, "platform_supported", lambda: True)
    monkeypatch.setattr(client, "UnixTransport", lambda path: made.append(path) or (lambda r: ({"ok": False}, 0)))
    monkeypatch.delenv("JARVIS_APPROVAL_SOCKET", raising=False)
    monkeypatch.delenv("JARVIS_APPROVAL_OPERATOR_SOCKET", raising=False)
    assert S.default_approval_hooks() == (None, None)
    monkeypatch.setenv("JARVIS_APPROVAL_SOCKET", "/run/req.sock")
    lst, status = S.default_approval_hooks()
    assert lst is None and status is not None                    # request socket alone cannot LIST
    monkeypatch.setenv("JARVIS_APPROVAL_OPERATOR_SOCKET", "/run/op.sock")
    lst, status = S.default_approval_hooks()
    assert lst is not None and status is not None
    assert made == ["/run/req.sock", "/run/req.sock", "/run/op.sock"]
