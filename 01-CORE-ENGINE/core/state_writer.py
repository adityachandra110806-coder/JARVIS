"""F-093 R1 state writer (CONTRACT-B6-R1 section 3, WP-B).

The only process that opens protected runtime state. It runs as
``jarvis-state`` (manifest ``daemon_uid``, primary group ``store_gid``) under
``jarvis-state-writer.service`` with an empty capability set, receives its two
SOCK_SEQPACKET listeners from systemd socket activation (``Accept=no``) and
serves the closed verb set of core.state_protocol to ``jarvis`` peers only.

Fixed rules (every one fails closed):
- append/lower only: audit rows are appended, autonomy may only be lowered,
  the ledger keeps today's claim/complete/fail semantics with code-default
  lease and attempts; there is no arm, raise, clear, reset, delete, begin or
  time-setting path, and no verb removes HALT;
- the writer never calls ``KillSwitch.status()`` in its own process
  (``SAFETY_STATUS`` reads its sources non-admissively); ``SWEEP_PASS`` halt
  checks run ``KillSwitch.status()`` in fresh bounded children of a
  single-threaded status supervisor forked before any thread or SQLite
  connection exists; ``TRIP`` latches the writer for life (a restart is the
  only way to clear a writer latch);
- server-side actor prefixes ``jarvis-peer:`` / ``jarvis-peer-oversize:``
  mark the account class only, never operator identity (Council CQ-6);
- no subprocess, no network, no preflight; the only process creation is
  ``os.fork`` in the status supervisor.

Deviation from the contract text (disclosed in RESULT-B): the state socket is
served on the main thread (which constructed AuditLog, AutonomyDial and
IdempotencyLedger at startup step (4)), plus one control thread. The ledger's
single sqlite3 connection may only be used by the thread that created it, so a
separate state thread would need the ledger built inside it. Thread budget:
main(state) + control + supervisor + 1 status child = 4 <= TasksMax=16.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import select
import selectors
import signal
import socket
import stat
import sys
import threading
import time
from collections import OrderedDict, deque
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Optional

from core import safety
from core import safety_binding as binding
from core import state_protocol as sp
from core.audit_log import AuditLog
from core.autonomy import AutonomyDial, AutonomyLevel, AutonomyViolation
from core.campaign_state import CampaignStateStore
from core.idempotency import IdempotencyLedger, IntentState, LeaseOutcome
from infrastructure.guards import RecoveryReservationStore
from infrastructure.persistent_guards import (
    RECOVERY_CLAIM_STATE_FILENAME,
    RECONCILIATION_GRACE_SECONDS,
    _HEARTBEAT_RESOURCE_KEY,
    _open_campaign_state_with_retry,
    MalformedClaimError,
    _scan_pending_claims,
    reconcile_service,
    write_heartbeat,
)

# Literal copies (the writer must not import core.mission_runner; B-T21 pins
# them against the originals at test time).
LEDGER_FILENAME = "jarvis_intent.db"
RECOVERY_GUARD_FILENAME = "jarvis_recovery_guard.db"
AUDIT_FILENAME = "jarvis_audit.db"
AUTONOMY_FILENAME = "jarvis_autonomy.db"
STATE_READ_GROUP = "jarvis-stateread"
STATE_DIR_MODE = 0o710

# Same resource key and CAS semantics as core/reconciliation_sweep.py:93,104-121
# (B-T25 pins the behaviour against the original).
PERSISTENT_FAILURE_THRESHOLD = 3
_FAILURE_COUNTS_RESOURCE_KEY = "recovery_sweep_failure_counts"

EXIT_CONFIG = 78
EXIT_FATAL = 1
STATUS_CHILD_TIMEOUT = 10.0
PUBLICATION_LOCK_TIMEOUT = 2.0
PUBLICATION_BUSY_TIMEOUT_MS = 500
RATE_PER_SECOND, RATE_BURST = 50.0, 100.0
AUDIT_RATE_PER_SECOND, AUDIT_RATE_BURST = 20.0, 20.0
# JV-REL-808: wall time (monotonic, from accept) after which a state.sock
# connection reads no further request. The client sends one request per
# connection; a request already read still runs under its own deadline.
STATE_CONNECTION_LIMIT = 30.0
REFUSAL_LOG_INTERVAL = 10.0

# Exactly the statement of IdempotencyLedger.complete (core/idempotency.py
# :325-330); B-T30 compares this text with the source.
_COMPLETE_SQL = """UPDATE execution_intent SET state=?, finished_at=?, result_hash=?
               WHERE intent_key=? AND (side_effect_free = 1 OR lease_token IS ?)"""


class StartupRefused(RuntimeError):
    """A startup precondition failed: exit 78, no listener served."""


class SweepPeerRefused(RuntimeError):
    """SWEEP_PASS peer binding failed (ERR_SWEEP_PEER)."""


class SupervisorBroken(RuntimeError):
    """The status supervisor is gone or answered malformed: the writer refuses
    every SWEEP_PASS and exits 1."""


# ------------------------------------------------------------------ paths
@dataclass(frozen=True)
class StatePaths:
    state: str

    def _join(self, name):
        return os.path.join(self.state, name)

    @property
    def audit(self):
        return self._join(AUDIT_FILENAME)

    @property
    def autonomy(self):
        return self._join(AUTONOMY_FILENAME)

    @property
    def ledger(self):
        return self._join(LEDGER_FILENAME)

    @property
    def guard(self):
        return self._join(RECOVERY_GUARD_FILENAME)

    @property
    def claims(self):
        return self._join(RECOVERY_CLAIM_STATE_FILENAME)

    def store_files(self):
        audit = self.audit
        return (audit, f"{audit}.checkpoint", f"{audit}.checkpoint.lock", self.autonomy,
                self.ledger, self.guard, self.claims)


# -------------------------------------------------------- wire conversions
def intent_wire(record):
    if record is None:
        return None
    return {"intent_key": record.intent_key, "state": IntentState(record.state).value,
            "attempt": record.attempt, "side_effect_free": bool(record.side_effect_free),
            "result_hash": record.result_hash, "lease_token": record.lease_token}


def claim_wire(claim):
    return {"action": claim.action.value, "intent": intent_wire(claim.intent),
            "record": intent_wire(claim.record), "note": claim.note}


def _error_text(exc):
    return f"{type(exc).__name__}: {str(exc)[:200]}"


# ---------------------------------------------------- owner-side helpers
def _complete_with_fingerprint(ledger, key, fingerprint, lease_token):
    """LEDGER_COMPLETE_OVERSIZE (CQ-12): the exact atomic UPDATE of
    IdempotencyLedger.complete on the ledger's own connection, with
    result_hash = the client's 32-hex payload_hash of the normalized original
    result; rowcount maps to LeaseOutcome exactly as complete() does."""
    cur = ledger.conn.execute(
        _COMPLETE_SQL,
        (IntentState.COMPLETED.value, time.time(), fingerprint, key, lease_token),
    )
    return LeaseOutcome.APPLIED if cur.rowcount == 1 else LeaseOutcome.STALE_LEASE_IGNORED


def _load_failure_counts(cs):
    row = cs.read(_FAILURE_COUNTS_RESOURCE_KEY)
    if row is None:
        return {}
    return dict(row.payload.get("counts", {}))


def _save_failure_counts(cs, counts):
    row = cs.read(_FAILURE_COUNTS_RESOURCE_KEY)
    if row is None:
        cs.create(_FAILURE_COUNTS_RESOURCE_KEY, "active", {"counts": counts})
        return
    cs.transition(_FAILURE_COUNTS_RESOURCE_KEY, row.generation, "active", "active",
                  {"counts": counts})
    # A lost CAS race is a missed update to a diagnostic-only counter (as in
    # core/reconciliation_sweep.py); no retry.


# ------------------------------------------------------- rate / replay / log
class TokenBucket:
    def __init__(self, rate, burst, clock):
        self.rate, self.burst, self.clock = rate, burst, clock
        self.tokens, self.stamp = burst, clock()

    def take(self):
        now = self.clock()
        self.tokens = min(self.burst, self.tokens + (now - self.stamp) * self.rate)
        self.stamp = now
        if self.tokens >= 1.0:
            self.tokens -= 1.0
            return True
        return False


class ReplayWindow:
    """The last 4096 request ids of this boot."""

    def __init__(self, size=sp.REPLAY_WINDOW):
        self._order, self._seen, self._size = deque(), set(), size
        self._lock = threading.Lock()

    def admit(self, request_id):
        with self._lock:
            if request_id in self._seen:
                return False
            self._order.append(request_id)
            self._seen.add(request_id)
            while len(self._order) > self._size:
                self._seen.discard(self._order.popleft())
            return True


class RefusalLog:
    """``STATE-WRITER-REFUSAL code=<C> verb=<V> peer_uid=<u> peer_pid=<p>``,
    at most one line per (code, pid) per 10 s, with the suppressed count."""

    def __init__(self, stream=None, clock=time.monotonic, interval=REFUSAL_LOG_INTERVAL):
        self.stream, self.clock, self.interval = stream, clock, interval
        self._last = OrderedDict()
        self._lock = threading.Lock()

    def refusal(self, code, verb, peer_uid, peer_pid):
        with self._lock:
            now = self.clock()
            key = (code, peer_pid)
            last, suppressed = self._last.get(key, (None, 0))
            if last is not None and now - last < self.interval:
                self._last[key] = (last, suppressed + 1)
                return
            line = (f"STATE-WRITER-REFUSAL code={code} verb={verb} "
                    f"peer_uid={peer_uid} peer_pid={peer_pid}")
            if suppressed:
                line += f" suppressed={suppressed}"
            self._last[key] = (now, 0)
            self._last.move_to_end(key)
            while len(self._last) > 4096:
                self._last.popitem(last=False)
            try:
                print(line, file=self.stream or sys.stderr, flush=True)
            except Exception:  # noqa: BLE001 - logging never changes an outcome
                pass


# ------------------------------------------------------------------- peers
@dataclass
class Peer:
    """One request's peer: SO_PEERCRED of the connection plus the request's
    own SCM_CREDENTIALS (pid, uid, gid) or None. ``sweep`` is the pidfd
    admission object (3.2(3)) with ``admit() -> identity``; None means no
    pidfd support was available for this connection."""
    uid: int
    pid: int
    creds: Optional[tuple]
    sweep: object = None


def _read_text(path, limit=4096):
    with open(path, "rb") as handle:
        raw = handle.read(limit + 1)
    if len(raw) > limit:
        raise SweepPeerRefused(f"oversized {path}")
    return raw.decode("ascii")


def read_ptrace_scope(path="/proc/sys/kernel/yama/ptrace_scope"):
    """YAMA ptrace_scope as an int >= 1, else SweepPeerRefused (S-7)."""
    try:
        text = _read_text(path, 64)
    except (OSError, UnicodeDecodeError) as exc:
        raise SweepPeerRefused("ptrace_scope unreadable") from exc
    value = text[:-1] if text.endswith("\n") else text
    if not value.isdigit() or not value.isascii():
        raise SweepPeerRefused("ptrace_scope is not an integer")
    if int(value) < 1:
        raise SweepPeerRefused("ptrace_scope below 1")
    return int(value)


class PidfdAdmission:
    """3.2(3) (a)-(g), poll-based (review B-1: no signal probe). Keeps the
    pidfd open until close(), which the socket layer calls after the reply
    is sent. Every failure raises SweepPeerRefused."""

    def __init__(self, conn, *, proc="/proc", ptrace_path=None, poll_factory=None):
        self.conn, self.proc = conn, proc
        self.ptrace_path = ptrace_path or f"{proc}/sys/kernel/yama/ptrace_scope"
        self.poll_factory = poll_factory or getattr(select, "poll", None)
        self.pidfd = None

    def _fdinfo_pid(self):
        try:
            text = _read_text(f"{self.proc}/self/fdinfo/{self.pidfd}", 8192)
        except (OSError, UnicodeDecodeError) as exc:
            raise SweepPeerRefused("pidfd fdinfo unreadable") from exc
        for line in text.splitlines():
            if line.startswith("Pid:"):
                try:
                    return int(line.split(":", 1)[1].strip())
                except ValueError as exc:
                    raise SweepPeerRefused("pidfd fdinfo Pid malformed") from exc
        raise SweepPeerRefused("pidfd fdinfo has no Pid")

    def _alive(self):
        if self.poll_factory is None:
            raise SweepPeerRefused("poll unavailable")
        poller = self.poll_factory()
        # POLLIN on a pidfd = the process exited; POLLHUP/POLLERR/POLLNVAL are
        # always reported. Any event refuses (3.2(3)(c)/(e)).
        poller.register(self.pidfd, getattr(select, "POLLIN", 1))
        if poller.poll(0):
            raise SweepPeerRefused("peer process exited")

    def _starttime(self, pid):
        try:
            text = _read_text(f"{self.proc}/{pid}/stat", 4096)
        except (OSError, UnicodeDecodeError) as exc:
            raise SweepPeerRefused("peer stat unreadable") from exc
        fields = text[text.rfind(")") + 2:].split()
        if len(fields) < 20 or not fields[19].isdigit():
            raise SweepPeerRefused("peer stat malformed")
        return int(fields[19])  # field 22 (starttime)

    def admit(self, creds_pid):
        self.close()
        try:
            self.pidfd = self.conn.getsockopt(socket.SOL_SOCKET, sp.SO_PEERPIDFD)
        except OSError as exc:
            # ENOPROTOOPT / EINVAL: pidfd unsupported; anything else refuses too.
            raise SweepPeerRefused(f"SO_PEERPIDFD unavailable: errno {exc.errno}") from exc
        if type(self.pidfd) is not int or self.pidfd < 0:
            self.pidfd = None
            raise SweepPeerRefused("SO_PEERPIDFD returned no descriptor")
        pid1 = self._fdinfo_pid()                                   # (b)
        if pid1 <= 0 or pid1 != creds_pid:
            raise SweepPeerRefused("pidfd pid differs from the request credentials")
        self._alive()                                               # (c)
        try:                                                        # (d)
            cgroup = _read_text(f"{self.proc}/{pid1}/cgroup", 4096)
        except (OSError, UnicodeDecodeError) as exc:
            raise SweepPeerRefused("peer cgroup unreadable") from exc
        if cgroup != sp.SWEEP_CGROUP_LINE + "\n":
            raise SweepPeerRefused("peer is not in the sweep unit cgroup")
        starttime = self._starttime(pid1)
        self._alive()                                               # (e)
        pid2 = self._fdinfo_pid()                                   # (f)
        if pid2 == -1 or pid2 != pid1:
            raise SweepPeerRefused("pidfd no longer identifies the same process")
        read_ptrace_scope(self.ptrace_path)                         # (g)
        return (pid1, starttime)

    def close(self):
        if self.pidfd is not None:
            try:
                os.close(self.pidfd)
            finally:
                self.pidfd = None


# -------------------------------------------------------- status supervisor
def _status_child_verdict():
    """Run in a fresh child of the supervisor: True iff halted."""
    return safety.KillSwitch(_defer_status=True).status().halted


def run_status_child(child_fn=_status_child_verdict, timeout=STATUS_CHILD_TIMEOUT, *,
                     child_body=None):
    """One bounded status check in a fresh forked child (3.10, F-8).

    Returns b"0" (armed) only for exactly one byte b"0" AND exit status 0;
    EOF, a short read, extra or other bytes, a non-zero exit, a signal or a
    timeout return b"1" (halted). A timed-out child is SIGKILLed; the child
    is always reaped. ``child_body(write_fd)`` is a test seam replacing the
    whole child body (B-T26 malformed-child cases)."""
    read_fd, write_fd = os.pipe()
    pid = os.fork()
    if pid == 0:  # pragma: no cover - runs in the forked child
        try:
            os.close(read_fd)
            if child_body is not None:
                child_body(write_fd)
                os._exit(0)
            halted = child_fn()
            os.write(write_fd, b"1" if halted is not False else b"0")
            os._exit(0)
        except BaseException:
            os._exit(1)
    os.close(write_fd)
    data, timed_out = b"", False
    deadline = time.monotonic() + timeout
    try:
        poller = select.poll()
        poller.register(read_fd, select.POLLIN | select.POLLHUP)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = True
                break
            if not poller.poll(int(remaining * 1000) + 1):
                continue
            chunk = os.read(read_fd, 8)
            if not chunk:
                break
            data += chunk
            if len(data) > 1:
                break
    finally:
        if timed_out or len(data) > 1:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        _, status = os.waitpid(pid, 0)
        os.close(read_fd)
    if (not timed_out and data == b"0" and os.WIFEXITED(status)
            and os.WEXITSTATUS(status) == 0):
        return b"0"
    return b"1"


def open_sqlite_descriptors(fd_dir="/proc/self/fd"):
    """Descriptor targets of this process that look like SQLite files
    (``*.db``, ``*-wal``, ``*-shm``, ``*-journal``). Review F3: the supervisor
    refuses to fork while any is open. An unreadable fd directory or fd link
    refuses (review B2 L3); only an fd that closed meanwhile is skipped. A
    deleted-but-open file (" (deleted)" suffix) still counts."""
    try:
        names = os.listdir(fd_dir)
    except OSError as exc:
        return [f"unreadable {fd_dir}: {exc}"]
    found = []
    for name in names:
        try:
            target = os.readlink(os.path.join(fd_dir, name))
        except FileNotFoundError:
            continue                      # closed in a race (e.g. listdir's own fd)
        except OSError as exc:
            found.append(f"unreadable {name}: {exc}")
            continue
        if target.endswith(" (deleted)"):
            target = target[:-len(" (deleted)")]
        if target.endswith((".db", "-wal", "-shm", "-journal")):
            found.append(target)
    return found


class StatusSupervisor:
    """Single-threaded status supervisor (3.10, S-1, F-2): forked before any
    thread or SQLite connection exists; talks to the writer over two
    os.pipe() pairs only (no socketpair). One request byte in, one verdict
    byte out; exits on EOF of its request pipe."""

    REQUEST = b"S"

    def __init__(self, pid, request_fd, reply_fd, reply_timeout):
        self.pid, self.request_fd, self.reply_fd = pid, request_fd, reply_fd
        self.reply_timeout = reply_timeout
        self._lock = threading.Lock()

    @classmethod
    def start(cls, *, child_fn=_status_child_verdict, child_timeout=STATUS_CHILD_TIMEOUT,
              require_single_thread=True):
        if require_single_thread and threading.active_count() != 1:
            raise RuntimeError("status supervisor must be forked while single-threaded")
        if require_single_thread and open_sqlite_descriptors():
            raise RuntimeError("status supervisor must be forked before any SQLite connection")
        req_r, req_w = os.pipe()
        rep_r, rep_w = os.pipe()
        pid = os.fork()
        if pid == 0:  # pragma: no cover - supervisor process
            code = 1
            try:
                keep = {0, 1, 2, req_r, rep_w}
                for name in os.listdir("/proc/self/fd"):
                    fd = int(name)
                    if fd not in keep:
                        try:
                            os.close(fd)
                        except OSError:
                            pass
                while True:
                    request = os.read(req_r, 1)
                    if not request:
                        code = 0
                        break
                    if request != cls.REQUEST:
                        break
                    os.write(rep_w, run_status_child(child_fn, child_timeout))
            except BaseException:
                code = 1
            os._exit(code)
        os.close(req_r)
        os.close(rep_w)
        return cls(pid, req_w, rep_r, child_timeout + 5.0)

    def check(self):
        """True iff armed. Raises SupervisorBroken on EOF, timeout or a
        malformed answer."""
        with self._lock:
            try:
                os.write(self.request_fd, self.REQUEST)
                poller = select.poll()
                poller.register(self.reply_fd, select.POLLIN | select.POLLHUP)
                if not poller.poll(int(self.reply_timeout * 1000)):
                    raise SupervisorBroken("status supervisor timed out")
                answer = os.read(self.reply_fd, 1)
            except OSError as exc:
                raise SupervisorBroken(f"status supervisor channel: {exc}") from exc
            if answer == b"0":
                return True
            if answer == b"1":
                return False
            raise SupervisorBroken("status supervisor EOF or malformed answer")

    def close(self):
        for fd in (self.request_fd, self.reply_fd):
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            os.waitpid(self.pid, 0)
        except ChildProcessError:
            pass


# ------------------------------------------------------------------ writer
class StateWriter:
    """Verb dispatch (transport-independent; the socket layer below feeds it
    raw request bytes and the peer)."""

    def __init__(self, startup_binding, paths, audit, autonomy, ledger, supervisor, *,
                 monotonic=time.monotonic, wall_clock=time.time, refusal_log=None,
                 boot_id="unknown", pid=None, ptrace_reader=None):
        self.binding = startup_binding
        self.paths = paths
        self.audit, self.autonomy, self.ledger = audit, autonomy, ledger
        self.supervisor = supervisor
        self.monotonic, self.wall_clock = monotonic, wall_clock
        self.refusals = refusal_log or RefusalLog()
        self.boot_id = boot_id
        self.pid = os.getpid() if pid is None else pid
        self.replay = ReplayWindow()
        self._buckets = OrderedDict()
        self._global_buckets = None
        self._bucket_lock = threading.Lock()
        self._sweep_lock = threading.Lock()
        self._sweep_identities = set()
        self._last_sweep = None
        self.fatal = None
        self.hooks = {}

    # ------------------------------------------------------------ plumbing
    def _hook(self, name):
        hook = self.hooks.get(name)
        if hook is not None:
            hook()

    def _journal(self, line):
        """One accepted-action line to the writer's stderr (journal); never
        changes an outcome."""
        try:
            print(line, file=self.refusals.stream or sys.stderr, flush=True)
        except Exception:  # noqa: BLE001
            pass

    def _refuse(self, request_id, code, verb, peer):
        self.refusals.refusal(code, verb, getattr(peer, "uid", None), getattr(peer, "pid", None))
        return sp.encode_reply(request_id, False, None, code)

    def admit_peer(self, peer):
        """3.2 server steps 1-2: uid == manifest reader_uid (never 0), and the
        request's SCM_CREDENTIALS uid equals the SO_PEERCRED uid."""
        reader = self.binding.reader_uid
        if (peer is None or type(peer.uid) is not int or peer.uid == 0
                or type(reader) is not int or peer.uid != reader):
            raise sp.ProtocolError(sp.ERR_PEER, "peer uid is not the manifest reader")
        if peer.creds is None:
            raise sp.ProtocolError(sp.ERR_PEER, "request carries no credentials")
        if len(peer.creds) != 3 or peer.creds[1] != peer.uid:
            raise sp.ProtocolError(sp.ERR_PEER, "credentials differ from the peer")

    def _rate_ok(self, peer, verb):
        """state.sock rate limit (JV-REL-808): buckets are keyed by the
        authenticated peer UID (a forking client cannot reset its budget by
        changing PID), and every state.sock request also draws on one global
        bucket shared by all UIDs. The control socket is never limited here."""
        with self._bucket_lock:
            if self._global_buckets is None:
                self._global_buckets = (
                    TokenBucket(RATE_PER_SECOND, RATE_BURST, self.monotonic),
                    TokenBucket(AUDIT_RATE_PER_SECOND, AUDIT_RATE_BURST, self.monotonic))
            key = peer.uid
            buckets = self._buckets.get(key)
            if buckets is None:
                buckets = (TokenBucket(RATE_PER_SECOND, RATE_BURST, self.monotonic),
                           TokenBucket(AUDIT_RATE_PER_SECOND, AUDIT_RATE_BURST, self.monotonic))
                self._buckets[key] = buckets
                while len(self._buckets) > 1024:
                    self._buckets.popitem(last=False)
            self._buckets.move_to_end(key)
            audit = verb in sp.AUDIT_APPEND_VERBS
            for pair in (self._global_buckets, buckets):
                if not pair[0].take():
                    return False
                if audit and not pair[1].take():
                    return False
            return True

    def serve_request(self, socket_name, raw, peer):
        """handle() plus the state-socket per-request deadline (3.1; review F7):
        10 s, SWEEP_PASS 300 s. A request that overran gets no reply (the
        client has already given up: reads -> unavailable, writes ->
        uncertain) and the socket layer closes the connection; returns None."""
        start = self.monotonic()
        reply = self.handle(socket_name, raw, peer)
        if socket_name != sp.STATE:
            return reply
        verb = _peek_verb(raw)
        limit = sp.SWEEP_DEADLINE if verb == "SWEEP_PASS" else sp.STATE_DEADLINE
        elapsed = self.monotonic() - start
        if elapsed > limit:
            try:
                print(f"STATE-WRITER-DEADLINE verb={verb} elapsed={elapsed:.1f}s limit={limit:.0f}s",
                      file=sys.stderr, flush=True)
            except Exception:  # noqa: BLE001
                pass
            return None
        return reply

    def handle(self, socket_name, raw, peer):
        """One request -> one reply (bytes). Never raises."""
        request_id, verb = sp.peek_request_id(raw) if type(raw) is bytes else None, "-"
        try:
            self.admit_peer(peer)
            request_id, verb, args = sp.decode_request(raw)
            if socket_name not in sp.VERBS[verb][0]:
                raise sp.ProtocolError(sp.ERR_WRONG_SOCKET, verb)
            sp.validate_args(verb, args)
            if not self.replay.admit(request_id):
                raise sp.ProtocolError(sp.ERR_REPLAY, verb)
            if (socket_name == sp.STATE and verb not in sp.UNLIMITED_VERBS
                    and not self._rate_ok(peer, verb)):
                raise sp.ProtocolError(sp.ERR_RATE, verb)
        except sp.ProtocolError as exc:
            return self._refuse(request_id, exc.code, verb, peer)
        try:
            result = getattr(self, "_v_" + verb.lower())(args, peer)
        except sp.ProtocolError as exc:
            return self._refuse(request_id, exc.code, verb, peer)
        except AutonomyViolation:
            return self._refuse(request_id, sp.ERR_AUTONOMY_RAISE, verb, peer)
        except Exception as exc:  # noqa: BLE001 - writer exception -> ERR_INTERNAL
            self.refusals.refusal(sp.ERR_INTERNAL, verb, peer.uid, peer.pid)
            try:
                print(f"STATE-WRITER-INTERNAL verb={verb} {_error_text(exc)}",
                      file=sys.stderr, flush=True)
            except Exception:  # noqa: BLE001
                pass
            return sp.encode_reply(request_id, False, None, sp.ERR_INTERNAL)
        return sp.encode_reply(request_id, True, result, None)

    # ------------------------------------------------------- control verbs
    def _v_ping(self, args, peer):
        return {"writer_pid": self.pid, "boot_id": self.boot_id}

    def _v_safety_status(self, args, peer):
        """3.6: non-admissive; never latches the writer; no HALT report."""
        start = self.binding
        current, detail, verified, restart_block = None, None, False, "UNKNOWN"
        try:
            current = binding.load_binding()
            if current != start:
                raise binding.BindingError("fixed manifest changed since writer startup")
            if current.protocol != 2:
                raise binding.BindingError("writer requires manifest protocol 2")
            current.require_daemon()
            with current.store():
                pass
            with current.anchor() as directory:
                verified = True
                try:
                    restart_block = ("PRESENT" if binding.verified_flag(directory, "RESTART_BLOCK")
                                     else "ABSENT")
                except Exception:  # noqa: BLE001 - unknown, not absent
                    restart_block = "UNKNOWN"
        except Exception as exc:  # noqa: BLE001
            verified, detail = False, _error_text(exc)
        if current is None:
            db = witness = {"ok": False, "error": detail or "binding unavailable"}
        else:
            try:
                epoch, phase, switch = safety._read_db(current)
                db = {"ok": True, "epoch": epoch, "phase": phase, "switch": switch}
            except Exception as exc:  # noqa: BLE001
                db = {"ok": False, "error": _error_text(exc)}
            try:
                with current.store() as directory:
                    record = current.read_witness(directory)
                witness = {"ok": True, "epoch": record["epoch"], "state": record["state"]}
            except Exception as exc:  # noqa: BLE001
                witness = {"ok": False, "error": _error_text(exc)}
        latch = safety.process_latch_reason()
        return {
            "nonce": args["nonce"], "protocol": start.protocol,
            "installation_id": start.installation_id, "manifest_sha256": start.digest,
            "binding_verified": verified, "binding_detail": detail,
            "restart_block": restart_block, "db": db, "witness": witness,
            "writer_latched": latch is not None, "writer_latch_reason": latch,
            "writer_pid": self.pid, "boot_id": self.boot_id,
        }

    def _v_trip(self, args, peer):
        """3.7: KillSwitch.trip in-process (latches the writer for life). The
        reason/by values are normalized under 3.4a (Council
        COUNCIL-b6r1-trip-sweeprole-r1 Q1), never refused, once admitted."""
        text = sp.normalize_trip_args(args)
        reason_bytes = text["reason"].encode("utf-8")
        result = None
        try:
            switch = safety.KillSwitch(_defer_status=True)
            try:
                result = switch.trip(text["reason"], by=sp.ACTOR_PREFIX + text["by"])
            except safety.TripPersistenceError as exc:
                result = exc.result
            return asdict(result)
        finally:
            # Accepted TRIP: exactly one STATE-WRITER-TRIP line (F-ALIGN-3,
            # COUNCIL-b6r1-verify-a27-r1 N-1). No free text: reason length and
            # SHA-256 of the normalized reason only.
            if result is None:
                code, epoch, cid = "INTERNAL", "-", "-"
            else:
                code, cid = result.code, result.correlation_id
                epoch = result.database.epoch if result.database.epoch is not None \
                    else result.witness.epoch
                epoch = "-" if epoch is None else epoch
            self._journal(f"STATE-WRITER-TRIP peer_uid={peer.uid} peer_pid={peer.pid} "
                          f"code={code} epoch={epoch} correlation_id={cid} "
                          f"reason_len={len(text['reason'])} "
                          f"reason_sha256={hashlib.sha256(reason_bytes).hexdigest()}")

    # --------------------------------------------------------- audit verbs
    def _v_audit_record(self, args, peer):
        actor = sp.ACTOR_PREFIX + args["actor"]
        cid, phase = args["correlation_id"], args["phase"]
        if phase == "INTENT":
            row = self.audit.record_intent(cid, actor=actor, tool=args["tool"],
                                           payload=args["payload"])
        elif phase == "AUTHORIZATION":
            row = self.audit.record_authorization(cid, args["decision"], args["reason"],
                                                  risk_tier=args["risk_tier"], actor=actor)
        elif phase == "APPROVAL":
            row = self.audit.record_approval(cid, args["decision"], args["reason"], actor=actor,
                                             approval_binding=args["approval_binding"],
                                             approval_id=args["approval_id"])
        else:
            row = self.audit.record_outcome(cid, result=args["result"], error=args["error"],
                                            actor=actor)
        return {"row_hash": row}

    def _v_audit_record_outcome_oversize(self, args, peer):
        """CQ-12 typed overflow form; the distinct actor prefix marks it."""
        row = self.audit.record_outcome(
            args["correlation_id"],
            result={"oversize_result": True, "bytes": args["bytes"], "sha256": args["sha256"]},
            error=args["error"], actor=sp.OVERSIZE_ACTOR_PREFIX + args["actor"],
        )
        return {"row_hash": row}

    def _v_audit_verify(self, args, peer):
        return self.audit.verify_chain()

    def _v_audit_read_recent(self, args, peer):
        keys = ("seq", "correlation_id", "phase", "actor", "tool", "decision", "reason",
                "risk_tier", "recorded_at")
        rows = self.audit.conn.execute(
            "SELECT seq, correlation_id, phase, actor, tool, decision, reason, risk_tier, "
            "recorded_at FROM audit_log ORDER BY seq DESC LIMIT ?", (args["limit"],)).fetchall()
        # Review F5: the same read-side budget as AUDIT_READ_BY_CORRELATION
        # (reply only; stored rows are never modified).
        out = []
        for row in rows:
            item = dict(zip(keys, row))
            item["reason"] = _budget_reason(item["reason"])
            out.append(item)
        truncated = False
        while True:
            result = {"rows": out, "rows_truncated": truncated}
            if not out or not _reply_overflowed(result):
                return result
            out = out[:-1]
            truncated = True

    def _v_audit_read_by_correlation(self, args, peer):
        """One id per call (F-4); read-side truncation in the reply only."""
        keys = ("seq", "phase", "actor", "tool", "decision", "reason", "risk_tier",
                "payload_json")
        cid = args["ids"][0]
        # JV-PERF-802: never select more rows than the reply budget could
        # carry, plus one extra row as a probe that more rows exist.
        row_limit = _correlation_row_limit()
        rows = self.audit.conn.execute(
            "SELECT seq, phase, actor, tool, decision, reason, risk_tier, payload_json "
            "FROM audit_log WHERE correlation_id=? ORDER BY seq LIMIT ?",
            (cid, row_limit + 1)).fetchall()
        probe_truncated = len(rows) > row_limit
        rows = rows[:row_limit]
        out = []
        for row in rows:
            item = dict(zip(keys, row))
            text = item["payload_json"]
            if type(text) is str:
                encoded = text.encode("utf-8", "surrogatepass")
                if len(encoded) > sp.READ_PAYLOAD_BUDGET:
                    item["payload_json"] = {"payload_truncated": True, "bytes": len(encoded),
                                            "sha256": hashlib.sha256(encoded).hexdigest()}
            item["reason"] = _budget_reason(item["reason"])
            out.append(item)
        result = {"rows": {cid: out}, "rows_truncated": probe_truncated}
        if not out or not _reply_overflowed(result):
            return result
        # Binary search for the largest ordered prefix that fits (O(log n)
        # overflow checks); the empty prefix always fits.
        lo, hi = 0, len(out) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if _reply_overflowed({"rows": {cid: out[:mid]}, "rows_truncated": True}):
                hi = mid - 1
            else:
                lo = mid
        return {"rows": {cid: out[:lo]}, "rows_truncated": True}

    # ------------------------------------------------------ autonomy verbs
    def _v_autonomy_current(self, args, peer):
        return {"level": self.autonomy.current().name}

    def _v_autonomy_lower(self, args, peer):
        level = AutonomyLevel[args["level"]]
        done = self.autonomy.set_level(level, by=sp.ACTOR_PREFIX + args["by"], operator=False)
        return {"level": done.name}

    # -------------------------------------------------------- ledger verbs
    def _v_ledger_lookup(self, args, peer):
        return intent_wire(self.ledger.lookup(args["mission_id"], args["step_id"], args["payload"]))

    def _v_ledger_resume_action(self, args, peer):
        action = self.ledger.resume_action(
            args["mission_id"], args["step_id"], args["payload"],
            side_effect_free=args["side_effect_free"], has_verifier=args["has_verifier"])
        return {"action": action.value}

    def _v_ledger_claim(self, args, peer):
        return claim_wire(self.ledger.claim(
            args["mission_id"], args["step_id"], args["payload"],
            side_effect_free=args["side_effect_free"], has_verifier=args["has_verifier"],
            correlation_id=args["correlation_id"]))

    def _v_ledger_complete(self, args, peer):
        outcome = self.ledger.complete(args["key"], args["result"], args["lease_token"])
        return {"outcome": outcome.value}

    def _v_ledger_complete_oversize(self, args, peer):
        outcome = _complete_with_fingerprint(self.ledger, args["key"],
                                             args["result_fingerprint"], args["lease_token"])
        return {"outcome": outcome.value}

    def _v_ledger_fail(self, args, peer):
        return {"outcome": self.ledger.fail(args["key"], args["lease_token"]).value}

    # ---------------------------------------------------------- SWEEP_PASS
    @staticmethod
    def _sweep_result(swept=False, results=None, failures=None, heartbeat_at=None, refused=None):
        return {"swept": swept, "results": results or {}, "persistent_failures": failures or [],
                "heartbeat_at": heartbeat_at, "refused": refused}

    def _status_armed(self):
        try:
            return self.supervisor.check() is True
        except SupervisorBroken as exc:
            self.fatal = f"status supervisor: {exc}"
            return False
        except Exception as exc:  # noqa: BLE001 - any supervisor fault is fatal
            self.fatal = f"status supervisor: {_error_text(exc)}"
            return False

    def _admit_sweep_peer(self, peer):
        """(a): pidfd binding + ptrace gate, then (h) one pass per process and
        none within 150 s of the last accepted pass (writer monotonic clock)."""
        if peer.sweep is None:
            raise sp.ProtocolError(sp.ERR_SWEEP_PEER, "no pidfd support")
        try:
            identity = peer.sweep.admit(peer.creds[0])
        except SweepPeerRefused as exc:
            raise sp.ProtocolError(sp.ERR_SWEEP_PEER, str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 - any admission fault refuses
            raise sp.ProtocolError(sp.ERR_SWEEP_PEER, _error_text(exc)) from exc
        with self._sweep_lock:
            now = self.monotonic()
            if identity in self._sweep_identities or (
                    self._last_sweep is not None and now - self._last_sweep < sp.SWEEP_MIN_INTERVAL):
                raise sp.ProtocolError(sp.ERR_SWEEP_RATE, "sweep pass spacing")
            self._sweep_identities.add(identity)
            self._last_sweep = now

    def _publication_halt_absent(self):
        """In-process protected-HALT read: no SQLite, no latch."""
        with binding.pin_directory(binding.ANCHOR) as directory:
            return not binding.verified_flag(directory, binding.HALT)

    def _v_sweep_pass(self, args, peer):
        self._admit_sweep_peer(peer)                                          # (a)
        # Accepted (passed admission): exactly one STATE-WRITER-SWEEP line,
        # whatever the outcome (F-ALIGN-3).
        result = None
        try:
            result = self._sweep_pass_admitted(args, peer)
            return result
        finally:
            if result is None:
                swept, refused, heartbeat = "false", "INTERNAL", "-"
            else:
                swept = "true" if result["swept"] is True else "false"
                refused = result["refused"] or "-"
                heartbeat = "-" if result["heartbeat_at"] is None else repr(result["heartbeat_at"])
            self._journal(f"STATE-WRITER-SWEEP peer_uid={peer.uid} peer_pid={peer.pid} "
                          f"cgroup={sp.SWEEP_CGROUP_LINE} swept={swept} refused={refused} "
                          f"heartbeat_at={heartbeat}")

    def _sweep_pass_admitted(self, args, peer):
        if self.fatal is not None or safety.process_latch_reason() is not None:
            return self._sweep_result(refused=sp.SWEEP_HALTED)                # (b)
        if not self._status_armed():                                          # (c)
            return self._sweep_result(refused=sp.SWEEP_HALTED)
        verification = self.audit.verify_chain()                              # (d)
        if not (type(verification) is dict and verification.get("intact") is True):
            return self._sweep_result(refused=sp.SWEEP_AUDIT)
        if self.autonomy._broken:
            return self._sweep_result(refused=sp.SWEEP_AUTONOMY)
        now = self.wall_clock()                                               # (e)
        claims, guard = self.paths.claims, self.paths.guard
        cs = _open_campaign_state_with_retry(claims)
        try:
            cs_pub = CampaignStateStore(claims)
        except BaseException:
            cs.close()
            raise
        try:
            cs_pub.conn.execute(f"PRAGMA busy_timeout={PUBLICATION_BUSY_TIMEOUT_MS}")
            reservation_store = RecoveryReservationStore(guard)
            # JV-REL-855: a malformed claim row is reported, stays blocking and
            # withholds release; it no longer aborts the pass before publication.
            pending, withheld, malformed = _scan_pending_claims(claims)
            services = sorted(pending)
            for key in malformed:
                self._journal(f"STATE-WRITER-SWEEP-MALFORMED-CLAIM key_sha256="
                              f"{hashlib.sha256(key.encode('utf-8', 'surrogatepass')).hexdigest()}")
            results, failures = {}, []
            counts = _load_failure_counts(cs)
            for service in services:
                try:
                    if service in withheld:
                        raise MalformedClaimError(withheld[service])
                    reconcile_service(cs, reservation_store, claims, guard, service, now,
                                      RECONCILIATION_GRACE_SECONDS)
                    results[service] = "ok"
                    counts[service] = 0
                except Exception as exc:  # noqa: BLE001 - one service never aborts the pass
                    results[service] = f"error: {exc}"
                    counts[service] = counts.get(service, 0) + 1
                    if counts[service] >= PERSISTENT_FAILURE_THRESHOLD:
                        failures.append(service)
            _save_failure_counts(cs, counts)
            self._hook("after_pass_body")
            if not self._status_armed():                                      # (f)
                return self._sweep_result(False, results, failures, None,
                                          sp.SWEEP_HALTED_DURING_PASS)
            self._hook("before_publication")
            return self._publish(cs_pub, now, results, failures)              # (g)
        finally:
            try:
                cs_pub.close()
            finally:
                cs.close()

    def _publish(self, cs_pub, now, results, failures):
        refused = self._sweep_result(False, results, failures, None, sp.SWEEP_HALTED_DURING_PASS)
        if not safety._LATCH_LOCK.acquire(timeout=PUBLICATION_LOCK_TIMEOUT):
            return refused
        try:
            if safety.process_latch_reason() is not None:
                return refused
            try:
                if not self._publication_halt_absent():
                    return refused
            except Exception:  # noqa: BLE001 - unverifiable HALT denies credit
                return refused
            self._hook("before_heartbeat_commit")
            try:
                write_heartbeat(cs_pub, now)
                # Review F4: write_heartbeat ignores a lost CAS; credit the pass
                # only if the committed row now carries exactly this pass's time.
                row = cs_pub.read(_HEARTBEAT_RESOURCE_KEY)
            except Exception:  # noqa: BLE001 - nothing committed (autocommit statement)
                return refused
            if (row is None or type(row.payload) is not dict
                    or row.payload.get("last_swept_at") != now):
                return refused
            return self._sweep_result(True, results, failures, now, None)
        finally:
            safety._LATCH_LOCK.release()


def _peek_verb(raw):
    try:
        value = json.loads(raw.decode("ascii"))
        verb = value.get("verb") if type(value) is dict else None
    except Exception:  # noqa: BLE001
        return "-"
    return verb if type(verb) is str and verb in sp.VERBS else "-"


STORE_BUSY_TIMEOUT_MS = 8000


def bound_store_timeouts(audit, ledger):
    """Review F7: cap SQLite busy waits on the writer's own state-thread
    connections below the 10 s request deadline (the modules default to
    30 s). AutonomyDial opens a fresh connection per call and the audit
    checkpoint flock waits up to 30 s; both contend only with operator
    maintenance under HALT (disclosed residual)."""
    for conn in (audit.conn, ledger.conn):
        conn.execute(f"PRAGMA busy_timeout={STORE_BUSY_TIMEOUT_MS}")


def _budget_reason(reason):
    """Reply-only substitution for a stored reason over 4096 characters."""
    if type(reason) is str and len(reason) > sp.READ_REASON_BUDGET:
        encoded = reason.encode("utf-8", "surrogatepass")
        return {"reason_truncated": True, "bytes": len(encoded),
                "sha256": hashlib.sha256(encoded).hexdigest()}
    return reason


# JV-PERF-802: a lower bound on the canonical bytes of one row of an
# AUDIT_READ_BY_CORRELATION reply (its eight keys, quotes, colons and
# separators alone exceed this), so REPLY_CAP // this bounds the rows that
# could ever fit and the SQL LIMIT never drops a row that would have fitted.
_MIN_CORRELATION_ROW_BYTES = 64


def _correlation_row_limit():
    return sp.REPLY_CAP // _MIN_CORRELATION_ROW_BYTES


def _reply_overflowed(result):
    raw = binding.canonical({"v": sp.PROTOCOL_VERSION, "id": "0" * 32, "ok": True,
                             "result": result, "error": None})
    return len(raw) > sp.REPLY_CAP


# ------------------------------------------------------------ socket layer
def _send_reply(conn, reply, timeout):
    conn.settimeout(timeout)
    sp.send_message(conn, reply)


def _connection_peer(writer, conn):
    """SO_PEERCRED on the accepted fd; None (after an ERR_PEER reply) if the
    peer is not exactly the manifest reader."""
    try:
        pid, uid, _ = sp.peer_credentials(conn)
    except OSError:
        return None
    reader = writer.binding.reader_uid
    if uid == 0 or uid != reader:
        writer.refusals.refusal(sp.ERR_PEER, "-", uid, pid)
        try:
            _send_reply(conn, sp.encode_reply(None, False, None, sp.ERR_PEER), 1.0)
        except OSError:
            pass
        return None
    try:
        conn.setsockopt(socket.SOL_SOCKET, sp.SO_PASSCRED, 1)
        sp.ensure_buffers(conn)
    except OSError:
        return None
    return pid, uid


def _receive(conn, cap):
    """(data, creds) where creds is None if absent/malformed (-> ERR_PEER in
    handle). Oversize/truncated -> ProtocolError(ERR_TOO_LARGE)."""
    data, ancdata = sp.recv_message(conn, cap)
    try:
        creds = sp.parse_credentials(ancdata)
    except sp.ProtocolError:
        creds = None
    return data, creds


def serve_control(writer, listener, stop):
    """control.sock: non-blocking selector, <= 64 connections, 1.0 s to
    deliver a complete request, one request per connection, TRIP handled
    the moment its frame is read.

    Readiness-aware eviction (JV-REL-801): in each selector batch every
    readable connection is serviced BEFORE listener readiness, so a peer
    whose request has already arrived is never evicted unread. A newcomer
    is accepted and peer-checked first; only if all slots are still full is
    the oldest idle connection evicted to make room."""
    selector = selectors.DefaultSelector()
    listener.setblocking(False)
    selector.register(listener, selectors.EVENT_READ, None)
    conns = {}
    try:
        while not stop.is_set():
            listener_ready = False
            for key, _ in selector.select(timeout=0.2):
                if key.data is None:
                    listener_ready = True       # handled after the readable connections
                    continue
                conn = key.fileobj
                entry = conns.pop(conn, None)
                if entry is None:
                    continue                    # stale entry: already serviced or evicted
                _, (pid, uid) = entry
                selector.unregister(conn)
                try:
                    try:
                        data, creds = _receive(conn, sp.REQUEST_CAP)
                    except sp.ProtocolError as exc:
                        _send_reply(conn, sp.encode_reply(None, False, None, exc.code), 1.0)
                        continue
                    except (EOFError, BlockingIOError, OSError):
                        continue
                    reply = writer.handle(sp.CONTROL, data, Peer(uid, pid, creds))
                    _send_reply(conn, reply, 1.0)
                except OSError:
                    pass
                finally:
                    conn.close()
            if listener_ready:
                try:
                    conn, _ = listener.accept()
                except (BlockingIOError, InterruptedError):
                    conn = None
                peer = None if conn is None else _connection_peer(writer, conn)
                if conn is not None and peer is None:
                    conn.close()                # refused peer: nobody is evicted for it
                elif conn is not None:
                    if len(conns) >= sp.CONTROL_MAX_CONNECTIONS:
                        oldest = min(conns, key=lambda c: conns[c][0])
                        conns.pop(oldest, None)
                        try:
                            selector.unregister(oldest)
                        except (KeyError, ValueError, OSError):
                            pass
                        oldest.close()
                    conn.setblocking(False)
                    conns[conn] = (time.monotonic(), peer)
                    selector.register(conn, selectors.EVENT_READ, "conn")
            now = time.monotonic()
            for conn in [c for c, (t, _) in conns.items() if now - t > sp.CONTROL_REQUEST_WINDOW]:
                selector.unregister(conn)
                conns.pop(conn)
                conn.close()
    finally:
        for conn in conns:
            conn.close()
        selector.close()


def serve_state(writer, listener, stop, admission_factory=PidfdAdmission, *,
                monotonic=time.monotonic):
    """state.sock: one connection at a time, <= 64 sequential requests, a
    peer silent for 5 s is closed; the SWEEP_PASS pidfd stays open until
    the reply is sent. JV-REL-808: one connection-wide monotonic deadline
    (STATE_CONNECTION_LIMIT from accept); once it passes no further request
    is read, so intermittent traffic cannot hold the socket."""
    listener.settimeout(0.5)
    while not stop.is_set() and writer.fatal is None:
        try:
            conn, _ = listener.accept()
        except (socket.timeout, InterruptedError):
            continue
        with conn:
            deadline = monotonic() + STATE_CONNECTION_LIMIT
            peer_ids = _connection_peer(writer, conn)
            if peer_ids is None:
                continue
            pid, uid = peer_ids
            admission = admission_factory(conn)
            try:
                for _ in range(sp.STATE_MAX_REQUESTS):
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        break
                    conn.settimeout(min(sp.STATE_IDLE_LIMIT, remaining))
                    try:
                        data, creds = _receive(conn, sp.REQUEST_CAP)
                    except sp.ProtocolError as exc:
                        _send_reply(conn, sp.encode_reply(None, False, None, exc.code),
                                    sp.STATE_DEADLINE)
                        break
                    except (EOFError, socket.timeout, OSError):
                        break
                    reply = writer.serve_request(sp.STATE, data, Peer(uid, pid, creds, admission))
                    if reply is None:          # per-request deadline overran: close, no reply
                        break
                    try:
                        _send_reply(conn, reply, sp.STATE_DEADLINE)
                    except OSError:
                        break
                    if writer.fatal is not None:
                        break
            finally:
                admission.close()


# ---------------------------------------------------------------- startup
def listeners_from_env(environ, *, getpid=os.getpid, socket_factory=None):
    """sd_listen_fds(3) without the systemd package: LISTEN_PID must equal
    our pid, LISTEN_FDS exactly 2 (fds 3 and 4), each an AF_UNIX
    SOCK_SEQPACKET listener bound to exactly control.sock / state.sock.
    The LISTEN_* variables are unset afterwards."""
    listen_pid, listen_fds = environ.get("LISTEN_PID"), environ.get("LISTEN_FDS")
    try:
        if (listen_pid is None or not listen_pid.isdigit() or not listen_pid.isascii()
                or int(listen_pid) != getpid()):
            raise StartupRefused("LISTEN_PID does not name this process")
        if listen_fds != "2":
            raise StartupRefused("expected exactly two listening sockets")
        names = environ.get("LISTEN_FDNAMES")
        if names is not None and len(names.split(":")) != 2:
            raise StartupRefused("LISTEN_FDNAMES does not name two sockets")
        factory = socket_factory or (lambda fd: socket.socket(fileno=fd))
        listeners = {}
        for fd in (3, 4):
            sock = factory(fd)
            if (sock.family != socket.AF_UNIX
                    or sock.type != getattr(socket, "SOCK_SEQPACKET", -1)):
                raise StartupRefused(f"fd {fd} is not a SEQPACKET unix socket")
            path = sock.getsockname()
            if isinstance(path, bytes):
                path = path.decode("ascii", "strict")
            names_by_path = {v: k for k, v in sp.SOCKET_PATHS.items()}
            name = names_by_path.get(path)
            if name is None or name in listeners:
                raise StartupRefused(f"fd {fd} is bound to an unexpected path")
            listeners[name] = sock
        return listeners
    finally:
        for key in ("LISTEN_PID", "LISTEN_FDS", "LISTEN_FDNAMES"):
            environ.pop(key, None)


GROUP_FILE = "/etc/group"
GROUP_FILE_MAX = 1 << 20


def _stateread_gid(group_file=None):
    """GID of jarvis-stateread, parsed once per startup from /etc/group
    (COUNCIL-b6r1-a14-apparmor-r2 condition 2). No NSS account or group
    lookup (grp/pwd): under the jarvis-state profile those open AF_UNIX
    streams (nscd/systemd-userdb) that the tripwire alerts on. Requires
    exactly one well-formed local entry name:passwd:gid:members with a
    positive decimal GID; a missing, duplicate, malformed or unreadable
    entry or file raises StartupRefused (exit 78, before SQLite opens).
    Enrollment-time local-account and NSS consistency checks are separate
    and unchanged."""
    group_file = GROUP_FILE if group_file is None else group_file
    # O_NONBLOCK: a FIFO (or other non-regular file) at /etc/group must not
    # hang the open; the fstat check below then refuses it (exit 78).
    flags = (os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOCTTY", 0)
             | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    try:
        fd = os.open(group_file, flags)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise StartupRefused(f"{group_file} is not a regular file")
            with os.fdopen(os.dup(fd), "rb") as handle:
                raw = handle.read(GROUP_FILE_MAX + 1)
        finally:
            os.close(fd)
    except OSError as exc:
        raise StartupRefused(f"{group_file} unreadable: {_error_text(exc)}") from exc
    if len(raw) > GROUP_FILE_MAX:
        raise StartupRefused(f"{group_file} exceeds {GROUP_FILE_MAX} bytes")
    name = STATE_READ_GROUP.encode("ascii")
    found = []
    for line in raw.split(b"\n"):
        fields = line.split(b":")
        if fields[0] != name:
            if fields[0].strip(b" \t\r+-") == name:
                raise StartupRefused(f"malformed {STATE_READ_GROUP} entry in {group_file}")
            continue
        if len(fields) != 4:
            raise StartupRefused(f"malformed {STATE_READ_GROUP} entry in {group_file}")
        gid_text = fields[2]
        # At most 10 digits (4294967294 is the largest valid gid_t): also keeps
        # int() below Python's 4300-digit conversion limit (REVIEW-r2-code B1).
        if (not gid_text or len(gid_text) > 10 or not gid_text.isdigit()
                or not gid_text.isascii()
                or (len(gid_text) > 1 and gid_text.startswith(b"0"))):
            raise StartupRefused(f"{STATE_READ_GROUP} GID in {group_file} is not a decimal number")
        try:
            gid = int(gid_text)
        except ValueError as exc:
            raise StartupRefused(
                f"{STATE_READ_GROUP} GID in {group_file} is not a decimal number") from exc
        if gid <= 0 or gid >= 0xFFFFFFFF:
            raise StartupRefused(f"{STATE_READ_GROUP} GID in {group_file} is not a valid positive GID")
        found.append(gid)
    if not found:
        raise StartupRefused(f"{STATE_READ_GROUP} has no entry in {group_file}")
    if len(found) != 1:
        raise StartupRefused(f"{STATE_READ_GROUP} has {len(found)} entries in {group_file}")
    return found[0]


def _canonical_absolute(value):
    if type(value) is not str or not value:
        raise StartupRefused("JARVIS_STATE is not set")
    path = Path(value)
    if (not os.path.isabs(value) or os.path.normpath(value) != value or str(path) != value
            or ".." in path.parts or value.startswith("//") or "\x00" in value
            or path == Path(path.anchor)):
        raise StartupRefused("JARVIS_STATE is not a canonical absolute path")
    return value


def startup_checks(environ, *, load=None, stateread_gid=_stateread_gid, lstat=os.lstat):
    """3.10 (2): no SQLite opened here (load_binding, require_daemon, a store
    pin, and lstat of the state tree only). Daemon UID, store GID and reader
    UID come from the validated protocol-2 binding; the jarvis-stateread GID
    is parsed from /etc/group and checked against the state directory. No
    NSS account or group lookup on this path."""
    load = load or binding.load_binding
    try:
        current = load()
        if current.protocol != 2:
            raise StartupRefused("writer requires manifest protocol 2")
        current.require_daemon()
        with current.store():
            pass
    except StartupRefused:
        raise
    except Exception as exc:  # noqa: BLE001
        raise StartupRefused(f"safety binding: {_error_text(exc)}") from exc
    state = _canonical_absolute(environ.get("JARVIS_STATE"))
    try:
        info = lstat(state)
        gid = stateread_gid()                 # once per startup; no NSS (r2 cond. 2)
    except (OSError, KeyError) as exc:
        raise StartupRefused(f"state directory: {_error_text(exc)}") from exc
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != current.uid or info.st_gid != gid
            or stat.S_IMODE(info.st_mode) != STATE_DIR_MODE):
        raise StartupRefused("state directory must be jarvis-state:jarvis-stateread 0710")
    paths = StatePaths(state)
    for name, expected in (("JARVIS_AUDIT_DB", paths.audit), ("JARVIS_AUTONOMY_DB", paths.autonomy)):
        supplied = environ.get(name)
        if supplied not in (None, "", expected):
            raise StartupRefused(f"{name} is not under JARVIS_STATE")
    for path in paths.store_files():
        try:
            entry = lstat(path)
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise StartupRefused(f"store path: {_error_text(exc)}") from exc
        if (not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1
                or entry.st_uid != current.uid or stat.S_IMODE(entry.st_mode) & 0o077):
            raise StartupRefused(f"unexpected store file: {path}")
    return current, paths


def _read_boot_id():
    try:
        with open("/proc/sys/kernel/random/boot_id", "rb") as handle:
            return handle.read(64).decode("ascii").strip() or "unknown"
    except (OSError, UnicodeDecodeError):
        return "unknown"


def main(argv=None, environ=None) -> int:
    environ = os.environ if environ is None else environ
    try:
        listeners = listeners_from_env(environ)                     # (1)
        current, paths = startup_checks(environ)                    # (2)
    except StartupRefused as exc:
        print(f"STATE-WRITER-STARTUP-REFUSED {exc}", file=sys.stderr, flush=True)
        return EXIT_CONFIG
    try:
        supervisor = StatusSupervisor.start()                       # (3)
    except Exception as exc:  # noqa: BLE001
        print(f"STATE-WRITER-FATAL status supervisor: {_error_text(exc)}",
              file=sys.stderr, flush=True)
        return EXIT_FATAL
    try:                                                            # (4)
        audit = AuditLog(paths.audit)
        autonomy = AutonomyDial(paths.autonomy)
        ledger = IdempotencyLedger(paths.ledger)
        bound_store_timeouts(audit, ledger)
        writer = StateWriter(current, paths, audit, autonomy, ledger, supervisor,
                             boot_id=_read_boot_id())
        stop = threading.Event()
        signal.signal(signal.SIGTERM, lambda *_: stop.set())

        def control_main():
            try:
                serve_control(writer, listeners[sp.CONTROL], stop)
            except BaseException as exc:  # noqa: BLE001 - lost control thread is fatal
                writer.fatal = f"control thread: {_error_text(exc)}"
            else:
                if not stop.is_set():
                    writer.fatal = "control thread ended"

        control = threading.Thread(target=control_main, name="state-writer-control",
                                   daemon=True)
        control.start()
        serve_state(writer, listeners[sp.STATE], stop)
        stop.set()
        control.join(timeout=2.0)
        if writer.fatal is not None:
            print(f"STATE-WRITER-FATAL {writer.fatal}", file=sys.stderr, flush=True)
            return EXIT_FATAL
        return 0
    finally:
        supervisor.close()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
