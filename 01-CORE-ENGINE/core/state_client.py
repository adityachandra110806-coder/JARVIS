"""F-093 R1 client (CONTRACT-B6-R1 r2.x, WP-C): every protected write and read
of a ``jarvis`` process goes to the state writer (core.state_writer) through
the closed verb set of core.state_protocol. A ``jarvis`` process never opens a
protected store in R1 mode.

Contents:
- transport per 3.2 (Council CQ-2) and 3.9: ``/run/jarvis-state`` pinned
  through a no-follow directory descriptor (root:root 0755), socket entry
  checked relative to it (socket, ``daemon_uid``:``jarvis`` 0660), identity
  re-checked after connect, ``SO_PASSCRED`` set before connect, and exactly one
  kernel ``SCM_CREDENTIALS`` record per reply with the manifest writer uid and
  store gid;
- size rules of 3.4a: pre-dispatch overflow refused before sending
  (``StateWriterRefused("TOO_LARGE:<field>")``), normalization errors refused
  (``UNNORMALIZABLE``), reason/error truncated with a visible suffix, CQ-12
  typed oversize forms selected by measured size only;
- wire table of 3.4b with the real enum members rebuilt (MissionRunner
  compares ``LeaseOutcome``/``ResumeAction`` with ``is``);
- ``RemoteAuditLog``, ``RemoteAutonomyDial``, ``RemoteIdempotencyLedger``,
  ``StateClient``, ``open_audit()``;
- ``r1_required()`` (S-6, F-5 order) with the test-only ``MANIFEST_PROBE``
  seam (01-CORE-ENGINE/conftest.py).

No write is ever retried automatically. Every failure fails closed: reads
raise ``StateWriterUnavailable`` (callers: halted / OBSERVE / chain not
intact), writes raise ``StateWriterUncertain``, credential failures raise
``StateWriterUnauthenticated``.
"""

from __future__ import annotations

import hashlib
import json
import os
import socket
import stat
import sys
import time
from typing import Any, Dict, List, Optional

from core import safety_binding as binding
from core import state_protocol as sp
from core.autonomy import AutonomyDial, AutonomyLevel, AutonomyViolation
from core.idempotency import (
    DEFAULT_LEASE_SECONDS,
    ClaimResult,
    IntentRecord,
    IntentState,
    LeaseOutcome,
    ResumeAction,
    intent_key,
    payload_hash,
)
from core.state_protocol import (
    StateWriterError,
    StateWriterRefused,
    StateWriterUnauthenticated,
    StateWriterUnavailable,
    StateWriterUncertain,
)

# --------------------------------------------------------------- mode selection
#: The manifest location probed by r1_required(). Production code has no
#: override; the 01-CORE-ENGINE/conftest.py test seam patches it (F-5).
MANIFEST_PROBE = "/etc/jarvis/safety-manifest.json"

R1_STATE_MISSING = "R1_STATE_MISSING"
R1_UNDETERMINED = "R1_UNDETERMINED"
SOCKET_GROUP = "jarvis"
RUN_DIR_PARENT = "/run"

# Transport failure codes (3.6 "state writer unavailable: <CODE>").
CONNECT, TIMEOUT, EOF, PEER, MALFORMED, SOCKET_PATH = (
    "CONNECT", "TIMEOUT", "EOF", "PEER", "MALFORMED", "SOCKET_PATH")


class R1Undetermined(RuntimeError):
    """r1_required() could not decide (unreadable manifest, ...): refuse."""


class R1StateMissing(RuntimeError):
    """R1 is required (manifest protocol 2) but JARVIS_STATE is not set."""

    code = R1_STATE_MISSING


def _is_linux() -> bool:
    return sys.platform == "linux"


def r1_required(environ=None) -> bool:
    """R1 iff JARVIS_STATE is set or the safety manifest is protocol 2 (S-6).

    Order (r2.1, F-5): (1) JARVIS_STATE in the environment -> True; (2) not
    Linux -> False; (3) lstat(MANIFEST_PROBE): file or parent missing ->
    False, with no pin_directory call; (4) present (any type) ->
    load_binding(): protocol 2 -> True, protocol 1 -> False; (5) anything
    else -> R1Undetermined (callers refuse)."""
    env = os.environ if environ is None else environ
    if "JARVIS_STATE" in env:
        return True
    if not _is_linux():
        return False
    try:
        os.lstat(MANIFEST_PROBE)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError as exc:
        raise R1Undetermined(f"manifest probe failed: {type(exc).__name__}: {exc}") from None
    try:
        current = binding.load_binding()
    except Exception as exc:  # noqa: BLE001 - unreadable/invalid manifest: undetermined
        raise R1Undetermined(f"manifest unreadable: {type(exc).__name__}: {exc}") from None
    if type(current.protocol) is int and current.protocol == 2:
        return True
    if type(current.protocol) is int and current.protocol == 1:
        return False
    raise R1Undetermined("unknown manifest protocol")


def require_r1_state(environ=None) -> str:
    """The JARVIS_STATE value when R1 is required; raises R1StateMissing when R1
    is required and JARVIS_STATE is unset; returns None in legacy mode."""
    env = os.environ if environ is None else environ
    if not r1_required(env):
        return None
    if "JARVIS_STATE" not in env:
        raise R1StateMissing("R1_STATE_MISSING: the safety manifest is protocol 2 but "
                             "JARVIS_STATE is not set; refusing (no unregistered store "
                             "is ever created)")
    return env["JARVIS_STATE"]


# ------------------------------------------------------------------ transport
class TransportError(Exception):
    """One exchange failed; ``code`` is a 3.6 unavailable code."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


def _jarvis_gid() -> int:
    import grp  # Linux only
    return grp.getgrnam(SOCKET_GROUP).gr_gid


def check_run_dir(info, *, parent=False) -> None:
    """``/run/jarvis-state`` (and ``/run``): a directory owned by root:root,
    mode exactly 0755 (``/run``: root-owned, not group/other writable)."""
    if not stat.S_ISDIR(info.st_mode):
        raise TransportError(SOCKET_PATH, "run directory is not a directory")
    if info.st_uid != 0:
        raise TransportError(SOCKET_PATH, "run directory is not root-owned")
    mode = stat.S_IMODE(info.st_mode)
    if parent:
        if mode & 0o022:
            raise TransportError(SOCKET_PATH, "/run is group/other writable")
        return
    if info.st_gid != 0 or mode != 0o755:
        raise TransportError(SOCKET_PATH, "run directory is not root:root 0755")


def check_socket_entry(info, daemon_uid, socket_gid) -> None:
    """The socket entry (lstat, no follow): a socket owned by
    ``daemon_uid``:``jarvis`` with mode exactly 0660."""
    if not stat.S_ISSOCK(info.st_mode):
        raise TransportError(SOCKET_PATH, "socket entry is not a socket")
    if (type(daemon_uid) is not int or info.st_uid != daemon_uid
            or info.st_gid != socket_gid or stat.S_IMODE(info.st_mode) != 0o660):
        raise TransportError(SOCKET_PATH, "socket entry owner or mode differs")


def authenticate_reply(ancdata, flags, daemon_uid, store_gid):
    """Exactly one complete SCM_CREDENTIALS record whose uid/gid are the
    manifest writer uid and store gid (Council CQ-2); else PEER."""
    if flags & sp.MSG_CTRUNC:
        raise TransportError(PEER, "control data truncated")
    try:
        pid, uid, gid = sp.parse_credentials(ancdata)
    except sp.ProtocolError as exc:
        raise TransportError(PEER, exc.detail) from None
    if type(daemon_uid) is not int or type(store_gid) is not int:
        raise TransportError(PEER, "no manifest writer identity")
    if uid != daemon_uid or gid != store_gid:
        raise TransportError(PEER, "reply credentials are not the manifest writer")
    return pid


class _OsOps:
    """Filesystem/socket primitives (a seam for hermetic tests)."""

    def open_dir(self, path):
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0) \
            | getattr(os, "O_CLOEXEC", 0)
        return os.open(path, flags)

    def fstat(self, fd):
        return os.fstat(fd)

    def lstat_at(self, name, fd):
        return os.stat(name, dir_fd=fd, follow_symlinks=False)

    def lstat(self, path):
        return os.lstat(path)

    def close(self, fd):
        os.close(fd)

    def socket(self):
        return socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)


def _identity(info):
    return (info.st_dev, info.st_ino)


class SocketTransport:
    """One request per connection over the writer's SEQPACKET sockets."""

    def __init__(self, daemon_uid, store_gid, *, run_dir=sp.RUN_DIR, ops=None,
                 socket_gid=None, clock=time.monotonic):
        self.daemon_uid, self.store_gid = daemon_uid, store_gid
        self.run_dir = run_dir
        self.ops = ops or _OsOps()
        self._socket_gid = socket_gid
        self.clock = clock

    def _gid(self):
        if self._socket_gid is None:
            try:
                self._socket_gid = _jarvis_gid()
            except Exception as exc:  # noqa: BLE001
                raise TransportError(SOCKET_PATH, f"group {SOCKET_GROUP} unresolvable: {exc}")
        return self._socket_gid

    def _pin(self, name):
        ops = self.ops
        try:
            parent = ops.open_dir(os.path.dirname(self.run_dir) or RUN_DIR_PARENT)
        except OSError as exc:
            raise TransportError(SOCKET_PATH, f"/run: {exc}") from None
        try:
            check_run_dir(ops.fstat(parent), parent=True)
        finally:
            ops.close(parent)
        try:
            fd = ops.open_dir(self.run_dir)
        except OSError as exc:
            raise TransportError(SOCKET_PATH, f"run directory: {exc}") from None
        try:
            dir_info = ops.fstat(fd)
            check_run_dir(dir_info)
            try:
                entry = ops.lstat_at(name, fd)
            except OSError as exc:
                raise TransportError(SOCKET_PATH, f"socket entry: {exc}") from None
            check_socket_entry(entry, self.daemon_uid, self._gid())
            self._check_path_identity(_identity(dir_info))
        except BaseException:
            ops.close(fd)
            raise
        return fd, _identity(dir_info), _identity(entry)

    def _check_path_identity(self, dir_id):
        """REVIEW-C1 F-5: the absolute run-directory path (no follow) must still
        name the pinned directory, so a rename between pin and connect is seen."""
        try:
            info = self.ops.lstat(self.run_dir)
        except OSError as exc:
            raise TransportError(SOCKET_PATH, f"run directory path: {exc}") from None
        if not stat.S_ISDIR(info.st_mode) or _identity(info) != dir_id:
            raise TransportError(SOCKET_PATH, "run directory path no longer names the pinned directory")

    def exchange(self, socket_name: str, raw: bytes, timeout: float) -> bytes:
        name = sp.SOCKET_FILES[socket_name]
        deadline = self.clock() + timeout
        fd, dir_id, entry_id = self._pin(name)
        sock = None
        try:
            try:
                sock = self.ops.socket()
                sp.ensure_buffers(sock)          # 3.1: both sides >= 2 x cap, verified
                sock.setsockopt(socket.SOL_SOCKET, sp.SO_PASSCRED, 1)
                sock.settimeout(max(0.001, deadline - self.clock()))
                sock.connect(os.path.join(self.run_dir, name))
            except socket.timeout:
                raise TransportError(TIMEOUT, "connect") from None
            except OSError as exc:
                raise TransportError(CONNECT, str(exc)) from None
            # root-only replacement window: identical identities before/after
            if _identity(self.ops.fstat(fd)) != dir_id:
                raise TransportError(SOCKET_PATH, "run directory replaced during connect")
            self._check_path_identity(dir_id)   # the absolute path connect() resolved
            try:
                after = self.ops.lstat_at(name, fd)
            except OSError as exc:
                raise TransportError(SOCKET_PATH, f"socket entry vanished: {exc}") from None
            if _identity(after) != entry_id:
                raise TransportError(SOCKET_PATH, "socket entry replaced during connect")
            check_socket_entry(after, self.daemon_uid, self._gid())
            try:
                sock.settimeout(max(0.001, deadline - self.clock()))
                sp.send_message(sock, raw)
                sock.settimeout(max(0.001, deadline - self.clock()))
                data, ancdata, flags, _ = sock.recvmsg(sp.REPLY_CAP + 1,
                                                       sp._CMSG_SPACE(sp.UCRED.size))
            except socket.timeout:
                raise TransportError(TIMEOUT, "reply") from None
            except OSError as exc:
                raise TransportError(EOF, str(exc)) from None
            if not data and not ancdata and not (flags & (sp.MSG_TRUNC | sp.MSG_CTRUNC)):
                # the writer closed without a reply (e.g. died after committing)
                raise TransportError(EOF, "writer closed without a reply")
            authenticate_reply(ancdata, flags, self.daemon_uid, self.store_gid)
            if (flags & sp.MSG_TRUNC) or len(data) > sp.REPLY_CAP:
                raise TransportError(MALFORMED, "reply truncated or over the cap")
            if not data:
                raise TransportError(EOF, "writer closed without a reply")
            return data
        finally:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
            self.ops.close(fd)


# ------------------------------------------------------------- normalization
def normalize(value):
    """3.4b: ``json.loads(json.dumps(v, sort_keys=True, default=str))``, once,
    before any local key computation and before sending. A failure is a
    pre-dispatch refusal ``UNNORMALIZABLE`` (r2.1)."""
    try:
        # allow_nan=False (REVIEW-C1 F-3): NaN/Infinity are not JSON and the
        # wire refuses them, so they are refused here, typed.
        return json.loads(json.dumps(value, sort_keys=True, default=str, allow_nan=False))
    except (TypeError, ValueError, RecursionError) as exc:
        raise StateWriterRefused("UNNORMALIZABLE", type(exc).__name__) from None


def _clean_text(text, *, nul_ok=True):
    """Council COUNCIL-b6r1-trip-sweeprole-r1 Q1 (3.4a): valid surrogate pairs
    become their Unicode scalar, each unpaired surrogate becomes U+FFFD, and
    (where the field forbids it) NUL becomes U+FFFD. Used for every text field
    the client shortens, so a text field is never refused for its encoding."""
    if type(text) is not str:
        text = str(text)
    text = text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
    if not nul_ok:
        text = text.replace("\x00", "�")
    return text


def fit_text(text, cap, *, nul_ok=True):
    """Council COUNCIL-b6r1-trip-sweeprole-r1 Q1 (3.4a), exact: after the
    replacement above, a field longer than ``cap`` keeps its first
    ``cap - len("…[truncated]")`` characters and gets the suffix appended
    (TRIP reason 500 / by 100 including the suffix, before the writer adds
    ``jarvis-peer:``; also used for AUTONOMY_LOWER by <= 100)."""
    text = _clean_text(text, nul_ok=nul_ok)
    if len(text) <= cap:
        return text
    suffix = sp.TRUNCATION_SUFFIX
    return text[:cap - len(suffix)] + suffix


TRIP_REASON_LIMIT = sp.TRIP_REASON_LIMIT
TRIP_BY_LIMIT = sp.TRIP_BY_LIMIT


def normalize_trip_text(reason, by):
    """The exact outbound TRIP values: the shared protocol rule
    (state_protocol.normalize_trip_args, Council Q1), so the client's values
    equal what the writer itself would normalize to."""
    out = sp.normalize_trip_args({"reason": reason if type(reason) is str else str(reason),
                                  "by": by if type(by) is str else str(by)})
    return out["reason"], out["by"]


# ---------------------------------------------------------------- the client
_READ_TIMEOUT_CODES = frozenset({CONNECT, TIMEOUT, EOF, MALFORMED, SOCKET_PATH})


def _socket_for(verb: str) -> str:
    return sp.CONTROL if verb in ("SAFETY_STATUS", "TRIP") else sp.STATE


def _deadline_for(verb: str) -> float:
    if verb == "SWEEP_PASS":
        return sp.SWEEP_DEADLINE
    return sp.CONTROL_DEADLINE if _socket_for(verb) == sp.CONTROL else sp.STATE_DEADLINE


class StateClient:
    """Owns the transport and the request/reply rules of 3.3/3.9."""

    def __init__(self, daemon_uid=None, store_gid=None, *, transport=None):
        self.daemon_uid, self.store_gid = daemon_uid, store_gid
        self.transport = transport or SocketTransport(daemon_uid, store_gid)

    @classmethod
    def from_binding(cls, bound, **kwargs):
        if bound is None:
            return cls(None, None, **kwargs)
        return cls(bound.uid, bound.gid, **kwargs)

    @classmethod
    def from_environment(cls, **kwargs):
        """The manifest supplies the writer identity; an unreadable manifest
        leaves it unset, so every reply is refused as unauthenticated."""
        try:
            bound = binding.load_binding()
        except Exception:  # noqa: BLE001 - fail closed at every call
            bound = None
        return cls.from_binding(bound, **kwargs)

    # -------------------------------------------------------------- core
    def encode(self, verb: str, args: dict, request_id=None) -> bytes:
        try:
            return sp.encode_request(verb, args, request_id)
        except sp.ProtocolError as exc:
            if exc.code == sp.ERR_TOO_LARGE:
                raise StateWriterRefused(f"TOO_LARGE:{exc.detail}") from None
            raise StateWriterRefused(f"{exc.code.replace('ERR_', '')}:{exc.detail}") from None

    def call(self, verb: str, args: dict, *, timeout: Optional[float] = None):
        """One request -> the reply ``result``. Raises the 3.4b/3.9 exceptions."""
        request_id = sp.new_request_id()
        raw = self.encode(verb, args, request_id)
        write = verb in sp.WRITE_VERBS
        unavailable = StateWriterUncertain if write else StateWriterUnavailable
        try:
            reply = self.transport.exchange(_socket_for(verb), raw,
                                            _deadline_for(verb) if timeout is None else timeout)
        except TransportError as exc:
            if exc.code == PEER:
                # 3.9: an unauthenticated reply to a write is uncertain (the
                # request was delivered somewhere); to a read, unauthenticated.
                if write:
                    raise StateWriterUncertain(PEER, verb) from None
                raise StateWriterUnauthenticated(PEER, verb) from None
            if exc.code in (SOCKET_PATH, CONNECT):
                # Refused before the request left this process: nothing was
                # delivered, so even a write is unavailable, not uncertain.
                raise StateWriterUnavailable(exc.code, verb) from None
            raise unavailable(exc.code, verb) from None
        except Exception as exc:  # noqa: BLE001 - any transport defect fails closed
            raise unavailable(MALFORMED, f"{verb}: {type(exc).__name__}") from None
        try:
            ok, result, error = sp.decode_reply(reply, request_id)
        except sp.ProtocolError:
            raise unavailable(MALFORMED, verb) from None
        if ok:
            return result
        if error == sp.ERR_AUTONOMY_RAISE:
            raise AutonomyViolation("refusing to raise autonomy over the state socket")
        raise sp.exception_for(error, verb)

    # ------------------------------------------------------------ verbs
    def ping(self) -> dict:
        result = self.call("PING", {})
        if (type(result) is not dict or list(result) != ["writer_pid", "boot_id"]
                or type(result["writer_pid"]) is not int or type(result["boot_id"]) is not str):
            raise StateWriterUnavailable(MALFORMED, "PING")
        return result

    def sweep_pass(self, *, report_sha256: str) -> dict:
        """SWEEP_PASS after a literal-role preflight GO (the caller's duty)."""
        result = self.call("SWEEP_PASS", {"role": sp.SWEEP_ROLE, "preflight_go": True,
                                          "report_sha256": report_sha256})
        keys = ["swept", "results", "persistent_failures", "heartbeat_at", "refused"]
        if (type(result) is not dict or list(result) != keys or type(result["swept"]) is not bool
                or type(result["results"]) is not dict
                or type(result["persistent_failures"]) is not list):
            raise StateWriterUncertain(MALFORMED, "SWEEP_PASS")
        # REVIEW-C2 L-6: heartbeat_at is a float or None, refused a str or None,
        # and they agree with swept (3.8: a credited pass carries its heartbeat
        # and no refusal; an uncredited pass carries no heartbeat).
        heartbeat, refused = result["heartbeat_at"], result["refused"]
        if (type(heartbeat) not in (float, type(None)) or type(refused) not in (str, type(None))
                or (result["swept"] is True and (refused is not None or type(heartbeat) is not float))
                or (result["swept"] is False and heartbeat is not None)):
            raise StateWriterUncertain(MALFORMED, "SWEEP_PASS")
        return result


# --------------------------------------------------------------- wire table
def _malformed(write: bool, verb: str):
    return (StateWriterUncertain if write else StateWriterUnavailable)(MALFORMED, verb)


def intent_from_wire(value, *, write=False, verb="LEDGER"):
    if value is None:
        return None
    keys = ["intent_key", "state", "attempt", "side_effect_free", "result_hash", "lease_token"]
    if type(value) is not dict or list(value) != keys:
        raise _malformed(write, verb)
    try:
        state = IntentState(value["state"])
    except ValueError:
        raise _malformed(write, verb) from None
    if (type(value["intent_key"]) is not str or type(value["attempt"]) is not int
            or type(value["side_effect_free"]) is not bool
            or not (value["result_hash"] is None or type(value["result_hash"]) is str)
            or not (value["lease_token"] is None or type(value["lease_token"]) is str)):
        raise _malformed(write, verb)
    return IntentRecord(value["intent_key"], state, value["attempt"], value["side_effect_free"],
                        value["result_hash"], value["lease_token"])


def claim_from_wire(value):
    if type(value) is not dict or list(value) != ["action", "intent", "record", "note"]:
        raise _malformed(True, "LEDGER_CLAIM")
    try:
        action = ResumeAction(value["action"])
    except ValueError:
        raise _malformed(True, "LEDGER_CLAIM") from None
    if type(value["note"]) is not str:
        raise _malformed(True, "LEDGER_CLAIM")
    return ClaimResult(action, intent_from_wire(value["intent"], write=True, verb="LEDGER_CLAIM"),
                       intent_from_wire(value["record"], write=True, verb="LEDGER_CLAIM"),
                       value["note"])


def _enum_from(result, key, enum, *, write, verb):
    if type(result) is not dict or list(result) != [key]:
        raise _malformed(write, verb)
    try:
        return enum(result[key])
    except ValueError:
        raise _malformed(write, verb) from None


def level_from_wire(result, *, write, verb):
    if (type(result) is not dict or list(result) != ["level"]
            or result["level"] not in sp.AUTONOMY_LEVEL_NAMES):
        raise _malformed(write, verb)
    return AutonomyLevel[result["level"]]


def _row_hash(result, verb):
    if type(result) is not dict or list(result) != ["row_hash"] or type(result["row_hash"]) is not str:
        raise _malformed(True, verb)
    return result["row_hash"]


# ------------------------------------------------------------------- audit
class AuditRows(list):
    """Rows of an AUDIT_READ_* reply; ``rows_truncated`` is True when the
    writer dropped rows to fit the reply cap (the list is then partial)."""

    def __init__(self, rows, rows_truncated: bool):
        super().__init__(rows)
        self.rows_truncated = rows_truncated


class RemoteAuditLog:
    """AuditLog over the state writer. Same ``record_*`` signatures and
    defaults as core.audit_log.AuditLog; ``actor`` is always sent explicitly
    and the writer adds the ``jarvis-peer:`` prefix. No raw connection."""

    def __init__(self, client: StateClient, db_path: Optional[str] = None):
        self.client = client
        self.db_path = db_path
        self.checkpoint_path = f"{db_path}.checkpoint" if db_path else None

    @property
    def conn(self):
        raise StateWriterRefused("RAW_AUDIT_ACCESS", "no raw audit connection in R1 mode")

    def _fits(self, verb, args, field):
        def check(candidate):
            trial = dict(args)
            trial[field] = candidate
            try:
                sp.encode_request(verb, trial)
            except sp.ProtocolError as exc:
                return exc.code != sp.ERR_TOO_LARGE
            return True
        return check

    def _text_field(self, verb, args, field):
        """F-10 / CQ-12: over 16384 characters keep 16368 + suffix, shorter
        still until the frame fits; lone surrogates replaced first."""
        value = args[field]
        if value is None:
            return
        args[field] = sp.truncate_text(_clean_text(value), self._fits(verb, args, field))

    def _record(self, args, verb="AUDIT_RECORD"):
        return _row_hash(self.client.call(verb, args), verb)

    def record_intent(self, correlation_id: str, actor: str, tool: str, payload: Any) -> str:
        return self._record({"phase": "INTENT", "correlation_id": correlation_id, "actor": actor,
                             "tool": tool, "payload": normalize(payload)})

    def record_authorization(self, correlation_id: str, decision: str, reason: str,
                             risk_tier: Optional[int] = None, actor: str = "trust_engine") -> str:
        args = {"phase": "AUTHORIZATION", "correlation_id": correlation_id, "decision": decision,
                "reason": reason, "risk_tier": risk_tier, "actor": actor}
        self._text_field("AUDIT_RECORD", args, "reason")
        return self._record(args)

    def record_approval(self, correlation_id: str, decision: str, reason: str,
                        actor: str = "operator", *, approval_binding: Optional[str] = None,
                        approval_id: Optional[str] = None) -> str:
        # JV-GOV-1800 (fix1215 C2): the structured binding and consumed id
        # travel as their own checked fields, never inside `reason`.
        args = {"phase": "APPROVAL", "correlation_id": correlation_id, "decision": decision,
                "reason": reason, "actor": actor, "approval_binding": approval_binding,
                "approval_id": approval_id}
        self._text_field("AUDIT_RECORD", args, "reason")
        return self._record(args)

    def record_outcome(self, correlation_id: str, result: Any = None,
                       error: Optional[str] = None, actor: str = "executor") -> str:
        """CQ-12: the normalized original result's canonical bytes decide the
        form; never its keys. Over 131072 bytes -> the typed oversize verb with
        the byte count and the full 64-hex SHA-256 of those bytes."""
        norm = normalize(result)
        encoded = sp.value_bytes(norm)
        if len(encoded) > sp.VALUE_CAP:
            verb = "AUDIT_RECORD_OUTCOME_OVERSIZE"
            args = {"correlation_id": correlation_id, "bytes": len(encoded),
                    "sha256": hashlib.sha256(encoded).hexdigest(), "error": error, "actor": actor}
        else:
            verb = "AUDIT_RECORD"
            args = {"phase": "OUTCOME", "correlation_id": correlation_id, "result": norm,
                    "error": error, "actor": actor}
        self._text_field(verb, args, "error")
        return self._record(args, verb)

    def verify_chain(self) -> Dict[str, Any]:
        try:
            result = self.client.call("AUDIT_VERIFY", {})
        except StateWriterError as exc:
            return {"intact": False, "reason": f"state writer unavailable: {exc.code}"}
        if type(result) is not dict or type(result.get("intact")) is not bool:
            return {"intact": False, "reason": f"state writer unavailable: {MALFORMED}"}
        return result

    def read_recent(self, limit: int) -> List[Dict[str, Any]]:
        """Newest first; the writer may budget ``reason`` and drop the oldest
        rows when the reply would exceed the cap (``rows_truncated``)."""
        result = self.client.call("AUDIT_READ_RECENT", {"limit": limit})
        if (type(result) is not dict or list(result) != ["rows", "rows_truncated"]
                or type(result["rows"]) is not list or type(result["rows_truncated"]) is not bool):
            raise StateWriterUnavailable(MALFORMED, "AUDIT_READ_RECENT")
        return AuditRows(result["rows"], result["rows_truncated"])

    def read_by_correlation(self, correlation_id: str) -> List[Dict[str, Any]]:
        """One id per call (F-4). Rows may carry read-side truncation objects
        in ``payload_json``/``reason``; stored rows are never modified."""
        result = self.client.call("AUDIT_READ_BY_CORRELATION", {"ids": [correlation_id]})
        if (type(result) is not dict or list(result) != ["rows", "rows_truncated"]
                or type(result["rows"]) is not dict
                or type(result["rows"].get(correlation_id)) is not list
                or type(result["rows_truncated"]) is not bool):
            raise StateWriterUnavailable(MALFORMED, "AUDIT_READ_BY_CORRELATION")
        return AuditRows(result["rows"][correlation_id], result["rows_truncated"])

    def close(self) -> None:
        pass


# ---------------------------------------------------------------- autonomy
class RemoteAutonomyDial(AutonomyDial):
    """AutonomyDial over the state writer: lower only. ``current()`` fails
    closed to OBSERVE; an operator raise is refused (W9)."""

    def __init__(self, client: StateClient, db_path: Optional[str] = None):
        # deliberately NOT calling AutonomyDial.__init__ (it opens the store)
        self.client = client
        self.db_path = db_path
        self._broken = False

    def current(self) -> AutonomyLevel:
        try:
            return level_from_wire(self.client.call("AUTONOMY_CURRENT", {}), write=False,
                                   verb="AUTONOMY_CURRENT")
        except Exception:  # noqa: BLE001 - unset/unreadable = most restricted
            return AutonomyLevel.OBSERVE

    def set_level(self, level: AutonomyLevel, by: str, operator: bool = False) -> AutonomyLevel:
        if operator:
            raise StateWriterRefused("operator raise not available over the state socket")
        if not isinstance(level, AutonomyLevel):
            raise StateWriterRefused("MALFORMED:level")
        result = self.client.call("AUTONOMY_LOWER", {"level": level.name,
                                                     "by": fit_text(by, 100, nul_ok=False)})
        return level_from_wire(result, write=True, verb="AUTONOMY_LOWER")

    def request_raise(self, to_level: AutonomyLevel, rationale: str) -> bool:
        raise StateWriterRefused("RAISE_REQUEST_NOT_AVAILABLE",
                                 "autonomy raise requests are not available in R1 mode")

    def pending_requests(self):
        raise StateWriterRefused("RAISE_REQUEST_NOT_AVAILABLE",
                                 "autonomy raise requests are not available in R1 mode")


# ------------------------------------------------------------------ ledger
class RemoteIdempotencyLedger:
    """IdempotencyLedger over the state writer: exactly the verbs MissionRunner
    calls (no begin). Lease and attempt limits are the code defaults."""

    def __init__(self, client: StateClient, db_path: Optional[str] = None):
        self.client = client
        self.db_path = db_path

    @staticmethod
    def local_intent_key(mission_id: str, step_id: str, payload: Any) -> str:
        """The key the writer computes for the same (normalized) payload."""
        return intent_key(mission_id, step_id, payload_hash(normalize(payload)))

    def begin(self, *args, **kwargs):
        raise StateWriterRefused("BEGIN_NOT_AVAILABLE", "the ledger has no begin verb in R1 mode")

    def lookup(self, mission_id: str, step_id: str, payload: Any) -> Optional[IntentRecord]:
        result = self.client.call("LEDGER_LOOKUP", {"mission_id": mission_id, "step_id": step_id,
                                                    "payload": normalize(payload)})
        return intent_from_wire(result, verb="LEDGER_LOOKUP")

    def resume_action(self, mission_id: str, step_id: str, payload: Any,
                      side_effect_free: bool = False, has_verifier: bool = False,
                      max_attempts: int = 3) -> ResumeAction:
        if type(max_attempts) is not int or max_attempts != 3:
            raise StateWriterRefused("NON_DEFAULT_LIMIT:max_attempts")
        result = self.client.call("LEDGER_RESUME_ACTION", {
            "mission_id": mission_id, "step_id": step_id, "payload": normalize(payload),
            "side_effect_free": bool(side_effect_free), "has_verifier": bool(has_verifier)})
        return _enum_from(result, "action", ResumeAction, write=False, verb="LEDGER_RESUME_ACTION")

    def claim(self, mission_id: str, step_id: str, payload: Any, side_effect_free: bool = False,
              has_verifier: bool = False, correlation_id: str = "",
              lease_seconds: float = DEFAULT_LEASE_SECONDS, max_attempts: int = 3) -> ClaimResult:
        if lease_seconds != DEFAULT_LEASE_SECONDS:
            raise StateWriterRefused("NON_DEFAULT_LIMIT:lease_seconds")
        if type(max_attempts) is not int or max_attempts != 3:
            raise StateWriterRefused("NON_DEFAULT_LIMIT:max_attempts")
        result = self.client.call("LEDGER_CLAIM", {
            "mission_id": mission_id, "step_id": step_id, "payload": normalize(payload),
            "side_effect_free": bool(side_effect_free), "has_verifier": bool(has_verifier),
            "correlation_id": correlation_id})
        return claim_from_wire(result)

    def complete(self, key: str, result: Any = None,
                 lease_token: Optional[str] = None) -> LeaseOutcome:
        """CQ-12: over 131072 canonical bytes -> LEDGER_COMPLETE_OVERSIZE with
        payload_hash(normalized original result); chosen by size only."""
        norm = normalize(result)
        encoded = sp.value_bytes(norm)
        if len(encoded) > sp.VALUE_CAP:
            reply = self.client.call("LEDGER_COMPLETE_OVERSIZE", {
                "key": key, "result_fingerprint": payload_hash(norm), "bytes": len(encoded),
                "lease_token": lease_token})
            verb = "LEDGER_COMPLETE_OVERSIZE"
        else:
            reply = self.client.call("LEDGER_COMPLETE", {"key": key, "result": norm,
                                                         "lease_token": lease_token})
            verb = "LEDGER_COMPLETE"
        return _enum_from(reply, "outcome", LeaseOutcome, write=True, verb=verb)

    def fail(self, key: str, lease_token: Optional[str] = None) -> LeaseOutcome:
        reply = self.client.call("LEDGER_FAIL", {"key": key, "lease_token": lease_token})
        return _enum_from(reply, "outcome", LeaseOutcome, write=True, verb="LEDGER_FAIL")

    def close(self) -> None:
        pass


# ---------------------------------------------------------------- openers
def default_audit_db(state: str) -> str:
    return os.environ.get("JARVIS_AUDIT_DB") or os.path.join(state, "jarvis_audit.db")


def open_audit(client: Optional[StateClient] = None) -> RemoteAuditLog:
    """The R1 audit object for tools outside Runtime (intake, morning report).
    Refuses (R1StateMissing) when R1 is required and JARVIS_STATE is unset;
    never constructs a local AuditLog and never creates a database file."""
    state = require_r1_state()
    if state is None:
        raise R1Undetermined("open_audit() is R1-only; legacy callers open AuditLog")
    return RemoteAuditLog(client or StateClient.from_environment(), default_audit_db(state))
