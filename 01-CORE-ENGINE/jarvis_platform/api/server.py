"""Local API: http.server + SSE. Never executes tools; everything goes through the
Executive / MissionEngine / MissionRunner. No un-halt endpoint, no autonomy raise.
/api/sync/changes reads/writes the desktop sync data store (signed changes, no tool runs).

Write inventory (JV-GOV-2182): POST /api/sync/changes is a DELIBERATE consequential write
OUTSIDE MissionRunner (no AutonomyDial, ScopeGuard or tier check). It writes only the desktop
sync key/value store (tools/batch2/sync.py `_s()`, an in-memory SQLite store: its contents live
as long as this process and are lost at restart). Its actual controls: the API bearer token,
the 1..SYNC_PAGE batch limit, the HALT refusal, the HMAC signature of every change checked before
any is applied, the integer-timestamp refusal, the store's clock-skew check, and one audit row
per batch (no audit log, or a failed audit write: 503, nothing applied; JV-GOV-507). Synced
values are NOT an input of the planner, memory or executive: no module under
jarvis_platform/planner, memory or executive may read the store, directly or through a
platform wrapper (guard test tests/platform/api/test_fix1215_w6b_api.py)."""
from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import threading
import time
import uuid
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

DEFAULT_HOST, DEFAULT_PORT = "127.0.0.1", 8765
TOKEN_HEADER = "X-Jarvis-Token"
MAX_BODY = 64 * 1024
HANDLER_TIMEOUT_S = 15.0        # JV-SEC-1055: socket timeout of one connection
MAX_HANDLERS = 32               # JV-SEC-1055: connections served at once (SSE streams included)
MIN_TOKEN_LEN = 32
SSE_PATTERNS = ("mission.*", "gate.*", "notice.*", "schedule.due", "initiative.notice")
_ORIGIN_OK = re.compile(r"^(tauri://localhost|https?://tauri\.localhost|"
                        r"https?://(localhost|127\.0\.0\.1)(:\d+)?)$")


def _price_table_status() -> dict:
    """JV-MNT-411: the configured price table's safe error diagnostic ({"fallback", "error"})."""
    try:
        from jarvis_platform.budget.usage import price_table_status
        return price_table_status()
    except Exception as exc:   # noqa: BLE001
        return {"fallback": True, "error": f"price table status unavailable: {type(exc).__name__}"}


class TokenFileInsecure(RuntimeError):
    """JV-SEC-512: the API token file's owner-only ACL could not be set or verified (Windows).
    The API is not served with it."""


def _acl_cmd(argv: List[str]) -> Any:
    """Runs icacls / whoami (Windows). Module-level so a test can make it fail."""
    import subprocess
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=30, shell=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise TokenFileInsecure(f"{argv[0]} could not run: {type(exc).__name__}") from None


def _win_user() -> tuple:
    """(account name, SID) of the current user, from `whoami /user`."""
    p = _acl_cmd(["whoami", "/user", "/fo", "csv", "/nh"])
    parts = [x.strip().strip('"') for x in (p.stdout or "").strip().split('","')]
    if p.returncode != 0 or len(parts) != 2 or not parts[1].startswith("S-1-"):
        raise TokenFileInsecure("the current Windows user cannot be determined")
    return parts[0], parts[1]


def _win_acl_entries(path: str) -> List[str]:
    """The ACEs `icacls <path>` lists, e.g. ["DESKTOP\\dell:(F)"]."""
    p = _acl_cmd(["icacls", path])
    if p.returncode != 0:
        raise TokenFileInsecure("the token file's ACL cannot be read")
    out = []
    for i, line in enumerate((p.stdout or "").splitlines()):
        line = line[len(path):] if i == 0 and line.startswith(path) else line
        line = line.strip()
        if not line or line.lower().startswith("successfully processed"):
            continue
        out.append(line)
    return out


def _win_secure_token_file(path: str) -> None:
    """JV-SEC-512 (Windows): owner-only ACL (inheritance removed, full control for the current
    user only), then verified. Raises TokenFileInsecure when either step fails."""
    name, sid = _win_user()
    p = _acl_cmd(["icacls", path, "/inheritance:r", "/grant:r", f"*{sid}:(F)"])
    if p.returncode != 0:
        raise TokenFileInsecure("the token file's owner-only ACL could not be set")
    aces = _win_acl_entries(path)
    if len(aces) != 1 or aces[0].lower() != f"{name.lower()}:(f)":
        raise TokenFileInsecure("the token file's ACL is not owner-only after securing it")


def load_or_create_token(data_dir: str) -> str:
    """The API bearer token from <data_dir>/api_token, created when absent. On Windows (where
    0600 means nothing) the file gets a verified owner-only ACL BEFORE the token is written, and
    an existing file is re-secured and verified before its token is reused (JV-SEC-512);
    TokenFileInsecure when that fails: the API is not served."""
    path = os.path.join(data_dir, "api_token")
    try:
        with open(path, encoding="utf-8") as f:
            tok = f.read().strip()
        if len(tok) >= 32:
            if os.name == "nt":
                _win_secure_token_file(path)
            return tok
    except OSError:
        pass
    os.makedirs(data_dir, exist_ok=True)
    tok = secrets.token_urlsafe(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    if os.name == "nt":
        try:
            _win_secure_token_file(path)     # still empty: nothing is exposed if this fails
        except BaseException:
            os.close(fd)
            raise
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(tok)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return tok


@dataclass
class ApiContext:
    rt: Any                                   # core.bootstrap.Runtime-like: kill_switch, autonomy, audit
    token: str
    engine: Any = None                        # MissionEngine
    executive: Any = None                     # ExecutiveAgent
    bus: Any = None
    memory: Any = None
    state: Any = None                         # DaemonState
    queue: Any = None
    # broker: None when unavailable. approvals_list() -> pending items; may raise (then the API
    # reports the broker as unavailable, never an empty list). approvals_forward(challenge_id, body)
    # -> the broker's STATUS reply; it is a read-only lookup, NOT a decision (F-102 pending).
    approvals_list: Optional[Callable[[], List[dict]]] = None
    approvals_forward: Optional[Callable[[str, dict], dict]] = None
    # None = missions may run; a string = why they may not. build_api_context() (every production
    # path) always binds this to the daemon: strict preflight passed and not halted. Left unset
    # (in-process library/test use only) the API adds no check of its own; the kernel gates in
    # MissionRunner still apply to every step.
    mission_gate: Optional[Callable[[], Optional[str]]] = None
    extra_origins: tuple = ()
    static_dir: Optional[str] = None
    # () -> the desktop sync.SyncStore (phone sync endpoints). None, or a provider that raises
    # (e.g. no sync_key secret), makes /api/sync/changes answer 503 "sync unavailable: ...".
    sync_store: Optional[Callable[[], Any]] = None
    stop: threading.Event = field(default_factory=threading.Event)


APPROVAL_DECISION_UNSUPPORTED = ("approval decisions not supported yet (F-102 pending): nothing was "
                                 "approved or denied; Tier-3 steps stay denied")


AUTONOMY_UNAVAILABLE = "autonomy store unavailable"


class BrokerUnavailable(RuntimeError):
    """The approval broker could not be asked, or it refused the verb."""


class SyncUnavailable(RuntimeError):
    """No desktop SyncStore could be obtained (not configured, or no/short sync_key secret)."""


SYNC_PAGE = 200     # most changes one GET returns / one POST may carry


APPROVAL_DISPLAY_MALFORMED = ("malformed approval display (more than one gate line): not available "
                              "for approval")
_JSON_STRING = r'"(?:[^"\\]|\\.)*"'
# approval/decide.py render(): both IDs are JSON string literals (decide.display_id, JV-SEC-1050)
_MISSION_LINE = re.compile(rf"mission: ({_JSON_STRING})  index: \d+  step_id: ({_JSON_STRING})")


def _display_ids(line: str) -> Optional[tuple]:
    """(mission_id, step_id) decoded from a render() mission line, or None when the line is not in
    that exact format (the old raw format included)."""
    m = _MISSION_LINE.fullmatch(line)
    if m is None:
        return None
    try:
        ids = (json.loads(m.group(1)), json.loads(m.group(2)))
    except ValueError:
        return None
    return ids if all(isinstance(x, str) for x in ids) else None


def enrich_pending(item: dict, rendered: Optional[str] = None) -> dict:
    """One broker LIST row (challenge_id, gate, full_digest, expires) as the UI reads it: adds `id`
    and, when the broker's SHOW text is available, `tier`, `mission_id`, `action` and `reason`.
    Unparseable text adds nothing (the UI then shows the challenge id and 'Tier ?').

    JV-SEC-1050 (Council fix1215-w1 item 8): the mission line is decoded from the JSON-escaped
    display format; for the gate and mission lines the FIRST match is kept, never a later one. A
    display with more than one `gate:` line is malformed: the row is still listed by id, marked
    `malformed: True`, with a fixed `reason` and NOTHING taken from the text (no tier, action or
    mission_id), so it is not offered for approval on forged content."""
    out = dict(item)
    if isinstance(out.get("challenge_id"), str):
        out["id"] = out["challenge_id"]
    lines = (rendered or "").splitlines()
    if sum(1 for line in lines if line.startswith("gate:")) > 1:
        out["malformed"] = True
        out["reason"] = APPROVAL_DISPLAY_MALFORMED
        return out
    reasons: List[str] = []
    for line in lines:
        m = re.fullmatch(r"gate: \S+  tier: (-?\d+)", line)
        if m:
            out.setdefault("tier", int(m.group(1)))
            continue
        if line.startswith("mission: "):
            ids = _display_ids(line)
            if ids is not None:
                out.setdefault("mission_id", ids[0])
            continue
        try:
            if line.startswith("step: "):
                step = json.loads(line[len("step: "):])
                if isinstance(step, dict) and isinstance(step.get("action"), str):
                    out["action"] = step["action"]
            elif re.match(r"reason\[\d+\]: ", line):
                r = json.loads(line.split(": ", 1)[1])
                if isinstance(r, str):
                    reasons.append(r)
        except ValueError:
            continue
    if reasons:
        out["reason"] = "; ".join(reasons)
    return out


def make_approval_hooks(request_tr: Any, operator_tr: Any) -> tuple:
    """(list_fn, status_fn) over broker transports (request dict -> (reply, peer uid)).

    The broker serves STATUS on the REQUEST socket and LIST/SHOW on the OPERATOR socket
    (approval/server.py REQUEST_VERBS / OPERATOR_VERBS); each verb goes to the socket that serves
    it. A missing transport gives None for that hook. Any refusal raises BrokerUnavailable."""
    from jarvis_platform.approval.protocol import Request

    def ask(tr: Any, req: Any) -> dict:
        reply, _uid = tr(req.to_dict())
        if not isinstance(reply, dict) or reply.get("ok") is not True:
            err = reply.get("err") if isinstance(reply, dict) else None
            raise BrokerUnavailable(str(err or "bad broker reply"))
        return reply

    def lst() -> List[dict]:
        pending = ask(operator_tr, Request("LIST")).get("pending")
        if not isinstance(pending, list):
            raise BrokerUnavailable("bad LIST reply")
        out = []
        for item in pending:
            if not isinstance(item, dict):
                raise BrokerUnavailable("bad LIST row")
            rendered = None
            try:
                rendered = ask(operator_tr, Request("SHOW", challenge_id=item.get("challenge_id"))
                               ).get("rendered")
            except Exception:
                pass   # the row is still listed, without action/tier
            out.append(enrich_pending(item, rendered if isinstance(rendered, str) else None))
        return out

    def status(cid: str, body: dict) -> dict:
        return ask(request_tr, Request("STATUS", challenge_id=cid))
    return (lst if operator_tr is not None else None), (status if request_tr is not None else None)


def default_approval_hooks() -> tuple:
    """(list_fn, status_fn) bound to the F-102 broker sockets, or None for each one not configured.
    JARVIS_APPROVAL_SOCKET = request socket (STATUS); JARVIS_APPROVAL_OPERATOR_SOCKET = operator
    socket (LIST/SHOW). Neither can record a decision: the broker has no decision verb."""
    try:
        from jarvis_platform.approval.client import UnixTransport, platform_supported
    except Exception:
        return None, None
    if not platform_supported():
        return None, None
    req_sock = os.environ.get("JARVIS_APPROVAL_SOCKET")
    op_sock = os.environ.get("JARVIS_APPROVAL_OPERATOR_SOCKET")
    return make_approval_hooks(UnixTransport(req_sock) if req_sock else None,
                               UnixTransport(op_sock) if op_sock else None)


class ApiServer(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR lets a second process bind the SAME port and receive clients' requests
    # (and their tokens); only use it where it means "reuse TIME_WAIT" (POSIX).
    allow_reuse_address = os.name != "nt"

    # JV-SEC-1055: at most `max_handlers` connections are served at once. The slot is taken BEFORE
    # a handler thread is created; above the cap the connection gets a 503 and is closed without a
    # thread. The slot is released on every exit path of the handler thread.
    max_handlers = MAX_HANDLERS

    def __init__(self, addr, ctx: ApiContext):
        self.ctx = ctx
        self._slots = threading.BoundedSemaphore(self.max_handlers)
        super().__init__(addr, _Handler)

    def process_request(self, request, client_address) -> None:
        if not self._slots.acquire(blocking=False):
            self._refuse_busy(request)
            return
        try:
            super().process_request(request, client_address)   # starts the handler thread
        except BaseException:
            self._slots.release()
            self.shutdown_request(request)
            raise

    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()

    def _refuse_busy(self, request) -> None:
        body = b'{"error": "server busy: too many open connections"}'
        try:
            request.settimeout(1.0)
            try:
                request.recv(MAX_BODY)        # take what the client sent, so the close is clean
            except OSError:
                pass
            request.sendall(b"HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json\r\n"
                            b"Cache-Control: no-store\r\nConnection: close\r\nRetry-After: 1\r\n"
                            b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
        except OSError:
            pass
        finally:
            self.shutdown_request(request)

    def shutdown(self) -> None:
        self.ctx.stop.set()
        super().shutdown()


def make_server(ctx: ApiContext, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> ApiServer:
    return ApiServer((host, port), ctx)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: ApiServer
    # JV-SEC-1055: socket timeout per blocking read / write; a client that stalls (headers or body
    # never completed, idle keep-alive) is dropped. SSE streams only write, and ping every 15 s.
    timeout = HANDLER_TIMEOUT_S

    def log_message(self, *a: Any) -> None:
        pass

    # ------------------------------------------------------------- plumbing
    @property
    def ctx(self) -> ApiContext:
        return self.server.ctx

    def _origin(self) -> Optional[str]:
        o = self.headers.get("Origin")
        if o and (_ORIGIN_OK.match(o) or o in self.ctx.extra_origins):
            return o
        return None

    def _cors(self) -> None:
        o = self._origin()
        if o:
            self.send_header("Access-Control-Allow-Origin", o)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Headers", f"{TOKEN_HEADER}, Content-Type")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def _send(self, code: int, obj: Any) -> None:
        data = json.dumps(obj, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self._cors()
        self.end_headers()
        self.wfile.write(data)

    def _authed(self) -> bool:
        # Fail closed on a missing/weak configured token: with an empty ctx.token an empty (absent)
        # header would compare equal and every request would be authenticated (P7 integration fix).
        want = self.ctx.token if isinstance(self.ctx.token, str) else ""
        if len(want) < MIN_TOKEN_LEN:
            return False
        got = self.headers.get(TOKEN_HEADER, "")
        return hmac.compare_digest(got.encode("utf-8"), want.encode("utf-8"))

    def _read_raw(self) -> Optional[bytes]:
        """Read the request body exactly once, up front (even for requests that are refused before
        they look at it): an unread body on a keep-alive connection makes some clients see the
        connection abort instead of the status code."""
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self.close_connection = True
            return None
        if n < 0 or n > MAX_BODY:
            self.close_connection = True
            return None
        return self.rfile.read(n) if n else b""

    def _body(self) -> Optional[dict]:
        raw = getattr(self, "_raw", None)
        if raw is None:
            return None
        try:
            v = json.loads(raw or b"{}")
        except ValueError:
            return None
        return v if isinstance(v, dict) else None

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Content-Length", "0")
        self._cors()
        self.end_headers()

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def _dispatch(self, method: str) -> None:
        u = urlparse(self.path)
        path, q = u.path, parse_qs(u.query)
        if method == "GET" and path.startswith("/phone"):
            return self._static(path)
        if not path.startswith("/api/"):
            return self._send(404, {"error": "not found"})
        self._raw = self._read_raw() if method == "POST" else b""
        if not self._authed():
            return self._send(401, {"error": "unauthorized"})
        try:
            self._route(method, path, q)
        except (BrokenPipeError, ConnectionError):
            raise
        except Exception as exc:
            self._send(500, {"error": f"{type(exc).__name__}"})

    # --------------------------------------------------------------- routes
    def _route(self, method: str, path: str, q: Dict[str, List[str]]) -> None:
        c = self.ctx
        if method == "GET":
            if path == "/api/state":
                return self._send(200, self._state())
            if path == "/api/missions":
                return self._send(200, {"missions": self._missions()})
            m = re.fullmatch(r"/api/missions/([A-Za-z0-9_\-]{1,80})", path)
            if m:
                d = self._mission(m.group(1))
                return self._send(200 if d else 404, d or {"error": "unknown mission"})
            if path == "/api/audit":
                return self._audit_get(_int(q, "limit", 50, 1, 500))
            if path == "/api/autonomy":
                try:
                    return self._send(200, {"level": self._dial().current().name})
                except Exception:   # AUD-1211-010: an unavailable store is 503, not 500
                    return self._send(503, {"error": AUTONOMY_UNAVAILABLE})
            if path == "/api/approvals":
                return self._approvals_get()
            if path == "/api/memory":
                return self._send(200, {"items": self._memory((q.get("q") or [""])[0])})
            if path == "/api/events":
                return self._sse()
            if path == "/api/sync/changes":
                return self._sync_get(q)
            # --- WP-02 task intake (read)
            if path == "/api/tasks":
                return self._tasks_get(q)
            m = re.fullmatch(r"/api/tasks/([A-Za-z0-9_\-]{1,80})", path)
            if m:
                return self._task_get(m.group(1))
            # --- end WP-02
            return self._send(404, {"error": "not found"})
        if path == "/api/sync/changes":
            return self._sync_post()
        # --- WP-02 task intake (write)
        if path == "/api/tasks":
            return self._task_submit()
        m = re.fullmatch(r"/api/tasks/([A-Za-z0-9_\-]{1,80})/cancel", path)
        if m:
            return self._task_cancel(m.group(1))
        # --- end WP-02
        if path == "/api/chat":
            b = self._body()
            msg = b.get("message") if b else None
            if not isinstance(msg, str) or not msg.strip() or len(msg) > 8000:
                return self._send(400, {"error": "message required"})
            if c.executive is None:
                return self._send(503, {"error": "executive unavailable"})
            blocked = self._missions_blocked()
            if blocked:
                # The route stays closed as a whole unless the daemon passed the strict preflight
                # and is not halted (no mission, no planner call). Kept after JV-ARCH-503: test
                # wiring with chat missions on can still create and run a mission here.
                return self._send(503, {"error": "missions unavailable: " + blocked})
            # JV-ARCH-503 (Council fix1215 W3 item 24 (a)): production chat is answer-only. The
            # executive built by build_api_context() never creates a mission; a mission request
            # gets a reply that points to task intake, and `mission_refused: true`. Nothing in
            # the request (body, query, headers) and no environment variable can turn chat
            # missions on: only trusted test wiring that builds its own ExecutiveAgent can.
            r = c.executive.handle(msg)
            out = {"reply": r.text}
            if getattr(r, "mission_id", None):
                out["mission_id"] = r.mission_id
            if getattr(r, "mission_refused", False) is True:
                out["mission_refused"] = True
                out["submit_task"] = "POST /api/tasks"
            return self._send(200, out)
        if path == "/api/autonomy":
            return self._autonomy_post()
        if path == "/api/halt":
            return self._halt_post()
        m = re.fullmatch(r"/api/approvals/([A-Za-z0-9_\-]{1,80})", path)
        if m:
            return self._approval_post(m.group(1))
        self._send(404, {"error": "not found"})

    def _halt_post(self) -> None:
        """Operator halt (AUD-1211-009). The kernel trip() latches this process FIRST and then
        writes the durable sinks; when a sink is not confirmed it raises TripPersistenceError.
        That is still a halt, so it is reported as one: 200 `halted: true, durable: false` plus a
        warning (and an AuditLog row when the log is writable). This route never answers
        `halted: false`: if the trip failed with any other error and the kill switch does not
        CONFIRM halted (a status that cannot be read confirms nothing), the answer is a 500 that
        says the halt FAILED."""
        try:
            self.ctx.rt.kill_switch.trip("operator halt via local API", by="api")
            return self._send(200, {"halted": True, "durable": True})
        except Exception as exc:
            result = getattr(exc, "result", None)
            code = getattr(result, "code", None)
            code = code if isinstance(code, str) else type(exc).__name__
            try:
                from core.safety import TripPersistenceError as latched_errors
            except ImportError:   # a kernel without the B6 trip contract
                latched_errors = ()
            # Strict read here (review wp00c finding 2): an unknown trip failure is reported as
            # a halt only when status() itself CONFIRMS halted. _halted() treats an unreadable
            # status as halted, which is right for gating but would let this route claim a
            # halt that nothing confirms.
            if not isinstance(exc, latched_errors) and not self._halt_confirmed():
                return self._send(500, {"error": f"halt FAILED ({code}): the kill switch does not "
                                                 "confirm halted. Stop JARVIS on the host (create the "
                                                 "HALT file as the operator, or stop the service)."})
        restart_refused = getattr(result, "restart_refusal_confirmed", False) is True
        warning = (f"halted in this process only ({code}): "
                   + ("one of the two durable halt records was confirmed, the other was not. "
                      if restart_refused else
                      "no durable halt record could be confirmed, so a restart may not stay halted. ")
                   + "Create the HALT file on the host as the operator to make the halt durable.")
        # Decision "allow" (the operator halt was accepted and latched), as the other api/daemon
        # rows use allow/deny; the event name says what is missing (review wp00c NIT 6).
        audited = self._audit_api("api.halt.not_durable", "allow", warning)
        return self._send(200, {"halted": True, "durable": False, "code": code,
                                "restart_refusal_confirmed": restart_refused,
                                "warning": warning, "audited": audited})

    def _audit_api(self, event: str, decision: str, detail: str) -> bool:
        """One AUTHORIZATION row, actor "api". False when no row could be written (never raises)."""
        audit = getattr(self.ctx.rt, "audit", None)
        if audit is None:
            return False
        try:
            from core.identity import EntityType, new_id
            audit.record_authorization(new_id(EntityType.CORRELATION), decision,
                                       f"{event}: {detail}"[:500], actor="api")
            return True
        except Exception:
            return False

    def _dial(self) -> Any:
        """The AutonomyDial, or raise: a Runtime whose autonomy store did not open has None."""
        dial = getattr(self.ctx.rt, "autonomy", None)
        if dial is None:
            raise RuntimeError(AUTONOMY_UNAVAILABLE)
        return dial

    def _halted(self) -> bool:
        """Gating read: fail closed, an unreadable status counts as halted."""
        try:
            return bool(self.ctx.rt.kill_switch.status().halted)
        except Exception:
            return True

    def _halt_confirmed(self) -> bool:
        """Reporting read for /api/halt only: True only when status() answers and says halted.
        An unreadable status confirms nothing. Never use this to gate work (use _halted)."""
        try:
            return self.ctx.rt.kill_switch.status().halted is True
        except Exception:
            return False

    def _missions_blocked(self) -> Optional[str]:
        """Why chat/missions are refused right now, or None. Fail closed on any error."""
        gate = self.ctx.mission_gate
        if gate is None:
            return None
        try:
            return gate()
        except Exception as exc:
            return f"mission gate failed: {type(exc).__name__}"

    def _state(self) -> dict:
        c = self.ctx
        snap = c.state.snapshot() if c.state is not None else {}
        try:
            lvl = c.rt.autonomy.current().name
        except Exception:
            lvl = "unavailable"   # JV-MNT-1058: an unreadable dial is not reported as OBSERVE
        return {"daemon": snap.get("phase", "unknown"), "halted": self._halted() or bool(snap.get("halted")),
                "missions_blocked": self._missions_blocked(),
                "preflight_blockers": list(snap.get("preflight_blockers") or []),
                "objection_log": snap.get("objection_log", "unknown"),   # "ON" | "OFF (<reason>)"
                # Phase 4 wiring: container-engine check (rootful engine = ADVISORY); null = not run
                "sandbox_engine": snap.get("sandbox_engine"),
                "autonomy": lvl, "current_mission": snap.get("current_mission"),
                "queue": {"counts": (snap.get("queue") or {}).get("counts", {}),
                          "head": (snap.get("queue") or {}).get("head", [])},
                "notices": snap.get("notices", []),
                "price_table": _price_table_status()}

    def _missions(self) -> list:
        e = self.ctx.engine
        if e is None:
            return []
        out = []
        for mid in e.store.list():
            r = e.store.get(mid)
            if r:
                out.append({"id": mid, "goal": r.goal, "state": r.state.value, "reason": r.reason,
                            "updated_at": r.updated_at})
        return out

    def _mission(self, mid: str) -> Optional[dict]:
        from jarvis_platform.mission.gates import gates_for
        e = self.ctx.engine
        r = e.store.get(mid) if e is not None else None
        if r is None:
            return None
        recorded = e.store.step_gates(mid)
        steps = []
        for n, (i, sid, st, rs) in enumerate(e.store.steps(mid)):
            g = recorded[n] if n < len(recorded) else None
            if g is None:   # row written before per-gate recording existed
                # JV-GOV-104: the actual step, known only for an unrevised plan whose step at this
                # index has this step id; otherwise None (scope then reads not_evaluated).
                plan_steps = (r.plan or {}).get("steps") if isinstance(r.plan, dict) else None
                step = (plan_steps[i] if not r.retries and isinstance(plan_steps, list)
                        and isinstance(i, int) and 0 <= i < len(plan_steps)
                        and isinstance(plan_steps[i], dict)
                        and plan_steps[i].get("step_id") == sid else None)
                g = gates_for(st, rs or "", step)
            steps.append({"index": i, "step_id": sid, "status": st, "reason": rs or "", "gates": g})
        return {"id": mid, "goal": r.goal, "state": r.state.value, "reason": r.reason, "steps": steps}
    def _audit_get(self, limit: int) -> None:
        """GET /api/audit. F-093 R1 (CONTRACT-B6-R1 W6): an R1 audit object is read with
        AUDIT_READ_RECENT (never `.conn`); the reply carries the writer's `rows_truncated` and the
        limit actually used (the verb accepts 1..200). An unreachable writer is 503. Legacy mode:
        the local SQL read, response unchanged."""
        from jarvis_platform import r1_audit
        audit = getattr(self.ctx.rt, "audit", None)
        if r1_audit.is_r1_audit(audit):
            try:
                rows, truncated = r1_audit.read_recent(audit, limit)
            except Exception as exc:
                return self._send(503, {"error": f"audit log unavailable: {getattr(exc, 'code', None) or type(exc).__name__}"})
            return self._send(200, {"rows": rows, "rows_truncated": truncated,
                                    "limit": min(limit, r1_audit.READ_RECENT_MAX)})
        return self._send(200, {"rows": self._audit(limit)})

    def _audit(self, limit: int) -> list:
        conn = self.ctx.rt.audit.conn
        rows = conn.execute("SELECT seq, correlation_id, phase, actor, tool, decision, reason, risk_tier, "
                            "recorded_at FROM audit_log ORDER BY seq DESC LIMIT ?", (limit,)).fetchall()
        keys = ("seq", "correlation_id", "phase", "actor", "tool", "decision", "reason", "risk_tier",
                "recorded_at")
        return [dict(zip(keys, r)) for r in rows]

    def _memory(self, query: str) -> list:
        mem = self.ctx.memory
        if mem is None or not query:
            return []
        from jarvis_platform.memory import MemoryType
        out = []
        for t in MemoryType:
            try:
                for it in mem.search(t, "executive", query, limit=5):
                    out.append({"type": t.value if hasattr(t, "value") else str(t), "key": it.key,
                                "value": it.value})
            except Exception:
                continue
        return out[:25]

    def _autonomy_post(self) -> None:
        from core.autonomy import AutonomyLevel, AutonomyViolation
        b = self._body() or {}
        name = b.get("level")
        if not isinstance(name, str) or name.strip().upper() not in AutonomyLevel.__members__:
            return self._send(400, {"error": "level must be one of " + ", ".join(AutonomyLevel.__members__)})
        new = AutonomyLevel[name.strip().upper()]
        # AUD-1211-010: no dial (the store did not open) or a dial that raises is 503, not 500.
        # Nothing is changed in that case; the kernel gates keep reading the store fail-closed.
        try:
            dial = self._dial()
            if new > dial.current():
                return self._send(403, {"error": "raising autonomy is operator-only; operator path not built"})
            dial.set_level(new, by="api", operator=False)
            level = dial.current().name
        except AutonomyViolation as exc:
            return self._send(403, {"error": str(exc)})
        except Exception:
            return self._send(503, {"error": AUTONOMY_UNAVAILABLE})
        self._send(200, {"level": level})

    def _approvals_get(self) -> None:
        fn = self.ctx.approvals_list
        if fn is None:
            return self._send(200, {"approvals": [], "broker": False})
        try:
            items = fn()
            if not isinstance(items, list):
                raise BrokerUnavailable("bad list")
        except Exception as exc:
            # A failed LIST is NOT an empty list: say the broker could not be asked.
            return self._send(200, {"approvals": [], "broker": False,
                                    "error": f"approval broker unavailable: {type(exc).__name__}"})
        return self._send(200, {"approvals": items, "broker": True})

    def _approval_post(self, cid: str) -> None:
        """No decision can be recorded here: the F-102 broker has no decision verb and the mission
        runner has no approver wired. Always a non-2xx answer; never a fake success. Without a
        broker: 409 "broker required" (as before). With a broker: 501, plus the challenge's state
        from the broker's read-only STATUS lookup when that works (information only)."""
        fwd = self.ctx.approvals_forward
        if fwd is None:
            return self._send(409, {"error": "broker required"})
        out: Dict[str, Any] = {"error": APPROVAL_DECISION_UNSUPPORTED, "challenge_id": cid,
                               "decision_recorded": False}
        try:
            r = fwd(cid, {})
            if isinstance(r, dict) and isinstance(r.get("state"), str):
                out["state"] = r["state"]
        except Exception:
            pass
        self._send(501, out)

    # ---------------------------------------------------------------- tasks
    # WP-02 task intake (AUD-1211-003). These routes only read and write rows of the durable queue
    # (rules shared with the CLI: jarvis_platform.daemon.intake). They never run a tool or a
    # mission: a queued task runs only when a started, not-halted daemon claims it at a tick, and
    # its steps then go through the kernel gates. Each write records the actor ("api": the token
    # holder; the API has no per-person identity) in the AuditLog BEFORE the queue row changes.
    def _task_queue(self) -> Any:
        q = self.ctx.queue
        if q is None:
            self._send(503, {"error": "task queue unavailable"})
        return q

    @staticmethod
    def _task_id(raw: str) -> Optional[int]:
        return int(raw) if raw.isascii() and raw.isdigit() and len(raw) <= 12 else None

    def _tasks_get(self, q: Dict[str, List[str]]) -> None:
        from jarvis_platform.daemon import intake
        from jarvis_platform.daemon.queue import QState
        queue = self._task_queue()
        if queue is None:
            return
        raw = (q.get("state") or [""])[0].strip().upper()
        if raw and raw not in QState.__members__:
            return self._send(400, {"error": "state must be one of " + ", ".join(QState.__members__)})
        items = queue.list(QState[raw] if raw else None, limit=_int(q, "limit", 100, 1, 500))
        return self._send(200, {"tasks": [intake.task_view(i) for i in items]})

    def _task_get(self, raw: str) -> None:
        from jarvis_platform.daemon import intake
        queue = self._task_queue()
        if queue is None:
            return
        tid = self._task_id(raw)
        item = queue.get(tid) if tid is not None else None
        if item is None:
            return self._send(404, {"error": "unknown task"})
        return self._send(200, intake.task_view(item))

    def _task_submit(self) -> None:
        from jarvis_platform.daemon import intake
        b = self._body()
        if b is None:
            return self._send(400, {"error": "a JSON object is required"})
        extra = sorted(set(b) - {"goal", "repo", "max_minutes", "max_cost", "max_steps"})
        if extra:
            return self._send(400, {"error": "unknown field: " + ", ".join(str(k)[:40] for k in extra[:5])})
        queue = self._task_queue()
        if queue is None:
            return
        if self._halted():     # before the repo is looked at: no directory probing while halted
            return self._send(503, {"error": "halted: task not queued (nothing runs while halted)"})
        try:
            goal = intake.validate_goal(b.get("goal"))
            repo = intake.validate_repo(b.get("repo"), require_absolute=True)
            budget = intake.build_budget(b.get("max_minutes"), b.get("max_cost"), b.get("max_steps"))
        except intake.IntakeError as exc:
            return self._send(400, {"error": str(exc)})
        # approved-repo registry + always-deny list (Decisions 39/45, REVIEW-wp02 F2): refused and
        # audited; checked again when the task starts (isolation.prepare_task_worktree)
        refused = intake.repo_refusal(repo)
        if refused:
            intake.audit_repo_refusal(getattr(self.ctx.rt, "audit", None), intake.API_ACTOR, refused)
            return self._send(403, {"error": refused + " Task not queued."})
        try:
            tid = intake.submit_task(queue, getattr(self.ctx.rt, "audit", None), goal=goal, repo=repo,
                                     budget=budget, actor=intake.API_ACTOR)
        except intake.AuditUnavailable as exc:
            return self._send(503, {"error": str(exc)})
        return self._send(201, {"id": tid, "task": intake.task_view(queue.get(tid)),
                                "missions_blocked": self._missions_blocked()})

    def _task_cancel(self, raw: str) -> None:
        from jarvis_platform.daemon import intake
        queue = self._task_queue()
        if queue is None:
            return
        tid = self._task_id(raw)
        if tid is None:
            return self._send(404, {"error": "unknown task"})
        status, message = intake.cancel_task(queue, getattr(self.ctx.rt, "audit", None), tid,
                                             intake.API_ACTOR)
        code = {"cancelled": 200, "unknown": 404, "audit": 503}.get(status, 409)
        if code == 200:
            return self._send(200, {"id": tid, "cancelled": True, "state": "CANCELLED"})
        return self._send(code, {"error": "unknown task" if status == "unknown" else message,
                                 "cancelled": False})

    # ----------------------------------------------------------------- sync
    # Phone side of cross-device sync (AUDIT-P4-CAPABILITIES-2 issue 9). Two layers of auth: the
    # API token (like every /api route) AND the per-change HMAC (sync_key), checked by the same
    # sync.verify the desktop store uses. Loopback-only like the rest of the API (no LAN until
    # HTTPS). A POST is refused while halted, writes one AuditLog row BEFORE it applies anything
    # (no row, no write), and is refused whole if any change has a bad signature.
    def _sync(self) -> Any:
        prov = self.ctx.sync_store
        if prov is None:
            raise SyncUnavailable("sync not configured")
        try:
            return prov()
        except Exception as exc:
            raise SyncUnavailable(str(exc)[:120] or type(exc).__name__) from None

    def _sync_get(self, q: Dict[str, List[str]]) -> None:
        raw = (q.get("since") or ["0"])[0]
        if not re.fullmatch(r"\d{1,15}", raw or ""):
            return self._send(400, {"error": "since must be a non-negative integer"})
        try:
            store = self._sync()
        except SyncUnavailable as exc:
            return self._send(503, {"error": f"sync unavailable: {exc}"})
        page =store.changes_page(int(raw), SYNC_PAGE)
        return self._send(200, {"device": store.device, "changes": page["changes"],
                                "last_seq": page["last_seq"]})

    def _sync_post(self) -> None:
        from jarvis_platform.tools.batch2.sync import verify
        b = self._body()
        changes = b.get("changes") if b else None
        if not isinstance(changes, list) or not changes or len(changes) > SYNC_PAGE:
            return self._send(400, {"error": f"changes must be a list of 1-{SYNC_PAGE} signed changes"})
        if self._halted():
            return self._send(503, {"error": "halted: sync writes refused"})
        try:
            store = self._sync()
        except SyncUnavailable as exc:
            return self._send(503, {"error": f"sync unavailable: {exc}"})
        for i, ch in enumerate(changes):
            if not isinstance(ch, dict) or not verify(store.key, ch):
                self._audit_sync("deny", f"bad signature on change {i}; nothing applied")
                return self._send(400, {"error": f"bad signature on change {i}: nothing applied",
                                        "rejected_index": i})
            ts = ch.get("ts")
            if isinstance(ts, int) and not isinstance(ts, bool):
                # stored as REAL, an integer ts would come back as 5.0 and its signature (over "5")
                # would no longer verify at the next peer: refuse it now, visibly.
                return self._send(400, {"error": f"change {i}: ts must be a number with a fractional "
                                                 "part (seconds as float)", "rejected_index": i})
        devices = sorted({str(ch.get("device"))[:40] for ch in changes})
        if not self._audit_sync("allow", f"applying {len(changes)} signed change(s) from "
                                         f"{','.join(devices)[:200]}"):
            return self._send(503, {"error": "audit log not writable: sync write refused"})
        results = [store.apply(ch) for ch in changes]
        return self._send(200, {"results": results, "applied": results.count("applied"),
                                "last_seq": store.last_seq()})

    def _audit_sync(self, decision: str, detail: str) -> bool:
        audit = getattr(self.ctx.rt, "audit", None)
        if audit is None:
            return False    # JV-GOV-507: no audit log = no sync write (503, nothing applied)
        try:
            from core.identity import EntityType, new_id
            audit.record_authorization(new_id(EntityType.CORRELATION), decision,
                                       f"api.sync.changes: {detail}"[:500], actor="api")
            return True
        except Exception:
            return False

    # ------------------------------------------------------------------ SSE
    def _sse(self) -> None:
        bus = self.ctx.bus
        if bus is None:
            return self._send(503, {"error": "bus unavailable"})
        group = f"api-sse-{uuid.uuid4().hex[:12]}"
        self.close_connection = True
        try:
            for pat in SSE_PATTERNS:
                bus.subscribe(group, pat)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self._cors()
            self.end_headers()
            last_beat = time.time()
            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
            while not self.ctx.stop.is_set():
                got = bus.poll(group, 10)
                for d in got:
                    ev = d.envelope
                    data = json.dumps({"id": ev.id, "type": ev.type, "source": ev.source, "ts": ev.ts,
                                       "correlation_id": ev.correlation_id, "data": ev.payload},
                                      default=str)
                    self.wfile.write(f"event: {ev.type}\ndata: {data}\n\n".encode("utf-8"))
                    bus.ack(d)
                if got:
                    self.wfile.flush()
                    last_beat = time.time()
                elif time.time() - last_beat > 15:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    last_beat = time.time()
                else:
                    time.sleep(0.1)
        except (BrokenPipeError, ConnectionError, OSError):
            pass
        finally:
            # JV-REL-504: the per-connection group dies with the connection (idempotent)
            try:
                bus.unsubscribe(group)
            except Exception:
                pass

    # --------------------------------------------------------------- static
    def _static(self, path: str) -> None:
        root = self.ctx.static_dir
        rel = path[len("/phone"):].lstrip("/") or "index.html"
        if not root:
            return self._send(404, {"error": "not found"})
        full = os.path.realpath(os.path.join(root, rel))
        rootr = os.path.realpath(root)
        try:
            inside = os.path.commonpath([full, rootr]) == rootr
        except ValueError:   # e.g. /phone/C:/x on Windows: a different drive -> not inside (was an unhandled error)
            inside = False
        if not inside or not os.path.isfile(full):
            return self._send(404, {"error": "not found"})
        ext = os.path.splitext(full)[1].lower()
        ctype = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".json": "application/json",
                 ".webmanifest": "application/manifest+json", ".svg": "image/svg+xml",
                 ".css": "text/css"}.get(ext, "application/octet-stream")
        with open(full, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def _int(q: Dict[str, List[str]], key: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int((q.get(key) or [default])[0])))
    except ValueError:
        return default


def build_api_context(d: Any, extra_origins: tuple = ()) -> ApiContext:
    """ApiContext over a built daemon's own objects (same bus, state, queue, engine).

    JV-ARCH-503: the executive is built answer-only (chat_missions=False, stated here on purpose).
    Every production API path gets its context from this function, so /api/chat never creates a
    mission in production; mission requests go to task intake (/api/tasks)."""
    from jarvis_platform.executive import ExecutiveAgent
    ex = ExecutiveAgent(engine=d.engine, memory=d.memory, chat_missions=False)
    lst, fwd = default_approval_hooks()
    halt_seen = {"v": False}

    def mission_gate() -> Optional[str]:
        # Sticky: once this process has seen a halt, missions stay refused until it is restarted
        # (same rule as the daemon's halt latch; removing the HALT file is not enough).
        why = d.mission_refusal()
        if halt_seen["v"] and why is None:
            return "halted earlier in this process; restart after the operator clears the halt"
        if why is not None and why.startswith("halted"):
            halt_seen["v"] = True
        return why
    static = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "apps", "phone"))
    return ApiContext(rt=d.rt, token=load_or_create_token(d.rt.data), engine=d.engine, executive=ex,
                      bus=d.bus, memory=d.memory, state=d.state, queue=d.queue, approvals_list=lst,
                      approvals_forward=fwd, mission_gate=mission_gate, extra_origins=extra_origins,
                      static_dir=static if os.path.isdir(static) else None,
                      sync_store=_desktop_sync_store)


def _desktop_sync_store() -> Any:
    """The same desktop SyncStore the sync.* tools use (lazily built from the sync_key secret;
    raises when the secret is missing or too short -> the endpoints answer 503)."""
    from jarvis_platform.tools.batch2 import sync
    return sync._s()


class LanBindRefused(RuntimeError):
    """LAN (Wi-Fi) access was requested but HTTPS is not available."""


def _bind() -> tuple:
    # Owner decision 2026-12-10: phone/LAN access stays OFF until the API serves HTTPS.
    # This server speaks plain HTTP only, so a LAN bind would send the token unencrypted:
    # refuse it outright instead of binding 0.0.0.0.
    if os.environ.get("JARVIS_API_BIND_LAN", "0") not in ("", "0"):
        raise LanBindRefused(
            "JARVIS_API_BIND_LAN is refused: the API has no HTTPS yet, so LAN access would "
            "send the token unencrypted (owner decision 2026-12-10). Unset it to bind 127.0.0.1.")
    return DEFAULT_HOST, int(os.environ.get("JARVIS_API_PORT", DEFAULT_PORT))


def start_api_in_daemon(d: Any, host: Optional[str] = None, port: Optional[int] = None) -> ApiServer:
    """`python -m jarvis_platform daemon --api`: serve the API from a thread INSIDE the daemon
    process, so it shares the daemon's bus (SSE sees real events), state and queue. Returns the
    running server; the caller shuts it down.

    The server may be started before the daemon's strict preflight has run: until d.start()
    succeeds, the mission gate refuses /api/chat (503); status, audit and halt are served."""
    h, p = _bind()
    ctx = build_api_context(d)
    srv = make_server(ctx, host or h, p if port is None else port)
    threading.Thread(target=srv.serve_forever, name="jarvis-api", daemon=True).start()
    print(f"jarvis api (in-daemon) on {srv.server_address[0]}:{srv.server_address[1]} "
          f"(token file: {os.path.join(d.rt.data, 'api_token')})", flush=True)
    return srv


def standalone_context() -> tuple:
    """(daemon, ApiContext, refusal or None) for the standalone `api` command.

    Runs the SAME halt check and strict preflight as `daemon` (JarvisDaemon.authorize_missions).
    When it refuses, the context is still returned so the API can serve status / audit / halt and
    show WHY, but its mission gate answers 503 on /api/chat and no mission runs."""
    from jarvis_platform.__main__ import build_daemon
    from jarvis_platform.daemon import DaemonRefused
    d = build_daemon()
    # This process is not the daemon: never overwrite a running daemon's status snapshot.
    d.snapshot_path = None
    refusal = None
    try:
        d.authorize_missions()
    except DaemonRefused as exc:
        refusal = str(exc)
    return d, build_api_context(d), refusal


def run_from_env(argv: Optional[list] = None) -> int:
    """`python -m jarvis_platform api`: STANDALONE api with its own daemon wiring (separate
    process: its in-memory bus does NOT see a running daemon's events; prefer `daemon --api`)."""
    host, port = _bind()
    d, ctx, refusal = standalone_context()
    if refusal:
        print(f"refused: {refusal}", flush=True)
        print("jarvis api: serving status and halt only; /api/chat (missions) is REFUSED", flush=True)
    # --- WP-05 (review F-3): /api/chat runs missions in THIS process, so it needs the halt watcher
    # too (a halt kills running children within about 1 s). owns_queue=False: it never touches
    # queue rows (another process may be the daemon), and it keeps no leftover ledger (its
    # children are not a dead daemon's). Fail closed: if the watcher cannot start, the daemon
    # object audits it and the mission gate refuses /api/chat (JarvisDaemon.mission_refusal).
    from jarvis_platform.daemon import procs as _procs
    _procs.configure_ledger(None)
    if not refusal:
        try:
            d._halt_watch(True, owns_queue=False)
        except Exception as exc:
            print(f"refused: {exc}", flush=True)
            print("jarvis api: serving status and halt only; /api/chat (missions) is REFUSED", flush=True)
    # --- end WP-05
    srv = make_server(ctx, host, port)
    print(f"jarvis api on {host}:{port} (token file: {os.path.join(d.rt.data, 'api_token')})",
          flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        d._halt_watch(False)   # WP-05: stop the watcher thread; never raises
        srv.shutdown()
    return 0