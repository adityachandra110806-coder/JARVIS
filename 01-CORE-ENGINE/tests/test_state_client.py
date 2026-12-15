"""WP-C: core.state_client (CONTRACT-B6-R1 3.2 client, 3.4a, 3.4b, 3.9).

Hermetic (W): a real StateWriter behind an in-process transport, scripted
transports, and fake socket/filesystem seams for the CQ-2 transport checks.
Covers C-T9 (seams), C-T11, C-T26, C-T31 (r1_required), C-T32/C-T33/C-T34/
C-T38 at the client/writer boundary.
"""

import hashlib
import json
import socket
import sqlite3
import stat
import struct
from types import SimpleNamespace

import pytest

from core import state_client as sc
from core import state_protocol as sp
from core.autonomy import AutonomyDial, AutonomyLevel, AutonomyViolation
from core.idempotency import (
    ClaimResult,
    IdempotencyLedger,
    IntentRecord,
    LeaseOutcome,
    ResumeAction,
    payload_hash,
)
from core.state_protocol import (
    StateWriterRefused,
    StateWriterUnauthenticated,
    StateWriterUnavailable,
    StateWriterUncertain,
)
from tests._r1_support import DAEMON_UID, STORE_GID, ScriptedTransport, Writer

SUFFIX = sp.TRUNCATION_SUFFIX


@pytest.fixture
def w(tmp_path, monkeypatch):
    writer = Writer(tmp_path, monkeypatch)
    yield writer
    writer.close()


def rows(w, cid):
    with sqlite3.connect(w.paths.audit) as conn:
        return conn.execute("SELECT phase, actor, decision, reason, payload_json FROM audit_log "
                            "WHERE correlation_id=? ORDER BY seq", (cid,)).fetchall()


def sized(n):
    """A dict whose canonical value encoding is exactly n bytes."""
    value = {"x": "a" * (n - 8)}
    assert len(sp.value_bytes(value)) == n
    return value


# ------------------------------------------------------------ C-T11 types
def test_c_t11_remote_types_equal_local_types(w, tmp_path):
    audit = sc.RemoteAuditLog(w.client, w.paths.audit)
    dial = sc.RemoteAutonomyDial(w.client, w.paths.autonomy)
    ledger = sc.RemoteIdempotencyLedger(w.client, str(tmp_path / "x.db"))
    local = IdempotencyLedger(str(tmp_path / "local.db"))
    try:
        assert type(audit.record_intent("C1", actor="runner", tool="noop", payload={"a": 1})) is str
        assert type(audit.record_authorization("C1", "allow", "ok")) is str
        assert type(audit.record_approval("C1", "approve", "ok")) is str
        assert type(audit.record_outcome("C1", result={"r": 1})) is str
        chain = audit.verify_chain()
        assert chain["intact"] is True and chain.keys() == w.audit.verify_chain().keys()
        assert dial.current() is AutonomyLevel.OBSERVE
        assert isinstance(dial, AutonomyDial)
        payload = {"step": 1}
        assert ledger.lookup("M", "s1", payload) is None
        action = ledger.resume_action("M", "s1", payload)
        assert action is local.resume_action("M", "s1", payload)
        claim = ledger.claim("M", "s1", payload, correlation_id="C1")
        local_claim = local.claim("M", "s1", payload, correlation_id="C1")
        assert type(claim) is ClaimResult and type(claim.intent) is IntentRecord
        assert claim.action is local_claim.action is ResumeAction.RUN
        assert claim.intent.intent_key == local_claim.intent.intent_key
        outcome = ledger.complete(claim.intent.intent_key, {"ok": 1}, claim.intent.lease_token)
        assert outcome is LeaseOutcome.APPLIED
        found = ledger.lookup("M", "s1", payload)
        assert type(found) is IntentRecord and found.result_hash == payload_hash({"ok": 1})
        assert ledger.fail(claim.intent.intent_key, "wrong-token") is LeaseOutcome.STALE_LEASE_IGNORED
    finally:
        local.close()
    # actor sent without prefix; the writer prefixes it
    assert [r[1] for r in rows(w, "C1")] == [
        "jarvis-peer:runner", "jarvis-peer:trust_engine", "jarvis-peer:operator",
        "jarvis-peer:executor"]


def test_c_t11_conn_and_begin_refused(w):
    audit = sc.RemoteAuditLog(w.client, "/x/jarvis_audit.db")
    with pytest.raises(StateWriterRefused):
        audit.conn
    with pytest.raises(StateWriterRefused):
        sc.RemoteIdempotencyLedger(w.client).begin("M", "s", {})
    ledger = sc.RemoteIdempotencyLedger(w.client)
    with pytest.raises(StateWriterRefused):
        ledger.claim("M", "s", {}, lease_seconds=5)
    with pytest.raises(StateWriterRefused):
        ledger.claim("M", "s", {}, max_attempts=9)
    with pytest.raises(StateWriterRefused):
        ledger.resume_action("M", "s", {}, max_attempts=9)
    assert audit.db_path == "/x/jarvis_audit.db"


def test_read_recent_and_by_correlation(w):
    audit = sc.RemoteAuditLog(w.client)
    audit.record_intent("C20", actor="r", tool="t", payload={"big": "y" * 40000})
    audit.record_authorization("C20", "allow", "fine")
    recent = audit.read_recent(5)
    assert [r["phase"] for r in recent] == ["authorization", "intent"]
    assert recent[0]["actor"] == "jarvis-peer:trust_engine"
    rows_ = audit.read_by_correlation("C20")
    assert rows_[0]["payload_json"]["payload_truncated"] is True
    assert rows_[1]["reason"] == "fine"
    assert audit.read_by_correlation("NOPE") == []


def test_read_recent_accepts_object_reason_and_rows_truncated():
    """Contract r2.4 3.4 / RESULT-B review round 2 L5: AUDIT_READ_RECENT rows may
    carry a reason truncation object and the reply carries rows_truncated."""
    row = {"seq": 3, "correlation_id": "C", "phase": "authorization", "actor": "jarvis-peer:a",
           "tool": None, "decision": "allow",
           "reason": {"reason_truncated": True, "bytes": 9000, "sha256": "a" * 64},
           "risk_tier": None, "recorded_at": 1.0}
    replies = [{"rows": [row], "rows_truncated": True}, {"rows": [row]}]
    client = sc.StateClient(DAEMON_UID, STORE_GID,
                            transport=ScriptedTransport(lambda verb, args: replies.pop(0)))
    audit = sc.RemoteAuditLog(client)
    assert audit.read_recent(200) == [row]
    with pytest.raises(StateWriterUnavailable):
        audit.read_recent(200)          # rows_truncated missing: malformed


# ---------------------------------------------------------------- C-T26
def test_c_t26_autonomy_operator_raise_refused_and_errors_observe(w):
    dial = sc.RemoteAutonomyDial(w.client, "/s/jarvis_autonomy.db")
    assert dial.db_path == "/s/jarvis_autonomy.db" and dial._broken is False
    with pytest.raises(StateWriterRefused, match="operator raise not available"):
        dial.set_level(AutonomyLevel.ACT_AND_REPORT, by="x", operator=True)
    with pytest.raises(AutonomyViolation):
        dial.set_level(AutonomyLevel.PROPOSE, by="x")
    assert dial.set_level(AutonomyLevel.OBSERVE, by="b" * 300) is AutonomyLevel.OBSERVE
    with sqlite3.connect(w.paths.autonomy) as conn:
        set_by = conn.execute("SELECT set_by FROM autonomy_state").fetchone()[0]
    assert set_by == "jarvis-peer:" + "b" * (100 - len(SUFFIX)) + SUFFIX
    for method in (lambda: dial.request_raise(AutonomyLevel.PROPOSE, "r"), dial.pending_requests):
        with pytest.raises(StateWriterRefused):
            method()

    def broken(verb, args):
        raise sc.TransportError("TIMEOUT")

    dead = sc.RemoteAutonomyDial(sc.StateClient(DAEMON_UID, STORE_GID,
                                                transport=ScriptedTransport(broken)))
    assert dead.current() is AutonomyLevel.OBSERVE
    assert dead.permits_execution(0) is False


# ------------------------------------------------- C-T32 / C-T33 / C-T38
def test_c_t32_pre_dispatch_overflow_refused_before_sending(w):
    audit = sc.RemoteAuditLog(w.client)
    ledger = sc.RemoteIdempotencyLedger(w.client)
    big = sized(sp.VALUE_CAP + 1)
    with pytest.raises(StateWriterRefused) as err:
        audit.record_intent("C2", actor="runner", tool="noop", payload=big)
    assert err.value.code == "TOO_LARGE:payload"
    with pytest.raises(StateWriterRefused) as err:
        ledger.claim("M", "s" * 1025, {}, correlation_id="C2")
    assert err.value.code == "TOO_LARGE:step_id"
    with pytest.raises(StateWriterRefused) as err:
        ledger.lookup("M", "s", big)
    assert err.value.code == "TOO_LARGE:payload"
    assert w.transport.sent == []
    assert rows(w, "C2") == []


def test_c_t33_unicode_round_trip_and_equal_intent_keys(w):
    audit = sc.RemoteAuditLog(w.client)
    ledger = sc.RemoteIdempotencyLedger(w.client)
    payload = {"text": "नमस्ते दुनिया 🚀", "ints": {2: "b", 1: "a"}, "nested": {"é": [1, 2.5, None]}}
    audit.record_intent("C3", actor="रनर", tool="noop", payload=payload)
    audit.record_authorization("C3", "allow", "कारण 🚀")
    stored = rows(w, "C3")
    assert stored[0][1] == "jarvis-peer:रनर"
    assert json.loads(stored[0][4]) == sc.normalize(payload)
    assert stored[1][3] == "कारण 🚀"
    claim = ledger.claim("M", "s", payload, correlation_id="C3")
    assert claim.intent.intent_key == ledger.local_intent_key("M", "s", payload)
    # non-str keys normalized identically on both sides
    assert sc.normalize({2: "b", 1: "a"}) == {"1": "a", "2": "b"}


def test_c_t38_long_reason_truncated_and_unnormalizable_refused(w):
    audit = sc.RemoteAuditLog(w.client)
    audit.record_intent("C4", actor="runner", tool="noop", payload={})
    audit.record_authorization("C4", "allow", "r" * 20000)
    audit.record_approval("C4", "approve", "p" * 20000)
    stored = rows(w, "C4")
    assert [r[0] for r in stored] == ["intent", "authorization", "approval"]
    for row in stored[1:]:
        assert len(row[3]) == sp.TRUNCATION_KEEP + len(SUFFIX) and row[3].endswith(SUFFIX)
    with pytest.raises(StateWriterRefused) as err:
        audit.record_intent("C5", actor="runner", tool="noop", payload={1: "a", "b": 2})
    assert err.value.code == "UNNORMALIZABLE"
    assert rows(w, "C5") == []


# --------------------------------------------------------------- C-T34
def test_c_t34_outcome_at_and_over_the_cap(w):
    audit = sc.RemoteAuditLog(w.client)
    at, over = sized(sp.VALUE_CAP), sized(sp.VALUE_CAP + 1)
    audit.record_outcome("C6", result=at)
    audit.record_outcome("C7", result=over, error=None)
    ordinary = rows(w, "C6")[0]
    assert ordinary[1] == "jarvis-peer:executor" and json.loads(ordinary[4]) == {"result": at}
    oversize = rows(w, "C7")[0]
    digest = hashlib.sha256(sp.value_bytes(over)).hexdigest()
    assert oversize[1] == "jarvis-peer-oversize:executor"
    assert json.loads(oversize[4]) == {"result": {"oversize_result": True,
                                                  "bytes": sp.VALUE_CAP + 1, "sha256": digest}}
    assert oversize[2] == "ok"
    # an ordinary result shaped like the envelope stays ordinary
    shaped = {"oversize_result": True, "bytes": 5, "sha256": "0" * 64}
    audit.record_outcome("C8", result=shaped, error="boom")
    row = rows(w, "C8")[0]
    assert row[1] == "jarvis-peer:executor" and row[2] == "error"
    assert json.loads(row[4]) == {"result": shaped}
    assert audit.verify_chain()["intact"] is True


def test_c_t34_long_unicode_errors_shortened_to_fit(w):
    audit = sc.RemoteAuditLog(w.client)
    audit.record_outcome("C9", result=None, error="त" * 20000)
    row = rows(w, "C9")[0]
    assert row[2] == "error" and row[3].endswith(SUFFIX)
    assert len(row[3]) == sp.TRUNCATION_KEEP + len(SUFFIX)
    # encoding alone exceeds the frame: near-cap result + 16000 chars x 6 bytes
    audit.record_outcome("C10", result=sized(sp.VALUE_CAP - 64), error="त" * 16000)
    row = rows(w, "C10")[0]
    assert row[2] == "error" and row[3].endswith(SUFFIX) and len(row[3]) < 16000
    audit.record_outcome("C11", result=sized(sp.VALUE_CAP + 10), error="🚀" * 20000)
    row = rows(w, "C11")[0]
    assert row[1].startswith("jarvis-peer-oversize:") and row[2] == "error"
    assert row[3].endswith(SUFFIX)
    assert audit.verify_chain()["intact"] is True


def test_c_t34_ledger_complete_oversize_fingerprint_and_stale_lease(w):
    ledger = sc.RemoteIdempotencyLedger(w.client)
    over, at = sized(sp.VALUE_CAP + 1), sized(sp.VALUE_CAP)
    claim = ledger.claim("M", "big", {"p": 1}, correlation_id="C12")
    assert ledger.complete(claim.intent.intent_key, over, "stale") is LeaseOutcome.STALE_LEASE_IGNORED
    assert ledger.lookup("M", "big", {"p": 1}).result_hash is None
    assert ledger.complete(claim.intent.intent_key, over,
                           claim.intent.lease_token) is LeaseOutcome.APPLIED
    assert w.transport.sent[-1][1] == "LEDGER_COMPLETE_OVERSIZE"
    assert ledger.lookup("M", "big", {"p": 1}).result_hash == payload_hash(sc.normalize(over))
    claim2 = ledger.claim("M", "at", {"p": 2}, correlation_id="C13")
    assert ledger.complete(claim2.intent.intent_key, at,
                           claim2.intent.lease_token) is LeaseOutcome.APPLIED
    assert w.transport.sent[-1][1] == "LEDGER_COMPLETE"
    assert ledger.lookup("M", "at", {"p": 2}).result_hash == payload_hash(at)


# ------------------------------------------------- C-T13 (client part) 3.9
def test_lost_reply_on_write_is_uncertain_and_never_retried(w):
    w.transport.drop.add("AUDIT_RECORD")
    audit = sc.RemoteAuditLog(w.client)
    with pytest.raises(StateWriterUncertain):
        audit.record_intent("C14", actor="r", tool="t", payload={})
    assert [v for _, v, _ in w.transport.sent].count("AUDIT_RECORD") == 1
    w.transport.drop.add("AUDIT_VERIFY")
    assert audit.verify_chain() == {"intact": False,
                                    "reason": "state writer unavailable: TIMEOUT"}


def test_refusal_codes_map_per_wire_table():
    def handler(verb, args):
        return ("ERR", {"AUDIT_VERIFY": sp.ERR_INTERNAL, "LEDGER_LOOKUP": sp.ERR_INTERNAL,
                        "LEDGER_FAIL": sp.ERR_INTERNAL, "PING": sp.ERR_PEER,
                        "AUTONOMY_LOWER": sp.ERR_AUTONOMY_RAISE,
                        "AUDIT_READ_RECENT": sp.ERR_RATE}[verb])

    client = sc.StateClient(DAEMON_UID, STORE_GID, transport=ScriptedTransport(handler))
    with pytest.raises(StateWriterUnavailable):
        client.call("LEDGER_LOOKUP", {"mission_id": "m", "step_id": "s", "payload": {}})
    with pytest.raises(StateWriterUncertain):
        client.call("LEDGER_FAIL", {"key": "k", "lease_token": None})
    with pytest.raises(StateWriterUnauthenticated):
        client.call("PING", {})
    with pytest.raises(AutonomyViolation):
        client.call("AUTONOMY_LOWER", {"level": "OBSERVE", "by": "x"})
    with pytest.raises(StateWriterRefused):
        client.call("AUDIT_READ_RECENT", {"limit": 5})


def test_reply_id_not_echoed_is_malformed():
    class WrongId:
        def exchange(self, socket_name, raw, timeout):
            return sp.encode_reply("f" * 32, True, {"writer_pid": 1, "boot_id": "b"}, None)

    client = sc.StateClient(DAEMON_UID, STORE_GID, transport=WrongId())
    with pytest.raises(StateWriterUnavailable) as err:
        client.ping()
    assert err.value.code == "MALFORMED"


# ------------------------------------------------- C-T9 transport (seams)
def _st(mode, uid=0, gid=0, dev=1, ino=1):
    return SimpleNamespace(st_mode=mode, st_uid=uid, st_gid=gid, st_dev=dev, st_ino=ino)


DIR_OK = _st(stat.S_IFDIR | 0o755, ino=10)
SOCK_OK = _st(stat.S_IFSOCK | 0o660, uid=DAEMON_UID, gid=77, ino=20)
CREDS_OK = [(socket.SOL_SOCKET, sp.SCM_CREDENTIALS, sp.pack_ucred(5, DAEMON_UID, STORE_GID))]


class FakeSock:
    def __init__(self, reply_fn, ancdata=None, flags=0):
        self.reply_fn, self.ancdata, self.flags = reply_fn, ancdata, flags
        self.options, self.sent = {}, []

    buffer_size = None   # None: echo what was set; an int: report that size

    def setsockopt(self, level, opt, value):
        self.options[(level, opt)] = value

    def getsockopt(self, level, opt, *size):
        if self.buffer_size is not None:
            return self.buffer_size
        return self.options.get((level, opt), 0)

    def settimeout(self, value):
        pass

    def connect(self, path):
        self.path = path

    def sendmsg(self, parts):
        self.sent.append(parts[0])
        return len(parts[0])

    def recvmsg(self, size, ancsize):
        reply = self.reply_fn(self.sent[-1])
        return reply, (CREDS_OK if self.ancdata is None else self.ancdata), self.flags, None

    def close(self):
        pass


class FakeOps:
    def __init__(self, sock, parent=_st(stat.S_IFDIR | 0o755), run=DIR_OK, entries=None,
                 run_after=None, paths=None):
        self.sock, self.parent, self.run = sock, parent, run
        self.entries = list(entries or [SOCK_OK, SOCK_OK])
        self.run_after = run_after
        self.paths = list(paths or [])   # lstat(run_dir) results; default: the pinned dir
        self.fstats = 0
        self.closed = []

    def lstat(self, path):
        if self.paths:
            return self.paths.pop(0) if len(self.paths) > 1 else self.paths[0]
        return self.run

    def open_dir(self, path):
        if isinstance(self.run, Exception) and path.endswith("jarvis-state"):
            raise self.run
        return 3 if path.endswith("jarvis-state") else 4

    def fstat(self, fd):
        if fd == 4:
            return self.parent
        self.fstats += 1
        if self.fstats > 1 and self.run_after is not None:
            return self.run_after
        return self.run

    def lstat_at(self, name, fd):
        return self.entries.pop(0) if len(self.entries) > 1 else self.entries[0]

    def close(self, fd):
        self.closed.append(fd)

    def socket(self):
        return self.sock


def echo_ping(raw):
    rid, _, _ = sp.decode_request(raw)
    return sp.encode_reply(rid, True, {"writer_pid": 9, "boot_id": "b"}, None)


def client_with(ops):
    transport = sc.SocketTransport(DAEMON_UID, STORE_GID, ops=ops, socket_gid=77)
    return sc.StateClient(DAEMON_UID, STORE_GID, transport=transport)


def test_c_t9_transport_happy_path_sets_passcred_and_closes_fds():
    sock = FakeSock(echo_ping)
    ops = FakeOps(sock)
    assert client_with(ops).ping() == {"writer_pid": 9, "boot_id": "b"}
    assert sock.options[(socket.SOL_SOCKET, sp.SO_PASSCRED)] == 1
    assert sock.path.endswith("state.sock")
    assert sorted(ops.closed) == [3, 4]


@pytest.mark.parametrize("ancdata,flags", [
    ([], 0),                                                     # zero records
    (CREDS_OK * 2, 0),                                           # duplicate
    ([(socket.SOL_SOCKET, sp.SCM_CREDENTIALS, b"\x00" * 8)], 0),  # short
    ([(socket.SOL_SOCKET, sp.SCM_CREDENTIALS,
       sp.pack_ucred(5, DAEMON_UID, STORE_GID) + b"\x00")], 0),  # long / malformed
    (CREDS_OK, sp.MSG_CTRUNC),                                   # truncated control data
    ([(socket.SOL_SOCKET, sp.SCM_CREDENTIALS, sp.pack_ucred(5, 4242, STORE_GID))], 0),  # impostor uid
    ([(socket.SOL_SOCKET, sp.SCM_CREDENTIALS, sp.pack_ucred(5, DAEMON_UID, 4242))], 0),  # wrong gid
    ([(socket.SOL_SOCKET, sp.SCM_CREDENTIALS, sp.pack_ucred(5, 0, 0))], 0),  # root listener
])
def test_c_t9_reply_credentials_refused(ancdata, flags):
    ops = FakeOps(FakeSock(echo_ping, ancdata=ancdata, flags=flags))
    with pytest.raises(StateWriterUnauthenticated):
        client_with(ops).ping()


@pytest.mark.parametrize("ops_kwargs", [
    {"run": _st(stat.S_IFDIR | 0o775, ino=10)},                 # wrong mode
    {"run": _st(stat.S_IFDIR | 0o755, uid=5, ino=10)},          # not root-owned
    {"run": _st(stat.S_IFDIR | 0o755, gid=5, ino=10)},          # not root group
    {"run": OSError(40, "ELOOP: symlink")},                       # O_NOFOLLOW refused a symlink
    {"parent": _st(stat.S_IFDIR | 0o777)},                        # /run writable
    {"entries": [_st(stat.S_IFLNK | 0o777, uid=DAEMON_UID, gid=77)]},   # entry is a symlink
    {"entries": [_st(stat.S_IFSOCK | 0o660, uid=4242, gid=77)]},        # wrong owner
    {"entries": [_st(stat.S_IFSOCK | 0o666, uid=DAEMON_UID, gid=77)]},  # wrong mode
    {"entries": [_st(stat.S_IFSOCK | 0o660, uid=DAEMON_UID, gid=78)]},  # wrong group
    {"entries": [SOCK_OK, _st(stat.S_IFSOCK | 0o660, uid=DAEMON_UID, gid=77, ino=21)]},  # replaced
    {"run_after": _st(stat.S_IFDIR | 0o755, ino=11)},             # dir replaced across connect
    {"paths": [DIR_OK, _st(stat.S_IFDIR | 0o755, ino=12)]},     # path renamed (REVIEW-C1 F-5)
    {"paths": [_st(stat.S_IFLNK | 0o777, ino=10)]},             # path is now a symlink
])
def test_c_t9_socket_path_refusals(ops_kwargs):
    sock = FakeSock(echo_ping)
    ops = FakeOps(sock, **ops_kwargs)
    with pytest.raises(StateWriterUnavailable) as err:
        client_with(ops).ping()
    assert err.value.code == "SOCKET_PATH"
    assert sock.sent == []          # nothing delivered


def test_c_t9_unknown_writer_identity_refuses_every_reply():
    ops = FakeOps(FakeSock(echo_ping))
    transport = sc.SocketTransport(None, None, ops=ops, socket_gid=77)
    with pytest.raises(StateWriterUnavailable):
        sc.StateClient(None, None, transport=transport).ping()


# --------------------------------------------------- C-T31 r1_required
def test_c_t31_r1_required_order(monkeypatch, tmp_path):
    assert sc.r1_required({"JARVIS_STATE": ""}) is True
    monkeypatch.setattr(sc, "_is_linux", lambda: False)
    assert sc.r1_required({}) is False
    monkeypatch.setattr(sc, "_is_linux", lambda: True)
    calls = []
    monkeypatch.setattr(sc.binding, "load_binding", lambda: calls.append(1))
    assert sc.r1_required({}) is False            # probe absent (conftest seam)
    monkeypatch.setattr(sc, "MANIFEST_PROBE", str(tmp_path / "nodir" / "x" / "m.json"))
    assert sc.r1_required({}) is False and calls == []
    probe = tmp_path / "m.json"
    probe.write_text("{}")
    monkeypatch.setattr(sc, "MANIFEST_PROBE", str(probe))
    monkeypatch.setattr(sc.binding, "load_binding", lambda: SimpleNamespace(protocol=2))
    assert sc.r1_required({}) is True
    monkeypatch.setattr(sc.binding, "load_binding", lambda: SimpleNamespace(protocol=1))
    assert sc.r1_required({}) is False

    def unreadable():
        raise PermissionError("denied")

    monkeypatch.setattr(sc.binding, "load_binding", unreadable)
    with pytest.raises(sc.R1Undetermined):
        sc.r1_required({})
    monkeypatch.setattr(sc.binding, "load_binding", lambda: SimpleNamespace(protocol=3))
    with pytest.raises(sc.R1Undetermined):
        sc.r1_required({})


def test_c_t31_open_audit_refuses_without_state(monkeypatch, tmp_path):
    monkeypatch.setattr(sc, "r1_required", lambda environ=None: True)
    with pytest.raises(sc.R1StateMissing):
        sc.open_audit()
    assert list(tmp_path.iterdir()) == []


def test_trip_text_normalization_council_q1():
    lone, fffd = chr(0xD800), chr(0xFFFD)
    reason, by = sc.normalize_trip_text("r" + chr(0) + "x" * 600, "b" + chr(0) + lone + "y" * 200)
    assert len(reason) == 500 and reason.endswith(SUFFIX) and reason.startswith("r" + chr(0))
    assert len(by) == 100 and by.endswith(SUFFIX) and by.startswith("b" + fffd + fffd)
    pair = chr(0xD83D) + chr(0xDE80)   # a valid surrogate pair as two code points (F-7)
    assert len(pair) == 2
    assert sc.normalize_trip_text(pair, "ok") == (chr(0x1F680), "ok")
    assert sc.normalize_trip_text(chr(0xDE80) + chr(0xD83D), "ok")[0] == fffd + fffd


def test_review_c1_f1_empty_reply_is_eof_and_write_peer_uncertain():
    empty = FakeOps(FakeSock(lambda raw: b"", ancdata=[]))
    with pytest.raises(StateWriterUnavailable) as err:
        client_with(empty).ping()
    assert err.value.code == "EOF"
    lost = FakeOps(FakeSock(lambda raw: b"", ancdata=[]))
    with pytest.raises(StateWriterUncertain) as err:
        client_with(lost).call("LEDGER_FAIL", {"key": "k", "lease_token": None})
    assert err.value.code == "EOF"
    impostor = [(socket.SOL_SOCKET, sp.SCM_CREDENTIALS, sp.pack_ucred(5, 4242, STORE_GID))]
    write = FakeOps(FakeSock(lambda raw: echo_ping(raw), ancdata=impostor))
    with pytest.raises(StateWriterUncertain) as err:
        client_with(write).call("LEDGER_FAIL", {"key": "k", "lease_token": None})
    assert err.value.code == "PEER"
    read = FakeOps(FakeSock(echo_ping, ancdata=impostor))
    with pytest.raises(StateWriterUnauthenticated):
        client_with(read).ping()


def test_review_c1_f2_client_sets_and_verifies_buffers():
    sock = FakeSock(echo_ping)
    client_with(FakeOps(sock)).ping()
    assert sock.options[(socket.SOL_SOCKET, socket.SO_SNDBUF)] >= 2 * sp.REQUEST_CAP
    assert sock.options[(socket.SOL_SOCKET, socket.SO_RCVBUF)] >= 2 * sp.REQUEST_CAP
    small = FakeSock(echo_ping)
    small.buffer_size = 4096
    with pytest.raises(StateWriterUnavailable) as err:
        client_with(FakeOps(small)).ping()
    assert err.value.code == "CONNECT" and small.sent == []


def test_review_c1_f3_non_finite_numbers_refused(w):
    audit = sc.RemoteAuditLog(w.client)
    ledger = sc.RemoteIdempotencyLedger(w.client)
    for bad in (float("nan"), float("inf"), {"x": -float("inf")}):
        with pytest.raises(StateWriterRefused) as err:
            audit.record_outcome("C30", result=bad)
        assert err.value.code == "UNNORMALIZABLE"
        with pytest.raises(StateWriterRefused):
            ledger.complete("k", bad, None)
    assert rows(w, "C30") == []


def test_review_c1_f4_rows_truncated_surfaced():
    row = {"seq": 1, "phase": "intent", "actor": "a", "tool": "t", "decision": None,
           "reason": "", "risk_tier": None, "payload_json": "{}"}
    replies = [{"rows": {"C": [row]}, "rows_truncated": True},
               {"rows": {"C": [row]}, "rows_truncated": "no"}]
    client = sc.StateClient(DAEMON_UID, STORE_GID,
                            transport=ScriptedTransport(lambda verb, args: replies.pop(0)))
    audit = sc.RemoteAuditLog(client)
    got = audit.read_by_correlation("C")
    assert got == [row] and got.rows_truncated is True
    with pytest.raises(StateWriterUnavailable):
        audit.read_by_correlation("C")
    exact = "z" * 500
    assert sc.normalize_trip_text(exact, "w" * 100) == (exact, "w" * 100)

# REVIEW-C2 L-6: SWEEP_PASS reply heartbeat_at / refused types and their
# consistency with swept.
def _sweep_reply(**over):
    reply = {"swept": True, "results": {}, "persistent_failures": [], "heartbeat_at": 1.5,
             "refused": None}
    reply.update(over)
    return reply


@pytest.mark.parametrize("reply", [
    _sweep_reply(),
    _sweep_reply(swept=False, heartbeat_at=None, refused="HALTED"),
    _sweep_reply(swept=False, heartbeat_at=None, refused=None),
])
def test_review_c2_l6_sweep_pass_consistent_replies_accepted(reply):
    client = sc.StateClient(DAEMON_UID, STORE_GID,
                            transport=ScriptedTransport(lambda verb, args: dict(reply)))
    assert client.sweep_pass(report_sha256="0" * 64) == reply


@pytest.mark.parametrize("reply", [
    _sweep_reply(heartbeat_at="1.5"),                         # not a float
    _sweep_reply(heartbeat_at=1),                             # int, not float
    _sweep_reply(heartbeat_at=True),                          # bool
    _sweep_reply(heartbeat_at=None),                          # swept without heartbeat
    _sweep_reply(refused="HALTED"),                           # swept with a refusal
    _sweep_reply(refused=7),                                  # refused not a str
    _sweep_reply(swept=False, heartbeat_at=None, refused=["HALTED"]),
    _sweep_reply(swept=False, heartbeat_at=2.0, refused="HALTED"),   # heartbeat without credit
])
def test_review_c2_l6_sweep_pass_inconsistent_replies_malformed(reply):
    client = sc.StateClient(DAEMON_UID, STORE_GID,
                            transport=ScriptedTransport(lambda verb, args: dict(reply)))
    with pytest.raises(StateWriterUncertain) as err:
        client.sweep_pass(report_sha256="0" * 64)
    assert err.value.code == "MALFORMED"
