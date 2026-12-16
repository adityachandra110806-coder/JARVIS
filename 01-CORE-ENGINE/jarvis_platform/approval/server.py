"""Unix-socket approval broker. Linux only; refuses to run elsewhere.

Verbs: PROPOSE, STATUS, CONSUME (request socket), SHOW, LIST (operator socket).
There is no decision verb, no RAISE, no clear-HALT, no dispatch.
"""
from __future__ import annotations

import os
import socket
import stat
import struct
import threading
from typing import Callable, Iterable

from .decide import Enrollment, render
from .errors import ApprovalError, BusyError, ProtocolError, StoreError, UnavailableError
from .protocol import Request, encode_frame, read_frame
from .store import DecisionStore

REQUEST_VERBS = frozenset({"PROPOSE", "STATUS", "CONSUME"})
OPERATOR_VERBS = frozenset({"SHOW", "LIST"})
IO_TIMEOUT_S = 10.0
DEFAULT_SOCKET_MODE = 0o600  # owner only; a deployment may add group access explicitly
# COUNCIL-fix1215-w1 item 12 (F-102): the kernel store security/approval_broker.py
# is the SOLE approval authority. This platform DecisionStore is not one: CONSUME
# here never approves and never touches the store. Serving the kernel store over
# this socket is a separate, not-yet-built step (fix1215 C2 RESULT.md).
NOT_AN_AUTHORITY = ("platform approval store is not an approval authority; the kernel "
                    "security/approval_broker.py store is the sole approval authority")


def platform_supported() -> bool:
    return hasattr(socket, "AF_UNIX") and hasattr(socket, "SO_PEERCRED")


def peer_uid(sock: socket.socket) -> int:
    raw = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    _pid, uid, _gid = struct.unpack("3i", raw)
    return uid


class BrokerServer:
    def __init__(self, store: DecisionStore, socket_path: str, *,
                 enrollment: Enrollment,
                 halt_present: Callable[[], bool],
                 verbs: Iterable[str] = REQUEST_VERBS,
                 allowed_peer_uids: Iterable[int] | None = None,
                 socket_mode: int = DEFAULT_SOCKET_MODE,
                 supported: bool | None = None):
        """`allowed_peer_uids=None` (the default) admits ONLY the broker's own effective
        uid; where that cannot be read, nobody is admitted. Other accounts (for example the
        daemon's) must be listed explicitly. The socket file is created with `socket_mode`
        (default 0600, owner only); a mode that grants anything to "other" is refused."""
        if not (platform_supported() if supported is None else supported):
            raise UnavailableError("approval broker unavailable on this platform")
        if isinstance(socket_mode, bool) or not isinstance(socket_mode, int) \
                or socket_mode & ~0o770 or not socket_mode & 0o600 == 0o600:
            raise ValueError("socket_mode must be owner rw, optional group, nothing for other")
        self.store = store
        self.path = socket_path
        self.enrollment = enrollment
        self.halt_present = halt_present
        self.verbs = frozenset(verbs)
        if allowed_peer_uids is None:
            geteuid = getattr(os, "geteuid", None)
            self.allowed = frozenset({geteuid()}) if geteuid is not None else frozenset()
        else:
            uids = list(allowed_peer_uids)
            if any(isinstance(u, bool) or not isinstance(u, int) or u < 0 for u in uids):
                raise ValueError("allowed_peer_uids must be non-negative integers")
            self.allowed = frozenset(uids)
        self.socket_mode = socket_mode
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def peer_allowed(self, uid: object) -> bool:
        return isinstance(uid, int) and not isinstance(uid, bool) and uid in self.allowed

    # -- request logic (platform independent, directly testable) ----------
    def handle(self, raw: object, uid: int) -> dict:
        if not self.peer_allowed(uid):
            return {"ok": False, "err": "peer not allowed"}
        try:
            req = Request.from_dict(raw)
            if req.verb not in self.verbs:
                raise ProtocolError("verb not served here")
            if req.verb == "PROPOSE":
                cid, digest = self.store.propose(dict(req.body), uid)
                return {"ok": True, "challenge_id": cid, "digest": digest}
            if req.verb == "STATUS":
                return {"ok": True,
                        "state": self.store.status(req.challenge_id, peer_uid=uid)}
            if req.verb == "CONSUME":
                return {"ok": True, "approved": False, "reason": NOT_AN_AUTHORITY}
            if req.verb == "LIST":
                return {"ok": True, "pending": self.store.list_pending()}
            if req.verb == "SHOW":
                row = self.store.get(req.challenge_id)
                if row is None:
                    raise StoreError("unknown challenge")
                return {"ok": True, "rendered": render(row), "state": row["state"]}
            raise ProtocolError("unreachable")
        except BusyError:
            return {"ok": False, "err": "busy"}
        except ApprovalError as exc:
            return {"ok": False, "err": f"{type(exc).__name__}: {exc}"}
        except Exception:
            return {"ok": False, "err": "internal"}  # no state change claimed

    # -- socket plumbing --------------------------------------------------
    def _serve_conn(self, conn: socket.socket) -> None:
        try:
            conn.settimeout(IO_TIMEOUT_S)
            uid = peer_uid(conn)
            if not self.peer_allowed(uid):
                reply = {"ok": False, "err": "peer not allowed"}
            else:
                try:
                    raw = read_frame(conn.recv)
                    reply = self.handle(raw, uid)
                except ProtocolError as exc:
                    reply = {"ok": False, "err": f"ProtocolError: {exc}"}
            conn.sendall(encode_frame(reply))
        except (OSError, ApprovalError):
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def bind(self) -> None:
        """Create the socket file owner-only. It is created under umask 0177 (so it is never
        briefly wider) and then set to `socket_mode`. A stale SOCKET at the path is replaced;
        anything else there (a file, a directory, a symlink) is refused, never unlinked.
        The umask change is process-wide for the duration of bind(): call it at start-up."""
        try:
            st = os.lstat(self.path)
        except FileNotFoundError:
            st = None
        if st is not None:
            if not stat.S_ISSOCK(st.st_mode):
                raise UnavailableError("socket path exists and is not a socket: refused")
            os.unlink(self.path)
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            old = os.umask(0o177)
            try:
                s.bind(self.path)
            finally:
                os.umask(old)
            os.chmod(self.path, self.socket_mode)
        except BaseException:
            s.close()
            raise
        s.listen(16)
        s.settimeout(0.2)
        self._sock = s

    def serve_forever(self) -> None:
        if self._sock is None:
            self.bind()
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._serve_conn, args=(conn,), daemon=True).start()

    def start(self) -> None:
        self.bind()
        self._thread = threading.Thread(target=self.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        if self._sock:
            self._sock.close()
        try:
            os.unlink(self.path)
        except OSError:
            pass
