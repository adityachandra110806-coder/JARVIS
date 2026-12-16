"""WP-B (CONTRACT-B6-R1 section 3): the state writer, hermetic (W).

Runs on Windows and Linux with the emulated protocol-2 safety store of
tests/_cp0708_service_worker.py (writer/daemon view), real AuditLog,
AutonomyDial and IdempotencyLedger files in a tmp state directory, and
injected peers, status supervisor, clocks and pidfd admission seams.

Covers B-T2, B-T4..B-T15, B-T17, B-T19..B-T21, B-T23, B-T25, B-T27, B-T29,
B-T30 (and the hermetic parts of B-T3, B-T5, B-T11, B-T12, B-T20).
"""

import ast
import hashlib
import inspect
import io
import json
import os
import sqlite3
import subprocess
import sys
import textwrap
import threading
import time
import types
from pathlib import Path

import pytest

from core import safety, safety_binding as binding
from core import state_protocol as sp
from core import state_writer as sw
from core.audit_log import AuditLog
from core.autonomy import AutonomyDial, AutonomyLevel
from core.idempotency import IdempotencyLedger, payload_hash
from tests._cp0708_service_worker import READER_UID, setup_enrollment

ROOT = Path(__file__).resolve().parents[1]
READER_PID = 4242


class FakeSupervisor:
    def __init__(self, verdicts=(True,)):
        self.verdicts = list(verdicts)
        self.calls = 0

    def check(self):
        self.calls += 1
        verdict = self.verdicts.pop(0) if len(self.verdicts) > 1 else self.verdicts[0]
        if isinstance(verdict, BaseException):
            raise verdict
        return verdict


class FakeAdmission:
    def __init__(self, identity=(777, 1), error=None):
        self.identity, self.error, self.calls = identity, error, []

    def admit(self, creds_pid):
        self.calls.append(creds_pid)
        if self.error is not None:
            raise self.error
        return self.identity

    def close(self):
        pass


class Clock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def env(tmp_path, monkeypatch):
    db, halt = setup_enrollment(tmp_path / "safety" / "jarvis_safety.db",
                                tmp_path / "etc" / "HALT", monkeypatch, protocol=2)
    current = binding.load_binding()
    state = tmp_path / "state"
    state.mkdir()
    paths = sw.StatePaths(str(state))
    audit = AuditLog(paths.audit)
    autonomy = AutonomyDial(paths.autonomy)
    ledger = IdempotencyLedger(paths.ledger)
    log = io.StringIO()
    mono = Clock()
    writer = sw.StateWriter(current, paths, audit, autonomy, ledger, FakeSupervisor(),
                            monotonic=mono, wall_clock=lambda: 1234.5,
                            refusal_log=sw.RefusalLog(log, clock=mono), boot_id="boot", pid=99)

    class Env:
        pass

    e = Env()
    e.__dict__.update(db=db, halt=halt, binding=current, paths=paths, audit=audit,
                      autonomy=autonomy, ledger=ledger, writer=writer, log=log, mono=mono,
                      tmp=tmp_path)
    yield e
    ledger.close()


def peer(uid=READER_UID, pid=READER_PID, creds="same", sweep=None):
    if creds == "same":
        creds = (pid, uid, uid)
    return sw.Peer(uid, pid, creds, sweep)


def call(env, verb, args, socket=None, who=None, rid=None):
    socket = socket or (sp.CONTROL if verb in ("SAFETY_STATUS", "TRIP") else sp.STATE)
    rid = rid or sp.new_request_id()
    raw = sp.encode_request(verb, args, rid)
    reply = env.writer.handle(socket, raw, who or peer())
    return sp.decode_reply(reply, rid)


def raw_call(env, raw, socket=sp.STATE, who=None):
    reply = env.writer.handle(socket, raw, who or peer())
    value = json.loads(reply)
    return value["ok"], value["result"], value["error"]


def audit_rows(env):
    with sqlite3.connect(env.paths.audit) as conn:
        return conn.execute("SELECT seq, phase, actor, payload_json, reason FROM audit_log "
                            "ORDER BY seq").fetchall()


def intent(cid="c1", actor="runner", payload=None):
    return {"phase": "INTENT", "correlation_id": cid, "actor": actor, "tool": "noop",
            "payload": {"x": 1} if payload is None else payload}


def sweep_args():
    return {"role": "reconciliation_sweep", "preflight_go": True, "report_sha256": "a" * 64}


# ------------------------------------------------------------------ B-T2
def test_b_t2_framing_through_the_writer_has_no_effect(env):
    rid = sp.new_request_id()
    bad = [
        b'{"v": 1}\n',
        sp.canonical({"v": 1, "id": rid, "verb": "AUDIT_RECORD", "args": {**intent(), "x": 1}}),
        sp.canonical({"v": 1, "id": rid, "verb": "AUDIT_RECORD",
                      "args": {k: v for k, v in intent().items() if k != "tool"}}),
        sp.canonical({"v": 1, "id": rid, "verb": "AUDIT_RECORD", "args": {**intent(), "tool": 5}}),
        sp.canonical({"v": 1, "id": rid, "verb": "PING", "args": {}}).replace(b"PING", b"PING\xc3"),
        sp.canonical({"v": 1, "id": "x" * 32, "verb": "PING", "args": {}}),
    ]
    for raw in bad:
        assert raw_call(env, raw)[2] == sp.ERR_MALFORMED
    assert raw_call(env, sp.canonical({"v": 1, "id": rid, "verb": "ARM", "args": {}}))[2] == \
        sp.ERR_UNKNOWN_VERB
    assert call(env, "TRIP", {"reason": "r", "by": "b"}, socket=sp.STATE)[2] == sp.ERR_WRONG_SOCKET
    assert call(env, "AUDIT_VERIFY", {}, socket=sp.CONTROL)[2] == sp.ERR_WRONG_SOCKET
    assert call(env, "PING", {}, socket=sp.CONTROL)[0] is True
    assert audit_rows(env) == []
    assert safety.process_latch_reason() is None


# ------------------------------------------------------------- B-T3 (W part)
def test_b_t3_sizes_through_the_writer(env):
    at_cap = "x" * (sp.VALUE_CAP - 2)
    ok = call(env, "AUDIT_RECORD", intent(payload=at_cap))
    assert ok[0] is True
    raw = sp.canonical({"v": 1, "id": sp.new_request_id(), "verb": "AUDIT_RECORD",
                        "args": intent(cid="c2", payload=at_cap + "x")})
    assert raw_call(env, raw)[2] == sp.ERR_TOO_LARGE
    assert raw_call(env, b"x" * (sp.REQUEST_CAP + 1))[2] == sp.ERR_TOO_LARGE
    assert len(audit_rows(env)) == 1


# ------------------------------------------------------------------ B-T3b
def test_b_t3b_unicode_round_trip_through_storage(env):
    text = "\u0928\u092e\u0938\u094d\u0924\u0947 \U0001F600"
    assert call(env, "AUDIT_RECORD", intent(payload={"t": text}))[0]
    assert call(env, "AUDIT_RECORD", {"phase": "AUTHORIZATION", "correlation_id": "c1",
                                      "decision": "allow", "reason": text, "risk_tier": 1,
                                      "actor": "\u0905"})[0]
    ok, result, _ = call(env, "AUDIT_READ_BY_CORRELATION", {"ids": ["c1"]})
    rows = result["rows"]["c1"]
    assert json.loads(rows[0]["payload_json"]) == {"t": text}
    assert rows[1]["reason"] == text and rows[1]["actor"] == "jarvis-peer:\u0905"
    surrogate = sp.canonical({"v": 1, "id": sp.new_request_id(), "verb": "AUDIT_RECORD",
                              "args": intent(cid="c3", payload={"t": "\ud800"})})
    assert raw_call(env, surrogate)[2] == sp.ERR_MALFORMED


# ------------------------------------------------------------------- B-T4
def test_b_t4_replay_refused_no_second_row(env):
    rid = sp.new_request_id()
    raw = sp.encode_request("AUDIT_RECORD", intent(), rid)
    assert json.loads(env.writer.handle(sp.STATE, raw, peer()))["ok"] is True
    again = json.loads(env.writer.handle(sp.STATE, raw, peer()))
    assert again["error"] == sp.ERR_REPLAY and again["id"] == rid
    assert len(audit_rows(env)) == 1


def test_b_t4_replay_window_is_4096():
    window = sw.ReplayWindow()
    ids = [f"{i:032x}" for i in range(4097)]
    assert all(window.admit(i) for i in ids)
    assert window.admit(ids[0]) is True          # evicted after 4096 newer ids
    assert window.admit(ids[-1]) is False


# --------------------------------------------------------- B-T5 (injected)
@pytest.mark.parametrize("who", [
    peer(uid=1002), peer(uid=0, creds=(READER_PID, 0, 0)), peer(creds=None),
    peer(creds=(READER_PID, 1002, 1002)), peer(creds=(READER_PID, READER_UID)),
])
def test_b_t5_server_peer_checks(env, who):
    ok, result, error = call(env, "AUDIT_RECORD", intent(), who=who)
    assert (ok, error) == (False, sp.ERR_PEER)
    ok, result, error = call(env, "TRIP", {"reason": "r", "by": "b"}, who=who)
    assert (ok, error) == (False, sp.ERR_PEER)
    assert audit_rows(env) == [] and safety.process_latch_reason() is None


# ------------------------------------------------------------------- B-T6
def test_b_t6_audit_record_all_phases_prefixed_and_chain_intact(env):
    for args in (intent(),
                 {"phase": "AUTHORIZATION", "correlation_id": "c1", "decision": "allow",
                  "reason": "ok", "risk_tier": 1, "actor": "trust_engine"},
                 {"phase": "APPROVAL", "correlation_id": "c1", "decision": "approve",
                  "reason": "ok", "actor": "operator", "approval_binding": None,
                  "approval_id": None},
                 {"phase": "OUTCOME", "correlation_id": "c1", "result": {"r": 1}, "error": None,
                  "actor": "executor"}):
        ok, result, error = call(env, "AUDIT_RECORD", args)
        assert ok and len(result["row_hash"]) == 64
    rows = audit_rows(env)
    assert [r[1] for r in rows] == ["intent", "authorization", "approval", "outcome"]
    assert [r[2] for r in rows] == ["jarvis-peer:runner", "jarvis-peer:trust_engine",
                                    "jarvis-peer:operator", "jarvis-peer:executor"]
    assert env.audit.verify_chain()["intact"] is True
    before = audit_rows(env)
    for raw_args in ({**intent(), "actor": "a" * 257}, {**intent(), "extra": 1},
                     {**intent(), "phase": "DELETE"}):
        raw = sp.canonical({"v": 1, "id": sp.new_request_id(), "verb": "AUDIT_RECORD",
                            "args": raw_args})
        assert raw_call(env, raw)[0] is False
    assert audit_rows(env) == before


# ------------------------------------------------------------------- B-T7
def test_b_t7_verify_and_reads(env):
    call(env, "AUDIT_RECORD", intent())
    ok, result, _ = call(env, "AUDIT_VERIFY", {})
    assert ok and result["intact"] is True
    ok, result, _ = call(env, "AUDIT_READ_RECENT", {"limit": 5})
    assert ok and result["rows"][0]["actor"] == "jarvis-peer:runner"
    assert list(result["rows"][0]) == ["seq", "correlation_id", "phase", "actor", "tool",
                                       "decision", "reason", "risk_tier", "recorded_at"]
    for limit in (0, 201):
        raw = sp.canonical({"v": 1, "id": sp.new_request_id(), "verb": "AUDIT_READ_RECENT",
                            "args": {"limit": limit}})
        assert raw_call(env, raw)[2] == sp.ERR_MALFORMED
    for ids in (["c1"] * 51, ["c1", "c2"], []):
        raw = sp.canonical({"v": 1, "id": sp.new_request_id(),
                            "verb": "AUDIT_READ_BY_CORRELATION", "args": {"ids": ids}})
        assert raw_call(env, raw)[2] == sp.ERR_MALFORMED
    ok, result, _ = call(env, "AUDIT_READ_BY_CORRELATION", {"ids": ["c1"]})
    assert ok and result["rows_truncated"] is False
    assert list(result["rows"]["c1"][0]) == ["seq", "phase", "actor", "tool", "decision",
                                             "reason", "risk_tier", "payload_json"]


# ------------------------------------------------------------------- B-T8
def test_b_t8_autonomy_lower_only(env):
    env.autonomy.set_level(AutonomyLevel.APPROVE_TO_ACT, by="op", operator=True)
    ok, result, error = call(env, "AUTONOMY_LOWER", {"level": "ACT_AND_REPORT", "by": "d"})
    assert (ok, error) == (False, sp.ERR_AUTONOMY_RAISE)
    assert env.autonomy.current() is AutonomyLevel.APPROVE_TO_ACT
    ok, result, _ = call(env, "AUTONOMY_LOWER", {"level": "PROPOSE", "by": "daemon"})
    assert ok and result == {"level": "PROPOSE"}
    with sqlite3.connect(env.paths.autonomy) as conn:
        assert conn.execute("SELECT level, set_by FROM autonomy_state").fetchone() == \
            ("PROPOSE", "jarvis-peer:daemon")
    assert call(env, "AUTONOMY_CURRENT", {})[1] == {"level": "PROPOSE"}


# ------------------------------------------------------------------- B-T9
def test_b_t9_ledger_verbs_mirror_idempotency_ledger(env, tmp_path):
    mirror = IdempotencyLedger(str(tmp_path / "mirror.db"))
    try:
        base = {"mission_id": "m1", "step_id": "s1", "payload": {"a": [1, 2]}}
        assert call(env, "LEDGER_LOOKUP", base)[1] is None
        flags = {"side_effect_free": False, "has_verifier": False}
        assert call(env, "LEDGER_RESUME_ACTION", {**base, **flags})[1] == {"action": "run"}
        ok, claim, _ = call(env, "LEDGER_CLAIM", {**base, **flags, "correlation_id": "c1"})
        expected = mirror.claim("m1", "s1", {"a": [1, 2]}, correlation_id="c1")
        assert claim["action"] == expected.action.value == "run"
        assert claim["intent"]["intent_key"] == expected.intent.intent_key
        assert list(claim) == ["action", "intent", "record", "note"]
        assert list(claim["intent"]) == ["intent_key", "state", "attempt", "side_effect_free",
                                         "result_hash", "lease_token"]
        key, token = claim["intent"]["intent_key"], claim["intent"]["lease_token"]
        again = call(env, "LEDGER_CLAIM", {**base, **flags, "correlation_id": "c1"})[1]
        assert again["action"] == mirror.claim("m1", "s1", {"a": [1, 2]}).action.value
        assert call(env, "LEDGER_COMPLETE", {"key": key, "result": {"r": 1},
                                             "lease_token": "f" * 32})[1] == \
            {"outcome": "stale_lease_ignored"}
        assert call(env, "LEDGER_COMPLETE", {"key": key, "result": {"r": 1},
                                             "lease_token": token})[1] == {"outcome": "applied"}
        record = call(env, "LEDGER_LOOKUP", base)[1]
        assert record["state"] == "completed" and record["result_hash"] == payload_hash({"r": 1})
        assert call(env, "LEDGER_FAIL", {"key": key, "lease_token": token})[1] == \
            {"outcome": "applied"}
        assert call(env, "LEDGER_RESUME_ACTION", {**base, **flags})[1] == {"action": "escalate"}
    finally:
        mirror.close()
    for args in ({**base, **flags, "correlation_id": "c1", "lease_seconds": 1.0},
                 {**base, **flags, "correlation_id": "c1", "max_attempts": 9}):
        raw = sp.canonical({"v": 1, "id": sp.new_request_id(), "verb": "LEDGER_CLAIM",
                            "args": args})
        assert raw_call(env, raw)[2] == sp.ERR_MALFORMED
    raw = sp.canonical({"v": 1, "id": sp.new_request_id(), "verb": "LEDGER_BEGIN",
                        "args": base})
    assert raw_call(env, raw)[2] == sp.ERR_UNKNOWN_VERB
    assert not hasattr(env.writer, "_v_ledger_begin")
    source = inspect.getsource(sw)
    assert ".begin(" not in source


# ------------------------------------------------------------------ B-T10
STATUS_KEYS = ["nonce", "protocol", "installation_id", "manifest_sha256", "binding_verified",
               "binding_detail", "restart_block", "db", "witness", "writer_latched",
               "writer_latch_reason", "writer_pid", "boot_id"]


def test_b_t10_safety_status_fields_and_never_latches(env):
    nonce = "ab" * 16
    ok, result, _ = call(env, "SAFETY_STATUS", {"nonce": nonce})
    assert ok and list(result) == STATUS_KEYS
    assert result["nonce"] == nonce and result["protocol"] == 2
    assert result["manifest_sha256"] == env.binding.digest
    assert result["binding_verified"] is True and result["binding_detail"] is None
    assert result["restart_block"] == "ABSENT"
    assert result["db"] == {"ok": True, "epoch": 1, "phase": "ACTIVE", "switch": "ARMED"}
    assert result["witness"] == {"ok": True, "epoch": 1, "state": "ARMED"}
    assert result["writer_latched"] is False and result["writer_pid"] == 99
    assert "halt" not in json.dumps(list(result)).lower()
    (env.halt.parent / "RESTART_BLOCK").write_bytes(b"")
    env.halt.write_bytes(b"")
    with sqlite3.connect(env.db) as conn:
        conn.execute("UPDATE safety_state SET value='TRIPPED'")
    conn.close()
    Path(f"{env.db}.witness").unlink()
    ok, result, _ = call(env, "SAFETY_STATUS", {"nonce": nonce})
    assert result["restart_block"] == "PRESENT"
    assert result["db"]["switch"] == "TRIPPED"
    assert result["witness"]["ok"] is False and "FileNotFoundError" in result["witness"]["error"]
    assert safety.process_latch_reason() is None and result["writer_latched"] is False


def test_b_t10_safety_status_binding_change_reported(env, monkeypatch):
    other = dict(env.binding.__dict__)
    monkeypatch.setattr(binding, "load_binding",
                        lambda: binding.SafetyBinding(**{**other, "digest": "0" * 64}))
    ok, result, _ = call(env, "SAFETY_STATUS", {"nonce": "cd" * 16})
    assert result["binding_verified"] is False and "changed" in result["binding_detail"]
    assert safety.process_latch_reason() is None


# ------------------------------------------------------------------ B-T11
def test_b_t11_trip_confirmed_prefixed_and_latches_writer(env):
    ok, result, _ = call(env, "TRIP", {"reason": "operator test", "by": "proof"})
    assert ok and result["code"] == "TRIPPED"
    assert result["witness"]["outcome"] == result["database"]["outcome"] == "CONFIRMED"
    with sqlite3.connect(env.db) as conn:
        assert conn.execute("SELECT value, updated_by FROM safety_state").fetchone() == \
            ("TRIPPED", "jarvis-peer:proof")
    conn.close()
    assert safety.process_latch_reason() == "operator test"
    status = call(env, "SAFETY_STATUS", {"nonce": "ef" * 16})[1]
    assert status["writer_latched"] is True and status["writer_latch_reason"] == "operator test"
    assert status["witness"]["state"] == "TRIPPED"


def test_b_t11_trip_persistence_failure_is_ok_with_result(env, monkeypatch):
    failed = safety.SinkResult("FAILED", "test", None, "X")
    monkeypatch.setattr(safety, "_trip_witness", lambda current: failed)
    ok, result, _ = call(env, "TRIP", {"reason": "r", "by": "b"})
    assert ok and result["code"] == "HALT_PERSIST_DEGRADED"
    assert result["witness"]["outcome"] == "FAILED"
    assert safety.process_latch_reason() == "r"


# ------------------------------------------------------- B-T12 (seams)
class FakeConn:
    def __init__(self, fd=None, error=None):
        self.fd, self.error = fd, error

    def getsockopt(self, level, option, *size):
        assert option == sp.SO_PEERPIDFD
        if self.error is not None:
            raise self.error
        return self.fd


class FakePoll:
    def __init__(self, script):
        self.script = script

    def __call__(self):
        outer = self

        class Poller:
            def register(self, fd, events):
                pass

            def poll(self, timeout):
                assert timeout == 0
                return outer.script.pop(0) if outer.script else []

        return Poller()


def _proc_tree(tmp_path, fd, pid=READER_PID, cgroup=sp.SWEEP_CGROUP_LINE + "\n",
               fdinfo_pid=None, ptrace="1\n"):
    proc = tmp_path / "proc"
    (proc / "self" / "fdinfo").mkdir(parents=True, exist_ok=True)
    (proc / str(pid)).mkdir(exist_ok=True)
    (proc / "sys" / "kernel" / "yama").mkdir(parents=True, exist_ok=True)
    (proc / "self" / "fdinfo" / str(fd)).write_text(
        f"pos:\t0\nflags:\t02000002\nPid:\t{pid if fdinfo_pid is None else fdinfo_pid}\n",
        newline="")
    if cgroup is not None:
        (proc / str(pid) / "cgroup").write_text(cgroup, newline="")
    (proc / str(pid) / "stat").write_text(
        f"{pid} (python3 (x)) S 1 " + " ".join(str(i) for i in range(5, 22)) + " 987654 0 0\n", newline="")
    if ptrace is not None:
        (proc / "sys" / "kernel" / "yama" / "ptrace_scope").write_text(ptrace, newline="")
    return proc


@pytest.fixture
def devnull_fd():
    fd = os.open(os.devnull, os.O_RDONLY)
    yield fd
    try:
        os.close(fd)
    except OSError:
        pass


def test_b_t12_pidfd_admission_positive_identity(tmp_path, devnull_fd):
    proc = _proc_tree(tmp_path, devnull_fd)
    admission = sw.PidfdAdmission(FakeConn(devnull_fd), proc=str(proc),
                                  poll_factory=FakePoll([]))
    assert admission.admit(READER_PID) == (READER_PID, 987654)
    admission.close()


class ScriptedAdmission(sw.PidfdAdmission):
    def __init__(self, *args, pids, **kwargs):
        super().__init__(*args, **kwargs)
        self.pids = list(pids)

    def _fdinfo_pid(self):
        return self.pids.pop(0)


@pytest.mark.parametrize("case", [
    "wrong_cgroup", "cgroup_extra_line", "creds_pid_mismatch", "pollin_before", "pollin_after",
    "fdinfo_changed", "fdinfo_minus_one", "unreadable_cgroup", "enoprotoopt", "einval",
    "ptrace_zero", "ptrace_missing", "ptrace_nonint", "pid_zero",
])
def test_b_t12_sweep_peer_negatives_refuse_and_touch_nothing(env, tmp_path, devnull_fd, case):
    import errno as errno_mod
    kwargs, conn, poll, cls, extra = {}, FakeConn(devnull_fd), FakePoll([]), sw.PidfdAdmission, {}
    creds_pid = READER_PID
    if case == "wrong_cgroup":
        kwargs["cgroup"] = "0::/system.slice/jarvis-platform.service\n"
    elif case == "cgroup_extra_line":
        kwargs["cgroup"] = sp.SWEEP_CGROUP_LINE + "\n1:name=x:/\n"
    elif case == "creds_pid_mismatch":
        creds_pid = READER_PID + 1
    elif case == "pollin_before":
        poll = FakePoll([[(devnull_fd, 1)]])
    elif case == "pollin_after":
        poll = FakePoll([[], [(devnull_fd, 16)]])
    elif case == "fdinfo_changed":
        cls, extra = ScriptedAdmission, {"pids": [READER_PID, READER_PID + 7]}
    elif case == "fdinfo_minus_one":
        cls, extra = ScriptedAdmission, {"pids": [READER_PID, -1]}
    elif case == "pid_zero":
        cls, extra, creds_pid = ScriptedAdmission, {"pids": [0, 0]}, 0
    elif case == "unreadable_cgroup":
        kwargs["cgroup"] = None
    elif case == "enoprotoopt":
        conn = FakeConn(error=OSError(errno_mod.ENOPROTOOPT, "no"))
    elif case == "einval":
        conn = FakeConn(error=OSError(errno_mod.EINVAL, "no"))
    elif case == "ptrace_zero":
        kwargs["ptrace"] = "0\n"
    elif case == "ptrace_missing":
        kwargs["ptrace"] = None
    elif case == "ptrace_nonint":
        kwargs["ptrace"] = "one\n"
    proc = _proc_tree(tmp_path, devnull_fd, **kwargs)
    admission = cls(conn, proc=str(proc), poll_factory=poll, **extra)
    who = peer(creds=(creds_pid, READER_UID, READER_UID), sweep=admission)
    ok, result, error = call(env, "SWEEP_PASS", sweep_args(), who=who)
    assert (ok, error) == (False, sp.ERR_SWEEP_PEER)
    assert not Path(env.paths.claims).exists() and not Path(env.paths.guard).exists()
    assert env.writer.supervisor.calls == 0


def test_b_t12_no_pidfd_support_object_refuses(env):
    ok, _, error = call(env, "SWEEP_PASS", sweep_args(), who=peer(sweep=None))
    assert (ok, error) == (False, sp.ERR_SWEEP_PEER)


def test_b_t12_no_signal_probe_anywhere():
    tree = ast.parse(inspect.getsource(sw))
    names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    names |= {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    assert "pidfd_send_signal" not in names
    assert "pidfd_send_signal" not in inspect.getsource(sw)


# ------------------------------------------------------------------ B-T13
def _heartbeat(env):
    if not Path(env.paths.claims).exists():
        return None
    with sqlite3.connect(env.paths.claims) as conn:
        row = conn.execute("SELECT state_payload, generation FROM resource_state "
                           "WHERE resource_key='recovery_sweep_heartbeat'").fetchone()
    return None if row is None else (json.loads(row[0])["last_swept_at"], row[1])


def _sweep(env, identity=(777, 1)):
    return call(env, "SWEEP_PASS", sweep_args(), who=peer(sweep=FakeAdmission(identity)))


def test_b_t13_halt_cases(env, monkeypatch):
    monkeypatch.setattr(safety, "_LATCH_REASON", "latched")
    ok, result, _ = _sweep(env, (1, 1))
    assert ok and result["refused"] == "HALTED" and result["heartbeat_at"] is None
    monkeypatch.setattr(safety, "_LATCH_REASON", None)
    env.mono.now += 200
    env.writer.supervisor = FakeSupervisor([False])
    ok, result, _ = _sweep(env, (2, 1))
    assert result["refused"] == "HALTED" and not Path(env.paths.claims).exists()
    env.mono.now += 200
    env.writer.supervisor = FakeSupervisor([True, False])
    ok, result, _ = _sweep(env, (3, 1))
    assert result == {"swept": False, "results": {}, "persistent_failures": [],
                      "heartbeat_at": None, "refused": "HALTED_DURING_PASS"}
    assert _heartbeat(env) is None


def test_b_t13_supervisor_broken_refuses_and_is_fatal(env):
    env.writer.supervisor = FakeSupervisor([sw.SupervisorBroken("EOF")])
    ok, result, _ = _sweep(env)
    assert result["refused"] == "HALTED" and env.writer.fatal is not None
    env.mono.now += 200
    env.writer.supervisor = FakeSupervisor([True])
    assert _sweep(env, (9, 9))[1]["refused"] == "HALTED"   # fatal writer never sweeps again


# ------------------------------------------------------------------ B-T14
def test_b_t14_accepted_pass_heartbeat_and_spacing(env):
    ok, result, _ = _sweep(env, (777, 1))
    assert ok and result == {"swept": True, "results": {}, "persistent_failures": [],
                             "heartbeat_at": 1234.5, "refused": None}
    assert _heartbeat(env) == (1234.5, 0)
    assert _sweep(env, (777, 1))[2] == sp.ERR_SWEEP_RATE          # same process
    env.mono.now += 149
    assert _sweep(env, (778, 1))[2] == sp.ERR_SWEEP_RATE          # < 150 s
    env.mono.now += 2
    assert _sweep(env, (777, 1))[2] == sp.ERR_SWEEP_RATE          # same process, later
    assert _sweep(env, (779, 1))[1]["swept"] is True
    raw = sp.canonical({"v": 1, "id": sp.new_request_id(), "verb": "SWEEP_PASS",
                        "args": {**sweep_args(), "now": 1.0}})
    assert raw_call(env, raw, who=peer(sweep=FakeAdmission((780, 1))))[2] == sp.ERR_MALFORMED


@pytest.mark.parametrize("content,ok", [("0\n", False), ("1\n", True), ("2", True), ("3\n", True),
                                        ("x\n", False), ("", False), ("-1\n", False),
                                        (None, False)])
def test_b_t14_ptrace_scope_gate(tmp_path, content, ok):
    path = tmp_path / "ptrace_scope"
    if content is not None:
        path.write_text(content, newline="")
    if ok:
        assert sw.read_ptrace_scope(str(path)) >= 1
    else:
        with pytest.raises(sw.SweepPeerRefused):
            sw.read_ptrace_scope(str(path))


# ------------------------------------------------------------------ B-T15
def test_b_t15_requires_intact_audit_and_readable_autonomy(env, monkeypatch):
    call(env, "AUDIT_RECORD", intent())
    with sqlite3.connect(env.paths.audit) as conn:
        conn.execute("UPDATE audit_log SET actor='tampered'")
    conn.close()
    ok, result, _ = _sweep(env, (1, 1))
    assert result["refused"] == "AUDIT" and _heartbeat(env) is None
    env.mono.now += 200
    monkeypatch.setattr(env.audit, "verify_chain", lambda: {"intact": True})
    env.autonomy._broken = True
    assert _sweep(env, (2, 1))[1]["refused"] == "AUTONOMY"


# ------------------------------------------------------------------ B-T17
def test_b_t17_rate_limit_burst_and_audit_bucket(env):
    results = [call(env, "PING", {})[2] for _ in range(101)]
    assert results[:100] == [None] * 100 and results[100] == sp.ERR_RATE
    # TRIP/SAFETY_STATUS are never rate-limited
    assert call(env, "SAFETY_STATUS", {"nonce": "aa" * 16})[0] is True
    env.mono.now += 10
    codes = [call(env, "AUDIT_RECORD", intent(cid=f"c{i}"))[2] for i in range(21)]
    assert codes[:20] == [None] * 20 and codes[20] == sp.ERR_RATE


@pytest.mark.xfail(strict=True, reason="JV-REL-808: rate buckets are keyed by UID, not PID; "
                   "a second PID of the same UID no longer gets a fresh budget")
def test_b_t17_legacy_rate_bucket_per_peer_pid(env):
    for _ in range(101):
        call(env, "PING", {})
    other = peer(pid=5555)
    assert call(env, "PING", {}, who=other)[0] is True              # per peer pid


def test_b_t17_refusal_log_lines_are_rate_limited():
    stream, clock = io.StringIO(), Clock(0.0)
    log = sw.RefusalLog(stream, clock=clock)
    for _ in range(5):
        log.refusal("ERR_RATE", "PING", 1001, 7)
    log.refusal("ERR_RATE", "PING", 1001, 8)
    clock.now = 10.5
    log.refusal("ERR_RATE", "PING", 1001, 7)
    lines = stream.getvalue().splitlines()
    assert lines == [
        "STATE-WRITER-REFUSAL code=ERR_RATE verb=PING peer_uid=1001 peer_pid=7",
        "STATE-WRITER-REFUSAL code=ERR_RATE verb=PING peer_uid=1001 peer_pid=8",
        "STATE-WRITER-REFUSAL code=ERR_RATE verb=PING peer_uid=1001 peer_pid=7 suppressed=4",
    ]


def test_refusals_are_logged_by_the_writer(env):
    call(env, "AUDIT_VERIFY", {}, socket=sp.CONTROL)
    assert "STATE-WRITER-REFUSAL code=ERR_WRONG_SOCKET verb=AUDIT_VERIFY" in env.log.getvalue()


# ------------------------------------------------------------------ B-T19
def test_b_t19_import_closure_fresh_interpreter():
    script = textwrap.dedent("""
        import sys, json
        sys.path.insert(0, %r)
        import core.state_writer
        print(json.dumps(sorted(sys.modules)))
    """ % str(ROOT))
    out = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, text=True,
                         check=True).stdout
    modules = set(json.loads(out))
    forbidden_prefixes = ("capabilities", "jarvis_platform", "core.codex_cli_dispatcher",
                          "core.f108_", "core.recovery_executor", "security.exec_verify",
                          "core.mission_runner", "core.reconciliation_sweep", "core.bootstrap")
    assert not [m for m in modules if m.startswith(forbidden_prefixes)]
    assert "subprocess" not in modules
    allowed_local = {"core", "core.safety_binding", "core.safety", "core.audit_log",
                     "core.autonomy", "core.idempotency", "core.state_protocol",
                     "core.campaign_state", "core.state_writer", "infrastructure",
                     "infrastructure.persistent_guards", "infrastructure.guards"}
    local = {m for m in modules if m.split(".")[0] in ("core", "infrastructure", "security",
                                                       "tools", "capabilities")}
    assert local <= allowed_local


def test_b_t19_no_subprocess_or_network_in_writer_source():
    tree = ast.parse(inspect.getsource(sw))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module)
    assert not imported & {"subprocess", "urllib", "http", "requests", "ssl"}
    calls = {n.func.attr for n in ast.walk(tree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert not calls & {"system", "popen", "execv", "execve", "spawnv", "Popen", "run"}


# ------------------------------------------------------------------ B-T20
def test_b_t20_startup_refusals(env, monkeypatch, tmp_path):
    state = env.paths.state
    good = os.lstat(state)

    class FakeStat:
        def __init__(self, mode, uid=env.binding.uid, gid=4321):
            self.st_mode, self.st_uid, self.st_gid, self.st_nlink = mode, uid, gid, 1

    def lstat_ok(path, store_mode=0o100600):
        if path == state:
            return FakeStat(0o040710)
        os.lstat(path)                     # FileNotFoundError for absent stores
        return FakeStat(store_mode)        # emulated jarvis-state 0600 store file

    for store_mode in (0o100644, 0o120777, 0o100660):
        with pytest.raises(sw.StartupRefused):
            sw.startup_checks({"JARVIS_STATE": state}, stateread_gid=lambda: 4321,
                              lstat=lambda p, m=store_mode: lstat_ok(p, m))

    environ = {"JARVIS_STATE": state}
    current, paths = sw.startup_checks(environ, stateread_gid=lambda: 4321, lstat=lstat_ok)
    assert current == env.binding and paths.state == state
    for bad in (FakeStat(0o040750), FakeStat(0o040710, uid=5), FakeStat(0o040710, gid=1),
                FakeStat(0o100710)):
        with pytest.raises(sw.StartupRefused):
            sw.startup_checks(environ, stateread_gid=lambda: 4321,
                              lstat=lambda p, b=bad: b if p == state else lstat_ok(p))
    for environ_bad in ({}, {"JARVIS_STATE": "relative/state"}, {"JARVIS_STATE": state + "/../x"},
                        {"JARVIS_STATE": state, "JARVIS_AUDIT_DB": "/tmp/other.db"}):
        with pytest.raises(sw.StartupRefused):
            sw.startup_checks(environ_bad, stateread_gid=lambda: 4321, lstat=lstat_ok)
    monkeypatch.setattr(binding.SafetyBinding, "require_daemon",
                        lambda self: (_ for _ in ()).throw(binding.BindingError("uid differs")))
    with pytest.raises(sw.StartupRefused):
        sw.startup_checks(environ, stateread_gid=lambda: 4321, lstat=lstat_ok)
    p1 = binding.SafetyBinding(**{**env.binding.__dict__, "protocol": 1, "reader_uid": None})
    with pytest.raises(sw.StartupRefused):
        sw.startup_checks(environ, load=lambda: p1, stateread_gid=lambda: 4321, lstat=lstat_ok)


def test_b_t20_protocol_1_manifest_refused(tmp_path, monkeypatch):
    setup_enrollment(tmp_path / "s" / "db", tmp_path / "etc" / "HALT", monkeypatch, protocol=1)
    with pytest.raises(sw.StartupRefused):
        sw.startup_checks({"JARVIS_STATE": str(tmp_path)}, stateread_gid=lambda: 1)


def test_b_t20_listen_env_checks_and_main_exit_78():
    for environ in ({}, {"LISTEN_PID": "1", "LISTEN_FDS": "2"},
                    {"LISTEN_PID": str(os.getpid()), "LISTEN_FDS": "1"},
                    {"LISTEN_PID": str(os.getpid()), "LISTEN_FDS": "2", "LISTEN_FDNAMES": "a"}):
        environ = dict(environ)
        with pytest.raises(sw.StartupRefused):
            sw.listeners_from_env(environ, socket_factory=lambda fd: pytest.fail("no socket"))
        assert not any(k.startswith("LISTEN_") for k in environ)
    environ = {"LISTEN_PID": "1", "LISTEN_FDS": "2", "JARVIS_STATE": "/srv/jarvis/state"}
    assert sw.main(environ=environ) == 78


# ------------------------------------- r2 condition 2: /etc/group, no NSS
# COUNCIL-b6r1-a14-apparmor-r2: the writer resolves jarvis-stateread once per
# startup by parsing /etc/group; no grp/pwd lookup on the startup path.
_GROUP_OK = (b"root:x:0:\nadm:x:4:syslog\njarvis-state:x:997:\n"
             b"jarvis-stateread:x:4321:jarvis\njarvis:x:1000:\n")


def _group_file(tmp_path, raw, name="group"):
    path = tmp_path / name
    path.write_bytes(raw)
    return str(path)


def test_r2_stateread_gid_good_entry(tmp_path):
    assert sw._stateread_gid(_group_file(tmp_path, _GROUP_OK)) == 4321
    # last line without a newline, empty member list
    assert sw._stateread_gid(_group_file(tmp_path, b"root:x:0:\njarvis-stateread:x:7:")) == 7


@pytest.mark.parametrize("raw", [
    b"root:x:0:\njarvis:x:1000:\n",                                     # missing
    b"",                                                                # empty file
    b"jarvis-statereader:x:5:\njarvis-stateread2:x:6:\n",               # prefix names only
    _GROUP_OK + b"jarvis-stateread:x:4321:\n",                          # duplicate (same GID)
    _GROUP_OK + b"jarvis-stateread:x:999:\n",                           # duplicate (other GID)
    b"jarvis-stateread:x:4321\n",                                       # 3 fields
    b"jarvis-stateread:x:4321::\n",                                     # 5 fields
    b" jarvis-stateread:x:4321:\n",                                     # leading blank
    b"+jarvis-stateread:x:4321:\n",                                     # compat entry
    b"jarvis-stateread:x:abc:\n",                                       # non-numeric
    b"jarvis-stateread:x::\n",                                          # empty GID
    b"jarvis-stateread:x:0:\n",                                         # zero GID
    b"jarvis-stateread:x:-5:\n",                                        # negative
    b"jarvis-stateread:x:+5:\n",                                        # signed
    b"jarvis-stateread:x:0042:\n",                                      # leading zero
    b"jarvis-stateread:x: 42:\n",                                       # blank in GID
    b"jarvis-stateread:x:\xd9\xa4\xd9\xa2:\n",                          # non-ASCII digits
    b"jarvis-stateread:x:4294967295:\n",                                # (gid_t)-1
    b"jarvis-stateread:x:99999999999:\n",                               # out of range
    b"jarvis-stateread:x:" + b"1" * 5000 + b":\n",                      # > int() digit limit
    b"jarvis-stateread:x:00000000001:\n",                               # 11 digits
])
def test_r2_stateread_gid_missing_duplicate_malformed_refused(tmp_path, raw):
    with pytest.raises(sw.StartupRefused):
        sw._stateread_gid(_group_file(tmp_path, raw))


def test_r2_stateread_gid_unreadable_refused(tmp_path, monkeypatch):
    with pytest.raises(sw.StartupRefused, match="unreadable"):
        sw._stateread_gid(str(tmp_path / "absent"))
    if os.name != "nt":
        with pytest.raises(sw.StartupRefused):
            sw._stateread_gid(str(tmp_path))                    # a directory
    real_open = os.open

    def denied(path, *args, **kwargs):
        if str(path).endswith("group"):
            raise PermissionError(13, "Permission denied", str(path))
        return real_open(path, *args, **kwargs)

    path = _group_file(tmp_path, _GROUP_OK)
    monkeypatch.setattr(sw.os, "open", denied)
    with pytest.raises(sw.StartupRefused, match="unreadable"):
        sw._stateread_gid(path)


def test_r2_stateread_gid_int_valueerror_maps_to_refusal(tmp_path, monkeypatch):
    # belt for REVIEW-r2-code B1: any ValueError from int() is a StartupRefused
    real_int = int

    def bad_int(value, *args):
        if isinstance(value, bytes):
            raise ValueError("Exceeds the limit (4300 digits) for integer string conversion")
        return real_int(value, *args)

    monkeypatch.setattr(sw, "int", bad_int, raising=False)
    with pytest.raises(sw.StartupRefused):
        sw._stateread_gid(_group_file(tmp_path, _GROUP_OK))


def test_r2_stateread_gid_largest_valid_gid(tmp_path):
    raw = b"jarvis-stateread:x:4294967294:\n"
    assert sw._stateread_gid(_group_file(tmp_path, raw)) == 4294967294


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs mkfifo (POSIX)")
def test_r2_stateread_gid_fifo_refused_without_hanging(tmp_path):
    fifo = tmp_path / "group"
    os.mkfifo(fifo)
    result = {}

    def run():
        try:
            sw._stateread_gid(str(fifo))
        except sw.StartupRefused as exc:
            result["refused"] = str(exc)

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(5.0)
    if t.is_alive():                       # unblock a hung open before failing
        with open(fifo, "wb"):
            pass
        pytest.fail("open of a FIFO /etc/group blocked (O_NONBLOCK missing)")
    assert "not a regular file" in result.get("refused", "")


def test_r2_stateread_gid_oversize_refused(tmp_path):
    raw = _GROUP_OK + b"#" * (sw.GROUP_FILE_MAX + 1)
    with pytest.raises(sw.StartupRefused):
        sw._stateread_gid(_group_file(tmp_path, raw))


class _StateDirStat:
    def __init__(self, uid, gid, mode=0o040710):
        self.st_mode, self.st_uid, self.st_gid, self.st_nlink = mode, uid, gid, 1


def _lstat_state(state, uid, gid):
    def lstat(path):
        if path == state:
            return _StateDirStat(uid, gid)
        os.lstat(path)                     # FileNotFoundError for absent stores
        return _StateDirStat(uid, 0, 0o100600)
    return lstat


class _NoNss(types.ModuleType):
    def __getattr__(self, name):
        raise AssertionError(f"NSS lookup on the writer startup path: {self.__name__}.{name}")


def test_r2_startup_uses_group_file_and_checks_state_dir_gid(env, monkeypatch, tmp_path):
    state = env.paths.state
    monkeypatch.setattr(sw, "GROUP_FILE", _group_file(tmp_path, _GROUP_OK))
    for mod in ("grp", "pwd"):
        monkeypatch.setitem(sys.modules, mod, _NoNss(mod))
    current, paths = sw.startup_checks({"JARVIS_STATE": state},
                                       lstat=_lstat_state(state, env.binding.uid, 4321))
    assert current == env.binding and paths.state == state
    # GID mismatch between /etc/group and the state directory refuses
    with pytest.raises(sw.StartupRefused, match="jarvis-stateread 0710"):
        sw.startup_checks({"JARVIS_STATE": state},
                          lstat=_lstat_state(state, env.binding.uid, 4322))
    # the stateread_gid seam is still honoured
    sw.startup_checks({"JARVIS_STATE": state}, stateread_gid=lambda: 4322,
                      lstat=_lstat_state(state, env.binding.uid, 4322))


@pytest.mark.parametrize("raw", [b"root:x:0:\n", _GROUP_OK + _GROUP_OK,
                                 b"jarvis-stateread:x:zz:\n", None])
def test_r2_main_exits_78_before_sqlite_on_bad_group_file(tmp_path, monkeypatch, capsys, raw):
    setup_enrollment(tmp_path / "safety" / "jarvis_safety.db", tmp_path / "etc" / "HALT",
                     monkeypatch, protocol=2)
    state = tmp_path / "state"
    state.mkdir()
    group = str(tmp_path / "absent-group") if raw is None else _group_file(tmp_path, raw)
    monkeypatch.setattr(sw, "GROUP_FILE", group)
    monkeypatch.setattr(sw, "listeners_from_env", lambda environ: {})
    for mod in ("grp", "pwd"):
        monkeypatch.setitem(sys.modules, mod, _NoNss(mod))

    def no_sqlite(*args, **kwargs):
        raise AssertionError("SQLite opened before the startup refusal")

    monkeypatch.setattr(sqlite3, "connect", no_sqlite)
    monkeypatch.setattr(sw.StatusSupervisor, "start",
                        classmethod(lambda cls: pytest.fail("supervisor started")))
    assert sw.main(environ={"JARVIS_STATE": str(state)}) == sw.EXIT_CONFIG == 78
    err = capsys.readouterr().err
    assert "STATE-WRITER-STARTUP-REFUSED" in err and group in err
    assert list(state.iterdir()) == []


_NSS_NAMES = {"pwd", "grp", "getpwnam", "getgrnam", "getpwuid", "getgrgid", "getpwall",
              "getgrall", "getgrouplist", "initgroups", "getlogin", "getuser"}


def test_r2_writer_startup_import_closure_has_no_nss_lookup():
    """Static: the writer and every project module it imports at startup
    (measured in a fresh -I -B -S interpreter) name no grp/pwd lookup, and
    importing the writer loads neither grp nor pwd."""
    probe = ("import json, sys; sys.path.insert(0, sys.argv[1]); import core.state_writer; "
             "print(json.dumps([sorted(m for m in sys.modules if m.split('.')[0] in "
             "('core', 'infrastructure', 'security')), 'pwd' in sys.modules, "
             "'grp' in sys.modules]))")
    root = Path(__file__).resolve().parents[1]
    out = subprocess.run([sys.executable, "-I", "-B", "-S", "-c", probe, str(root)],
                         capture_output=True, text=True, timeout=60, check=True).stdout
    modules, pwd_loaded, grp_loaded = json.loads(out)
    assert "core.state_writer" in modules and not pwd_loaded and not grp_loaded
    assert "core.state_client" not in modules
    for name in modules:
        module_path = root.joinpath(*name.split("."))
        source = (module_path / "__init__.py" if module_path.is_dir()
                  else module_path.with_suffix(".py"))
        tree = ast.parse(source.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert not {a.name for a in node.names} & {"pwd", "grp", "getpass"}, name
            elif isinstance(node, ast.ImportFrom):
                assert node.module not in ("pwd", "grp", "getpass"), name
            elif isinstance(node, ast.Attribute):
                assert node.attr not in _NSS_NAMES, (name, node.attr)
            elif isinstance(node, ast.Name):
                assert node.id not in _NSS_NAMES, (name, node.id)


def test_b_t20_listeners_must_be_the_two_named_paths():
    import socket as socket_mod

    class FakeListener:
        family = socket_mod.AF_UNIX if hasattr(socket_mod, "AF_UNIX") else 1
        type = getattr(socket_mod, "SOCK_SEQPACKET", -1)

        def __init__(self, path):
            self.path = path

        def getsockname(self):
            return self.path

    def factory(paths):
        return lambda fd: FakeListener(paths[fd - 3])

    environ = {"LISTEN_PID": str(os.getpid()), "LISTEN_FDS": "2"}
    good = factory([sp.SOCKET_PATHS["control"], sp.SOCKET_PATHS["state"]])
    if FakeListener.family != getattr(socket_mod, "AF_UNIX", None):
        pytest.skip("AF_UNIX constant unavailable on this platform")
    listeners = sw.listeners_from_env(dict(environ), socket_factory=good)
    assert set(listeners) == {"control", "state"}
    for paths in ([sp.SOCKET_PATHS["control"]] * 2, ["/tmp/x.sock", sp.SOCKET_PATHS["state"]]):
        with pytest.raises(sw.StartupRefused):
            sw.listeners_from_env(dict(environ), socket_factory=factory(paths))


# ------------------------------------------------------------------ B-T21
def test_b_t21_filename_constants_match_originals():
    from core import mission_runner
    from infrastructure import persistent_guards
    assert sw.LEDGER_FILENAME == mission_runner.LEDGER_FILENAME
    assert sw.RECOVERY_GUARD_FILENAME == mission_runner.RECOVERY_GUARD_FILENAME
    assert sw.RECOVERY_CLAIM_STATE_FILENAME == persistent_guards.RECOVERY_CLAIM_STATE_FILENAME


# ------------------------------------------------------------------ B-T23
@pytest.mark.parametrize("name", ["jarvis-state-writer.socket", "jarvis-state-writer.service"])
def test_b_t23_units_equal_fixture_byte_for_byte(name):
    deployed = (ROOT / "deploy" / "state" / name).read_bytes()
    fixture = (ROOT / "tests" / "fixtures" / "state_units" / name).read_bytes()
    assert deployed == fixture
    assert b"\r" not in deployed and deployed.endswith(b"\n")


def test_b_t23_unit_content_rules():
    service = (ROOT / "deploy" / "state" / "jarvis-state-writer.service").read_text()
    directives = [line for line in service.splitlines() if not line.startswith("#")]
    assert not [line for line in directives if "ExecStartPre" in line]   # serves while halted
    assert "CapabilityBoundingSet=\n" in service and "AmbientCapabilities=\n" in service
    assert "TasksMax=16" in service and "ProtectProc" not in service
    socket_unit = (ROOT / "deploy" / "state" / "jarvis-state-writer.socket").read_text()
    for line in ("Accept=no", "PassCredentials=yes", "SocketMode=0660", "SocketUser=jarvis-state",
                 "SocketGroup=jarvis", "DirectoryMode=0755", "Backlog=64"):
        assert line + "\n" in socket_unit


# ------------------------------------------------------------------ B-T25
def test_b_t25_failure_count_helpers_match_sweep(tmp_path):
    from core import reconciliation_sweep as rs
    from core.campaign_state import CampaignStateStore
    a = CampaignStateStore(str(tmp_path / "a.db"))
    b = CampaignStateStore(str(tmp_path / "b.db"))
    try:
        assert sw._FAILURE_COUNTS_RESOURCE_KEY == rs._FAILURE_COUNTS_RESOURCE_KEY
        assert sw.PERSISTENT_FAILURE_THRESHOLD == rs.PERSISTENT_FAILURE_THRESHOLD
        for counts in ({}, {"svc": 1}, {"svc": 2, "x": 0}):
            sw._save_failure_counts(a, counts)
            rs._save_failure_counts(b, counts)
            assert sw._load_failure_counts(a) == rs._load_failure_counts(b) == counts
            assert sw._load_failure_counts(b) == rs._load_failure_counts(a)
        ra = a.read(sw._FAILURE_COUNTS_RESOURCE_KEY)
        rb = b.read(sw._FAILURE_COUNTS_RESOURCE_KEY)
        assert (ra.state, ra.payload, ra.generation) == (rb.state, rb.payload, rb.generation)
    finally:
        a.close()
        b.close()


# ------------------------------------------------------------------ B-T27
def _trip_thread(env, out):
    def run():
        start = time.monotonic()
        out["reply"] = call(env, "TRIP", {"reason": "race", "by": "t"})
        out["elapsed"] = time.monotonic() - start
    thread = threading.Thread(target=run)
    thread.start()
    return thread


def test_b_t27a_trip_before_publication_denies_heartbeat(env):
    out = {}

    def hook():
        _trip_thread(env, out).join(timeout=10)
    env.writer.hooks["before_publication"] = hook
    ok, result, _ = _sweep(env)
    assert result["refused"] == "HALTED_DURING_PASS" and _heartbeat(env) is None
    assert out["reply"][1]["code"] == "TRIPPED" and out["elapsed"] <= 2.0


def test_b_t27a_trip_during_publication_waits_then_latches(env):
    out, holder = {}, {}

    def hook():
        holder["thread"] = _trip_thread(env, out)
        time.sleep(0.2)
        assert safety.process_latch_reason() is None    # TRIP is waiting on _LATCH_LOCK
    env.writer.hooks["before_heartbeat_commit"] = hook
    ok, result, _ = _sweep(env)
    holder["thread"].join(timeout=10)
    assert result["swept"] is True and _heartbeat(env) == (1234.5, 0)
    assert safety.process_latch_reason() == "race"
    assert out["reply"][1]["code"] == "TRIPPED" and out["elapsed"] <= 2.0


def test_b_t27b_halt_just_before_publication_read(env):
    env.writer.hooks["before_publication"] = lambda: env.halt.write_bytes(b"")
    ok, result, _ = _sweep(env)
    assert result["refused"] == "HALTED_DURING_PASS" and _heartbeat(env) is None


def test_b_t27b_unverifiable_halt_denies(env, monkeypatch):
    def broken():
        raise binding.BindingError("anchor replaced")
    monkeypatch.setattr(env.writer, "_publication_halt_absent", broken)
    assert _sweep(env)[1]["refused"] == "HALTED_DURING_PASS" and _heartbeat(env) is None


def test_b_t27c_latch_lock_unavailable_for_two_seconds(env):
    ready, release = threading.Event(), threading.Event()

    def hold():
        with safety._LATCH_LOCK:
            ready.set()
            release.wait(10)
    holder = threading.Thread(target=hold)
    env.writer.hooks["before_publication"] = lambda: (holder.start(), ready.wait(5))
    start = time.monotonic()
    ok, result, _ = _sweep(env)
    waited = time.monotonic() - start
    release.set()
    holder.join(timeout=5)
    assert result["refused"] == "HALTED_DURING_PASS" and _heartbeat(env) is None
    assert 1.9 <= waited < 5.0


def test_b_t27d_locked_campaign_db_bounded_and_trip_within_two_seconds(env):
    out, holder, locker = {}, {}, {}

    def lock_db():
        conn = sqlite3.connect(env.paths.claims, isolation_level=None, timeout=0.1)
        conn.execute("BEGIN IMMEDIATE")
        locker["conn"] = conn

    def start_trip():
        holder["thread"] = _trip_thread(env, out)
        holder["t0"] = time.monotonic()
    env.writer.hooks["before_publication"] = lock_db
    env.writer.hooks["before_heartbeat_commit"] = start_trip
    ok, result, _ = _sweep(env)
    publication_end = time.monotonic()
    holder["thread"].join(timeout=10)
    locker["conn"].execute("ROLLBACK")
    locker["conn"].close()
    assert result["refused"] == "HALTED_DURING_PASS" and _heartbeat(env) is None
    assert publication_end - holder["t0"] < 1.5          # ~0.5 s busy timeout
    assert out["reply"][1]["code"] == "TRIPPED" and out["elapsed"] <= 2.0


# ------------------------------------------------------------------ B-T29
CAP_CASES = [
    ("AUDIT_RECORD", intent(), "correlation_id", "c" * 128),
    ("AUDIT_RECORD", intent(), "actor", "a" * 256),
    ("AUDIT_RECORD", intent(), "tool", "t" * 1024),
    ("AUDIT_RECORD", {"phase": "AUTHORIZATION", "correlation_id": "c", "decision": "d",
                      "reason": "r", "risk_tier": 0, "actor": "a"}, "decision", "d" * 64),
    ("AUDIT_RECORD", {"phase": "APPROVAL", "correlation_id": "c", "decision": "d",
                      "reason": "r", "actor": "a", "approval_binding": None,
                      "approval_id": None}, "reason", "r" * 16384),
    ("AUDIT_RECORD", {"phase": "OUTCOME", "correlation_id": "c", "result": None,
                      "error": "e", "actor": "a"}, "error", "e" * 16384),
    ("AUDIT_RECORD", {"phase": "OUTCOME", "correlation_id": "c", "result": None,
                      "error": None, "actor": "a"}, "result", "x" * (131072 - 2)),
    ("LEDGER_LOOKUP", {"mission_id": "m", "step_id": "s", "payload": {}}, "mission_id", "m" * 1024),
    ("LEDGER_LOOKUP", {"mission_id": "m", "step_id": "s", "payload": {}}, "step_id", "s" * 1024),
    ("LEDGER_LOOKUP", {"mission_id": "m", "step_id": "s", "payload": {}}, "payload",
     "p" * (131072 - 2)),
    ("LEDGER_FAIL", {"key": "k", "lease_token": None}, "key", "k" * 2100),
    ("LEDGER_FAIL", {"key": "k", "lease_token": None}, "lease_token", "l" * 128),
    ("AUTONOMY_LOWER", {"level": "OBSERVE", "by": "b"}, "by", "b" * 100),
    # TRIP reason/by are normalized, never refused (COUNCIL-b6r1-trip-sweeprole-r1 Q1).
    ("AUDIT_RECORD_OUTCOME_OVERSIZE", {"correlation_id": "c", "bytes": 131073,
                                       "sha256": "a" * 64, "error": None, "actor": "a"},
     "actor", "a" * 256),
]


@pytest.mark.parametrize("verb,args,field,at_limit", CAP_CASES,
                         ids=[f"{c[0]}-{c[2]}" for c in CAP_CASES])
def test_b_t29_every_field_cap_one_past_the_limit(env, monkeypatch, verb, args, field, at_limit):
    monkeypatch.setattr(safety.KillSwitch, "trip",
                        lambda self, reason, by="operator": pytest.fail("TRIP must not run"))
    over = at_limit + at_limit[-1]
    sp.validate_args(verb, {**args, field: at_limit})            # the limit itself passes
    before = (audit_rows(env), env.autonomy.current())
    socket = sp.CONTROL if verb == "TRIP" else sp.STATE
    raw = sp.canonical({"v": 1, "id": sp.new_request_id(), "verb": verb,
                        "args": {**args, field: over}})
    ok, result, error = raw_call(env, raw, socket=socket)
    assert (ok, error) == (False, sp.ERR_TOO_LARGE)
    assert (audit_rows(env), env.autonomy.current()) == before
    assert safety.process_latch_reason() is None


# ------------------------------------------------------------------ B-T30
def _complete_sql_from_source():
    from core import idempotency
    tree = ast.parse(inspect.getsource(idempotency))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "IdempotencyLedger")
    method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "complete")
    for node in ast.walk(method):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "execute"):
            return node.args[0].value
    raise AssertionError("no execute() in IdempotencyLedger.complete")


def test_b_t30_complete_with_fingerprint_is_the_exact_complete_update(env):
    assert sw._COMPLETE_SQL == _complete_sql_from_source()
    claim = env.ledger.claim("m", "s", {"p": 1})
    key, token = claim.intent.intent_key, claim.intent.lease_token
    fp = payload_hash({"big": "x" * 200000})
    assert len(fp) == 32
    args = {"key": key, "result_fingerprint": fp, "bytes": 200012, "lease_token": "0" * 32}
    assert call(env, "LEDGER_COMPLETE_OVERSIZE", args)[1] == {"outcome": "stale_lease_ignored"}
    assert env.ledger.lookup("m", "s", {"p": 1}).state.value == "in_flight"
    args["lease_token"] = token
    assert call(env, "LEDGER_COMPLETE_OVERSIZE", args)[1] == {"outcome": "applied"}
    record = env.ledger.lookup("m", "s", {"p": 1})
    assert record.state.value == "completed" and record.result_hash == fp
    for bad in ({**args, "bytes": 131072}, {**args, "result_fingerprint": "g" * 32},
                {**args, "result_fingerprint": fp + fp}):
        raw = sp.canonical({"v": 1, "id": sp.new_request_id(), "verb": "LEDGER_COMPLETE_OVERSIZE",
                            "args": bad})
        assert raw_call(env, raw)[2] == sp.ERR_MALFORMED


def test_b_t30_audit_outcome_oversize_typed_and_distinct(env):
    digest = hashlib.sha256(b"x").hexdigest()
    ok, result, _ = call(env, "AUDIT_RECORD_OUTCOME_OVERSIZE", {
        "correlation_id": "c1", "bytes": 131073, "sha256": digest, "error": None,
        "actor": "executor"})
    assert ok
    # an ordinary result that happens to carry the same keys stays distinguishable
    call(env, "AUDIT_RECORD", {"phase": "OUTCOME", "correlation_id": "c2",
                               "result": {"oversize_result": True, "bytes": 131073,
                                          "sha256": digest},
                               "error": None, "actor": "executor"})
    rows = audit_rows(env)
    assert rows[0][2] == "jarvis-peer-oversize:executor"
    assert rows[1][2] == "jarvis-peer:executor"
    assert json.loads(rows[0][3]) == {"result": {"oversize_result": True, "bytes": 131073,
                                                 "sha256": digest}}
    assert env.audit.verify_chain()["intact"] is True
    for bad in ({"bytes": 131072}, {"bytes": True}, {"sha256": digest.upper()},
                {"sha256": digest[:32]}):
        args = {"correlation_id": "c3", "bytes": 131073, "sha256": digest, "error": None,
                "actor": "a", **bad}
        raw = sp.canonical({"v": 1, "id": sp.new_request_id(),
                            "verb": "AUDIT_RECORD_OUTCOME_OVERSIZE", "args": args})
        assert raw_call(env, raw)[2] == sp.ERR_MALFORMED
    over = {"phase": "OUTCOME", "correlation_id": "c4", "result": "x" * 131072, "error": None,
            "actor": "a"}
    raw = sp.canonical({"v": 1, "id": sp.new_request_id(), "verb": "AUDIT_RECORD", "args": over})
    assert raw_call(env, raw)[2] == sp.ERR_TOO_LARGE
    claim = env.ledger.claim("m", "s", {})
    raw = sp.canonical({"v": 1, "id": sp.new_request_id(), "verb": "LEDGER_COMPLETE", "args": {
        "key": claim.intent.intent_key, "result": "x" * 131072,
        "lease_token": claim.intent.lease_token}})
    assert raw_call(env, raw)[2] == sp.ERR_TOO_LARGE
    assert env.ledger.lookup("m", "s", {}).state.value == "in_flight"


def test_b_t30_read_side_truncation_leaves_stored_rows_identical(env):
    big = {"blob": "z" * 40000}
    call(env, "AUDIT_RECORD", intent(payload=big))
    call(env, "AUDIT_RECORD", {"phase": "AUTHORIZATION", "correlation_id": "c1",
                               "decision": "allow", "reason": "q" * 5000, "risk_tier": 1,
                               "actor": "a"})
    stored_before = audit_rows(env)
    ok, result, _ = call(env, "AUDIT_READ_BY_CORRELATION", {"ids": ["c1"]})
    rows = result["rows"]["c1"]
    stored_text = stored_before[0][3].encode("utf-8")
    assert rows[0]["payload_json"] == {"payload_truncated": True, "bytes": len(stored_text),
                                       "sha256": hashlib.sha256(stored_text).hexdigest()}
    assert rows[1]["reason"]["reason_truncated"] is True and rows[1]["reason"]["bytes"] == 5000
    assert result["rows_truncated"] is False
    assert audit_rows(env) == stored_before
    assert env.audit.verify_chain()["intact"] is True


def test_b_t30_read_side_rows_dropped_when_reply_too_large(env, monkeypatch):
    monkeypatch.setattr(sw, "AUDIT_RATE_BURST", 1000.0)
    env.writer._buckets.clear()
    for i in range(14):
        env.audit.record_intent("c1", actor="a", tool="t", payload={"blob": "w" * 15000})
    ok, result, _ = call(env, "AUDIT_READ_BY_CORRELATION", {"ids": ["c1"]})
    assert ok and result["rows_truncated"] is True
    assert 0 < len(result["rows"]["c1"]) < 14
    assert len(env.audit.conn.execute("SELECT * FROM audit_log").fetchall()) == 14


# ------------------------------------------------------------- misc / hooks
def test_ping_and_internal_error_mapping(env, monkeypatch):
    assert call(env, "PING", {})[1] == {"writer_pid": 99, "boot_id": "boot"}

    def boom(*a, **k):
        raise RuntimeError("disk")
    monkeypatch.setattr(env.audit, "record_intent", boom)
    assert call(env, "AUDIT_RECORD", intent())[2] == sp.ERR_INTERNAL


def test_no_halt_removal_or_raise_paths_in_writer_source():
    source = inspect.getsource(sw)
    tree = ast.parse(source)
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    for node in calls:
        if isinstance(node.func, ast.Attribute) and node.func.attr in ("unlink", "remove",
                                                                        "rmdir", "replace"):
            raise AssertionError(f"filesystem removal call in writer: {ast.dump(node)}")
        for kw in node.keywords:
            if kw.arg == "operator":
                assert isinstance(kw.value, ast.Constant) and kw.value.value is False
    assert "request_raise" not in source and "set_level(" in source


def test_b_t26_supervisor_channel_is_two_pipes_no_socketpair():
    source = inspect.getsource(sw.StatusSupervisor) + inspect.getsource(sw.run_status_child)
    tree = ast.parse(inspect.getsource(sw))
    assert not [n for n in ast.walk(tree) if isinstance(n, ast.Attribute) and n.attr == "socketpair"]
    assert source.count("os.pipe()") >= 3      # two supervisor pairs + one per status child

# ------------------------------------------------- review F3: startup order
def _fake_main_env(monkeypatch, order, *, startup_error=None, supervisor_error=None):
    class Sup:
        def close(self):
            order.append("supervisor.close")

    def listeners(environ):
        order.append("listeners")
        return {sp.CONTROL: object(), sp.STATE: object()}

    def startup(environ):
        order.append("startup_checks")
        if startup_error:
            raise startup_error
        return types.SimpleNamespace(reader_uid=READER_UID), sw.StatePaths("/srv/jarvis/state")

    def supervisor(**kwargs):
        order.append("supervisor.start")
        if supervisor_error:
            raise supervisor_error
        return Sup()

    def store(name):
        def build(*args, **kwargs):
            order.append(name)
            return types.SimpleNamespace(conn=None, _broken=False)
        return build

    def control(writer, listener, stop):
        order.append("serve_control")
        stop.wait(5)

    def state(writer, listener, stop):
        order.append("serve_state")

    monkeypatch.setattr(sw, "listeners_from_env", listeners)
    monkeypatch.setattr(sw, "startup_checks", startup)
    monkeypatch.setattr(sw.StatusSupervisor, "start", staticmethod(supervisor))
    monkeypatch.setattr(sw, "AuditLog", store("AuditLog"))
    monkeypatch.setattr(sw, "AutonomyDial", store("AutonomyDial"))
    monkeypatch.setattr(sw, "IdempotencyLedger", store("IdempotencyLedger"))
    monkeypatch.setattr(sw, "bound_store_timeouts", lambda a, l: order.append("timeouts"))
    monkeypatch.setattr(sw, "serve_control", control)
    monkeypatch.setattr(sw, "serve_state", state)
    monkeypatch.setattr(sw.signal, "signal", lambda *a: None)


def test_f3_main_forks_supervisor_before_any_store_or_thread(monkeypatch):
    order = []
    _fake_main_env(monkeypatch, order)
    assert sw.main(environ={}) == 0
    sup = order.index("supervisor.start")
    assert order[:3] == ["listeners", "startup_checks", "supervisor.start"]
    for later in ("AuditLog", "AutonomyDial", "IdempotencyLedger", "timeouts", "serve_control",
                  "serve_state"):
        assert order.index(later) > sup, order
    assert order.index("timeouts") > order.index("IdempotencyLedger")
    assert order[-1] == "supervisor.close"


def test_f3_main_refusals_build_nothing(monkeypatch):
    order = []
    _fake_main_env(monkeypatch, order, startup_error=sw.StartupRefused("protocol 1"))
    assert sw.main(environ={}) == 78
    assert order == ["listeners", "startup_checks"]
    order = []
    _fake_main_env(monkeypatch, order, supervisor_error=OSError("fork failed"))
    assert sw.main(environ={}) == 1
    assert order == ["listeners", "startup_checks", "supervisor.start"]


def test_f3_supervisor_refuses_with_open_sqlite_descriptor(monkeypatch):
    # Pin the single-thread precondition so this test exercises the SQLite-descriptor refusal itself:
    # in a full suite run earlier tests leave threads alive, and the supervisor would (correctly, fail
    # closed) refuse first for "not single-threaded" (Linux full run on 6fbec6f, 2026-12-11).
    monkeypatch.setattr(sw.threading, "active_count", lambda: 1)
    monkeypatch.setattr(sw, "open_sqlite_descriptors", lambda: ["/srv/jarvis/state/jarvis_audit.db"])
    monkeypatch.setattr(sw.os, "fork", lambda: pytest.fail("must not fork"), raising=False)
    with pytest.raises(RuntimeError, match="SQLite"):
        sw.StatusSupervisor.start()


def test_f3_open_sqlite_descriptor_scan(tmp_path, monkeypatch):
    fd_dir = tmp_path / "fd"
    fd_dir.mkdir()
    links = {"3": "/srv/jarvis/state/jarvis_audit.db-wal", "4": "pipe:[1]", "5": "/x/y.db"}
    monkeypatch.setattr(sw.os, "listdir", lambda d: list(links))
    monkeypatch.setattr(sw.os, "readlink", lambda p: links[os.path.basename(p)])
    assert sorted(sw.open_sqlite_descriptors(str(fd_dir))) == ["/srv/jarvis/state/jarvis_audit.db-wal",
                                                              "/x/y.db"]
    monkeypatch.setattr(sw.os, "listdir", lambda d: (_ for _ in ()).throw(OSError("no proc")))
    assert sw.open_sqlite_descriptors(str(fd_dir)) != []          # unreadable refuses


def test_l3_fd_scan_refuses_unreadable_links_and_counts_deleted_files(tmp_path, monkeypatch):
    import errno as errno_mod
    links = {"3": PermissionError(errno_mod.EACCES, "denied"), "4": "pipe:[1]"}

    def readlink(path):
        value = links[os.path.basename(path)]
        if isinstance(value, BaseException):
            raise value
        return value
    monkeypatch.setattr(sw.os, "listdir", lambda d: list(links))
    monkeypatch.setattr(sw.os, "readlink", readlink)
    found = sw.open_sqlite_descriptors(str(tmp_path))
    assert len(found) == 1 and found[0].startswith("unreadable 3:")     # EACCES refuses
    links.clear()
    links.update({"5": FileNotFoundError(errno_mod.ENOENT, "gone"), "6": "pipe:[2]"})
    assert sw.open_sqlite_descriptors(str(tmp_path)) == []              # closed fd skipped
    links.clear()
    links.update({"7": "/srv/jarvis/state/jarvis_audit.db (deleted)",
                  "8": "/srv/jarvis/state/x.db-shm (deleted)", "9": "/tmp/notes (deleted)"})
    assert sorted(sw.open_sqlite_descriptors(str(tmp_path))) == [
        "/srv/jarvis/state/jarvis_audit.db", "/srv/jarvis/state/x.db-shm"]


# --------------------------------------------- review F4: lost heartbeat CAS
def test_f4_lost_heartbeat_write_is_not_credited(env, monkeypatch):
    monkeypatch.setattr(sw, "write_heartbeat", lambda cs, now: None)     # lost race / no row
    ok, result, _ = _sweep(env, (1, 1))
    assert result["swept"] is False and result["refused"] == "HALTED_DURING_PASS"
    assert result["heartbeat_at"] is None


def test_f4_heartbeat_overwritten_by_other_time_is_not_credited(env, monkeypatch):
    from infrastructure import persistent_guards as pg
    monkeypatch.setattr(sw, "write_heartbeat", lambda cs, now: pg.write_heartbeat(cs, now - 1.0))
    ok, result, _ = _sweep(env, (1, 1))
    assert result["swept"] is False and result["refused"] == "HALTED_DURING_PASS"


# ------------------------------------------ review F5: READ_RECENT budget
def test_f5_read_recent_reason_budget_and_row_dropping(env, monkeypatch):
    long_reason = "\u0905" * 16000
    for i in range(12):
        env.audit.record_authorization(f"c{i}", "allow", long_reason, risk_tier=1, actor="a")
    env.audit.record_authorization("short", "allow", "fine", risk_tier=1, actor="a")
    stored = audit_rows(env)
    ok, result, _ = call(env, "AUDIT_READ_RECENT", {"limit": 200})
    assert ok and result["rows_truncated"] is False and len(result["rows"]) == 13
    assert result["rows"][0]["reason"] == "fine"
    encoded = long_reason.encode("utf-8")
    assert result["rows"][1]["reason"] == {"reason_truncated": True, "bytes": len(encoded),
                                           "sha256": hashlib.sha256(encoded).hexdigest()}
    assert audit_rows(env) == stored
    monkeypatch.setattr(sp, "READ_REASON_BUDGET", 10 ** 9)          # force the size budget
    ok, result, _ = call(env, "AUDIT_READ_RECENT", {"limit": 200})
    assert ok and result["rows_truncated"] is True and 0 < len(result["rows"]) < 13
    assert result["rows"][0]["reason"] == "fine"                     # newest kept, oldest dropped


# --------------------------------------------- review F7: request deadline
def test_f7_state_request_over_deadline_gets_no_reply(env, monkeypatch):
    def slow_verify():
        env.mono.now += sp.STATE_DEADLINE + 0.5
        return {"intact": True}
    monkeypatch.setattr(env.audit, "verify_chain", slow_verify)
    raw = sp.encode_request("AUDIT_VERIFY", {})
    assert env.writer.serve_request(sp.STATE, raw, peer()) is None
    fast = sp.encode_request("AUDIT_READ_RECENT", {"limit": 1})
    assert env.writer.serve_request(sp.STATE, fast, peer()) is not None


def test_f7_sweep_deadline_is_300_seconds(env, monkeypatch):
    def slow_check():
        env.mono.now += 200
        return False
    env.writer.supervisor = types.SimpleNamespace(check=slow_check)
    raw = sp.encode_request("SWEEP_PASS", sweep_args())
    assert env.writer.serve_request(sp.STATE, raw, peer(sweep=FakeAdmission())) is not None
    env.mono.now += 200
    env.writer.supervisor = types.SimpleNamespace(check=lambda: (setattr(env.mono, "now",
                                                  env.mono.now + 301), False)[1])
    raw = sp.encode_request("SWEEP_PASS", sweep_args())
    assert env.writer.serve_request(sp.STATE, raw, peer(sweep=FakeAdmission((5, 5)))) is None


def test_f7_control_socket_replies_are_never_dropped(env, monkeypatch):
    raw = sp.encode_request("PING", {})
    monkeypatch.setattr(env.writer, "monotonic", iter([0.0, 999.0]).__next__)
    assert env.writer.serve_request(sp.CONTROL, raw, peer()) is not None


def test_f7_store_busy_timeouts_bounded(env):
    sw.bound_store_timeouts(env.audit, env.ledger)
    assert env.audit.conn.execute("PRAGMA busy_timeout").fetchone()[0] == 8000
    assert env.ledger.conn.execute("PRAGMA busy_timeout").fetchone()[0] == 8000
    assert sw.STORE_BUSY_TIMEOUT_MS < sp.STATE_DEADLINE * 1000

# ------------------- B-T11 (COUNCIL-b6r1-trip-sweeprole-r1 Q1): TRIP normalization
SUFFIX = sp.TRUNCATION_SUFFIX


def _raw_trip(reason_json, by_json, rid=None):
    """A canonical, in-cap TRIP frame built by hand (bypasses client
    normalization; the JSON string literals may carry escaped surrogates/NUL)."""
    rid = rid or sp.new_request_id()
    raw = ('{"v":1,"id":"%s","verb":"TRIP","args":{"reason":%s,"by":%s}}\n'
           % (rid, reason_json, by_json)).encode("ascii")
    assert sp.canonical(json.loads(raw)) == raw          # canonical frame
    return rid, raw


def _persisted(env):
    with sqlite3.connect(env.db) as conn:
        value, updated_by = conn.execute("SELECT value, updated_by FROM safety_state").fetchone()
        epoch = conn.execute("SELECT epoch FROM safety_enrollment").fetchone()[0]
    conn.close()
    witness = json.loads(Path(f"{env.db}.witness").read_bytes())
    return value, updated_by, epoch, witness


@pytest.mark.parametrize("reason_json,by_json,reason,by", [
    (json.dumps("r" * 600), json.dumps("b" * 150),
     "r" * (500 - len(SUFFIX)) + SUFFIX, "b" * (100 - len(SUFFIX)) + SUFFIX),
    ('"bad \\ud800 reason \\udfff"', '"by \\udc00"', "bad \ufffd reason \ufffd", "by \ufffd"),
    ('"pair \\ud83d\\ude00 ok"', '"op\\u0000x"', "pair \U0001F600 ok", "op\ufffdx"),
    ('"nul \\u0000 kept"', '"b"', "nul \x00 kept", "b"),
    (json.dumps("e" * 500), json.dumps("f" * 100), "e" * 500, "f" * 100),       # exact limits
    (json.dumps("e" * 501), json.dumps("f" * 101),
     "e" * (500 - len(SUFFIX)) + SUFFIX, "f" * (100 - len(SUFFIX)) + SUFFIX),
    ('"' + "\\ud800" * 600 + '"', '"x"', "\ufffd" * (500 - len(SUFFIX)) + SUFFIX, "x"),
], ids=["overlength", "lone_surrogates", "pair_and_nul_by", "nul_reason", "exact_limit",
        "one_over", "surrogates_then_truncate"])
def test_b_t11_trip_normalizes_and_always_trips(env, reason_json, by_json, reason, by):
    rid, raw = _raw_trip(reason_json, by_json)
    reply = sp.decode_reply(env.writer.handle(sp.CONTROL, raw, peer()), rid)
    assert reply[0] is True and reply[1]["code"] == "TRIPPED"
    assert len(reason) <= 500 and len(by) <= 100
    assert safety.process_latch_reason() == (reason or "trip requested")
    value, updated_by, epoch, witness = _persisted(env)
    assert value == "TRIPPED" and updated_by == "jarvis-peer:" + by
    assert witness["state"] == "TRIPPED" and witness["epoch"] == epoch
    assert reply[1]["database"]["epoch"] == reply[1]["witness"]["epoch"] == epoch


def test_b_t11_normalize_trip_text_unit():
    assert sp.normalize_trip_text("a\ud83d\ude00b", 500, keep_nul=True) == "a\U0001F600b"
    assert sp.normalize_trip_text("\ude00\ud83d", 500, keep_nul=True) == "\ufffd\ufffd"
    assert sp.normalize_trip_text("a\x00", 100, keep_nul=False) == "a\ufffd"
    assert sp.normalize_trip_text("a\x00", 500, keep_nul=True) == "a\x00"
    cut = sp.normalize_trip_text("\U0001F600" * 200, 100, keep_nul=False)
    assert len(cut) == 100 and cut.endswith(SUFFIX)
    assert sp.normalize_trip_args({"reason": "r", "by": "b"}) == {"reason": "r", "by": "b"}


def _no_trip(monkeypatch):
    calls = []
    sink = safety.SinkResult("CONFIRMED", "read_back", 1)
    ok = safety.TripResult("TRIPPED", "0" * 32, None, sink, sink)
    monkeypatch.setattr(safety.KillSwitch, "trip",
                        lambda self, reason, by="operator": calls.append((reason, by)) or ok)
    return calls


def test_b_t11_trip_still_refuses_invalid_requests_without_a_trip(env, monkeypatch):
    calls = _no_trip(monkeypatch)
    rid = sp.new_request_id()
    cases = [
        (sp.canonical({"v": 1, "id": rid, "verb": "TRIP", "args": {"reason": 5, "by": "b"}}),
         sp.CONTROL, peer(), sp.ERR_MALFORMED),                                   # wrong type
        (sp.canonical({"v": 1, "id": rid, "verb": "TRIP", "args": {"reason": "r", "by": None}}),
         sp.CONTROL, peer(), sp.ERR_MALFORMED),
        (sp.canonical({"v": 1, "id": rid, "verb": "TRIP", "args": {"by": "b", "reason": "r"}}),
         sp.CONTROL, peer(), sp.ERR_MALFORMED),                                   # key order
        (sp.canonical({"v": 1, "id": rid, "verb": "TRIP",
                       "args": {"reason": "r", "by": "b", "x": 1}}),
         sp.CONTROL, peer(), sp.ERR_MALFORMED),                                   # extra key
        (b'{"v":1, "id":"%s","verb":"TRIP","args":{"reason":"r","by":"b"}}\n' % rid.encode(),
         sp.CONTROL, peer(), sp.ERR_MALFORMED),                                   # non-canonical
        (sp.canonical({"v": 1, "id": rid, "verb": "TRIP",
                       "args": {"reason": "r" * sp.REQUEST_CAP, "by": "b"}}),
         sp.CONTROL, peer(), sp.ERR_TOO_LARGE),                                   # over-cap frame
        (sp.canonical({"v": 1, "id": rid, "verb": "TRIP", "args": {"reason": "r", "by": "b"}}),
         sp.STATE, peer(), sp.ERR_WRONG_SOCKET),
        (sp.canonical({"v": 1, "id": rid, "verb": "TRIP", "args": {"reason": "r", "by": "b"}}),
         sp.CONTROL, peer(uid=1002), sp.ERR_PEER),                                # unauthenticated
        (sp.canonical({"v": 1, "id": rid, "verb": "TRIP", "args": {"reason": "r", "by": "b"}}),
         sp.CONTROL, peer(creds=None), sp.ERR_PEER),
    ]
    for raw, socket_name, who, code in cases:
        value = json.loads(env.writer.handle(socket_name, raw, who))
        assert (value["ok"], value["error"]) == (False, code), code
    assert calls == []
    # replay: the first admission trips (stubbed), the repeat is refused without a trip
    rid2, raw = _raw_trip('"r"', '"b"')
    assert json.loads(env.writer.handle(sp.CONTROL, raw, peer()))["ok"] is True
    assert json.loads(env.writer.handle(sp.CONTROL, raw, peer()))["error"] == sp.ERR_REPLAY
    assert calls == [("r", "jarvis-peer:b")]

# --------------------- F-ALIGN-3: journal lines for accepted TRIP / SWEEP_PASS
import re as _re

TRIP_LINE = _re.compile(
    r"STATE-WRITER-TRIP peer_uid=(\d+) peer_pid=(\d+) code=([A-Z_]+) epoch=(\d+|-) "
    r"correlation_id=([0-9a-f]{32}|-) reason_len=(\d+) reason_sha256=([0-9a-f]{64})")
SWEEP_LINE = _re.compile(
    r"STATE-WRITER-SWEEP peer_uid=(\d+) peer_pid=(\d+) "
    r"cgroup=0::/system\.slice/jarvis-reconciliation-sweep\.service swept=(true|false) "
    r"refused=([A-Z_]+|-) heartbeat_at=(\S+)")


def _lines(env, prefix):
    return [l for l in env.log.getvalue().splitlines() if l.startswith(prefix)]


def test_falign3_accepted_trip_logs_one_structured_line_without_free_text(env):
    secret = "operator reason with words " + "x" * 600
    ok, result, _ = call(env, "TRIP", {"reason": secret, "by": "proof"})
    assert ok and result["code"] == "TRIPPED"
    lines = _lines(env, "STATE-WRITER-TRIP")
    assert len(lines) == 1
    match = TRIP_LINE.fullmatch(lines[0])
    assert match, lines[0]
    normalized = sp.normalize_trip_args({"reason": secret, "by": "proof"})["reason"]
    assert match.groups() == (str(READER_UID), str(READER_PID), "TRIPPED", "1",
                              result["correlation_id"], str(len(normalized)),
                              hashlib.sha256(normalized.encode("utf-8")).hexdigest())
    assert "operator reason" not in env.log.getvalue() and "proof" not in lines[0]


def test_falign3_degraded_trip_logged_and_refused_trip_not_logged(env, monkeypatch):
    call(env, "TRIP", {"reason": "r", "by": "b"}, socket=sp.STATE)          # refused: wrong socket
    call(env, "TRIP", {"reason": "r", "by": "b"}, who=peer(uid=1002))       # refused: peer
    assert _lines(env, "STATE-WRITER-TRIP") == []
    failed = safety.SinkResult("FAILED", "test", None, "X")
    monkeypatch.setattr(safety, "_trip_witness", lambda current: failed)
    ok, result, _ = call(env, "TRIP", {"reason": "r", "by": "b"})
    assert ok and result["code"] == "HALT_PERSIST_DEGRADED"
    match = TRIP_LINE.fullmatch(_lines(env, "STATE-WRITER-TRIP")[0])
    assert match.group(3) == "HALT_PERSIST_DEGRADED" and match.group(4) == "1"


def test_falign3_accepted_sweep_logs_outcome_refused_peer_not_logged(env):
    ok, result, _ = _sweep(env, (1, 1))
    assert result["swept"] is True
    env.mono.now += 200
    env.writer.supervisor = FakeSupervisor([False])
    _sweep(env, (2, 1))
    _sweep(env, (2, 1))                                    # ERR_SWEEP_RATE: not accepted
    call(env, "SWEEP_PASS", sweep_args(), who=peer(sweep=None))   # ERR_SWEEP_PEER
    lines = _lines(env, "STATE-WRITER-SWEEP")
    assert len(lines) == 2
    first, second = (SWEEP_LINE.fullmatch(l) for l in lines)
    assert first.groups() == (str(READER_UID), str(READER_PID), "true", "-", "1234.5")
    assert second.groups() == (str(READER_UID), str(READER_PID), "false", "HALTED", "-")


def test_falign3_sweep_internal_error_still_logged(env, monkeypatch):
    def boom():
        raise RuntimeError("disk")
    monkeypatch.setattr(env.audit, "verify_chain", boom)
    assert _sweep(env, (1, 1))[2] == sp.ERR_INTERNAL
    match = SWEEP_LINE.fullmatch(_lines(env, "STATE-WRITER-SWEEP")[0])
    assert match.group(3, 4, 5) == ("false", "INTERNAL", "-")