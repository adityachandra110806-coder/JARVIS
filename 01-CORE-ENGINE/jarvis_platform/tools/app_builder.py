"""app_builder: describe -> scaffold web app -> test -> run locally (stdlib http.server app).

All three tools are confined to the ONE configured workspace root (`_common.workspace_root`): a
step-supplied `workspace` may only name a directory inside it, the app dir must resolve inside it,
and app_test / app_run refuse an app tree containing a symlink that resolves outside it."""
from __future__ import annotations

import os
import re
import sys

import shutil

from ._common import ToolError, check_tree, confine, isolated_env, need, run_cmd, scratch_dir, workspace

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
    check_tree(d, "app dir")   # a pre-planted app.py symlink must not redirect the write
    with open(os.path.join(d, "app.py"), "w", encoding="utf-8") as f:
        f.write(_APP.format(title=params["name"], desc=desc[:500]))
    with open(os.path.join(d, "test_app.py"), "w", encoding="utf-8") as f:
        f.write(_TEST)
    return {"ok": True, "dir": d, "files": ["app.py", "test_app.py"]}


def test(params: dict) -> dict:
    """Run the app's tests on a COPY in a scratch dir with a minimal env and POSIX limits.
    Best-effort isolation, NOT a full sandbox (see _common): sockets/other readable files are not
    blocked, Windows has no resource limits. The workspace copy is never modified by the run."""
    d = _dir(params)
    if not os.path.isdir(d):
        raise ToolError("app dir missing (scaffold first)")
    check_tree(d, "app dir")
    scratch = scratch_dir("jarvis_apptest_")
    try:
        work = os.path.join(scratch, "app")
        shutil.copytree(d, work, symlinks=False, ignore=shutil.ignore_patterns("__pycache__", ".git"))
        return run_cmd([sys.executable, "-I", "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=work,
                       timeout=60, runner=_runner, env=isolated_env(scratch), isolate=True)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def serve(params: dict) -> dict:
    """Start the app on 127.0.0.1 only; returns pid. Caller stops it."""
    import subprocess
    d = _dir(params)
    if not os.path.isdir(d):
        raise ToolError("app dir missing (scaffold first)")
    check_tree(d, "app dir")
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
     "description": "Run the scaffolded app's tests on a scratch copy (best-effort isolation; not a full sandbox)."},
    {"action": "app_run", "tier": 3, "scopes": ["proc.spawn", "net.listen.local"], "run": serve,
     "description": "Run the app locally on 127.0.0.1."},
]
