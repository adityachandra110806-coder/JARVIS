"""Sandbox routing for tools/_common.run_cmd (WP-04 hook; the only caller is run_cmd).

A code/test execution is a SANDBOX CALL when BOTH of these hold:
  1. the calling tool supplied a container-form argv (`sandbox_argv`, e.g. ["python", "-I", ...]):
     code_run / code_fix_loop, the approved `python -m pytest`, app_test / app_test_bound and
     app_run (tools/app_builder.py) all do; project_run starts nothing itself, its sub-mission's
     steps reach those tools under active_task;
  2. its working directory lies inside a REGISTERED task workspace
     (register_task_workspace, called by trusted wiring when a task worktree is prepared).

A sandbox call NEVER runs on the host (REVIEW-wp04 F1, "absence is not consent"): with no usable
engine (get_runner() is None: engine down, image missing, not installed) it is REFUSED, like any
other refusal or engine failure: ok=False, "nothing was run", sandboxed=False.

A call that is not a sandbox call returns None from route(). COUNCIL-fix1215-w2 item 1 (owner
Decision 71): run_cmd then REFUSES it (tools/_common.require_host_containment): untrusted code
runs only in the sandbox. The old best-effort host path ("best-effort, NOT a security sandbox")
is taken only when trusted wiring called tools/_common.configure_host_containment(True) (tests,
the simulator; default off, never read from a step), and not even then while a task is active
(active_task set, working directory outside its worktree). A caller that passed require=True
(run_cmd(require_sandbox=True)) is refused by route() itself. Callers that pre-authorize a step
because it will be sandboxed (WP-09) must pass require_sandbox=True and/or check
was_sandboxed(result): result["sandboxed"] is True ONLY when a container was actually started
for the call; every refusal carries sandboxed=False and sandbox_refused=True.

Run dirs (REVIEW-wp04 F2): tools/_common.run_dir() asks run_dir_base() and creates the private
per-run dir under `<task workspace>/.jarvis_runs`, so code_run's script and the pytest step's
generated config are inside the mount even when the task worktree is a subdirectory of the
tools' workspace root. `active_task(task_id)` names the task for calls that carry no path.

The task workspace is the one read-write bind mount (/work); its `.git` is mounted read-only on
top (docker.py). Host paths in the argv that lie inside the workspace are rewritten to
/work/..., and an absolute host path outside it is refused. Network is always off on this path.
"""
from __future__ import annotations

import contextlib
import contextvars
import os
import threading
from typing import Any, Dict, Iterator, List, Optional, Tuple

from security import path_containment as pc

from . import SANDBOX_LABEL, SandboxError, get_runner, reset_runner_cache
from .docker import CONTAINER_WORKDIR, ENGINE_ERROR_RC, _TASK_RE

_lock = threading.Lock()
_workspaces: Dict[str, str] = {}   # task_id -> resolved workspace path
_active: contextvars.ContextVar = contextvars.ContextVar("jarvis_sandbox_task", default=None)


def register_task_workspace(task_id: str, path: str) -> None:
    """Trusted wiring only: code/test runs inside `path` belong to `task_id` and are sandboxed.
    The id must be one the runner accepts (same pattern), so a bad id fails here, not at run."""
    if not isinstance(task_id, str) or not _TASK_RE.match(task_id):
        raise ValueError("task_id must match [A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
    if not isinstance(path, str) or not path.strip() or not os.path.isdir(path):
        raise ValueError("task workspace must be an existing directory")
    with _lock:
        _workspaces[task_id] = pc.resolve(path)


def unregister_task_workspace(task_id: str) -> None:
    with _lock:
        _workspaces.pop(task_id, None)


def task_for_path(path: Optional[str]) -> Optional[Tuple[str, str]]:
    """(task_id, workspace) of the innermost registered task workspace containing `path`."""
    if not isinstance(path, str) or not path.strip():
        return None
    with _lock:
        items = list(_workspaces.items())
    if not items:
        return None
    real = pc.resolve(path)
    hits = [(t, w) for t, w in items if pc.is_within(real, w)]
    return max(hits, key=lambda tw: len(tw[1])) if hits else None


@contextlib.contextmanager
def active_task(task_id: str) -> Iterator[None]:
    """Trusted wiring only: inside the block, calls that carry no path of their own (code_run's
    run dir) belong to the registered task `task_id`. Raises ValueError for an unregistered id."""
    with _lock:
        known = task_id in _workspaces if isinstance(task_id, str) else False
    if not known:
        raise ValueError("active_task: task workspace is not registered")
    token = _active.set(task_id)
    try:
        yield
    finally:
        _active.reset(token)


def run_dir_base(path: Optional[str]) -> Optional[str]:
    """The registered task workspace a private run dir for `path` must be created in:
    the innermost one containing `path`, else the active task's (active_task), else None."""
    hit = task_for_path(path)
    if hit is not None:
        return hit[1]
    tid = _active.get()
    if tid is None:
        return None
    with _lock:
        return _workspaces.get(tid)


def was_sandboxed(result: Any) -> bool:
    """True only for a run_cmd result that came from a container actually started by the sandbox
    runner. A refusal, the best-effort host path and anything malformed are False."""
    return (isinstance(result, dict) and result.get("sandboxed") is True
            and result.get("sandbox_refused") is not True
            and result.get("containment") == SANDBOX_LABEL)


def _to_container(value: str, ws: str) -> str:
    rel = os.path.relpath(pc.resolve(value), ws)
    return CONTAINER_WORKDIR if rel == "." else CONTAINER_WORKDIR + "/" + rel.replace(os.sep, "/")


def map_argv(argv: List[str], ws: str) -> List[str]:
    """Rewrite absolute host paths inside the workspace to /work/...; refuse (ValueError) an
    absolute host path outside it. argv[0] (the program name inside the image) is kept."""
    out = [argv[0]]
    for a in argv[1:]:
        head, val = "", a
        if a.startswith("--") and "=" in a:
            head, val = a.split("=", 1)
            head += "="
        if val and os.path.isabs(val):
            if not pc.is_within(pc.resolve(val), ws):
                raise ValueError(f"argument names a host path outside the task workspace: {a!r}")
            val = _to_container(val, ws)
        out.append(head + val)
    return out


def _refused(why: str, task_id: Optional[str]) -> Dict[str, Any]:
    """Nothing was run: not on the host, not in a container. sandboxed is False on purpose
    (it means "a container ran this"); sandbox_refused marks the refusal."""
    return {"ok": False, "returncode": None, "stdout": "",
            "stderr": f"sandbox refused ({why}): nothing was run", "timed_out": False,
            "containment": SANDBOX_LABEL, "sandboxed": False, "sandbox_refused": True,
            "sandbox_task": task_id}


def route(sandbox_argv: Optional[List[str]], *, cwd: Optional[str], timeout: float,
          env: Optional[Dict[str, str]] = None, output_cap: int = 8000,
          require: bool = False) -> Optional[Dict[str, Any]]:
    """Run through the sandbox and return a run_cmd-style result, or None = not a sandbox call
    (never None when `require` is anything but False: then a non-sandbox call is refused)."""
    require = require is not False
    if not sandbox_argv or cwd is None:
        return _refused("sandbox required, but the call has no container form or no working "
                        "directory", None) if require else None
    hit = task_for_path(cwd)
    if hit is None:
        return _refused("sandbox required, but the working directory is not inside a registered "
                        "task workspace", None) if require else None
    task_id, ws = hit
    runner = get_runner()
    if runner is None:
        # F1: a registered task workspace never falls back to the host. Absence is not consent.
        return _refused("no usable sandbox engine (container engine not installed, not running, "
                        "or the sandbox image is missing)", task_id)
    try:
        if not isinstance(sandbox_argv, list) or not all(isinstance(a, str) for a in sandbox_argv):
            raise ValueError("sandbox argv must be a list of strings")
        argv = map_argv(sandbox_argv, ws)
        extra = {} if pc.same_path(pc.resolve(cwd), ws) else {"cwd": cwd}
        r = runner.run(argv, workdir=ws, timeout_s=timeout, network=False, env=env,
                       task_id=task_id, **extra)
    except (SandboxError, ValueError, TypeError) as exc:
        return _refused(str(exc), task_id)
    if r.sandboxed is not True or r.label != SANDBOX_LABEL:
        # a runner that does not attest sandboxed execution: its result is not usable evidence
        out = _refused("", task_id)
        out["stderr"] = ("sandbox result discarded: the runner did not attest sandboxed "
                         "execution (whatever it ran is not trusted)")
        return out
    res = {"ok": r.ok, "returncode": None if r.timed_out else r.returncode,
           "stdout": r.stdout[-output_cap:], "stderr": r.stderr[-output_cap:],
           "timed_out": r.timed_out, "containment": r.label, "sandboxed": True,
           "sandbox_task": task_id}
    if r.returncode == ENGINE_ERROR_RC and not r.timed_out:
        # F9: 125 is the engine's own failure code (engine down, bad image, ...): the command
        # most likely never started. Flag it so a report does not read it as "tests failed", and
        # forget the cached runner so the next call probes the engine again. (A program that
        # itself exits 125 is flagged too; ok stays False either way.)
        res["engine_error"] = True
        res["stderr"] = ("sandbox engine error (exit 125 is the container engine's own failure "
                         "code; the command probably did not start)\n" + res["stderr"])[-output_cap:]
        reset_runner_cache()
    return res
