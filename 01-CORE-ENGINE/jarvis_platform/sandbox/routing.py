"""Sandbox routing for tools/_common.run_cmd (WP-04 hook; the only caller is run_cmd).

A code/test execution goes through the container sandbox when ALL of these hold:
  1. the calling tool supplied a container-form argv (`sandbox_argv`, e.g. ["python", "-I", ...]):
     only code_run / code_fix_loop and the approved `python -m pytest` do;
  2. its working directory lies inside a REGISTERED task workspace
     (register_task_workspace, called by trusted wiring when a task worktree is prepared);
  3. get_runner() returns a runner (docker/podman usable, sandbox image present).

Otherwise route() returns None and run_cmd keeps today's behaviour unchanged, labelled
"best-effort, NOT a security sandbox".

Once a call qualifies it never falls back: a refusal or an engine failure returns ok=False with
"nothing was run". The task workspace is the one bind mount (/work); host paths in the argv that
lie inside it are rewritten to /work/..., and an absolute host path outside it is refused.
Network is always off on this path.
"""
from __future__ import annotations

import os
import threading
from typing import Any, Dict, List, Optional, Tuple

from security import path_containment as pc

from . import SANDBOX_LABEL, SandboxError, get_runner
from .docker import CONTAINER_WORKDIR

_lock = threading.Lock()
_workspaces: Dict[str, str] = {}   # task_id -> resolved workspace path


def register_task_workspace(task_id: str, path: str) -> None:
    """Trusted wiring only: code/test runs inside `path` belong to `task_id` and are sandboxed."""
    if not isinstance(task_id, str) or not task_id.strip():
        raise ValueError("task_id must be a non-empty string")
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


def _refused(why: str, task_id: str) -> Dict[str, Any]:
    return {"ok": False, "returncode": None, "stdout": "",
            "stderr": f"sandbox refused ({why}): nothing was run", "timed_out": False,
            "containment": SANDBOX_LABEL, "sandboxed": True, "sandbox_task": task_id}


def route(sandbox_argv: Optional[List[str]], *, cwd: Optional[str], timeout: float,
          env: Optional[Dict[str, str]] = None, output_cap: int = 8000) -> Optional[Dict[str, Any]]:
    """Run through the sandbox and return a run_cmd-style result, or None = not a sandbox call."""
    if not sandbox_argv or cwd is None:
        return None
    hit = task_for_path(cwd)
    if hit is None:
        return None
    runner = get_runner()
    if runner is None:
        return None
    task_id, ws = hit
    try:
        if not isinstance(sandbox_argv, list) or not all(isinstance(a, str) for a in sandbox_argv):
            raise ValueError("sandbox argv must be a list of strings")
        argv = map_argv(sandbox_argv, ws)
        extra = {} if pc.same_path(pc.resolve(cwd), ws) else {"cwd": cwd}
        r = runner.run(argv, workdir=ws, timeout_s=timeout, network=False, env=env,
                       task_id=task_id, **extra)
    except (SandboxError, ValueError, TypeError) as exc:
        return _refused(str(exc), task_id)
    return {"ok": r.ok, "returncode": None if r.timed_out else r.returncode,
            "stdout": r.stdout[-output_cap:], "stderr": r.stderr[-output_cap:],
            "timed_out": r.timed_out, "containment": r.label, "sandboxed": r.sandboxed,
            "sandbox_task": task_id}
