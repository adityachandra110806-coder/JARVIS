"""Local API: http.server + SSE. Never executes tools; everything goes through the
Executive / MissionEngine / MissionRunner. No un-halt endpoint, no autonomy raise."""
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
MIN_TOKEN_LEN = 32
SSE_PATTERNS = ("mission.*", "gate.*", "notice.*", "schedule.due", "initiative.notice")
_ORIGIN_OK = re.compile(r"^(tauri://localhost|https?://tauri\.localhost|"
                        r"https?://(localhost|127\.0\.0\.1)(:\d+)?)$")


def load_or_create_token(data_dir: str) -> str:
    path = os.path.join(data_dir, "api_token")
    try:
        with open(path, encoding="utf-8") as f:
            tok = f.read().strip()
        if len(tok) >= 32:
            return tok
    except OSError:
        pass
    os.makedirs(data_dir, exist_ok=True)
    tok = secrets.token_urlsafe(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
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
    # broker: None when unavailable. Callable (challenge_id, body) -> dict; may raise.
    approvals_list: Optional[Callable[[], List[dict]]] = None
    approvals_forward: Optional[Callable[[str, dict], dict]] = None
    extra_origins: tuple = ()
    static_dir: Optional[str] = None
    stop: threading.Event = field(default_factory=threading.Event)


def default_approval_hooks() -> tuple:
    """(list_fn, forward_fn) bound to the F-102 broker client, or (None, None)."""
    try:
        from jarvis_platform.approval.client import UnixTransport, platform_supported
        from jarvis_platform.approval.protocol import Request
    except Exception:
        return None, None
    sock = os.environ.get("JARVIS_APPROVAL_SOCKET")
    if not platform_supported() or not sock:
        return None, None
    tr = UnixTransport(sock)

    def lst() -> List[dict]:
        reply, _uid = tr(Request("LIST").to_dict())
        return list(reply.get("pending", [])) if isinstance(reply, dict) else []

    def fwd(cid: str, body: dict) -> dict:
        reply, _uid = tr(Request("STATUS", challenge_id=cid).to_dict())
        return reply if isinstance(reply, dict) else {"ok": False}
    return lst, fwd


class ApiServer(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR lets a second process bind the SAME port and receive clients' requests
    # (and their tokens); only use it where it means "reuse TIME_WAIT" (POSIX).
    allow_reuse_address = os.name != "nt"

    def __init__(self, addr, ctx: ApiContext):
        self.ctx = ctx
        super().__init__(addr, _Handler)

    def shutdown(self) -> None:
        self.ctx.stop.set()
        super().shutdown()


def make_server(ctx: ApiContext, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> ApiServer:
    return ApiServer((host, port), ctx)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: ApiServer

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
                return self._send(200, {"rows": self._audit(_int(q, "limit", 50, 1, 500))})
            if path == "/api/autonomy":
                return self._send(200, {"level": c.rt.autonomy.current().name})
            if path == "/api/approvals":
                return self._approvals_get()
            if path == "/api/memory":
                return self._send(200, {"items": self._memory((q.get("q") or [""])[0])})
            if path == "/api/events":
                return self._sse()
            return self._send(404, {"error": "not found"})
        if path == "/api/chat":
            b = self._body()
            msg = b.get("message") if b else None
            if not isinstance(msg, str) or not msg.strip() or len(msg) > 8000:
                return self._send(400, {"error": "message required"})
            if c.executive is None:
                return self._send(503, {"error": "executive unavailable"})
            r = c.executive.handle(msg)
            out = {"reply": r.text}
            if getattr(r, "mission_id", None):
                out["mission_id"] = r.mission_id
            return self._send(200, out)
        if path == "/api/autonomy":
            return self._autonomy_post()
        if path == "/api/halt":
            c.rt.kill_switch.trip("operator halt via local API", by="api")
            return self._send(200, {"halted": True})
        m = re.fullmatch(r"/api/approvals/([A-Za-z0-9_\-]{1,80})", path)
        if m:
            return self._approval_post(m.group(1))
        self._send(404, {"error": "not found"})

    def _halted(self) -> bool:
        try:
            return bool(self.ctx.rt.kill_switch.status().halted)
        except Exception:
            return True

    def _state(self) -> dict:
        c = self.ctx
        snap = c.state.snapshot() if c.state is not None else {}
        try:
            lvl = c.rt.autonomy.current().name
        except Exception:
            lvl = "OBSERVE"
        return {"daemon": snap.get("phase", "unknown"), "halted": self._halted() or bool(snap.get("halted")),
                "autonomy": lvl, "current_mission": snap.get("current_mission"),
                "queue": {"counts": (snap.get("queue") or {}).get("counts", {}),
                          "head": (snap.get("queue") or {}).get("head", [])},
                "notices": snap.get("notices", [])}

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
                g = gates_for(st, rs or "")
            steps.append({"index": i, "step_id": sid, "status": st, "reason": rs or "", "gates": g})
        return {"id": mid, "goal": r.goal, "state": r.state.value, "reason": r.reason, "steps": steps}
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
        dial = self.ctx.rt.autonomy
        if new > dial.current():
            return self._send(403, {"error": "raising autonomy is operator-only; operator path not built"})
        try:
            dial.set_level(new, by="api", operator=False)
        except AutonomyViolation as exc:
            return self._send(403, {"error": str(exc)})
        self._send(200, {"level": dial.current().name})

    def _approvals_get(self) -> None:
        fn = self.ctx.approvals_list
        if fn is None:
            return self._send(200, {"approvals": [], "broker": False})
        try:
            return self._send(200, {"approvals": fn(), "broker": True})
        except Exception:
            return self._send(200, {"approvals": [], "broker": False})

    def _approval_post(self, cid: str) -> None:
        fwd = self.ctx.approvals_forward
        if fwd is None:
            return self._send(409, {"error": "broker required"})
        try:
            r = fwd(cid, self._body() or {})
        except Exception:
            return self._send(409, {"error": "broker required"})
        self._send(200, r)

    # ------------------------------------------------------------------ SSE
    def _sse(self) -> None:
        bus = self.ctx.bus
        if bus is None:
            return self._send(503, {"error": "bus unavailable"})
        group = f"api-sse-{uuid.uuid4().hex[:12]}"
        for pat in SSE_PATTERNS:
            bus.subscribe(group, pat)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self._cors()
        self.end_headers()
        self.close_connection = True
        last_beat = time.time()
        try:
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
    """ApiContext over a built daemon's own objects (same bus, state, queue, engine)."""
    from jarvis_platform.executive import ExecutiveAgent
    ex = ExecutiveAgent(engine=d.engine, memory=d.memory)
    lst, fwd = default_approval_hooks()
    static = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "apps", "phone"))
    return ApiContext(rt=d.rt, token=load_or_create_token(d.rt.data), engine=d.engine, executive=ex,
                      bus=d.bus, memory=d.memory, state=d.state, queue=d.queue, approvals_list=lst,
                      approvals_forward=fwd, extra_origins=extra_origins,
                      static_dir=static if os.path.isdir(static) else None)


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
    running server; the caller shuts it down."""
    h, p = _bind()
    ctx = build_api_context(d)
    srv = make_server(ctx, host or h, p if port is None else port)
    threading.Thread(target=srv.serve_forever, name="jarvis-api", daemon=True).start()
    print(f"jarvis api (in-daemon) on {srv.server_address[0]}:{srv.server_address[1]} "
          f"(token file: {os.path.join(d.rt.data, 'api_token')})", flush=True)
    return srv


def run_from_env(argv: Optional[list] = None) -> int:
    """`python -m jarvis_platform api`: STANDALONE api with its own daemon wiring (separate
    process: its in-memory bus does NOT see a running daemon's events; prefer `daemon --api`)."""
    from jarvis_platform.__main__ import build_daemon
    host, port = _bind()
    d = build_daemon()
    ctx = build_api_context(d)
    srv = make_server(ctx, host, port)
    print(f"jarvis api on {host}:{port} (token file: {os.path.join(d.rt.data, 'api_token')})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.shutdown()
    return 0