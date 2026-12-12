"""WP-B (CONTRACT-B6-R1 6 WP-B): state writer tests that need a real Linux
kernel (L), Linux root (LR), or VM clone A (A20b/A20c). Every test skips
elsewhere with its reason; none of them touches /etc/jarvis.

L : B-T3 (real SEQPACKET sizes), B-T12 (real SO_PEERPIDFD negative),
    B-T16 (trip priority), B-T18 (SIGKILL mid-append), B-T20 (real
    listeners), B-T26 (status supervisor)
LR: B-T5 (forked setresuid peers), B-T24 (reply SCM_CREDENTIALS across a
    setresuid fork)
VM clone A only (JARVIS_B6R1_CLONE_A=1, root): B-T11 (real store, A27),
    B-T12b (A20b), B-T28 (A20c)
"""

import io
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import types
from pathlib import Path

import pytest

from core import state_protocol as sp
from core import state_writer as sw
from tests.test_state_writer import FakeAdmission, call, env, peer  # noqa: F401 (env is a fixture)

ROOT = Path(__file__).resolve().parents[1]
IS_LINUX = sys.platform == "linux"
IS_ROOT = IS_LINUX and os.geteuid() == 0
linux_only = pytest.mark.skipif(not IS_LINUX, reason="Linux-only: real AF_UNIX SEQPACKET/fork")
linux_nonroot = pytest.mark.skipif(
    not IS_LINUX or IS_ROOT,
    reason="Linux non-root only: the writer refuses uid-0 peers by design")
linux_root = pytest.mark.skipif(
    not IS_ROOT, reason="Linux root only (VM clone A step A7 / CI-root): setresuid peers")
clone_a = pytest.mark.skipif(
    not IS_ROOT or os.environ.get("JARVIS_B6R1_CLONE_A") != "1",
    reason="VM clone A only (JARVIS_B6R1_CLONE_A=1, root, enrolled host, writer socket started)")


def _seqpacket_pair():
    return socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)


def _listener(path):
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    sock.setsockopt(socket.SOL_SOCKET, sp.SO_PASSCRED, 1)   # PassCredentials=yes
    sock.bind(path)
    sock.listen(sp.BACKLOG)
    return sock


def _stub_writer(reader_uid, handler=None):
    writer = sw.StateWriter(types.SimpleNamespace(reader_uid=reader_uid), None, None, None, None,
                            None, refusal_log=sw.RefusalLog(io.StringIO()))
    if handler is not None:
        writer.handle = handler
    return writer


# ------------------------------------------------------------------ B-T3
@linux_only
def test_b_t3_real_seqpacket_cap_and_buffers():
    a, b = _seqpacket_pair()
    with a, b:
        for sock in (a, b):
            sp.ensure_buffers(sock)
            for option in (socket.SO_SNDBUF, socket.SO_RCVBUF):
                assert sock.getsockopt(socket.SOL_SOCKET, option) >= 2 * sp.REQUEST_CAP
        b.setsockopt(socket.SOL_SOCKET, sp.SO_PASSCRED, 1)
        a.sendmsg([b"x" * sp.REQUEST_CAP])
        data, anc = sp.recv_message(b, sp.REQUEST_CAP)
        assert len(data) == sp.REQUEST_CAP
        assert sp.parse_credentials(anc) == (os.getpid(), os.getuid(), os.getgid())
        a.sendmsg([b"x" * (sp.REQUEST_CAP + 1)])
        with pytest.raises(sp.ProtocolError) as info:
            sp.recv_message(b, sp.REQUEST_CAP)
        assert info.value.code == sp.ERR_TOO_LARGE
        a.close()
        with pytest.raises(EOFError):
            sp.recv_message(b, sp.REQUEST_CAP)


# ------------------------------------------------------------------ B-T12
@linux_only
def test_b_t12_real_peer_outside_the_sweep_unit_is_refused():
    a, b = _seqpacket_pair()
    with a, b:
        admission = sw.PidfdAdmission(a)
        try:
            with pytest.raises(sw.SweepPeerRefused):
                # Either SO_PEERPIDFD is unsupported (refused, fail closed) or the
                # peer (this test process) is not in the sweep unit cgroup.
                admission.admit(os.getpid())
        finally:
            admission.close()


# ------------------------------------------------------------------ B-T16
@linux_nonroot
def test_b_t16_trip_lands_within_two_seconds_under_idle_flooding(tmp_path):
    control_path, state_path = str(tmp_path / "control.sock"), str(tmp_path / "state.sock")
    control, state = _listener(control_path), _listener(state_path)

    def handle(socket_name, raw, peer):
        rid, verb, _ = sp.decode_request(raw)
        return sp.encode_reply(rid, True, {"code": "TRIPPED"} if verb == "TRIP" else {})

    writer = _stub_writer(os.getuid(), handle)
    stop = threading.Event()
    threads = [threading.Thread(target=sw.serve_control, args=(writer, control, stop), daemon=True),
               threading.Thread(target=sw.serve_state, args=(writer, state, stop),
                                kwargs={"admission_factory": lambda conn: types.SimpleNamespace(
                                    close=lambda: None)}, daemon=True)]
    for thread in threads:
        thread.start()
    idle = []
    try:
        for _ in range(64):
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            sock.connect(control_path)
            idle.append(sock)
        for _ in range(200):
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            sock.setblocking(False)
            try:
                sock.connect(state_path)
            except (BlockingIOError, InterruptedError):
                pass                       # backlog full: the flood is still there
            idle.append(sock)
        start = time.monotonic()
        trip = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        trip.settimeout(2.0)
        trip.connect(control_path)
        rid = sp.new_request_id()
        trip.sendmsg([sp.encode_request("TRIP", {"reason": "flood", "by": "t"}, rid)])
        reply = trip.recv(sp.REPLY_CAP)
        elapsed = time.monotonic() - start
        assert sp.decode_reply(reply, rid) == (True, {"code": "TRIPPED"}, None)
        assert elapsed <= 2.0
        trip.close()
    finally:
        stop.set()
        for sock in idle:
            sock.close()
        for thread in threads:
            thread.join(timeout=3)
        control.close()
        state.close()


# ------------------------------------------------------------------ B-T18
@linux_nonroot
@pytest.mark.parametrize("kill_point,rows_after_kill", [
    ("checkpoint_fsynced_before_db_commit", 0),   # AuditLog._append writes the checkpoint
                                                  # BEFORE BEGIN/INSERT/COMMIT: true mid-append
    ("after_db_commit_before_reply", 1),
])
def test_b_t18_sigkill_mid_audit_append_then_restart(tmp_path, kill_point, rows_after_kill):
    import sqlite3
    from core.audit_log import AuditLog
    path = str(tmp_path / "state.sock")
    db = str(tmp_path / "jarvis_audit.db")
    listener = _listener(path)
    pid = os.fork()
    if pid == 0:  # pragma: no cover - child writer process
        try:
            audit = AuditLog(db)
            if kill_point == "checkpoint_fsynced_before_db_commit":
                original = AuditLog._append_checkpoint

                def append_then_die(self, *args):
                    original(self, *args)
                    os.kill(os.getpid(), signal.SIGKILL)
                AuditLog._append_checkpoint = append_then_die
            else:
                original_intent = AuditLog.record_intent

                def intent_then_die(self, *args, **kwargs):
                    original_intent(self, *args, **kwargs)
                    os.kill(os.getpid(), signal.SIGKILL)
                AuditLog.record_intent = intent_then_die
            writer = _stub_writer(os.getuid())
            writer.audit = audit
            sw.serve_state(writer, listener, threading.Event(),
                           admission_factory=lambda conn: types.SimpleNamespace(close=lambda: None))
        finally:
            os._exit(3)
    listener.close()
    client = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    client.settimeout(10)
    client.connect(path)
    rid = sp.new_request_id()
    client.sendmsg([sp.encode_request("AUDIT_RECORD", {
        "phase": "INTENT", "correlation_id": "c1", "actor": "a", "tool": "t", "payload": {}}, rid)])
    try:
        reply = client.recv(sp.REPLY_CAP)
    except ConnectionResetError:
        reply = b""
    client.close()
    assert reply == b""                          # lost reply on a write ...
    assert "AUDIT_RECORD" in sp.WRITE_VERBS      # ... is StateWriterUncertain for the client
    assert isinstance(sp.exception_for(sp.ERR_INTERNAL, "AUDIT_RECORD"), sp.StateWriterUncertain)
    _, status = os.waitpid(pid, 0)
    assert os.WIFSIGNALED(status) and os.WTERMSIG(status) == signal.SIGKILL
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == rows_after_kill
    conn.close()
    assert len(Path(db + ".checkpoint").read_text().splitlines()) == 1
    restarted = AuditLog(db)
    before_append = restarted.verify_chain()
    if kill_point == "checkpoint_fsynced_before_db_commit":
        # Existing AuditLog behaviour: the orphan checkpoint reads as not intact
        # until the next append resolves it (side effect: SWEEP_PASS step (d)
        # refuses AUDIT until then).
        assert before_append["intact"] is False
        assert "uncommitted checkpoint at seq 1" in before_append["reason"]
        assert "database ends at seq 0" in before_append["reason"]
    else:
        assert before_append["intact"] is True
    restarted.record_intent("c2", actor="jarvis-peer:a", tool="t", payload={})
    assert restarted.verify_chain()["intact"] is True


# ------------------------------------------------------------------ B-T20
@linux_only
def test_b_t20_real_listeners_at_wrong_paths_refused(tmp_path):
    socks = [_listener(str(tmp_path / "control.sock")), _listener(str(tmp_path / "state.sock"))]
    try:
        environ = {"LISTEN_PID": str(os.getpid()), "LISTEN_FDS": "2"}
        with pytest.raises(sw.StartupRefused):
            sw.listeners_from_env(environ, socket_factory=lambda fd: socks[fd - 3])
        assert "LISTEN_PID" not in environ
        stream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        with pytest.raises(sw.StartupRefused):
            sw.listeners_from_env({"LISTEN_PID": str(os.getpid()), "LISTEN_FDS": "2"},
                                  socket_factory=lambda fd: stream)
        stream.close()
    finally:
        for sock in socks:
            sock.close()


@linux_only
def test_b_t20_real_state_dir_wrong_mode_refused(tmp_path, monkeypatch):
    from tests._cp0708_service_worker import setup_enrollment
    setup_enrollment(tmp_path / "safety" / "db", tmp_path / "etc" / "HALT", monkeypatch,
                     protocol=2)
    state = tmp_path / "state"
    state.mkdir(mode=0o750)
    os.chmod(state, 0o750)
    monkeypatch.setattr(sw.binding.SafetyBinding, "require_daemon", lambda self: None)
    with pytest.raises(sw.StartupRefused):
        sw.startup_checks({"JARVIS_STATE": str(state)}, stateread_gid=os.getgid)


# ----------------------------------- SCM_RIGHTS closure (REVIEW-r2-code cond. A)
# COUNCIL-b6r1-a14-apparmor-r2 accepted attach_disconnected on the basis that
# the writer can never receive a foreign fd: recv_message's ancillary buffer
# holds exactly one SCM_CREDENTIALS record, so an SCM_RIGHTS fd is never
# installed (MSG_CTRUNC -> ERR_PEER). These tests pin that with real sockets.
def _fd_targets():
    """Multiset of this process's open fd targets (the listing's own dir fd
    vanishes before readlink and is skipped)."""
    targets = []
    for name in os.listdir("/proc/self/fd"):
        try:
            targets.append(os.readlink(f"/proc/self/fd/{name}"))
        except OSError:
            continue
    return sorted(targets)


def _send_with_fd(sock, raw, fd):
    import array
    sock.sendmsg([raw], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", [fd]))])


@linux_only
def test_scm_rights_fd_never_installed_by_recv_message(tmp_path):
    marker = tmp_path / "passed-fd-marker"
    marker.write_bytes(b"m")
    marker_fd = os.open(marker, os.O_RDONLY)
    a, b = _seqpacket_pair()
    try:
        b.setsockopt(socket.SOL_SOCKET, sp.SO_PASSCRED, 1)      # as the writer's conn
        raw = sp.encode_request("PING", {})

        # The ancillary buffer stays exactly one ucred record.
        seen = {}

        class Recorder:
            def recvmsg(self, bufsize, ancbufsize=0, flags=0):
                seen["ancbufsize"] = ancbufsize
                return b.recvmsg(bufsize, ancbufsize, flags)

        _send_with_fd(a, raw, marker_fd)
        before = _fd_targets()
        with pytest.raises(sp.ProtocolError) as info:
            sp.recv_message(Recorder(), sp.REQUEST_CAP)
        assert info.value.code == sp.ERR_PEER                     # MSG_CTRUNC
        assert seen["ancbufsize"] == socket.CMSG_SPACE(sp.UCRED.size)
        after = _fd_targets()
        assert after == before
        assert str(marker) not in [t for t in after if t not in before]

        # Second request, plain recv_message: same refusal, same fd table.
        _send_with_fd(a, raw, marker_fd)
        with pytest.raises(sp.ProtocolError) as info:
            sp.recv_message(b, sp.REQUEST_CAP)
        assert info.value.code == sp.ERR_PEER
        assert _fd_targets() == before

        # Positive control: with room for the fd the kernel DOES install it,
        # so the fd-count assertions above are sensitive.
        _send_with_fd(a, raw, marker_fd)
        room = socket.CMSG_SPACE(sp.UCRED.size) + socket.CMSG_SPACE(4)
        _, ancdata, flags, _ = b.recvmsg(sp.REQUEST_CAP + 1, room)
        received = [lvl_kind_data for lvl_kind_data in ancdata
                    if lvl_kind_data[:2] == (socket.SOL_SOCKET, socket.SCM_RIGHTS)]
        assert received and not flags & sp.MSG_CTRUNC
        import array
        got = array.array("i")
        got.frombytes(received[0][2][:got.itemsize])
        try:
            assert _fd_targets().count(str(marker)) == before.count(str(marker)) + 1
        finally:
            os.close(got[0])
        assert _fd_targets() == before
    finally:
        a.close()
        b.close()
        os.close(marker_fd)


_SCM_CLIENT = textwrap.dedent("""
    import array, os, socket, sys
    path, marker, uid = sys.argv[1], sys.argv[2], int(sys.argv[3])
    fd = os.open(marker, os.O_RDONLY)
    sys.path.insert(0, sys.argv[4])
    from core import state_protocol as sp      # import before dropping privileges
    if os.geteuid() == 0:
        os.setgroups([])
        os.setresgid(uid, uid, uid)
        os.setresuid(uid, uid, uid)
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    sock.settimeout(10)
    sock.connect(path)
    # 1) plain PING, no ancillary fd: must be admitted and served
    sock.sendmsg([sp.encode_request("PING", {}, "a" * 32)])
    print(sock.recv(sp.REPLY_CAP).hex())
    # 2) same connection, same identity: PING carrying an SCM_RIGHTS fd
    sock.sendmsg([sp.encode_request("PING", {}, "b" * 32)],
                 [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", [fd]))])
    print(sock.recv(sp.REPLY_CAP).hex())
""")


@linux_only
def test_scm_rights_fd_refused_by_serving_loop_and_fd_table_unchanged():
    """Writer receive path end to end: serve_state on a real listener; a
    client (setresuid to a non-root reader when run as root, as in VM step
    A7) first sends a plain PING (served, ok=true: the peer passes the
    connection-level identity check), then on the same connection a PING
    with an SCM_RIGHTS fd. That request is refused ERR_PEER without reaching
    serve_request, and the writer's fd table is unchanged."""
    base = tempfile.mkdtemp(prefix="jarvis-scm-", dir="/tmp")
    os.chmod(base, 0o755)
    path = os.path.join(base, "state.sock")
    marker = os.path.join(base, "passed-fd-marker")
    with open(marker, "wb") as handle:
        handle.write(b"m")
    os.chmod(marker, 0o644)
    reader_uid = 4245 if IS_ROOT else os.getuid()
    listener = _listener(path)
    os.chmod(path, 0o777)
    served = []
    writer = _stub_writer(reader_uid)

    def serve_request(socket_name, raw, peer):
        rid, verb, _ = sp.decode_request(raw)
        served.append((socket_name, verb, rid))
        return sp.encode_reply(rid, True, {})

    writer.serve_request = serve_request
    stop = threading.Event()
    thread = threading.Thread(
        target=sw.serve_state, args=(writer, listener, stop),
        kwargs={"admission_factory": lambda conn: types.SimpleNamespace(close=lambda: None)},
        daemon=True)
    try:
        thread.start()
        time.sleep(0.2)
        before = _fd_targets()
        out = subprocess.run([sys.executable, "-I", "-B", "-c", _SCM_CLIENT, path, marker,
                              str(reader_uid), str(ROOT)],
                             capture_output=True, text=True, timeout=30)
        assert out.returncode == 0, out.stderr
        lines = out.stdout.split()
        assert len(lines) == 2, out.stdout
        first, second = (json.loads(bytes.fromhex(line)) for line in lines)
        # The plain PING from the same client passed the connection-level
        # identity check and reached the handler exactly once ...
        assert (first["ok"], first["id"], first["error"]) == (True, "a" * 32, None)
        assert served == [(sp.STATE, "PING", "a" * 32)]
        # ... so the refusal below is the SCM_RIGHTS truncation, not identity.
        assert (second["ok"], second["error"], second["result"]) == (False, sp.ERR_PEER, None)
        assert served == [(sp.STATE, "PING", "a" * 32)]       # fd request never reached it
        deadline = time.monotonic() + 3.0
        while _fd_targets() != before and time.monotonic() < deadline:
            time.sleep(0.05)                                  # loop closes its conn
        assert _fd_targets() == before
        assert marker not in _fd_targets()
    finally:
        stop.set()
        thread.join(timeout=3)
        listener.close()
        for name in (path, marker):
            try:
                os.unlink(name)
            except FileNotFoundError:
                pass
        os.rmdir(base)


# ------------------------------------------------------------------ B-T26
@linux_only
def test_b_t26_supervisor_forked_single_threaded_without_sqlite_fds():
    script = textwrap.dedent(f"""
        import os, sys, threading
        sys.path.insert(0, {str(ROOT)!r})
        from core import state_writer as sw
        assert threading.active_count() == 1
        links = [os.readlink(f"/proc/self/fd/{{n}}") for n in os.listdir("/proc/self/fd")
                 if os.path.islink(f"/proc/self/fd/{{n}}")]
        assert not [l for l in links if l.endswith((".db", "-wal", "-shm"))], links
        sup = sw.StatusSupervisor.start(child_fn=lambda: False)
        assert sup.check() is True
        tasks = os.listdir(f"/proc/{{sup.pid}}/task")
        assert tasks == [str(sup.pid)], tasks
        sup.close()
        t = threading.Thread(target=lambda: threading.Event().wait(1)); t.start()
        try:
            sw.StatusSupervisor.start(child_fn=lambda: False)
        except RuntimeError:
            print("REFUSED-WITH-THREADS")
        t.join()
    """)
    out = subprocess.run([sys.executable, "-I", "-B", "-c", script], capture_output=True, text=True,
                         timeout=60)
    assert out.returncode == 0, out.stderr
    assert "REFUSED-WITH-THREADS" in out.stdout


def _body(write, code=0, kill=False):
    def body(fd):
        if write:
            os.write(fd, write)
        if kill:
            os.kill(os.getpid(), signal.SIGKILL)
        os._exit(code)
    return body


def _raise():
    raise RuntimeError("status child crashed")


@linux_only
@pytest.mark.parametrize("kwargs,expected", [
    ({"child_fn": lambda: False}, b"0"),
    ({"child_fn": lambda: True}, b"1"),
    ({"child_fn": _raise}, b"1"),
    ({"child_body": _body(b"0", code=3)}, b"1"),          # writes 0, exits non-zero
    ({"child_body": _body(b"")}, b"1"),                   # writes nothing
    ({"child_body": _body(b"00")}, b"1"),                 # two bytes
    ({"child_body": _body(b"2")}, b"1"),                  # other byte
    ({"child_body": _body(b"0", kill=True)}, b"1"),       # dies by signal
    ({"child_body": _body(b"0")}, b"0"),                  # exactly one 0 and exit 0
], ids=["armed", "halted", "crash", "zero_then_exit3", "nothing", "two_bytes", "other_byte",
        "signal", "exact"])
def test_b_t26_verdict_rule_f8(kwargs, expected):
    assert sw.run_status_child(timeout=5.0, **kwargs) == expected


def _my_children():
    """Live children of this process (every thread), from /proc (review F6:
    no waitpid(-1), which would reap other tests' children)."""
    found = set()
    for tid in os.listdir("/proc/self/task"):
        found |= set(Path(f"/proc/self/task/{tid}/children").read_text().split())
    return found


@linux_only
def test_b_t26_child_timeout_sigkilled_at_ten_seconds_and_reaped():
    before = _my_children()
    start = time.monotonic()
    assert sw.run_status_child(child_fn=lambda: time.sleep(30)) == b"1"
    elapsed = time.monotonic() - start
    assert 9.5 <= elapsed < 15.0
    assert _my_children() <= before          # the timed-out child was killed and reaped


@linux_only
def test_b_t26_two_hundred_checks_under_load_then_kill_and_eof(env):
    sup = sw.StatusSupervisor.start(child_fn=lambda: False, require_single_thread=False)
    stop = threading.Event()
    statuses = []

    def hammer():   # review F6: real SAFETY_STATUS on the emulated protocol-2 store
        while not stop.is_set():
            ok, result, _ = call(env, "SAFETY_STATUS", {"nonce": "ab" * 16})
            statuses.append(ok and result["db"]["ok"] and result["witness"]["ok"])
    thread = threading.Thread(target=hammer)
    thread.start()
    try:
        assert all(sup.check() is True for _ in range(200))
    finally:
        stop.set()
        thread.join()
    assert statuses and all(statuses)
    assert os.listdir(f"/proc/{sup.pid}/task") == [str(sup.pid)]
    children = Path(f"/proc/{sup.pid}/task/{sup.pid}/children").read_text().split()
    assert children == []
    os.kill(sup.pid, signal.SIGKILL)
    os.waitpid(sup.pid, 0)
    with pytest.raises(sw.SupervisorBroken):
        sup.check()
    writer = _stub_writer(1001)
    writer.supervisor = sup
    writer.monotonic = time.monotonic
    result = writer._v_sweep_pass({}, peer(sweep=FakeAdmission()))
    assert result["refused"] == "HALTED" and writer.fatal is not None
    for fd in (sup.request_fd, sup.reply_fd):
        try:
            os.close(fd)
        except OSError:
            pass
    fresh = sw.StatusSupervisor.start(child_fn=lambda: False, require_single_thread=False)
    os.close(fresh.request_fd)
    _, status = os.waitpid(fresh.pid, 0)
    assert os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0
    os.close(fresh.reply_fd)


# ------------------------------------------------------------------ B-T5
def _child_send(path, uid, raw):
    pid = os.fork()
    if pid == 0:  # pragma: no cover - child peer
        try:
            os.setgroups([])
            os.setresgid(uid, uid, uid)
            os.setresuid(uid, uid, uid)
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            sock.connect(path)
            sock.sendmsg([raw])
            sock.recv(16)
        finally:
            os._exit(0)
    return pid


@linux_root
def test_b_t5_real_setresuid_peers(tmp_path):
    base = tempfile.mkdtemp(prefix="jarvis-b-t5-", dir="/tmp")
    os.chmod(base, 0o755)
    path = os.path.join(base, "state.sock")
    listener = _listener(path)
    os.chmod(path, 0o777)
    try:
        raw = sp.encode_request("PING", {})
        pid = _child_send(path, 4243, raw)
        conn, _ = listener.accept()
        with conn:
            ppid, puid, _ = sp.peer_credentials(conn)
            data, anc = sp.recv_message(conn, sp.REQUEST_CAP)
            creds = sp.parse_credentials(anc)
            assert (puid, creds[1], creds[0]) == (4243, 4243, pid)
            accepted = _stub_writer(4243)
            accepted.admit_peer(sw.Peer(puid, ppid, creds))
            with pytest.raises(sp.ProtocolError) as info:
                _stub_writer(4244).admit_peer(sw.Peer(puid, ppid, creds))
            assert info.value.code == sp.ERR_PEER
            conn.send(b"x")
        os.waitpid(pid, 0)
        root_peer = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        root_peer.connect(path)
        conn, _ = listener.accept()
        with conn, root_peer:
            ppid, puid, _ = sp.peer_credentials(conn)
            assert puid == 0
            with pytest.raises(sp.ProtocolError):
                _stub_writer(0).admit_peer(sw.Peer(puid, ppid, (ppid, 0, 0)))
    finally:
        listener.close()
        os.unlink(path)
        os.rmdir(base)


# ------------------------------------------------------------------ B-T24
@linux_root
def test_b_t24_reply_credentials_identify_the_responder():
    client, writer_end = _seqpacket_pair()
    client.setsockopt(socket.SOL_SOCKET, sp.SO_PASSCRED, 1)
    pid = os.fork()
    if pid == 0:  # pragma: no cover - the "writer" process
        try:
            client.close()
            os.setgroups([])
            os.setresgid(4244, 4244, 4244)
            os.setresuid(4244, 4244, 4244)
            writer_end.sendmsg([sp.encode_reply("a" * 32, True, {})])
        finally:
            os._exit(0)
    writer_end.close()
    with client:
        data, anc = sp.recv_message(client, sp.REPLY_CAP)
        assert sp.parse_credentials(anc) == (pid, 4244, 4244)
        # SO_PEERCRED of a socketpair names its creator, not the responder:
        assert sp.peer_credentials(client)[1] == 0
    os.waitpid(pid, 0)


# ------------------------------------------------------- VM clone A only
@clone_a
def test_b_t11_real_trip_on_clone_store():
    pytest.skip("run as VM clone A step A27 (SafetyReader().trip from WP-C); WP-B has no client")


def _clone_client_script(verb, args):
    return textwrap.dedent(f"""
        import json, socket, sys
        sys.path.insert(0, "/srv/jarvis/app")
        from core import state_protocol as sp
        s = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        s.setsockopt(socket.SOL_SOCKET, sp.SO_PASSCRED, 1)
        s.settimeout(sp.SWEEP_DEADLINE)
        s.connect(sp.SOCKET_PATHS["state"])
        rid = sp.new_request_id()
        s.sendmsg([sp.encode_request({verb!r}, {args!r}, rid)])
        data, anc = sp.recv_message(s, sp.REPLY_CAP)
        print(json.dumps({{"reply": sp.decode_reply(data, rid), "creds": sp.parse_credentials(anc)}}))
    """)


@clone_a
def test_b_t12b_cross_uid_positive_and_shell_negative():
    args = {"role": "reconciliation_sweep", "preflight_go": True, "report_sha256": "0" * 64}
    script = _clone_client_script("SWEEP_PASS", args)
    unit = subprocess.run(
        ["systemd-run", "--wait", "--pipe", "--collect",
         "--unit=jarvis-reconciliation-sweep.service", "--uid=jarvis", "--gid=jarvis",
         "/srv/jarvis/venv/bin/python", "-B", "-c", script],
        capture_output=True, text=True, timeout=400)
    reply = json.loads(unit.stdout)["reply"]
    assert reply[0] is True and reply[1]["refused"] == "HALTED"        # peer accepted
    shell = subprocess.run(["sudo", "-u", "jarvis", "/usr/bin/python3", "-I", "-B", "-c", script],
                           capture_output=True, text=True, timeout=400)
    assert json.loads(shell.stdout)["reply"] == [False, None, "ERR_SWEEP_PEER"]


@clone_a
def test_b_t28_same_uid_cannot_enter_or_control_the_sweep_unit():
    subprocess.run(["systemd-run", "--collect", "--unit=jarvis-reconciliation-sweep.service",
                    "--uid=jarvis", "--gid=jarvis", "sleep", "120"], check=True)
    try:
        main_pid = subprocess.run(
            ["systemctl", "show", "-p", "MainPID", "--value", "jarvis-reconciliation-sweep.service"],
            capture_output=True, text=True, check=True).stdout.strip()
        assert main_pid.isdigit() and int(main_pid) > 0, main_pid     # the unit really runs
        probe = textwrap.dedent(f"""
            import ctypes, errno, json, os
            out = {{"uid": os.getuid()}}
            def name(err):
                return errno.errorcode.get(err, str(err))
            try:
                with open("/sys/fs/cgroup/system.slice/jarvis-reconciliation-sweep.service/cgroup.procs", "w") as f:
                    f.write(str(os.getpid()))
                out["cgroup"] = "WROTE"
            except OSError as e:
                out["cgroup"] = name(e.errno)
            libc = ctypes.CDLL(None, use_errno=True)
            libc.ptrace.argtypes = [ctypes.c_long, ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p]
            rc = libc.ptrace(16, {main_pid}, None, None)          # PTRACE_ATTACH
            out["ptrace"] = "ATTACHED" if rc == 0 else name(ctypes.get_errno())
            try:
                open("/proc/{main_pid}/mem", "r+b").close()
                out["mem"] = "OPENED"
            except OSError as e:
                out["mem"] = name(e.errno)
            print(json.dumps(out))
        """)
        probe_run = subprocess.run(["sudo", "-u", "jarvis", "/usr/bin/python3", "-I", "-c", probe],
                                   capture_output=True, text=True, timeout=60)
        assert probe_run.returncode == 0, probe_run.stderr        # review F2: no vacuous pass
        result = json.loads(probe_run.stdout.strip().splitlines()[-1])
        assert result["uid"] != 0
        assert result["cgroup"] in ("EACCES", "EROFS", "EPERM"), result
        assert result["ptrace"] == "EPERM", result
        assert result["mem"] == "EACCES", result
        start = subprocess.run(["sudo", "-u", "jarvis", "systemctl", "--no-ask-password", "start",
                                "jarvis-reconciliation-sweep.service"],
                               capture_output=True, text=True, timeout=60)
        assert start.returncode != 0
        assert ("Access denied" in start.stderr
                or "Interactive authentication required" in start.stderr), start.stderr
    finally:
        subprocess.run(["systemctl", "stop", "jarvis-reconciliation-sweep.service"])
        subprocess.run(["systemctl", "reset-failed", "jarvis-reconciliation-sweep.service"])
