"""app_builder: describe -> scaffold web app -> test -> run locally (stdlib http.server app)."""
from __future__ import annotations

import os
import re
import sys

from ._common import ToolError, confine, need, run_cmd, workspace

_runner = None
_NAME = re.compile(r"^[a-z][a-z0-9_]{1,40}$")

_APP = '''import http.server, json, sys
TITLE = {title!r}
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = ("<h1>%s</h1><p>%s</p>" % (TITLE, {desc!r})).encode()
        self.send_response(200); self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    http.server.HTTPServer(("127.0.0.1", port), H).serve_forever()
'''
_TEST = '''import app
def test_title():
    assert app.TITLE
'''


def configure(runner=None) -> None:
    global _runner
    _runner = runner


def _dir(params: dict) -> str:
    name = need(params, "name")
    if not _NAME.match(name):
        raise ToolError("name: lowercase letters, digits, underscore")
    return confine(workspace(params), name)


def scaffold(params: dict) -> dict:
    desc = need(params, "description")
    d = _dir(params)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "app.py"), "w", encoding="utf-8") as f:
        f.write(_APP.format(title=params["name"], desc=desc[:500]))
    with open(os.path.join(d, "test_app.py"), "w", encoding="utf-8") as f:
        f.write(_TEST)
    return {"ok": True, "dir": d, "files": ["app.py", "test_app.py"]}


def test(params: dict) -> dict:
    d = _dir(params)
    return run_cmd([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=d,
                   timeout=60, runner=_runner)


def serve(params: dict) -> dict:
    """Start the app on 127.0.0.1 only; returns pid. Caller stops it."""
    import subprocess
    d = _dir(params)
    port = params.get("port", 8080)
    if isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535:
        raise ToolError("port must be 1024-65535")
    launch = _runner or subprocess.Popen
    p = launch([sys.executable, os.path.join(d, "app.py"), str(port)], cwd=d, shell=False)
    return {"ok": True, "pid": getattr(p, "pid", None), "url": f"http://127.0.0.1:{port}/"}


TOOLS = [
    {"action": "app_scaffold", "tier": 1, "scopes": ["fs.workspace.write"], "run": scaffold,
     "description": "Scaffold a small web app in the workspace."},
    {"action": "app_test", "tier": 3, "scopes": ["proc.spawn"], "run": test,
     "description": "Run the scaffolded app's tests."},
    {"action": "app_run", "tier": 3, "scopes": ["proc.spawn", "net.listen.local"], "run": serve,
     "description": "Run the app locally on 127.0.0.1."},
]
