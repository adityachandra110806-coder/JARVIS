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
not built: this is containment, NOT a security sandbox.

Phase 4 (Decisions 39/45; WP-04 routing API): when the app dir lies inside a task workspace that
trusted wiring registered with the sandbox routing, app_test and app_run run in the no-network
container instead ("sandbox-enforced (tested config)") through run_cmd(require_sandbox=True). With
no usable container engine they are REFUSED; they never fall back to the host path there. A
sandboxed app_run is registered with the process registry (procs.register(task,
container_task=True)) and its container carries the task label, so a halt kills it.

COUNCIL-fix1215-w2 item 1 (owner Decision 71): OUTSIDE a registered task workspace app_test and
app_run are REFUSED in production ("untrusted code runs only in the sandbox"); they do not run on
the host. The best-effort host path described above exists only behind the default-off trusted
opt-in `_common.configure_host_containment(True)` (tests, the simulator), labelled as such, and
even then not while a sandbox task is active. A sandboxed app_run has no host URL."""
from __future__ import annotations

import atexit
import contextvars
import os
import re
import subprocess
import sys
import threading
from typing import Optional

import shutil

from . import containment as cm
from ._common import (ToolError, check_tree, confine, contained_python, default_limits, isolated_env,
                      need, pytest_config_args, require_host_containment, run_cmd, run_dir,
                      workspace)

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
    scratch = run_dir("jarvis_apptest_", near=d)   # inside the task workspace when one is active
    try:
        work = os.path.join(scratch, "app")
        shutil.copytree(d, work, symlinks=False, ignore=shutil.ignore_patterns("__pycache__", ".git"))
        # --rootdir/-c: pytest never searches above the copy for a config file (reads above the
        # workspace are refused) (REVIEW-FIX-P4-38f7479 #7)
        target = ["-m", "pytest", "-q", "-p", "no:cacheprovider"] + pytest_config_args(work, scratch)
        argv = contained_python(target, scratch, containment=_containment)
        # Phase 4 (WP-04 routing API): inside a registered task workspace the run MUST go through
        # the container sandbox (require_sandbox): refused, never the host, when no engine is
        # usable. Outside one: today's best-effort host path, labelled as such.
        task = _sandbox_task(work)
        res = run_cmd(argv, cwd=work, timeout=60, runner=_runner, env=isolated_env(scratch),
                      isolate=True, containment=_containment,
                      sandbox_argv=["python", "-I"] + target, require_sandbox=task is not None)
        return _checked(res, task)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


# ---- Phase 4: container sandbox for app_test / app_run inside an active task workspace ----
SANDBOX_SERVER_LIFETIME_S = 900.0   # a sandboxed app_run container is killed after this long
SANDBOX_START_GRACE_S = 3.0         # how long app_run waits for an early end (refusal, crash)
_servers_lock = threading.Lock()
_sandbox_servers: dict = {}         # handle id -> _SandboxServer (still running)
_atexit_set = False


def _sandbox_task(path: str):
    """(task_id, workspace) when `path` lies in a task workspace registered with the sandbox
    routing (trusted wiring registers it when the task worktree is prepared), else None."""
    from ..sandbox import routing
    return routing.task_for_path(path)


def _checked(res: dict, task) -> dict:
    """A run that had to be sandboxed is either attested by the runner or a refusal. Anything
    else is not passed on as a result (fail closed)."""
    if task is None:
        return res
    from ..sandbox import routing
    if routing.was_sandboxed(res) or (isinstance(res, dict) and res.get("sandbox_refused") is True):
        return res
    raise ToolError("sandbox required, but the result does not attest sandboxed execution: "
                    "result discarded")


class _SandboxServer:
    def __init__(self, task_id: str, private: str, port: int):
        self.id = f"{task_id}:{os.path.basename(private)}"
        self.task_id, self.private, self.port = task_id, private, port
        self.done = threading.Event()
        self.result: Optional[dict] = None


def _stop_sandbox_task(task_id: str) -> int:
    from .. import sandbox
    runner = sandbox.get_runner()
    return int(runner.stop_task(task_id) or 0) if runner is not None else 0


def stop_sandbox_servers(task_id: Optional[str] = None) -> int:
    """Stop the containers of sandboxed app_run servers (of one task, or of all). Returns the
    number of containers the engine reported killed. Note: `stop_task` kills EVERY sandbox
    container of that task, not only the server."""
    with _servers_lock:
        ids = sorted({s.task_id for s in _sandbox_servers.values()
                      if task_id is None or s.task_id == task_id})
    n = 0
    for tid in ids:
        try:
            n += _stop_sandbox_task(tid)
        except Exception:
            pass
    return n


def sandbox_server_status(handle: str) -> Optional[dict]:
    """{"running": bool, "result": run_cmd-style dict or None} for a handle app_run returned."""
    with _servers_lock:
        s = _sandbox_servers.get(handle)
    if s is None:
        return None
    return {"running": not s.done.is_set(), "result": s.result}


def _serve_sandboxed(d: str, app: str, port: int, task) -> dict:
    """app_run inside a registered task workspace: the server runs in the no-network container
    (label SANDBOX_LABEL), started through run_cmd(require_sandbox=True); it is NEVER started on
    the host instead. The container carries the label jarvis.task=<task id> and the task is
    registered with the process registry (procs.register(task, container_task=True)), so a halt
    (kill_all / kill_task -> runner.stop_task) kills it. It is also killed after
    SANDBOX_SERVER_LIFETIME_S. The container has no network: the port is reachable only from
    inside the container, not from the host (so there is no url)."""
    global _atexit_set
    task_id, _ws = task
    if _runner is not None or _containment is not True:
        raise ToolError("app_run inside a task workspace needs the container sandbox, but a test "
                        "runner / containment override is in force: refused, nothing was run")
    from ..sandbox import SANDBOX_LABEL
    private = run_dir("jarvis_apprun_", near=d)
    try:
        # documented WP-05 API: this task runs containers -> a halt stops them by task label
        from jarvis_platform.daemon import procs
        procs.register(task_id, container_task=True)
    except Exception as exc:
        shutil.rmtree(private, ignore_errors=True)
        raise ToolError(f"the sandboxed server could not be registered for halt "
                        f"({type(exc).__name__}): refused, nothing was run") from None
    server = _SandboxServer(task_id, private, port)
    box_argv = ["python", "-I", app, str(port)]
    ctx = contextvars.copy_context()

    def work() -> None:
        try:
            server.result = ctx.run(
                run_cmd, box_argv, cwd=private, timeout=SANDBOX_SERVER_LIFETIME_S,
                env=isolated_env(private), isolate=True, sandbox_argv=box_argv,
                require_sandbox=True)
        except BaseException as exc:       # recorded, never lost in a thread
            server.result = {"ok": False, "returncode": None, "stdout": "", "timed_out": False,
                             "stderr": f"sandboxed server not run: {type(exc).__name__}: {exc}"[:500],
                             "sandboxed": False, "sandbox_refused": True, "sandbox_task": task_id}
        finally:
            server.done.set()
            with _servers_lock:
                _sandbox_servers.pop(server.id, None)
            shutil.rmtree(private, ignore_errors=True)

    with _servers_lock:
        _sandbox_servers[server.id] = server
        if not _atexit_set:
            atexit.register(stop_sandbox_servers)   # daemon exit: do not leave the containers
            _atexit_set = True
    threading.Thread(target=work, daemon=True, name=f"jarvis-apprun-{task_id}").start()
    if server.done.wait(SANDBOX_START_GRACE_S):
        # ended already: refused (no engine / bad request), engine error, or the app exited
        out = dict(_checked(server.result or {}, task))
        out.update(ok=False, pid=None, url=None, running=False)
        return out
    return {"ok": True, "pid": None, "url": None, "running": True, "run_dir": private,
            "handle": server.id, "sandbox_task": task_id, "port_in_container": port,
            "reachable_from_host": False, "max_lifetime_s": SANDBOX_SERVER_LIFETIME_S,
            # None, not True: the runner attests sandboxed execution only when the run ENDS
            # (sandbox_server_status(handle)["result"]); until then this is a request in flight.
            "sandboxed": None,
            "containment": f"{SANDBOX_LABEL}: handed to the container sandbox (no network; never "
                           "started on the host); not yet attested by the runner"}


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
    task = _sandbox_task(d)
    if task is not None:      # Phase 4: an active task workspace -> the container, or refused
        return _serve_sandboxed(d, app, port, task)
    if _runner is None:
        # COUNCIL-fix1215-w2 item 1: a REAL host server (contained, or the containment=False
        # branch below) starts only under the trusted opt-in, and never while a sandbox task is
        # active. Refused here, before the run dir exists and before anything is spawned.
        require_host_containment(d)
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
                    "best-effort, NOT a security sandbox). Inside an active task workspace: runs in "
                    "the no-network container sandbox, or is refused when no engine is usable. "
                    "Outside a registered task workspace: refused in production (the host path "
                    "is a trusted test opt-in only)."},
    {"action": "app_run", "tier": 3, "scopes": ["proc.spawn", "net.listen.local"], "run": serve,
     "description": "Run the app locally on 127.0.0.1 (Python level: loopback listen only, "
                    "outbound connect refused; bypassable: native extensions do I/O without "
                    "audit events, so only allowlisted stdlib extensions load; containment: "
                    "best-effort, NOT a security sandbox). Inside an active task workspace: runs in "
                    "the no-network container sandbox (not reachable from the host; killed by a "
                    "halt), or is refused when no engine is usable. Outside a registered task "
                    "workspace: refused in production (the host path, with its 127.0.0.1 URL, is "
                    "a trusted test opt-in only)."},
]
