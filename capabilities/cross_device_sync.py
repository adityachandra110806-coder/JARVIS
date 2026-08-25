"""Cross-device synchronization — Capability #14 MMI.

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
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict


class SyncError(RuntimeError):
    pass


def _make_handler(state: Dict[str, Any], lock: threading.Lock):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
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
            if self.path != "/state":
                self.send_response(404)
                self.end_headers()
                return
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            try:
                update = json.loads(raw)
            except json.JSONDecodeError:
                self.send_response(400)
                self.end_headers()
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


def serve(host: str, port: int, initial_state: Dict[str, Any]) -> None:
    """Blocks forever. Intended to be run as a standalone process
    (`python -m capabilities.cross_device_sync_server`), not in-thread —
    genuine cross-environment sync means a real separate process on the
    other side of the network hop."""
    state = dict(initial_state)
    lock = threading.Lock()
    server = ThreadingHTTPServer((host, port), _make_handler(state, lock))
    server.serve_forever()


def pull_state(base_url: str, timeout: float = 5.0) -> Dict[str, Any]:
    try:
        with urllib.request.urlopen(f"{base_url}/state", timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise SyncError(f"pull_state failed against {base_url!r}: {exc}") from exc


def push_state(base_url: str, update: Dict[str, Any], timeout: float = 5.0) -> Dict[str, Any]:
    body = json.dumps(update).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/state", data=body, method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise SyncError(f"push_state failed against {base_url!r}: {exc}") from exc
