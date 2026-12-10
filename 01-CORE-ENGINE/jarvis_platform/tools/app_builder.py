"""app_builder: describe -> scaffold web app -> test -> run locally (stdlib http.server app).

All three tools are confined to the ONE configured workspace root (`_common.workspace_root`): a
step-supplied `workspace` may only name a directory inside it, the app dir must resolve inside it,
and app_test / app_run refuse an app tree containing a symlink that resolves outside it.

app_test and app_run run model-written code under tools/containment.py -- best-effort, NOT a
security sandbox: a private per-run dir inside the workspace, a minimal env, OS resource limits on
the whole child tree (fail closed) and a child-side audit-hook policy (no reads outside the
workspace or of other runs' private dirs, no writes outside the private dir, no process start, no
ctypes). Network is refused AT THE PYTHON LEVEL ONLY: app_test creates no socket at all; app_run
may bind/listen on loopback (127.0.0.1/::1) and its connect/sendto are refused. The audit hook is
defence-in-depth, NOT a boundary: code in the same process can bypass it (CPython bugs, memory
corruption, native code), and os.stat-style probing is not blocked. Real isolation (OS level) is
not built: this is containment, NOT a security sandbox."""
from __future__ import annotations

import os
import re
import subprocess
import sys

import shutil

from . import containment as cm
from ._common import (ToolError, check_tree, confine, contained_python, default_limits, isolated_env,
                      need, pytest_config_args, run_cmd, run_dir, workspace)

_runner = None
_containment = True  # trusted wiring only (configure); never read from a step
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
    env, OS resource limits and the child-side policy (network refused at the Python level, no
    reads outside the workspace, no writes outside the private dir; bypassable). Containment: best-effort, NOT a full sandbox (see
    tools/containment.py). The workspace copy is never modified by the run."""
    d = _dir(params)
    if not os.path.isdir(d):
        raise ToolError("app dir missing (scaffold first)")
    check_tree(d, "app dir")
    scratch = run_dir("jarvis_apptest_")
    try:
        work = os.path.join(scratch, "app")
        shutil.copytree(d, work, symlinks=False, ignore=shutil.ignore_patterns("__pycache__", ".git"))
        # --rootdir/-c: pytest never searches above the copy for a config file (reads above the
        # workspace are refused) (REVIEW-FIX-P4-38f7479 #7)
        argv = contained_python(["-m", "pytest", "-q", "-p", "no:cacheprovider"] +
                                pytest_config_args(work, scratch), scratch,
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
    child-side policy: at the Python level it may bind/listen on loopback only and its outbound
    connect/sendto are refused, no reads outside the workspace, no writes outside the private dir
    (defence-in-depth, bypassable by code in the same process). Containment: best-effort, NOT a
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
        # WP-05: no limits, no policy (trusted wiring), but still registered BEFORE it runs, so a
        # halt / kill_task stops its whole tree (Windows: suspended into the task job; POSIX: own
        # process group). Fail closed like the contained path.
        try:
            p, _job = cm.spawn(argv, None, cwd=private, env=isolated_env(private), shell=False)
        except cm.ContainmentUnavailable as exc:
            shutil.rmtree(private, ignore_errors=True)
            raise ToolError(f"process-tree tracking could not be applied ({exc}): refused, "
                            "nothing was run") from None
        if _job is not None:
            _job.close()   # per-run handle without kill-on-close; the task job holds the tree
    return {"ok": True, "pid": getattr(p, "pid", None), "url": f"http://127.0.0.1:{port}/",
            "run_dir": private, "containment": cm.LABEL if _containment else cm.DISABLED_LABEL}


def stop(pid: int) -> bool:
    """Stop a server started by app_run (whole process tree). False if it is not ours."""
    return cm.stop_server(pid)


TOOLS = [
    {"action": "app_scaffold", "tier": 1, "scopes": ["fs.workspace.write"], "run": scaffold,
     "description": "Scaffold a small web app in the workspace."},
    {"action": "app_test", "tier": 3, "scopes": ["proc.spawn"], "run": test,
     "description": "Run the scaffolded app's tests on a private copy with resource limits; network "
                    "refused at the Python level only (bypassable: native extensions do I/O "
                    "without audit events, so only allowlisted stdlib extensions load; containment: "
                    "best-effort, NOT a security sandbox)."},
    {"action": "app_run", "tier": 3, "scopes": ["proc.spawn", "net.listen.local"], "run": serve,
     "description": "Run the app locally on 127.0.0.1 (Python level: loopback listen only, "
                    "outbound connect refused; bypassable: native extensions do I/O without "
                    "audit events, so only allowlisted stdlib extensions load; containment: "
                    "best-effort, NOT a security sandbox)."},
]
