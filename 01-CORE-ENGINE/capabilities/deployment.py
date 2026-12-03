"""Deployment — Capability #7 MMI.

Bounded target definition, chosen from actual repository/environment
evidence (per the campaign directive's instruction to define the target
before attempting it, and not to count "deploying JARVIS itself" as a
generic deployment capability): deploy a small, real, standalone HTTP
health-check artifact as a genuinely separate OS process, verify it over a
real network request, then tear it down. This exercises the real lifecycle
a deployment capability needs — build/place an artifact, start it running
independently of this process, verify it's alive from the outside, stop it
cleanly — without redefining "deployment" as "the daemon starts."

Stdlib only (`http.server`, `subprocess`, `urllib.request`).

Direct calls to build, start, check, and stop the test HTTP artifact run
outside the H0 gate sequence. The H0 kill switch does not govern these
operations, and H0 writes no audit rows for them. This module is for
demo/dev use on a test HTTP artifact in an isolated environment.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

_ARTIFACT_SOURCE = '''
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

PORT = int(sys.argv[1])

class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/healthz":
            body = b"ok"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, fmt, *args):
        pass

HTTPServer(("127.0.0.1", PORT), Health).serve_forever()
'''


def build_artifact(artifact_dir: str) -> str:
    """The 'build' step: place a real, standalone deployable script on
    disk. Returns its path."""
    os.makedirs(artifact_dir, exist_ok=True)
    path = os.path.join(artifact_dir, "health_service.py")
    with open(path, "w", encoding="utf-8") as f:
        f.write(_ARTIFACT_SOURCE)
    return path


def deploy(artifact_path: str, port: int) -> subprocess.Popen:
    """The 'start' step: launch the artifact as a genuinely independent OS
    process (not a thread in this interpreter)."""
    proc = subprocess.Popen(
        [sys.executable, artifact_path, str(port)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        shell=False,
    )
    return proc


def verify_running(port: int, timeout: float = 10.0) -> bool:
    """The 'verify' step: a real HTTP request against the deployed
    artifact, from outside the process that started it."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=1.0) as resp:
                return resp.status == 200 and resp.read() == b"ok"
        except urllib.error.URLError:
            time.sleep(0.3)
    return False


def teardown(proc: subprocess.Popen) -> None:
    """The 'stop' step: real process termination and wait for exit."""
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=10)
