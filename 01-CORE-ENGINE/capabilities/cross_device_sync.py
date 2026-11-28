"""Cross-device synchronization — Capability #14 MMI.

The HTTP listener and direct state reads and updates run outside the H0
gate sequence. The H0 kill switch does not govern these operations, and H0
writes no audit rows for them. Use this module only for isolated demo/dev
testing with test data.

Explicitly NOT local persistence: the server here runs as an independent
OS process, and per the campaign directive's evidence for this capability
(`capabilities/CROSS_DEVICE_EVIDENCE` in the campaign report) it is
exercised by a client running inside WSL2 — a genuinely separate Linux
kernel, filesystem namespace, and process tree from the Windows host this
server runs on — reached over a real loopback network hop, not a shared
file. Two literally separate physical devices were not available in this
environment; WSL2-vs-Windows-host is the closest genuine
independent-environment test this environment can offer, and is reported
as such, not oversold as two physical machines.

Stdlib only: `http.server` for the server, `urllib.request` for the
client — consistent with `capabilities/research.py`.
"""

from __future__ import annotations

import json
import hmac
import os
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict


class SyncError(RuntimeError):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise SyncError("sync redirects are refused to prevent forwarding credentials")


def _open(request, timeout):
    return urllib.request.build_opener(_NoRedirect()).open(request, timeout=timeout)


def _token(token):
    token = token if token is not None else os.environ.get("JARVIS_SYNC_TOKEN")
    if not isinstance(token, str) or len(token) < 32 or not token.isascii() or any(c.isspace() for c in token):
        raise SyncError("JARVIS_SYNC_TOKEN must contain at least 32 non-whitespace ASCII characters")
    return token


def _make_handler(state: Dict[str, Any], lock: threading.Lock, token=None):
    expected = "Bearer " + _token(token)
    class Handler(BaseHTTPRequestHandler):
        def _authorized(self):
            supplied = self.headers.get("Authorization", "")
            if not hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8")):
                self.send_response(401)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return False
            return True

        def do_GET(self):
            if not self._authorized():
                return
            if self.path != "/state":
                self.send_response(404)
                self.end_headers()
                return
            with lock:
                body = json.dumps(state).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if not self._authorized():
                return
            if self.path != "/state":
                self.send_response(404)
                self.end_headers()
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self.send_error(400, "invalid Content-Length")
                return
            if not 0 < length <= 1024 * 1024:
                self.send_error(413, "state update too large or empty")
                return
            raw = self.rfile.read(length)
            try:
                update = json.loads(raw)
            except (json.JSONDecodeError, UnicodeDecodeError):
                self.send_response(400)
                self.end_headers()
                return
            if not isinstance(update, dict):
                self.send_error(400, "state update must be an object")
                return
            with lock:
                state.update(update)
                body = json.dumps(state).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):  # silence default stderr logging
            pass

    return Handler


def serve(host: str, port: int, initial_state: Dict[str, Any], *, token=None) -> None:
    """Blocks forever. Intended to be run as a standalone process
    (`python -m capabilities.cross_device_sync_server`), not in-thread —
    genuine cross-environment sync means a real separate process on the
    other side of the network hop."""
    state = dict(initial_state)
    lock = threading.Lock()
    with ThreadingHTTPServer((host, port), _make_handler(state, lock, token)) as server:
        server.serve_forever()


def pull_state(base_url: str, timeout: float = 5.0, *, token=None) -> Dict[str, Any]:
    req = urllib.request.Request(f"{base_url}/state", headers={"Authorization": "Bearer " + _token(token)})
    try:
        with _open(req, timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise SyncError(f"pull_state failed against {base_url!r}: {exc}") from exc


def push_state(base_url: str, update: Dict[str, Any], timeout: float = 5.0, *, token=None) -> Dict[str, Any]:
    body = json.dumps(update).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/state", data=body, method="POST",
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + _token(token)},
    )
    try:
        with _open(req, timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise SyncError(f"push_state failed against {base_url!r}: {exc}") from exc
