"""WP-C (CONTRACT-B6-R1 r2.3, 6 WP-C) tests that need a real Linux kernel (L)
or Linux root (LR). Every test skips elsewhere with its reason. None of them
reads or writes /etc/jarvis or /run/jarvis-state: the store, run directory and
manifest are scratch trees (root-owned where the check needs it), reached
through the existing seams (``SocketTransport(run_dir=...)``, the
tests/conftest.py ``MANIFEST_PROBE`` seam, the emulated anchor of
tests/_cp0708_service_worker.py).

L  (any Linux user):
  C-T9  (L part)  reply SCM_CREDENTIALS from the real kernel over a
                  SOCK_SEQPACKET socketpair: accepted only for the expected
                  uid/gid; another uid/gid or no credentials -> refused
  C-T12           MissionRunner end to end, non-recovery step, over a real
                  StateWriter behind a real socketpair: INTENT/AUTHORIZATION/
                  OUTCOME and ledger rows written by the writer, none by the
                  client (non-root: the writer refuses uid-0 peers)
  C-T31 (L part)  R1 required by a protocol-2 manifest (seamed probe) and
                  JARVIS_STATE unset: refusal everywhere, no
                  <data>/jarvis_audit.db ever created; an unreadable manifest
                  is R1Undetermined -> halted
LR (root; VM clone A step A7 runs this file as root, CQ-11):
  C-T9  (LR part) the real SocketTransport through a root-owned scratch run
                  directory: a responder running as the manifest writer uid
                  and store gid is accepted (positive control); an impostor
                  under another uid, under another gid, or as root is refused;
                  real-filesystem SOCKET_PATH refusals (run directory mode,
                  run directory symlink, socket entry symlink/owner/mode)
  CQ-1 / A12      a reader outside the store group can stat the DB, witness
                  and live sidecars of a 01771 store but cannot list the store
                  or read any file; SafetyReader.enforcement_report sees the DB
                  as not writable

Cases marked ``xfail(strict=True, reason="pending WP-C core wiring")`` need
the WP-C R1 wiring of core/bootstrap.py and jarvis_platform/daemon/intake.py
(not built at the client tip 0986fd1); strict, so they must be unmarked when
the wiring lands.

Not here (owned elsewhere): C-T21/C-T22/C-T36 need the wired R1 Runtime and
the registry tests (tests/test_r1_runtime.py, tests/test_protected_state_registry.py).
"""

import io
import json
import os
import socket
import sqlite3
import stat
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import state_client as sc
from core import state_protocol as sp
from core import state_writer as sw

IS_LINUX = sys.platform == "linux"
IS_ROOT = IS_LINUX and os.geteuid() == 0
PENDING = "pending WP-C core wiring"

linux_only = pytest.mark.skipif(not IS_LINUX, reason="Linux-only: real AF_UNIX SEQPACKET / "
                                                     "SCM_CREDENTIALS / manifest probe")
linux_nonroot = pytest.mark.skipif(
    not IS_LINUX or IS_ROOT,
    reason="Linux non-root only: the writer refuses uid-0 peers by design (3.2 step 1)")
linux_root = pytest.mark.skipif(
    not IS_ROOT, reason="Linux root only (VM clone A step A7 / CI-root): setresuid responders, "
                        "root-owned scratch run directory and 01771 store")

# scratch identities for LR (no passwd entry needed for setresuid as root)
WRITER_UID = 4271      # plays jarvis-state (manifest daemon_uid)
STORE_GID = 4272       # plays the store gid (jarvis-state's group)
SOCKET_GID = 4273      # plays group jarvis (socket entry group)
IMPOSTOR_UID = 4274
READER_UID = 4275      # plays jarvis; not a member of STORE_GID


def _seqpacket_pair():
    return socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)


def _recv_reply(sock):
    return sock.recvmsg(sp.REPLY_CAP + 1, sp._CMSG_SPACE(sp.UCRED.size))


# =================================================================== C-T9 (L)
@linux_only
def test_c_t9_l_real_kernel_reply_credentials_accepted_for_the_writer_identity():
    client, responder = _seqpacket_pair()
    with client, responder:
        client.setsockopt(socket.SOL_SOCKET, sp.SO_PASSCRED, 1)
        sp.send_message(responder, b"reply")
        data, ancdata, flags, _ = _recv_reply(client)
        assert data == b"reply"
        pid = sc.authenticate_reply(ancdata, flags, os.getuid(), os.getgid())
        assert pid == os.getpid()


@linux_only
@pytest.mark.parametrize("uid_delta,gid_delta", [(1, 0), (0, 1)],
                         ids=["responder-uid-is-not-the-writer", "responder-gid-is-not-the-store"])
def test_c_t9_l_real_kernel_reply_from_another_identity_refused(uid_delta, gid_delta):
    client, responder = _seqpacket_pair()
    with client, responder:
        client.setsockopt(socket.SOL_SOCKET, sp.SO_PASSCRED, 1)
        sp.send_message(responder, b"reply")
        _, ancdata, flags, _ = _recv_reply(client)
        with pytest.raises(sc.TransportError) as info:
            sc.authenticate_reply(ancdata, flags, os.getuid() + uid_delta,
                                  os.getgid() + gid_delta)
        assert info.value.code == sc.PEER


@linux_only
def test_c_t9_l_reply_without_kernel_credentials_refused():
    client, responder = _seqpacket_pair()
    with client, responder:          # SO_PASSCRED never set: no credential record
        sp.send_message(responder, b"reply")
        _, ancdata, flags, _ = _recv_reply(client)
        assert ancdata == []
        with pytest.raises(sc.TransportError) as info:
            sc.authenticate_reply(ancdata, flags, os.getuid(), os.getgid())
        assert info.value.code == sc.PEER


# ================================================================== C-T12 (L)
class SocketpairTransport:
    """Each exchange: a fresh SOCK_SEQPACKET socketpair; the request goes over
    the kernel with SO_PASSCRED; the writer side builds its Peer from the real
    SO_PEERCRED and SCM_CREDENTIALS and runs StateWriter.serve_request; the
    reply comes back over the kernel and is authenticated by the client rule
    (core.state_client.authenticate_reply) against this process's uid/gid."""

    def __init__(self, writer, daemon_uid, store_gid):
        self.writer, self.daemon_uid, self.store_gid = writer, daemon_uid, store_gid
        self.sent = []

    def exchange(self, socket_name, raw, timeout):
        client, server = _seqpacket_pair()
        with client, server:
            client.setsockopt(socket.SOL_SOCKET, sp.SO_PASSCRED, 1)
            server.setsockopt(socket.SOL_SOCKET, sp.SO_PASSCRED, 1)
            sp.send_message(client, raw)
            data, anc = sp.recv_message(server, sp.REQUEST_CAP)
            pid, uid, _ = sp.peer_credentials(server)
            peer = sw.Peer(uid, pid, sp.parse_credentials(anc))
            _, verb, _ = sp.decode_request(data)
            self.sent.append((socket_name, verb))
            reply = self.writer.serve_request(socket_name, data, peer)
            assert reply is not None
            sp.send_message(server, reply)
            data, ancdata, flags, _ = _recv_reply(client)
            sc.authenticate_reply(ancdata, flags, self.daemon_uid, self.store_gid)
            return data


class _Supervisor:
    def check(self):
        return True


def build_c_t12(env, rt, transport_factory, reader_uid):
    """A real StateWriter over scratch stores in <tmp>/state, reached by the
    R1 client objects; rt's local gates for audit/autonomy/ledger replaced by
    RemoteAuditLog/RemoteAutonomyDial/RemoteIdempotencyLedger (as an R1
    Runtime holds them). Returns (writer stores, client objects)."""
    from core.audit_log import AuditLog
    from core.autonomy import AutonomyDial, AutonomyLevel
    from core.idempotency import IdempotencyLedger

    state = Path(env.data).parent / "state"
    state.mkdir()
    paths = sw.StatePaths(str(state))
    w_audit, w_dial, w_ledger = (AuditLog(paths.audit), AutonomyDial(paths.autonomy),
                                 IdempotencyLedger(paths.ledger))
    # W20 operator maintenance (A24): the operator raises on the writer's own store.
    w_dial.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    writer = sw.StateWriter(SimpleNamespace(reader_uid=reader_uid), paths, w_audit, w_dial,
                            w_ledger, _Supervisor(), refusal_log=sw.RefusalLog(io.StringIO()),
                            boot_id="boot", pid=99)
    transport = transport_factory(writer)
    client = sc.StateClient(transport.daemon_uid, transport.store_gid, transport=transport)
    rt.audit = sc.RemoteAuditLog(client, paths.audit)
    rt.autonomy = sc.RemoteAutonomyDial(client, paths.autonomy)
    ledger = sc.RemoteIdempotencyLedger(client, paths.ledger)
    return SimpleNamespace(state=state, audit=w_audit, ledger=w_ledger, dial=w_dial,
                           transport=transport, client_ledger=ledger)


def run_c_t12(env, rt, w):
    """The C-T12 assertions (shared so the scenario logic is checkable on any
    OS with another transport; the test below runs it over the real kernel)."""
    from core.identity import EntityType, new_id
    from core.mission_runner import MissionRunner
    from tests.test_mission_runner import CountingDispatcher, make_step

    local_audit = Path(env.data) / "jarvis_audit.db"

    def local_rows():
        if not local_audit.exists():
            return 0
        with sqlite3.connect(f"file:{local_audit}?mode=ro", uri=True) as conn:
            return conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]

    before = local_rows()
    dispatcher = CountingDispatcher(result="read ok")
    runner = MissionRunner(rt, new_id(EntityType.MISSION), dispatcher, ledger=w.client_ledger)
    runner.run([make_step()])
    assert len(dispatcher.calls) == 1, "the non-recovery step was not dispatched"

    phases = [r[0].upper() for r in w.audit.conn.execute(
        "SELECT phase FROM audit_log ORDER BY seq").fetchall()]
    actors = [r[0] for r in w.audit.conn.execute("SELECT actor FROM audit_log").fetchall()]
    for phase in ("INTENT", "AUTHORIZATION", "OUTCOME"):
        assert phase in phases, (phase, phases)
    assert actors and all(a.startswith(sp.ACTOR_PREFIX) for a in actors), actors
    assert w.audit.verify_chain()["intact"] is True
    ledger_rows = w.ledger.conn.execute("SELECT COUNT(*) FROM execution_intent").fetchone()[0]
    assert ledger_rows == 1
    # none by the client: no local audit row added, no local ledger created
    assert local_rows() == before
    assert not (Path(env.data) / "jarvis_intent.db").exists()
    verbs = {v for _, v in w.transport.sent}
    assert {"AUDIT_RECORD", "LEDGER_CLAIM", "LEDGER_COMPLETE", "AUTONOMY_CURRENT"} <= verbs


@linux_nonroot
def test_c_t12_mission_runner_over_real_writer_on_socketpair(env):
    from core.bootstrap import Runtime

    rt = Runtime()
    w = build_c_t12(env, rt, lambda writer: SocketpairTransport(writer, os.getuid(), os.getgid()),
                    os.getuid())
    try:
        run_c_t12(env, rt, w)
    finally:
        w.ledger.close()
        w.audit.close()


# ================================================================== C-T31 (L)
@pytest.fixture
def protocol2_manifest(tmp_path, monkeypatch):
    """A protocol-2 manifest at an emulated anchor, reached by r1_required()
    through the conftest MANIFEST_PROBE seam; JARVIS_STATE unset (conftest);
    JARVIS_DATA a scratch data directory."""
    from core import safety_binding as binding
    from tests._cp0708_service_worker import setup_reader

    # protocol-2 store seen from the reader role (require_reader emulated)
    _, halt = setup_reader(tmp_path / "safety" / "jarvis_safety.db",
                           tmp_path / "etc" / "HALT", monkeypatch)
    manifest = halt.parent / binding.MANIFEST
    monkeypatch.setattr(sc, "MANIFEST_PROBE", str(manifest))
    data = tmp_path / "data"
    data.mkdir()
    for name, value in (("JARVIS_HOME", tmp_path), ("JARVIS_DATA", data),
                        ("JARVIS_APP", tmp_path / "app"),
                        ("JARVIS_WORKSPACE", tmp_path / "app" / "workspace")):
        monkeypatch.setenv(name, str(value))
    monkeypatch.setenv("JARVIS_HALT_FILE", str(halt))   # the manifest's own HALT path
    for name in ("JARVIS_AUDIT_DB", "JARVIS_AUTONOMY_DB", "JARVIS_SAFETY_DB"):
        monkeypatch.delenv(name, raising=False)
    assert "JARVIS_STATE" not in os.environ
    return SimpleNamespace(manifest=manifest, data=data)


def _no_store_created(data):
    return sorted(p.name for p in Path(data).iterdir() if p.name.startswith("jarvis_"))


@linux_only
def test_c_t31_l_protocol2_manifest_requires_r1_and_refuses_without_state(protocol2_manifest):
    from core import safety_reader as sr

    data = protocol2_manifest.data
    assert sc.r1_required() is True
    with pytest.raises(sc.R1StateMissing):
        sc.require_r1_state()
    with pytest.raises(sc.R1StateMissing):
        sc.open_audit()
    switch = sr.switch_for_environment()
    assert isinstance(switch, sr.SafetyReader)
    st = switch.status()
    assert st.halted and "state writer unavailable: R1_STATE_MISSING" in st.detail
    assert _no_store_created(data) == []


@linux_only
def test_c_t31_l_protocol1_manifest_is_legacy(tmp_path, monkeypatch):
    from core import safety_binding as binding
    from tests._cp0708_service_worker import setup_enrollment

    _, halt = setup_enrollment(tmp_path / "safety" / "jarvis_safety.db",
                               tmp_path / "etc" / "HALT", monkeypatch, protocol=1)
    monkeypatch.setattr(sc, "MANIFEST_PROBE", str(halt.parent / binding.MANIFEST))
    assert sc.r1_required() is False
    assert sc.require_r1_state() is None


@linux_only
def test_c_t31_l_unreadable_manifest_is_undetermined_and_halted(tmp_path, monkeypatch):
    from core import safety_binding as binding
    from core import safety_reader as sr
    from tests._cp0708_service_worker import emulate

    anchor = tmp_path / "etc"
    anchor.mkdir()
    emulate(anchor, monkeypatch)
    (anchor / binding.MANIFEST).write_bytes(b"{not a manifest")
    monkeypatch.setattr(sc, "MANIFEST_PROBE", str(anchor / binding.MANIFEST))
    with pytest.raises(sc.R1Undetermined):
        sc.r1_required()
    switch = sr.switch_for_environment()
    assert isinstance(switch, sr.SafetyReader)
    assert switch._unavailable == sc.R1_UNDETERMINED     # never reaches a writer
    assert switch.status().halted


@linux_only
@pytest.mark.xfail(strict=True, reason=PENDING)
def test_c_t31_l_runtime_refuses_r1_state_missing_before_any_resource(protocol2_manifest):
    from core.bootstrap import Runtime

    data = protocol2_manifest.data
    with pytest.raises(Exception) as info:
        Runtime()
    assert getattr(info.value, "code", None) == sc.R1_STATE_MISSING, repr(info.value)
    assert _no_store_created(data) == []


@linux_only
@pytest.mark.xfail(strict=True, reason=PENDING)
def test_c_t31_l_intake_refuses_and_never_creates_data_audit_db(protocol2_manifest):
    from jarvis_platform.daemon import intake

    data = protocol2_manifest.data
    halted, detail = intake.halt_state()
    assert halted is True and detail
    try:
        audit = intake._open_audit(str(data))
    except Exception:  # noqa: BLE001 - a refusal is the expected R1 answer
        audit = None
    if audit is not None:
        # "audit unavailable": the opener must not hand back a usable local log
        assert intake.audit_task(audit, "test", "allow", "probe") is None
    assert not (data / "jarvis_audit.db").exists()
    assert _no_store_created(data) == []


# ============================================================ LR helpers
def _root_tree(prefix):
    base = tempfile.mkdtemp(prefix=prefix, dir="/tmp")
    os.chown(base, 0, 0)
    os.chmod(base, 0o755)
    return Path(base)


def _drop_to(uid, gid):
    os.setgroups([])
    os.setresgid(gid, gid, gid)
    if uid != 0:
        os.setresuid(uid, uid, uid)


def _in_child(uid, gid, fn):
    """Run fn() in a forked child under uid/gid; returns its JSON result."""
    rfd, wfd = os.pipe()
    pid = os.fork()
    if pid == 0:  # pragma: no cover - child
        code = 0
        try:
            os.close(rfd)
            _drop_to(uid, gid)
            out = json.dumps(fn()).encode()
        except BaseException as exc:  # noqa: BLE001
            out = json.dumps({"child_error": f"{type(exc).__name__}: {exc}"}).encode()
            code = 1
        try:
            os.write(wfd, out)
        finally:
            os._exit(code)
    os.close(wfd)
    chunks = []
    while True:
        chunk = os.read(rfd, 65536)
        if not chunk:
            break
        chunks.append(chunk)
    os.close(rfd)
    os.waitpid(pid, 0)
    return json.loads(b"".join(chunks) or b"{}")


# ================================================================= C-T9 (LR)
def _scratch_run_dir():
    base = _root_tree("jarvis-c-t9-")
    run_dir = base / "jarvis-state"
    run_dir.mkdir()
    os.chown(run_dir, 0, 0)
    os.chmod(run_dir, 0o755)
    return base, run_dir


def _bind_state_socket(run_dir, *, uid=WRITER_UID, gid=SOCKET_GID, mode=0o660):
    path = run_dir / sp.SOCKET_FILES[sp.STATE]
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    listener.setsockopt(socket.SOL_SOCKET, sp.SO_PASSCRED, 1)
    listener.bind(str(path))
    listener.listen(sp.BACKLOG)
    os.chown(path, uid, gid)
    os.chmod(path, mode)
    return listener, path


def _serve_one_ping(listener, uid, gid):
    """Fork a responder under uid/gid that answers one PING with a correct,
    id-echoing reply. The kernel attaches the responder's own credentials."""
    pid = os.fork()
    if pid == 0:  # pragma: no cover - child responder
        try:
            _drop_to(uid, gid)
            listener.settimeout(10)
            conn, _ = listener.accept()
            with conn:
                data, _ = sp.recv_message(conn, sp.REQUEST_CAP)
                rid, verb, _ = sp.decode_request(data)
                sp.send_message(conn, sp.encode_reply(
                    rid, True, {"writer_pid": os.getpid(), "boot_id": "scratch"}, None))
                conn.settimeout(5)
                try:
                    conn.recv(1)
                except OSError:
                    pass
        finally:
            os._exit(0)
    return pid


def _client(run_dir):
    transport = sc.SocketTransport(WRITER_UID, STORE_GID, run_dir=str(run_dir),
                                   socket_gid=SOCKET_GID)
    return sc.StateClient(WRITER_UID, STORE_GID, transport=transport)


@linux_root
@pytest.mark.parametrize("uid,gid,accepted", [
    (WRITER_UID, STORE_GID, True),       # positive control: the manifest writer identity
    (IMPOSTOR_UID, STORE_GID, False),    # impostor under another uid
    (WRITER_UID, SOCKET_GID, False),     # right uid, wrong (non-store) gid
    (0, 0, False),                       # a root listener on the scratch path
], ids=["writer-accepted", "impostor-uid-refused", "wrong-gid-refused", "root-refused"])
def test_c_t9_lr_real_transport_reply_authentication(uid, gid, accepted):
    base, run_dir = _scratch_run_dir()
    listener, path = _bind_state_socket(run_dir)
    pid = None
    try:
        pid = _serve_one_ping(listener, uid, gid)
        client = _client(run_dir)
        if accepted:
            assert client.ping() == {"writer_pid": pid, "boot_id": "scratch"}
        else:
            with pytest.raises(sp.StateWriterUnauthenticated) as info:
                client.ping()
            assert info.value.code == sc.PEER
    finally:
        listener.close()
        if pid is not None:
            os.waitpid(pid, 0)
        path.unlink()
        run_dir.rmdir()
        base.rmdir()


def _expect_socket_path(run_dir):
    with pytest.raises(sp.StateWriterUnavailable) as info:
        _client(run_dir).ping()
    assert info.value.code == sc.SOCKET_PATH


@linux_root
def test_c_t9_lr_real_run_directory_and_socket_entry_refusals():
    base, run_dir = _scratch_run_dir()
    listener, path = _bind_state_socket(run_dir)
    try:
        # run directory not 0755
        os.chmod(run_dir, 0o775)
        _expect_socket_path(run_dir)
        os.chmod(run_dir, 0o755)
        # run directory not root:root
        os.chown(run_dir, 0, SOCKET_GID)
        _expect_socket_path(run_dir)
        os.chown(run_dir, 0, 0)
        # socket entry mode / owner
        os.chmod(path, 0o666)
        _expect_socket_path(run_dir)
        os.chmod(path, 0o660)
        os.chown(path, IMPOSTOR_UID, SOCKET_GID)
        _expect_socket_path(run_dir)
        os.chown(path, WRITER_UID, SOCKET_GID)
        # run directory reached through a symlink
        alias = base / "alias"
        alias.symlink_to(run_dir)
        try:
            _expect_socket_path(alias)
        finally:
            alias.unlink()
        # socket entry is a symlink to a real socket elsewhere
        real = base / "real.sock"
        os.rename(path, real)
        path.symlink_to(real)
        try:
            _expect_socket_path(run_dir)
        finally:
            path.unlink()
            os.rename(real, path)
    finally:
        listener.close()
        path.unlink()
        run_dir.rmdir()
        base.rmdir()


# ============================================================ CQ-1 / A12 (LR)
@linux_root
def test_cq1_reader_can_stat_but_not_list_or_read_the_01771_store():
    base = _root_tree("jarvis-cq1-")
    store = base / "safety"
    store.mkdir()
    os.chown(store, 0, STORE_GID)
    os.chmod(store, 0o1771)
    db = store / "jarvis_safety.db"
    witness = store / "jarvis_safety.db.witness"
    sidecars = [store / "jarvis_safety.db-wal", store / "jarvis_safety.db-shm"]
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE t (x)")
    conn.close()
    os.chown(db, 0, STORE_GID)
    os.chmod(db, 0o660)
    witness.write_bytes(b"{}")
    os.chown(witness, WRITER_UID, STORE_GID)
    os.chmod(witness, 0o640)
    for side in sidecars:
        side.write_bytes(b"")
        os.chown(side, WRITER_UID, STORE_GID)
        os.chmod(side, 0o660)
    files = [db, witness, *sidecars]

    def reader_view():
        from core import safety_binding as binding
        from core import safety_reader as sr

        out = {"stat": {}, "read": {}, "list": None, "sqlite": None}
        for f in files:
            try:
                info = os.stat(f)
                out["stat"][f.name] = [info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)]
            except OSError as exc:
                out["stat"][f.name] = type(exc).__name__
            try:
                with open(f, "rb") as handle:
                    handle.read(1)
                out["read"][f.name] = "READ"
            except OSError as exc:
                out["read"][f.name] = type(exc).__name__
        try:
            os.listdir(store)
            out["list"] = "LISTED"
        except OSError as exc:
            out["list"] = type(exc).__name__
        try:
            with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as conn:
                conn.execute("SELECT 1 FROM sqlite_master").fetchall()
            out["sqlite"] = "READ"
        except sqlite3.Error as exc:
            out["sqlite"] = type(exc).__name__

        def no_anchor():
            raise binding.BindingError("scratch test: no anchor")

        binding.load_binding = no_anchor     # child process only: never read /etc/jarvis
        reader = sr.SafetyReader(None, db_path=str(db), halt_file=str(base / "HALT"),
                                 _defer_status=True)
        report = reader.enforcement_report()
        out["db_writable"] = report["safety_db_writable_by_this_process"]
        out["os_enforced"] = report["os_enforced"]
        return out

    try:
        view = _in_child(READER_UID, READER_UID, reader_view)
        assert "child_error" not in view, view
        for f in files:
            assert isinstance(view["stat"][f.name], list), (f.name, view["stat"][f.name])
            assert view["read"][f.name] == "PermissionError", (f.name, view["read"][f.name])
        assert view["list"] == "PermissionError"
        assert view["sqlite"] != "READ"
        assert view["db_writable"] is False
        assert view["os_enforced"] is False      # no protected HALT in this scratch tree
    finally:
        for f in files:
            f.unlink()
        store.rmdir()
        base.rmdir()


# the shared env fixture of the MissionRunner tests (throwaway JARVIS
# environment with an emulated legacy enrollment) for C-T12
from tests.test_mission_runner import env  # noqa: E402,F401
