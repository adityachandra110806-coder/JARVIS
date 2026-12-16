"""WP-C: R1 runtime wiring (CONTRACT-B6-R1 section 6 WP-C, core/ parts).

Hermetic (W) unless marked: an emulated protocol-2 store seen from the reader
role, a real StateWriter (audit/autonomy/ledger verbs) behind an in-process
transport, and scripted SAFETY_STATUS / SWEEP_PASS replies.
Covers C-T2..C-T7, C-T12 (L), C-T13, C-T14, C-T15, C-T20, C-T21, C-T22 (L),
C-T25, C-T28, C-T29 (runtime), C-T30, C-T31 (runtime), C-T34 (MissionRunner),
C-T35, C-T36. C-T1 is the unchanged legacy suites.
"""

import os
import socket
import sqlite3
import stat
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

import core.bootstrap as bootstrap
import core.route_entrypoint as route
from core import safety, safety_binding as binding
from core import state_client as sc
from core import state_protocol as sp
from core.audit_log import AuditLog
from core.autonomy import AutonomyDial, AutonomyLevel
from core.bootstrap import Runtime, StateConfigurationError
from core.identity import EntityType, new_id
from core.idempotency import IdempotencyLedger, LeaseOutcome, payload_hash
from core.mission_runner import MissionRunner, StepStatus, ledger_path
from core.safety import KillSwitch
from core.safety_reader import SafetyReader
from security.protected_state_registry import (
    OBJECTION_STORE, OBJECTIONS_SUBDIR, RUNTIME_ARTIFACTS, RUNTIME_STORE, SOURCE_ARTIFACTS,
    Classification, audit_checkpoint_paths, resolve_runtime_protected_paths,
    source_protected_relative_paths,
)
from security.scope_guard import FORBIDDEN_RELATIVE, ScopeGuard
from tests._cp0708_service_worker import setup_enrollment, setup_reader
from tests._r1_support import (
    DAEMON_UID, STORE_GID, InProcessTransport, Writer, status_result,
)
from tests.cp13_test_support import TestExecutableBinding


class HybridTransport:
    """SAFETY_STATUS (and optionally other verbs) scripted; everything else to
    the real in-process writer. ``fail`` maps verb -> TransportError code."""

    def __init__(self, writer_transport, bound):
        self.inner = writer_transport
        self.bound = bound
        self.status = {}
        self.scripted = {}
        self.fail = {}
        self.sent = []

    def exchange(self, socket_name, raw, timeout):
        rid, verb, args = sp.decode_request(raw)
        self.sent.append((socket_name, verb, args))
        if verb in self.fail:
            raise sc.TransportError(self.fail[verb])
        if verb == "SAFETY_STATUS":
            return sp.encode_reply(rid, True, status_result(args["nonce"], self.bound,
                                                            **self.status), None)
        if verb in self.scripted:
            return sp.encode_reply(rid, True, self.scripted[verb](args), None)
        return self.inner.exchange(socket_name, raw, timeout)

    def verbs(self):
        return [v for _, v, _ in self.sent]


@pytest.fixture
def r1(tmp_path, monkeypatch):
    db, halt = setup_reader(tmp_path / "safety" / "jarvis_safety.db", tmp_path / "etc" / "HALT",
                            monkeypatch)
    app = tmp_path / "app"
    (app / "core").mkdir(parents=True)
    (app / "core" / "safety.py").write_text("# governance stand-in\n")
    workspace = app / "workspace"
    workspace.mkdir()
    data, state = tmp_path / "data", tmp_path / "state"
    data.mkdir()
    state.mkdir()
    for name in ("JARVIS_AUDIT_DB", "JARVIS_AUTONOMY_DB", "JARVIS_SAFETY_DB"):
        monkeypatch.delenv(name, raising=False)
    # the emulated anchor's HALT (the manifest value; the default /etc/jarvis/HALT
    # is not an absolute path on Windows)
    monkeypatch.setenv("JARVIS_HALT_FILE", str(halt))
    for name, value in (("JARVIS_HOME", tmp_path), ("JARVIS_APP", app),
                        ("JARVIS_WORKSPACE", workspace), ("JARVIS_DATA", data),
                        ("JARVIS_STATE", state)):
        monkeypatch.setenv(name, str(value))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    monkeypatch.setenv("JARVIS_CODEX_BIN", bootstrap.CODEX_DISABLED_VALUE)
    monkeypatch.setenv("JARVIS_SYSTEMCTL_BIN", str(tmp_path / "fake_systemctl"))
    monkeypatch.setattr("core.bootstrap.ExecutableBinding", TestExecutableBinding)
    monkeypatch.setattr(bootstrap, "_read_ptrace_scope", lambda: "1")
    w = Writer(tmp_path / "writer", monkeypatch, enroll=False)
    hybrid = HybridTransport(w.transport, binding.load_binding())
    client = sc.StateClient(DAEMON_UID, STORE_GID, transport=hybrid)
    monkeypatch.setattr(sc.StateClient, "from_environment", classmethod(lambda cls: client))
    env = SimpleNamespace(tmp=tmp_path, app=app, workspace=workspace, data=data, state=state,
                          db=db, halt=halt, writer=w, transport=hybrid, client=client)
    yield env
    w.close()


def nominal(rt, monkeypatch):
    monkeypatch.setattr(rt.kill_switch, "enforcement_report",
                        lambda: {"os_enforced": True, "verdict": "ENFORCED"})
    monkeypatch.setattr(rt.scope_guard, "enforcement_report",
                        lambda: {"os_enforced": True, "verdict": "ENFORCED"})
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    return rt


def fake_go(rt):
    rt.preflight = lambda **kw: {"go": True, "checks": {}, "blockers": []}
    return rt


# ------------------------------------------------------------ C-T30 / C-T28
def test_c_t30_green_r1_fixture_only_halt_blocks(r1, monkeypatch):
    rt = nominal(Runtime(), monkeypatch)
    assert rt.state == str(r1.state) and rt.state_client is r1.client
    assert isinstance(rt.kill_switch, SafetyReader)
    assert rt.audit.db_path == str(r1.state / "jarvis_audit.db")
    assert rt.autonomy.db_path == str(r1.state / "jarvis_autonomy.db")
    assert rt.kill_switch.db_path == str(r1.db)
    assert rt.kill_switch.halt_file == str(binding.ANCHOR / binding.HALT)
    report = rt.preflight()
    assert report["blockers"] == [] and report["go"] is True
    assert report["checks"]["state_paths_absolute"] is True
    r1.halt.write_bytes(b"")
    safety._LATCH_REASON = None
    report = nominal(Runtime(), monkeypatch).preflight()
    assert report["checks"]["state_paths_absolute"] is True
    # exactly one blocker, the HALT (the construction-time status already
    # latched the same text, so the detail repeats it as KillSwitch does)
    halt_detail = f"halt file present: {binding.ANCHOR / binding.HALT}"
    # REVIEW-C2 L-3 / contract r2.5 3.6 (F-ALIGN-8): the exact doubled form
    # that A17/A20 assert, not a set of the "; "-split parts.
    assert report["blockers"] == [f"kill switch halted: {halt_detail}; {halt_detail}"]


def test_c_t28_r1_runtime_constructs_no_local_store(r1, monkeypatch):
    def forbid(name):
        def boom(*a, **k):
            raise AssertionError(f"R1 constructed {name} locally")
        return boom

    for cls in (AuditLog, AutonomyDial, IdempotencyLedger, KillSwitch):
        monkeypatch.setattr(cls, "__init__", forbid(cls.__name__))
    rt = nominal(Runtime(), monkeypatch)
    rt.preflight()
    ledger = rt.ledger_factory()
    assert isinstance(ledger, sc.RemoteIdempotencyLedger)
    MissionRunner(rt, new_id(EntityType.MISSION), lambda step: "ok")


def test_c_t29_runtime_never_touches_store(r1, monkeypatch):
    store = str(r1.db.parent)
    current_pin = binding.pin_directory

    def pin_spy(path, **policy):
        assert str(path) != store
        return current_pin(path, **policy)

    def forbid(name):
        def boom(*a, **k):
            raise AssertionError(name)
        return boom

    monkeypatch.setattr(binding, "pin_directory", pin_spy)
    for owner, name in ((binding.SafetyBinding, "store"), (binding.SafetyBinding, "read_witness"),
                        (binding.SafetyBinding, "db_inventory"), (KillSwitch, "status"),
                        (KillSwitch, "binding_report"), (KillSwitch, "trip"),
                        (KillSwitch, "enforcement_report")):
        monkeypatch.setattr(owner, name, forbid(name))
    monkeypatch.setattr(safety, "_read_db", forbid("_read_db"))
    rt = Runtime()
    rt.preflight()
    rt.kill_switch.status()


# ------------------------------------------------------------ C-T2 / C-T3
def test_c_t2_c_t3_registry_and_safety_paths_under_state(r1, monkeypatch):
    captured = {}
    real = bootstrap.ScopeGuard

    def capture(**kw):
        captured.update(kw)
        return real(**kw)

    monkeypatch.setattr(bootstrap, "ScopeGuard", capture)
    rt = Runtime()
    state, data = str(r1.state), str(r1.data)
    objections = os.path.join(data, OBJECTIONS_SUBDIR)
    protected = [a for a in RUNTIME_ARTIFACTS
                 if a.classification is Classification.PROTECTED and a.resolve is not None]
    assert {a.store for a in protected} == {RUNTIME_STORE, OBJECTION_STORE}
    runtime_store = [a.resolve(state) for a in protected if a.store == RUNTIME_STORE]
    objection_store = [a.resolve(data) for a in protected if a.store == OBJECTION_STORE]
    resolved = resolve_runtime_protected_paths(data, state_dir=state)
    assert sorted(resolved) == sorted(runtime_store + objection_store)
    assert len(resolved) == len(protected)
    assert all(os.path.dirname(p) == state for p in runtime_store)
    # F-002 Track 2B (w1 item 14): the objection store stays where the
    # canonical opener puts it, JARVIS_DATA/objections, in R1 mode too.
    assert len(objection_store) == 10
    assert all(os.path.dirname(p) == objections for p in objection_store)
    forbidden = captured["forbidden_absolute"]
    assert set(objection_store) <= set(forbidden)
    assert not any(os.path.join(state, OBJECTIONS_SUBDIR) in p for p in forbidden)
    assert not any(p.startswith(data + os.sep) for p in forbidden
                   if not p.startswith(objections + os.sep))
    legacy_names = sorted(os.path.basename(p) for p in (
        os.path.join(data, "jarvis_audit.db"), os.path.join(data, "jarvis_autonomy.db"),
        *audit_checkpoint_paths(os.path.join(data, "jarvis_audit.db")),
        *resolve_runtime_protected_paths(data)))
    assert sorted(os.path.basename(p) for p in forbidden) == legacy_names
    safety_paths = [str(p) for p in captured["safety_paths"]]
    for suffix in ("", ".witness", "-wal", "-shm", "-journal"):
        assert os.path.join(state, "jarvis_safety.db" + suffix) in safety_paths
        assert os.path.join(data, "jarvis_safety.db" + suffix) not in safety_paths
    assert rt.scope_guard is not None


@pytest.mark.xfail(strict=True, reason=(
    "fix1215 C2 (COUNCIL-fix1215-w1-RULING item 14, F-002 Track 2B): the objection "
    "store is PROTECTED and lives in JARVIS_DATA/objections in R1 mode too, so R1 "
    "ScopeGuard now forbids paths under JARVIS_DATA; old pin retired"))
def test_c_t2_old_pin_nothing_forbidden_under_data(r1, monkeypatch):
    captured = {}
    real = bootstrap.ScopeGuard

    def capture(**kw):
        captured.update(kw)
        return real(**kw)

    monkeypatch.setattr(bootstrap, "ScopeGuard", capture)
    Runtime()
    data = str(r1.data)
    assert not any(p.startswith(data + os.sep) for p in captured["forbidden_absolute"])


# --------------------------------------------------------------- C-T4/C-T5
@pytest.mark.parametrize("value,code", [
    ("", "STATE_BLANK"), ("   ", "STATE_BLANK"), (":memory:", "STATE_MEMORY_OR_URI"),
    ("file:x", "STATE_MEMORY_OR_URI"), ("relative/state", "STATE_NOT_ABSOLUTE"),
    (" /abs", "STATE_NOT_ABSOLUTE"),
])
def test_c_t4_state_value_refused(r1, monkeypatch, value, code):
    monkeypatch.setenv("JARVIS_STATE", value)
    with pytest.raises(StateConfigurationError) as err:
        Runtime()
    assert err.value.code == code


def test_c_t4_state_nul_refused():
    with pytest.raises(StateConfigurationError) as err:
        bootstrap._resolve_state_path("JARVIS_STATE", "/srv/a\x00b", "STATE")
    assert err.value.code == "STATE_NOT_ABSOLUTE"


@pytest.mark.parametrize("case,code", [
    ("state_is_data", "STATE_OVERLAPS_DATA"), ("state_in_data", "STATE_OVERLAPS_DATA"),
    ("data_in_state", "STATE_OVERLAPS_DATA"), ("state_in_workspace", "STATE_OVERLAPS_WORKSPACE"),
    ("state_in_app", "STATE_OVERLAPS_APP"), ("audit_outside", "STATE_STORE_OUTSIDE"),
    ("autonomy_outside", "STATE_STORE_OUTSIDE"),
])
def test_c_t5_layout_guard(r1, monkeypatch, case, code):
    built = []
    monkeypatch.setattr(sc.StateClient, "from_environment",
                        classmethod(lambda cls: built.append(1)))
    if case == "state_is_data":
        monkeypatch.setenv("JARVIS_STATE", str(r1.data))
    elif case == "state_in_data":
        monkeypatch.setenv("JARVIS_STATE", str(r1.data / "s"))
    elif case == "data_in_state":
        monkeypatch.setenv("JARVIS_DATA", str(r1.state / "d"))
    elif case == "state_in_workspace":
        monkeypatch.setenv("JARVIS_STATE", str(r1.workspace / "s"))
    elif case == "state_in_app":
        monkeypatch.setenv("JARVIS_STATE", str(r1.app / "s"))
    elif case == "audit_outside":
        monkeypatch.setenv("JARVIS_AUDIT_DB", str(r1.data / "jarvis_audit.db"))
    else:
        monkeypatch.setenv("JARVIS_AUTONOMY_DB", str(r1.tmp / "jarvis_autonomy.db"))
    with pytest.raises(StateConfigurationError) as err:
        Runtime()
    assert err.value.code == code
    assert built == []                                   # before any resource
    assert not (r1.data / "jarvis_audit.db").exists()


# --------------------------------------------------------------- C-T6/C-T7
@pytest.mark.parametrize("code", ["CONNECT", "TIMEOUT", "PEER", "SOCKET_PATH"])
def test_c_t6_writer_unreachable_blocks(r1, monkeypatch, code):
    r1.transport.fail["PING"] = code
    rt = Runtime()
    assert rt._store_blocker == f"state writer unavailable: {code}"
    assert rt.audit is None and rt.autonomy is None
    assert safety.process_latch_reason() == rt._store_blocker
    report = rt.preflight()
    assert report["go"] is False


def test_c_t7_protocol_one_manifest_blocks(tmp_path, monkeypatch, r1):
    setup_enrollment(tmp_path / "p1" / "jarvis_safety.db", binding.ANCHOR / binding.HALT,
                     monkeypatch, protocol=1)
    rt = Runtime()
    assert rt._store_blocker == "R1 mode requires safety manifest protocol 2"
    assert rt.preflight()["go"] is False


# ------------------------------------------------------- C-T31 (runtime)
def test_c_t31_protocol_two_without_state_refused(r1, monkeypatch):
    monkeypatch.delenv("JARVIS_STATE")
    monkeypatch.setattr(sc, "_is_linux", lambda: True)
    monkeypatch.setattr(sc, "MANIFEST_PROBE", str(binding.ANCHOR / binding.MANIFEST))
    with pytest.raises(StateConfigurationError) as err:
        Runtime()
    assert err.value.code == "R1_STATE_MISSING"
    assert not (r1.data / "jarvis_audit.db").exists()
    assert list(r1.data.iterdir()) == []

    def unreadable():
        raise PermissionError("denied")

    monkeypatch.setattr(sc.binding, "load_binding", unreadable)
    with pytest.raises(StateConfigurationError) as err:
        Runtime()
    assert err.value.code == "R1_UNDETERMINED"
    assert list(r1.data.iterdir()) == []


def test_c_t31_seam_opt_in_only(r1, monkeypatch):
    """Without JARVIS_STATE and with the conftest seam in place, a protocol-2
    anchor does not select R1 unless the test opts into the probe."""
    monkeypatch.delenv("JARVIS_STATE")
    monkeypatch.setattr(sc, "_is_linux", lambda: True)
    assert sc.r1_required() is False


# ----------------------------------------------------------- C-T21 / C-T35
@pytest.mark.parametrize("suffix", ["", ".witness", "-wal", "-shm", "-journal"])
def test_c_t21_legacy_safety_artifact_blocks(r1, monkeypatch, suffix):
    path = r1.data / ("jarvis_safety.db" + suffix)
    path.write_bytes(b"")
    report = nominal(Runtime(), monkeypatch).preflight()
    assert f"legacy safety artifact present: {path}" in report["blockers"]
    assert report["go"] is False


def test_c_t21_dangling_symlink_counts(r1, monkeypatch):
    link = r1.data / "jarvis_safety.db"
    try:
        os.symlink(str(r1.tmp / "nowhere"), str(link))
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation not permitted on this host")
    report = nominal(Runtime(), monkeypatch).preflight()
    assert f"legacy safety artifact present: {link}" in report["blockers"]


def test_c_t21_legacy_mode_has_no_such_blocker():
    legacy = SimpleNamespace(state=None)
    assert Runtime._r1_blockers(legacy) == []


@pytest.mark.parametrize("value,blocked", [
    ("0", True), ("missing", True), ("garbage", True), ("", True), ("1", False), ("3", False),
])
def test_c_t35_ptrace_gate(r1, monkeypatch, value, blocked):
    monkeypatch.setattr(bootstrap, "_read_ptrace_scope", lambda: value)
    report = nominal(Runtime(), monkeypatch).preflight()
    expected = f"ptrace restriction missing: kernel.yama.ptrace_scope={value}"
    assert (expected in report["blockers"]) is blocked


def test_c_t35_ptrace_reader_values(tmp_path, monkeypatch):
    path = tmp_path / "ptrace_scope"
    monkeypatch.setattr(bootstrap, "PTRACE_SCOPE_PATH", str(path))
    assert bootstrap._read_ptrace_scope() == "missing"
    path.write_text("2\n")
    assert bootstrap._read_ptrace_scope() == "2"
    path.write_text("")
    assert bootstrap._read_ptrace_scope() == "empty"


# ------------------------------------------------------------------ C-T25
def test_c_t25_ledger_path():
    assert ledger_path(SimpleNamespace(data="/d", state="/s")) == os.path.join("/s",
                                                                              "jarvis_intent.db")
    assert ledger_path(SimpleNamespace(data="/d", state=None)) == os.path.join("/d",
                                                                              "jarvis_intent.db")
    assert ledger_path(SimpleNamespace(data="/d")) == os.path.join("/d", "jarvis_intent.db")


# REVIEW-C2 L-2: an R1 runtime (state set) without a ledger_factory never opens
# a local ledger; it is refused like jarvis_platform.__main__.runner_ledger.
def _forbid_local_ledger(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("local IdempotencyLedger opened for an R1 runtime")
    monkeypatch.setattr(IdempotencyLedger, "__init__", boom)


def test_l2_mission_runner_refuses_local_ledger_without_factory_in_r1(monkeypatch):
    _forbid_local_ledger(monkeypatch)
    with pytest.raises(sp.StateWriterRefused) as err:
        MissionRunner(SimpleNamespace(state="/s", data="/d"), new_id(EntityType.MISSION),
                      lambda s: "ok")
    assert err.value.code == "R1_LEDGER_FACTORY_MISSING"


def test_l2_mission_runner_legacy_fallback_unchanged(tmp_path):
    for rt in (SimpleNamespace(data=str(tmp_path)), SimpleNamespace(state=None, data=str(tmp_path)),
               SimpleNamespace(state="", data=str(tmp_path))):
        runner = MissionRunner(rt, new_id(EntityType.MISSION), lambda s: "ok")
        assert isinstance(runner.ledger, IdempotencyLedger)
        close = getattr(runner.ledger, "close", None)
        if close is not None:
            close()


def test_l2_route_refuses_local_ledger_without_factory_in_r1(monkeypatch):
    _forbid_local_ledger(monkeypatch)
    built = []
    monkeypatch.setattr(route, "build_dispatcher", lambda *a, **k: built.append("dispatcher"))
    monkeypatch.setattr(route, "MissionRunner", lambda *a, **k: built.append("runner"))
    rt = SimpleNamespace(state="/s", data="/d",
                         preflight=lambda **kw: {"go": True, "checks": {}, "blockers": []})
    payload = {"mission_id": new_id(EntityType.MISSION), "index": 0, "total_steps": 1,
               "step": step(step_id="s1")}
    with pytest.raises(sp.StateWriterRefused) as err:
        route.run_one_step(payload, rt)
    assert err.value.code == "R1_LEDGER_FACTORY_MISSING"
    assert built == []


# ------------------------------------------------------ MissionRunner in R1
def _act(r1):
    r1.writer.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="owner-side test",
                                 operator=True)


def writer_rows(r1, cid=None):
    with sqlite3.connect(r1.writer.paths.audit) as conn:
        sql = "SELECT correlation_id, phase, actor, decision, payload_json FROM audit_log"
        return conn.execute(sql + " ORDER BY seq").fetchall()


def step(**kw):
    s = {"action": "read_file", "risk_tier": 1, "description": "a step",
         "side_effect_free": True}
    s.update(kw)
    return s


def test_c_t13_uncertain_intent_dispatches_nothing(r1, monkeypatch):
    _act(r1)
    rt = Runtime()
    calls = []
    r1.writer.transport.drop.add("AUDIT_RECORD")
    runner = MissionRunner(rt, new_id(EntityType.MISSION), lambda s: calls.append(s) or "ok")
    try:
        outcome = runner.run_step(step())
    except Exception:  # noqa: BLE001 - refusal by exception is also a refusal
        outcome = None
    assert calls == []
    if outcome is not None:
        assert outcome.status is not StepStatus.DISPATCHED


def test_c_t12_hermetic_mission_step_rows_written_by_writer(r1):
    _act(r1)
    rt = Runtime()
    calls = []
    runner = MissionRunner(rt, new_id(EntityType.MISSION), lambda s: calls.append(s) or "done")
    outcome = runner.run_step(step())
    assert outcome.status is StepStatus.DISPATCHED and len(calls) == 1
    phases = [r[1] for r in writer_rows(r1)]
    assert "intent" in phases and "outcome" in phases
    assert all(r[2].startswith("jarvis-peer:") for r in writer_rows(r1))
    with sqlite3.connect(r1.writer.paths.ledger) as conn:
        assert conn.execute("SELECT count(*) FROM execution_intent").fetchone()[0] == 1
    assert not os.path.exists(os.path.join(rt.state, "jarvis_intent.db"))
    assert not os.path.exists(os.path.join(rt.state, "jarvis_audit.db"))
    assert rt.audit.verify_chain()["intact"] is True


@pytest.mark.parametrize("size,oversize", [(sp.VALUE_CAP, False), (sp.VALUE_CAP + 1, True)])
def test_c_t34_through_mission_runner(r1, size, oversize):
    import hashlib
    import json
    _act(r1)
    rt = Runtime()
    result = {"x": "a" * (size - 8)}
    assert len(sp.value_bytes(result)) == size
    runner = MissionRunner(rt, new_id(EntityType.MISSION), lambda s: result)
    outcome = runner.run_step(step())
    assert outcome.status is StepStatus.DISPATCHED
    out_rows = [r for r in writer_rows(r1) if r[1] == "outcome"]
    assert len(out_rows) == 1
    stored = json.loads(out_rows[0][4])["result"]
    if oversize:
        assert out_rows[0][2].startswith("jarvis-peer-oversize:")
        assert stored == {"oversize_result": True, "bytes": size,
                          "sha256": hashlib.sha256(sp.value_bytes(result)).hexdigest()}
    else:
        assert out_rows[0][2].startswith("jarvis-peer:") and stored == result
    assert out_rows[0][3] == "ok"
    with sqlite3.connect(r1.writer.paths.ledger) as conn:
        state_, result_hash = conn.execute(
            "SELECT state, result_hash FROM execution_intent").fetchone()
    assert state_ == "completed" and result_hash == payload_hash(result)
    assert rt.audit.verify_chain()["intact"] is True


# --------------------------------------------------------- C-T14 / C-T15
def test_c_t14_recovery_step_refused_in_r1(r1, monkeypatch):
    rt = fake_go(Runtime())
    touched = []
    monkeypatch.setattr(route, "build_recovery_authorizer", lambda rt: touched.append("auth"))
    monkeypatch.setattr(route, "build_guard_provider", lambda rt: touched.append("guard"))
    monkeypatch.setattr(route, "MissionRunner", lambda *a, **k: touched.append("runner"))
    rt.ledger_factory = lambda: touched.append("ledger")
    payload = {"mission_id": new_id(EntityType.MISSION), "index": 0, "total_steps": 1,
               "step": {"step_id": "s1", "action": "restart", "service": "demo",
                        "risk_tier": 2}}
    result = route.run_one_step(payload, rt)
    assert result["refused"] == "RECOVERY_NOT_AVAILABLE_IN_R1"
    assert result["dispatched"] is False and touched == []
    assert sorted(os.listdir(r1.state)) == []


def test_c_t14_order_after_mission_id_validation(r1):
    rt = fake_go(Runtime())
    payload = {"mission_id": "not-a-valid-id", "index": 0,
               "step": {"step_id": "s1", "action": "restart", "service": "demo"}}
    with pytest.raises(Exception) as err:
        route.run_one_step(payload, rt)
    assert "RECOVERY_NOT_AVAILABLE_IN_R1" not in str(err.value)


def test_c_t15_f108_refused_in_r1(r1, monkeypatch):
    from core import f108_supervision
    rt = fake_go(Runtime())
    payload = {"mission_id": new_id(EntityType.MISSION), "index": 0,
               "step": {"step_id": "s1", "action": "hello"},
               "dispatcher": {"timeout_seconds": 10.0}}
    result = f108_supervision.supervise(payload, rt)
    assert result["code"] == "F108_NOT_AVAILABLE_IN_R1"
    assert result["dispatched"] is False
    assert sorted(os.listdir(r1.state)) == [] and sorted(os.listdir(r1.data)) == []


def test_c_t15_f108_refusal_order_pinned(r1):
    """Contract 5.2 (F-ALIGN-7): preflight -> F-105 -> F108_NOT_AVAILABLE_IN_R1 ->
    F108_CODEX_DISABLED. The fixture runs Codex-disabled mode, so R1 wins over
    the disabled refusal; an F-105 override still wins over R1."""
    from core import f108_supervision
    assert os.environ.get("JARVIS_CODEX_BIN") == bootstrap.CODEX_DISABLED_VALUE
    rt = Runtime()
    rt.preflight = lambda **kw: {"go": False, "blockers": ["halted"]}
    base = {"mission_id": new_id(EntityType.MISSION), "index": 0,
            "step": {"step_id": "s1", "action": "hello"}, "dispatcher": {"timeout_seconds": 10.0}}
    first = f108_supervision.supervise(dict(base), rt)
    assert first["dispatched"] is False and "code" not in first        # preflight first
    fake_go(rt)
    override = dict(base, dispatcher={"timeout_seconds": 10.0, "codex_bin": "/x/codex"})
    result = f108_supervision.supervise(override, rt)
    assert result["error"]["code"] == "EXECUTABLE_OVERRIDE_FORBIDDEN"   # F-105 second
    assert f108_supervision.supervise(dict(base), rt)["code"] == "F108_NOT_AVAILABLE_IN_R1"
    service = dict(base, step={"step_id": "s1", "action": "restart", "service": "demo"})
    assert f108_supervision.supervise(service, rt)["code"] == "F108_NOT_AVAILABLE_IN_R1"


# ------------------------------------------------------------------ C-T20
def test_c_t20_sweep_r1(r1, monkeypatch):
    from core import reconciliation_sweep as sweep
    rt = Runtime()
    rt.preflight = lambda **kw: {"go": False, "blockers": ["x"]}
    assert sweep.run_one_sweep(rt) == {"preflight": {"go": False, "blockers": ["x"]},
                                       "swept": False}
    assert "SWEEP_PASS" not in r1.transport.verbs()
    roles = []
    rt.preflight = lambda **kw: roles.append(kw) or {"go": True, "blockers": []}
    r1.transport.scripted["SWEEP_PASS"] = lambda args: {
        "swept": True, "results": {}, "persistent_failures": [], "heartbeat_at": 12.5,
        "refused": None}
    result = sweep.run_one_sweep(rt)
    assert roles == [{"role": "reconciliation_sweep"}]
    sent = [a for _, v, a in r1.transport.sent if v == "SWEEP_PASS"]
    assert len(sent) == 1 and sent[0]["role"] == "reconciliation_sweep"
    assert sent[0]["preflight_go"] is True and len(sent[0]["report_sha256"]) == 64
    assert result["swept"] is True and result["heartbeat_at"] == 12.5
    r1.transport.fail["SWEEP_PASS"] = "TIMEOUT"
    result = sweep.run_one_sweep(rt)
    assert result["swept"] is False and result["refused"] == "STATE_WRITER:TIMEOUT"
    assert sorted(os.listdir(r1.state)) == []


# ------------------------------------------------------------------ C-T36
def test_c_t36_exec_verify_lockstep_and_advisory(tmp_path):
    assert "security/exec_verify.py" in FORBIDDEN_RELATIVE
    assert "security/exec_verify.py" in source_protected_relative_paths()
    for rel in ("core/state_protocol.py", "core/state_writer.py", "core/state_client.py",
                "core/safety_reader.py"):
        assert rel in FORBIDDEN_RELATIVE and rel in source_protected_relative_paths()
    app = tmp_path / "app"
    (app / "security").mkdir(parents=True)
    target = app / "security" / "exec_verify.py"
    target.write_text("# stand-in\n")
    report = ScopeGuard(repo_root=str(app)).enforcement_report()
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("root can write any file; Layer 1 verdict is not meaningful as root")
    assert report["os_enforced"] is False
    assert "exec_verify.py" in str(report)


# ------------------------------------------------------- Linux-only (L)
@pytest.mark.skipif(sys.platform != "linux", reason="C-T22 needs POSIX DAC (Linux)")
def test_c_t22_dac_truth_non_root_proxy(tmp_path, monkeypatch):
    if os.geteuid() == 0:
        pytest.skip("non-root proxy only")
    state = tmp_path / "state"
    state.mkdir()
    files = [state / n for n in ("jarvis_audit.db", "jarvis_autonomy.db")]
    for f in files:
        f.write_bytes(b"")
        f.chmod(0o400)
    state.chmod(0o510)
    try:
        guard = ScopeGuard(repo_root=str(tmp_path / "app"),
                           forbidden_absolute=[str(f) for f in files])
        # F-006 port (COUNCIL-fix1215-w1 item 13; fifth fixture, found by Linux L1, w13 item 4):
        # these files, their 0510 parent and tmp_path belong to the test user, who can chmod or
        # replace them, so the real report is ADVISORY and names the owned file, the owned parent
        # and the writable owned ancestor.
        report = guard.enforcement_report()
        targets = report["writable_governance_targets"]
        assert report["os_enforced"] is False
        real_state = os.path.realpath(state)
        assert f"{os.path.realpath(files[0])} (owned by this process's account — it can make the file writable)" in targets
        assert f"{real_state}/ (parent owned by this process's account — file can be replaced)" in targets
        assert any(t.startswith(f"{os.path.realpath(tmp_path)}/ (ancestor writable") for t in targets), targets
        # C-T22 DAC truth on the file and its parent: ownership and the ancestor walk are taken
        # out (covered in test_f006_port_enforcement_ancestors.py), the mode bits stay real.
        monkeypatch.setattr("security.path_containment.current_euid", lambda: None)
        monkeypatch.setattr("security.path_containment.ancestor_write_exposure", lambda path: [])
        assert guard.enforcement_report()["os_enforced"] is True
        files[0].chmod(0o600)
        report = guard.enforcement_report()
        assert report["os_enforced"] is False and str(files[0]) in str(report)
        files[0].chmod(0o400)
        state.chmod(0o710)
        report = guard.enforcement_report()
        assert report["os_enforced"] is False and str(state) in str(report)
    finally:
        state.chmod(0o700)


@pytest.mark.skipif(sys.platform != "linux" or not hasattr(socket, "SOCK_SEQPACKET"),
                    reason="C-T12 L: real SEQPACKET socketpair with SCM_CREDENTIALS")
def test_c_t12_linux_real_socketpair(r1):
    """The client authenticates kernel-attached credentials of a real peer
    (same uid here: the writer side of the pair runs in a thread)."""
    _act(r1)
    srv, cli = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    for s in (srv, cli):
        s.setsockopt(socket.SOL_SOCKET, sp.SO_PASSCRED, 1)
    stop = threading.Event()

    def serve():
        while not stop.is_set():
            try:
                data, _anc, _flags, _ = srv.recvmsg(sp.REQUEST_CAP + 1,
                                                   socket.CMSG_SPACE(sp.UCRED.size))
            except OSError:
                return
            if not data:
                return
            reply = r1.transport.exchange(sp.STATE, data, 10.0)
            srv.sendmsg([reply])

    class PairTransport:
        def exchange(self, socket_name, raw, timeout):
            if b'"SAFETY_STATUS"' in raw:
                return r1.transport.exchange(socket_name, raw, timeout)
            cli.sendmsg([raw])
            data, anc, flags, _ = cli.recvmsg(sp.REPLY_CAP + 1, socket.CMSG_SPACE(sp.UCRED.size))
            sc.authenticate_reply(anc, flags, os.getuid(), os.getgid())
            return data

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        client = sc.StateClient(os.getuid(), os.getgid(), transport=PairTransport())
        audit = sc.RemoteAuditLog(client)
        audit.record_intent(new_id(EntityType.CORRELATION), actor="pair", tool="t", payload={})
        assert audit.verify_chain()["intact"] is True
    finally:
        stop.set()
        cli.close()
        srv.close()
