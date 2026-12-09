"""app_builder: describe -> scaffold web app -> test -> run locally (stdlib http.server app).

All three tools are confined to the ONE configured workspace root (`_common.workspace_root`): a
step-supplied `workspace` may only name a directory inside it, the app dir must resolve inside it,
and app_test / app_run refuse an app tree containing a symlink that resolves outside it.

app_test and app_run run model-written code under tools/containment.py -- best-effort, NOT a
security sandbox: a private per-run dir inside the workspace, a minimal env, OS resource limits on
the whole child tree (fail closed) and a child-side audit-hook policy (no reads outside the
workspace, no writes outside the private dir, no process start, no ctypes). app_test has no
network at all; app_run may only bind/listen on loopback (127.0.0.1/::1) and makes no outbound
connections. Determined native code can bypass the audit hook; real isolation (WSL2/Docker) is not
built: this is containment, NOT a security sandbox."""
from __future__ import annotations

import os
import re
import subprocess
import sys

import shutil

from . import containment as cm
from ._common import (ToolError, check_tree, confine, contained_python, default_limits, isolated_env,
                      need, run_cmd, run_dir, workspace)

_runner = None
_containment = True  # trusted wiring only (configure); never read from a step
_INI_NAMES = ("pytest.ini", ".pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg")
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


def configure(runner=None, containment: bool = True) -> None:
    """containment=False disables the OS limits and child policy: trusted wiring code only."""
    global _runner, _containment
    _runner, _containment = runner, containment is not False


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
    """Run the app's tests on a COPY in a private per-run dir inside the workspace, with a minimal
    env, OS resource limits and the child-side policy (no network, no reads outside the workspace,
    no writes outside the private dir). Containment: best-effort, NOT a full sandbox (see
    tools/containment.py). The workspace copy is never modified by the run."""
    d = _dir(params)
    if not os.path.isdir(d):
        raise ToolError("app dir missing (scaffold first)")
    check_tree(d, "app dir")
    scratch = run_dir("jarvis_apptest_")
    try:
        work = os.path.join(scratch, "app")
        shutil.copytree(d, work, symlinks=False, ignore=shutil.ignore_patterns("__pycache__", ".git"))
        if not any(os.path.isfile(os.path.join(work, n)) for n in _INI_NAMES):
            # stop pytest's upward config search at the copy (reads above the workspace are refused)
            with open(os.path.join(work, "pytest.ini"), "w", encoding="utf-8") as f:
                f.write("[pytest]\n")
        argv = contained_python(["-m", "pytest", "-q", "-p", "no:cacheprovider"], scratch,
                                containment=_containment)
        return run_cmd(argv, cwd=work, timeout=60, runner=_runner, env=isolated_env(scratch),
                       isolate=True, containment=_containment)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def serve(params: dict) -> dict:
    """Start the app on 127.0.0.1 only; returns pid. Caller stops it (os.kill, or stop(pid) which
    kills the whole tree). The server runs with its working dir, HOME and TMP in a private per-run
    dir inside the workspace (kept while the server lives), under OS limits (memory, processes; no
    CPU-time limit for a server) in a Windows Job Object / POSIX rlimits (fail closed), and the
    child-side policy: it may bind/listen on loopback only, no outbound connections, no reads
    outside the workspace, no writes outside the private dir. Containment: best-effort, NOT a
    security sandbox. The job is closed (tree killed) when the daemon exits."""
    d = _dir(params)
    if not os.path.isdir(d):
        raise ToolError("app dir missing (scaffold first)")
    check_tree(d, "app dir")
    port = params.get("port", 8080)
    if isinstance(port, bool) or not isinstance(port, int) or not 1024 <= port <= 65535:
        raise ToolError("port must be 1024-65535")
    app = os.path.join(d, "app.py")
    private = run_dir("jarvis_apprun_")
    argv = contained_python([app, str(port)], private, net="loopback-listen", syspath0=d,
                            containment=_containment)
    if _runner is not None:
        p = _runner(argv, cwd=private, shell=False)
    elif _containment:
        try:
            p = cm.spawn_server(argv, default_limits(cpu=False), cwd=private, env=isolated_env(private),
                                stdin=subprocess.DEVNULL, shell=False)
        except cm.ContainmentUnavailable as exc:
            shutil.rmtree(private, ignore_errors=True)
            raise ToolError(f"containment could not be applied ({exc}): refused, nothing was run") from None
    else:
        p = subprocess.Popen(argv, cwd=private, env=isolated_env(private), shell=False)
    return {"ok": True, "pid": getattr(p, "pid", None), "url": f"http://127.0.0.1:{port}/",
            "run_dir": private, "containment": cm.LABEL if _containment else cm.DISABLED_LABEL}


def stop(pid: int) -> bool:
    """Stop a server started by app_run (whole process tree). False if it is not ours."""
    return cm.stop_server(pid)


TOOLS = [
    {"action": "app_scaffold", "tier": 1, "scopes": ["fs.workspace.write"], "run": scaffold,
     "description": "Scaffold a small web app in the workspace."},
    {"action": "app_test", "tier": 3, "scopes": ["proc.spawn"], "run": test,
     "description": "Run the scaffolded app's tests on a private copy with resource limits and no network "
                    "(containment: best-effort, NOT a security sandbox; not a full sandbox)."},
    {"action": "app_run", "tier": 3, "scopes": ["proc.spawn", "net.listen.local"], "run": serve,
     "description": "Run the app locally on 127.0.0.1 (loopback listen only, no outbound network; "
                    "containment: best-effort, NOT a security sandbox)."},
]
