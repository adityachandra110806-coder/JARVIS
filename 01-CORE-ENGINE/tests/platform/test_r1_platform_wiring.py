"""F-093 R1 platform wiring (CONTRACT-B6-R1 r2.3, WP-C platform part).

Every protected-state access in jarvis_platform/ and the two capability harnesses goes through
core.state_client / core.safety_reader in R1 mode; legacy mode is unchanged (the existing platform
tests). Covers C-T16 (intake rows via the writer), C-T17/C-T37 (morning report: AUDIT_VERIFY,
AUDIT_READ_BY_CORRELATION, read-side truncation), C-T18 (API audit view: AUDIT_READ_RECENT with
rows_truncated, never `.conn`), C-T19 (switch_for_environment, no `<data>` db default), C-T31
platform part (R1 required without JARVIS_STATE, or an undetermined mode: refusal everywhere and no
`<data>/jarvis_audit.db`), W9/W10 (sim and capability harnesses legacy-only; R1 ledger factory).

Hermetic (Windows and Linux): a real in-process StateWriter over an emulated protocol-2
enrollment (tests/_r1_support.py); the manifest probe seam of conftest.py (engine root) is redirected
explicitly where a test simulates a protocol-2 host.
"""
import hashlib
import json
import os
from types import SimpleNamespace

import pytest

from core import safety
from core import safety_binding as binding
from core import state_client
from core.state_client import RemoteAuditLog, StateClient, TransportError
from tests._r1_support import DAEMON_UID, STORE_GID, ScriptedTransport, Writer

BIG = 40000      # > the writer's 32768-byte read-side payload budget, < the 131072 write cap


# ------------------------------------------------------------------------ fixtures
@pytest.fixture
def no_latch(monkeypatch):
    """A refused/halted reader latches the process; undo it at teardown (monkeypatch restores)."""
    monkeypatch.setattr(safety, "_LATCH_REASON", None)


@pytest.fixture
def writer(tmp_path, monkeypatch, no_latch):
    w = Writer(tmp_path, monkeypatch)
    yield w
    w.close()


@pytest.fixture
def r1(writer, tmp_path, monkeypatch):
    """R1 mode: JARVIS_STATE set; every StateClient.from_environment() is the in-process writer."""
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("JARVIS_STATE", str(writer.state))
    monkeypatch.setenv("JARVIS_DATA", str(data))
    monkeypatch.delenv("JARVIS_AUDIT_DB", raising=False)
    monkeypatch.setattr(StateClient, "from_environment", classmethod(lambda cls, **kw: writer.client))
    return SimpleNamespace(w=writer, data=data)


@pytest.fixture
def protocol2_no_state(writer, tmp_path, monkeypatch):
    """A simulated protocol-2 host (manifest probe present, load_binding() protocol 2) with
    JARVIS_STATE unset (e.g. `sudo -u jarvis python -m jarvis_platform cancel 7`)."""
    probe = tmp_path / "probe-manifest.json"
    probe.write_text("{}")
    monkeypatch.setattr(state_client, "_is_linux", lambda: True)
    monkeypatch.setattr(state_client, "MANIFEST_PROBE", str(probe))
    monkeypatch.delenv("JARVIS_STATE", raising=False)
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("JARVIS_DATA", str(data))
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    for k in ("JARVIS_AUDIT_DB", "JARVIS_SAFETY_DB"):
        monkeypatch.delenv(k, raising=False)
    # the manifest's own HALT path (an explicit override must equal it; the /etc/jarvis/HALT
    # default is not an absolute path on Windows)
    monkeypatch.setenv("JARVIS_HALT_FILE", str(writer.halt))
    assert state_client.r1_required() is True
    return SimpleNamespace(w=writer, data=data, code=state_client.R1_STATE_MISSING)


@pytest.fixture
def undetermined(protocol2_no_state, monkeypatch):
    """The manifest is present but unreadable: r1_required() raises R1Undetermined."""
    def broken():
        raise binding.BindingError("unreadable manifest (test)")
    monkeypatch.setattr(state_client.binding, "load_binding", broken)
    with pytest.raises(state_client.R1Undetermined):
        state_client.r1_required()
    protocol2_no_state.code = state_client.R1_UNDETERMINED
    return protocol2_no_state


def _stored(w, cid):
    return w.audit.conn.execute(
        "SELECT phase, actor, reason, payload_json FROM audit_log WHERE correlation_id=? ORDER BY seq",
        (cid,)).fetchall()


def _no_local_audit_db(data):
    return not any(os.path.lexists(os.path.join(str(data), "jarvis_audit.db" + s))
                   for s in ("", "-wal", "-shm", ".checkpoint", ".checkpoint.lock"))


# ------------------------------------------------------------------------ C-T16 intake
def test_intake_audit_in_r1_is_the_state_writer(r1):
    from jarvis_platform.daemon import intake
    audit = intake._open_audit(str(r1.data))
    assert isinstance(audit, RemoteAuditLog)
    queue = intake.MissionQueue(intake.prepare_queue_db(str(r1.data)))
    try:
        tid = intake.submit_task(queue, audit, goal="fix it", repo="/r", budget={}, actor="cli:t")
    finally:
        queue.close()
    rows = r1.w.audit.conn.execute(
        "SELECT phase, actor, reason FROM audit_log ORDER BY seq").fetchall()
    assert [r[0] for r in rows] == ["authorization", "authorization"]
    assert all(r[1] == "jarvis-peer:cli:t" for r in rows)
    assert rows[0][2].startswith("task.submit:") and rows[1][2].startswith(f"task.queued: id={tid}")
    assert {(s, v) for s, v, _ in r1.w.transport.sent} == {("state", "AUDIT_RECORD")}
    assert _no_local_audit_db(r1.data)


def test_intake_cancel_cli_in_r1_writes_through_the_writer(r1, capsys):
    from jarvis_platform.daemon import intake
    queue = intake.MissionQueue(intake.prepare_queue_db(str(r1.data)))
    try:
        from tests.platform._provenance import seed
        tid = seed(queue, "queued goal", actor="t")
    finally:
        queue.close()
    assert intake.main(["cancel", str(tid)]) == intake.EXIT_OK
    assert f"task {tid} cancelled" in capsys.readouterr().out
    rows = r1.w.audit.conn.execute("SELECT actor, reason FROM audit_log").fetchall()
    assert rows == [("jarvis-peer:" + intake.cli_actor(), f"task.cancel: id={tid}")]
    assert _no_local_audit_db(r1.data)


# ------------------------------------------------------------------------ C-T19 switches
def test_intake_halt_state_uses_switch_for_environment_with_explicit_overrides_only(
        tmp_path, monkeypatch):
    from core import safety_reader
    from jarvis_platform.daemon import intake
    calls = []

    class Running:
        def status(self):
            return SimpleNamespace(halted=False, detail="")

    def spy(db=None, halt=None):
        calls.append((db, halt))
        return Running()
    monkeypatch.setattr(safety_reader, "switch_for_environment", spy)
    monkeypatch.setenv("JARVIS_DATA", str(tmp_path))
    monkeypatch.delenv("JARVIS_SAFETY_DB", raising=False)
    # an explicit absolute HALT path (the /etc/jarvis/HALT default is not absolute on Windows)
    halt = str(tmp_path / "HALT")
    monkeypatch.setenv("JARVIS_HALT_FILE", halt)
    assert intake.halt_state() == (False, "")
    assert calls == [(None, os.path.abspath(halt))]   # no <data>/jarvis_safety.db default override
    db = str(tmp_path / "s.db")
    monkeypatch.setenv("JARVIS_SAFETY_DB", db)
    intake.halt_state()
    assert calls[-1] == (os.path.abspath(db), os.path.abspath(halt))


def test_computer_default_switch_uses_switch_for_environment_without_data_default(
        tmp_path, monkeypatch):
    from core import safety_reader
    from jarvis_platform.tools import computer as C
    calls = []

    def spy(db=None, halt=None):
        calls.append((db, halt))
        return SimpleNamespace(status=lambda: SimpleNamespace(halted=False, detail=""))
    monkeypatch.setattr(safety_reader, "switch_for_environment", spy)
    monkeypatch.setattr(C, "_DEFAULT_KS", None)
    monkeypatch.setattr(C, "_KS", None)
    monkeypatch.setenv("JARVIS_DATA", str(tmp_path))
    monkeypatch.delenv("JARVIS_SAFETY_DB", raising=False)
    monkeypatch.delenv("JARVIS_HALT_FILE", raising=False)
    C.check_halt("test")
    assert calls == [(None, None)]


def test_legacy_switch_for_environment_is_still_the_kill_switch(monkeypatch):
    from core.safety_reader import switch_for_environment
    assert type(switch_for_environment(None, None)) is safety.KillSwitch


# ------------------------------------------------------------------------ C-T18 API audit
class _FakeHandler:
    def __init__(self, rt):
        self.ctx = SimpleNamespace(rt=rt)
        self.sent = []

    def _send(self, code, obj):
        self.sent.append((code, obj))

    def _audit(self, limit):          # the legacy SQL path: must never run in R1
        raise AssertionError("legacy .conn audit read used in R1 mode")


def test_api_audit_view_in_r1_reads_recent_with_rows_truncated(writer):
    from jarvis_platform.api import server
    audit = RemoteAuditLog(writer.client, str(writer.paths.audit))
    for i in range(3):
        audit.record_authorization(f"cor_{i}", "allow", f"r{i}", actor="api")
    h = _FakeHandler(SimpleNamespace(audit=audit))
    server._Handler._audit_get(h, 500)
    code, body = h.sent[-1]
    assert code == 200 and body["rows_truncated"] is False and body["limit"] == 200
    assert [r["correlation_id"] for r in body["rows"]] == ["cor_2", "cor_1", "cor_0"]
    assert body["rows"][0]["actor"] == "jarvis-peer:api"
    assert writer.transport.sent[-1][1:] == ("AUDIT_READ_RECENT", {"limit": 200})


def test_api_audit_view_in_r1_passes_the_writer_truncation_flag():
    from jarvis_platform.api import server
    row = {"seq": 1, "correlation_id": "c", "phase": "intent", "actor": "jarvis-peer:x",
           "tool": "t", "decision": None, "reason": None, "risk_tier": None, "recorded_at": 1.0}
    client = StateClient(DAEMON_UID, STORE_GID, transport=ScriptedTransport(
        lambda verb, args: {"rows": [row], "rows_truncated": True}))
    h = _FakeHandler(SimpleNamespace(audit=RemoteAuditLog(client, "x")))
    server._Handler._audit_get(h, 7)
    assert h.sent == [(200, {"rows": [row], "rows_truncated": True, "limit": 7})]


def test_api_audit_view_in_r1_writer_unreachable_is_503():
    from jarvis_platform.api import server

    def down(verb, args):
        raise TransportError("EOF", "test")
    client = StateClient(DAEMON_UID, STORE_GID, transport=ScriptedTransport(down))
    h = _FakeHandler(SimpleNamespace(audit=RemoteAuditLog(client, "x")))
    server._Handler._audit_get(h, 5)
    assert h.sent == [(503, {"error": "audit log unavailable: EOF"})]


def test_api_audit_view_legacy_path_unchanged():
    from jarvis_platform.api import server

    class Legacy(_FakeHandler):
        def _audit(self, limit):
            return [{"seq": limit}]
    h = Legacy(SimpleNamespace(audit=object()))
    server._Handler._audit_get(h, 9)
    assert h.sent == [(200, {"rows": [{"seq": 9}]})]


# ------------------------------------------------------------------------ C-T17 / C-T37 morning
def _rec(cids, rows, chain, cut=()):
    steps = [{"idx": i, "step_id": f"s{i}", "seq": i + 1, "status": "dispatched", "returncode": 0,
              "correlation_id": cid, "reason": "", "gates": None,
              "evidence": {"action": "t_echo", "risk_tier": 1}}
             for i, cid in enumerate(cids)]
    ev = {"mission": {"state": "done", "reason": "", "goal": "g", "created_at": 1.0,
                      "updated_at": 2.0, "retries": 0, "plan": {"steps": []}},
          "mission_id": "mis_1", "mission_ids": ["mis_1"], "steps": steps, "diff": None,
          "queue": None}
    return {"task_id": "T-1", "ev": ev, "chain": chain, "audit": rows, "audit_available": True,
            "audit_rows_truncated": list(cut), "objections": {"known": False, "why": "none"},
            "usage": {"known": False, "why": "none"},
            "paths": {"missions_db": "m.db", "audit_db": "a.db"}}


def test_morning_report_in_r1_reads_through_the_writer_with_read_side_truncation(writer):
    from jarvis_platform.report import morning as M
    audit = RemoteAuditLog(writer.client, str(writer.paths.audit))
    big = {"blob": "x" * BIG}
    audit.record_intent("cor_big", "executor", "t_echo", big)
    audit.record_authorization("cor_big", "allow", "ok", risk_tier=1)
    audit.record_outcome("cor_big", result={"ok": True})
    audit.record_intent("cor_small", "executor", "t_echo", {"a": 1})
    audit.record_outcome("cor_small", result={"ok": True})
    stored_before = _stored(writer, "cor_big")

    chain = M._chain(audit)
    assert chain == {"status": "INTACT", "reason": ""}
    cut = []
    rows = M._audit_rows(audit, ["cor_big", "cor_small", "cor_none"], cut)
    assert cut == []
    big_intent = rows["cor_big"][0]
    stored_payload = stored_before[0][3]
    encoded = stored_payload.encode("utf-8")
    assert big_intent["payload_truncated"] == {
        "payload_truncated": True, "bytes": len(encoded),
        "sha256": hashlib.sha256(encoded).hexdigest()}
    assert json.loads(big_intent["payload_json"]) == big_intent["payload_truncated"]
    assert [r["phase"] for r in rows["cor_big"]] == ["intent", "authorization", "outcome"]
    assert json.loads(rows["cor_small"][0]["payload_json"]) == json.loads(
        _stored(writer, "cor_small")[0][3])
    assert rows["cor_none"] == []
    assert _stored(writer, "cor_big") == stored_before        # stored rows never modified
    verbs = [v for _, v, _ in writer.transport.sent]
    assert verbs.count("AUDIT_VERIFY") == 1
    assert [a for _, v, a in writer.transport.sent if v == "AUDIT_READ_BY_CORRELATION"] == [
        {"ids": ["cor_big"]}, {"ids": ["cor_small"]}, {"ids": ["cor_none"]}]

    text = M.render_records(_rec(["cor_big", "cor_small"], rows, chain))
    assert text.splitlines()[0] == "**VERIFIED** AUDIT CHAIN: INTACT | FINAL MISSION STATE: DONE"
    assert "payload is shown truncated by the state writer's reply budget" in text
    assert f"`{len(encoded)}` bytes stored" in text
    assert "RECORD INCONSISTENCY" not in text


def test_morning_report_in_r1_rows_truncated_is_shown_and_not_cross_checked():
    from jarvis_platform.report import morning as M

    def handler(verb, args):
        if verb == "AUDIT_VERIFY":
            return {"intact": True, "rows": 1}
        cid = args["ids"][0]
        return {"rows": {cid: [{"seq": 1, "phase": "intent", "actor": "jarvis-peer:e",
                                "tool": "t_echo", "decision": None, "reason": None,
                                "risk_tier": None, "payload_json": "{}"}]},
                "rows_truncated": True}
    audit = RemoteAuditLog(StateClient(DAEMON_UID, STORE_GID,
                                       transport=ScriptedTransport(handler)), "a.db")
    cut = []
    rows = M._audit_rows(audit, ["cor_1"], cut)
    assert cut == ["cor_1"] and len(rows["cor_1"]) == 1
    rec = _rec(["cor_1"], rows, M._chain(audit), cut)
    assert M.cross_checks(rec) == []          # no OUTCOME row, but no pairing is guessed
    text = M.render_records(rec)
    assert "were cut from the state writer's reply" in text
    assert "could not all be read" in text


def test_morning_report_chain_unavailable_when_the_writer_is_down():
    from jarvis_platform.report import morning as M

    def down(verb, args):
        raise TransportError("TIMEOUT", "test")
    audit = RemoteAuditLog(StateClient(DAEMON_UID, STORE_GID, transport=ScriptedTransport(down)),
                           "a.db")
    assert M._chain(audit) == {"status": "UNAVAILABLE",
                               "reason": "state writer unavailable: TIMEOUT"}
    assert M._audit_rows(audit, ["c"], []) == {}


def test_morning_report_in_r1_failed_read_is_not_recorded_never_no_row():
    """REVIEW-C2 L-4: an AUDIT_READ_BY_CORRELATION that raises (writer outage) is shown as NOT
    RECORDED plus an Unresolved line, never as the verified "the audit log has no row for it",
    and is excluded from cross_checks."""
    from jarvis_platform.report import morning as M

    def handler(verb, args):
        if verb == "AUDIT_VERIFY":
            return {"intact": True, "rows": 2}
        cid = args["ids"][0]
        if cid == "cor_down":
            raise TransportError("TIMEOUT", "test")
        return {"rows": {cid: []}, "rows_truncated": False}
    audit = RemoteAuditLog(StateClient(DAEMON_UID, STORE_GID,
                                       transport=ScriptedTransport(handler)), "a.db")
    cut, unreadable = [], []
    rows = M._audit_rows(audit, ["cor_down", "cor_none"], cut, unreadable)
    assert cut == [] and unreadable == ["cor_down"]
    assert "cor_down" not in rows and rows["cor_none"] == []
    rec = _rec(["cor_down", "cor_none"], rows, M._chain(audit))
    rec["audit_rows_unreadable"] = unreadable
    checks = M.cross_checks(rec)
    assert not any("cor_down" in c for c in checks)            # excluded
    assert any("cor_none" in c for c in checks)                # a real empty read still is checked
    text = M.render_records(rec)
    lines = text.splitlines()
    down = [ln for ln in lines if "cor_down" in ln]
    assert not any("has no row for it" in ln for ln in down)
    assert any(ln.startswith(f"- {M.NOT_RECORDED}") and "could not be read from the state writer"
               in ln for ln in down)
    assert any("could not be read from the state writer; they were not cross-checked" in ln
               for ln in down)
    assert any("cor_none" in ln and "has no row for it" in ln for ln in lines)


def test_morning_open_audit_in_r1_is_remote_and_creates_no_file(r1):
    from jarvis_platform.report import morning as M
    paths = M.Sources().resolved()
    audit, opened = M._open_audit(M.Sources(), paths)
    assert isinstance(audit, RemoteAuditLog) and opened is True
    assert paths["audit_db"] == os.path.join(str(r1.w.state), "jarvis_audit.db")
    assert _no_local_audit_db(r1.data)


# ------------------------------------------------------------------------ C-T31 refusals
@pytest.mark.parametrize("mode", ["protocol2_no_state", "undetermined"])
def test_refusals_without_r1_state(mode, request, capsys, monkeypatch, tmp_path):
    env = request.getfixturevalue(mode)
    from jarvis_platform import __main__ as main_mod
    from jarvis_platform.daemon import intake
    from jarvis_platform.report import morning as M
    from jarvis_platform.tools import computer as C
    import core.bootstrap as bootstrap

    def no_runtime(*a, **k):
        raise AssertionError("Runtime constructed despite the R1 refusal")
    monkeypatch.setattr(bootstrap, "Runtime", no_runtime)

    # intake: halt check reads halted; cancel refuses (audit unavailable), nothing changes
    halted, why = intake.halt_state()
    assert halted is True and why
    from core.safety_reader import SafetyReader, switch_for_environment
    assert type(switch_for_environment(None, None)) is SafetyReader     # never a KillSwitch
    queue = intake.MissionQueue(intake.prepare_queue_db(str(env.data)))
    try:
        from tests.platform._provenance import seed
        tid = seed(queue, "queued", actor="t")
    finally:
        queue.close()
    assert intake.main(["cancel", str(tid)]) == intake.EXIT_FAILED
    assert "audit log not available" in capsys.readouterr().out
    queue = intake.MissionQueue(intake.prepare_queue_db(str(env.data)))
    try:
        assert queue.get(tid).state is intake.QState.QUEUED
    finally:
        queue.close()
    with pytest.raises((state_client.R1StateMissing, state_client.R1Undetermined)):
        intake._open_audit(str(env.data))

    # morning report refuses
    with pytest.raises((state_client.R1StateMissing, state_client.R1Undetermined)):
        M.render("T-1", sources=M.Sources(data_dir=str(env.data)), save=False)
    assert M.main(["T-1", "--data-dir", str(env.data)]) == M.EXIT_CONFIG
    assert capsys.readouterr().out.startswith("refused: ")

    # daemon / api build refuses before any Runtime
    assert main_mod.r1_refusal().startswith(env.code)
    with pytest.raises(main_mod.R1Refused):
        main_mod.build_daemon()
    for cmd in ("once", "daemon", "api"):
        assert main_mod.main([cmd]) == main_mod.EXIT_CONFIG
        out = capsys.readouterr().out
        assert out.startswith("refused: " + env.code)

    # computer control reads halted
    monkeypatch.setattr(C, "_DEFAULT_KS", None)
    monkeypatch.setattr(C, "_KS", None)
    with pytest.raises(C.Halted):
        C.check_halt("test")

    assert _no_local_audit_db(env.data)


@pytest.mark.parametrize("mode", ["protocol2_no_state", "undetermined", "r1"])
def test_sim_and_capability_harnesses_refuse_in_r1(mode, request, tmp_path):
    request.getfixturevalue(mode)
    from capabilities import demo_harness
    from capabilities import memory_documents_integration_harness as mdh
    from jarvis_platform.sim import harness

    with pytest.raises(harness.SimRefusedInR1, match=harness.SIM_LEGACY_ONLY):
        harness.refuse_in_r1()
    base = tmp_path / "sim"
    base.mkdir()
    with pytest.raises(harness.SimRefusedInR1):
        with harness.Sim(str(base)):
            pass
    root = tmp_path / "demo"
    with pytest.raises(demo_harness.HarnessRefusedInR1, match=demo_harness.HARNESS_LEGACY_ONLY):
        from tests import _demo_runtime   # JV-ARCH-2261: the builder is test support
        _demo_runtime.build_throwaway_runtime(str(root))
    assert not root.exists()
    with pytest.raises(demo_harness.HarnessRefusedInR1):
        mdh.run_development_integration_harness(str(root))
    assert not root.exists()
    with pytest.raises(demo_harness.HarnessRefusedInR1):
        demo_harness.run_project(SimpleNamespace(autonomy=None, audit=None), [])


def test_capability_harness_refuses_an_r1_runtime_even_in_legacy_process():
    from capabilities import demo_harness
    for rt in (SimpleNamespace(state_client=object()), SimpleNamespace(state="/srv/jarvis/state")):
        with pytest.raises(demo_harness.HarnessRefusedInR1, match="runtime is in R1"):
            demo_harness.run_project(rt, [])
    demo_harness.refuse_in_r1("legacy", SimpleNamespace(state_client=None, state=None))


# ------------------------------------------------------------------------ W10 ledger
def test_runner_ledger_uses_the_runtime_factory_and_never_a_local_ledger_in_r1(monkeypatch):
    from jarvis_platform import __main__ as main_mod
    import core.idempotency as idem
    sentinel = object()
    assert main_mod.runner_ledger(SimpleNamespace(ledger_factory=lambda: sentinel)) is sentinel

    def no_local(*a, **k):
        raise AssertionError("local IdempotencyLedger opened for an R1 runtime")
    monkeypatch.setattr(idem, "IdempotencyLedger", no_local)
    for rt in (SimpleNamespace(state_client=object(), state=None, data="d"),
               SimpleNamespace(state_client=None, state="/srv/jarvis/state", data="d")):
        with pytest.raises(main_mod.R1Refused):
            main_mod.runner_ledger(rt)


def test_runner_ledger_legacy_is_the_local_ledger(tmp_path):
    from jarvis_platform import __main__ as main_mod
    from core.idempotency import IdempotencyLedger
    from core.mission_runner import ledger_path
    rt = SimpleNamespace(data=str(tmp_path))
    led = main_mod.runner_ledger(rt)
    try:
        assert isinstance(led, IdempotencyLedger) and os.path.isfile(ledger_path(rt))
    finally:
        led.close()


# ------------------------------------------------------------------------ approved repos
def test_approved_repos_protect_the_state_directory(tmp_path, monkeypatch):
    from jarvis_platform.workspace import approved_repos as AR
    state = tmp_path / "state"
    (state / "inner").mkdir(parents=True)
    env = {"JARVIS_HOME": str(tmp_path / "home"), "JARVIS_STATE": str(state)}
    labels = dict(AR.protected_locations(env))
    assert "JARVIS_STATE" in labels
    assert AR.deny_reason(str(state / "inner"), env)
