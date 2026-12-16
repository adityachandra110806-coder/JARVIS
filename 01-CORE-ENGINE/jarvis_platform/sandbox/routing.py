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
top (docker.py). While a container runs on it, host terminal operations that use paths of that
worktree are refused, and a container start is refused while one is in flight (JV-SEC-204: one
worktree exclusion for both sides, see host_admission). Host paths in the argv that lie inside the workspace are rewritten to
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
from . import inflight as _inflight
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


# ---- JV-SEC-204 (COUNCIL-fix1215-w3 item 28): one exclusion per task worktree ----
# A sandbox container mounts the task worktree read-write, so code in it can swap a path between
# a host terminal tool's check and the host command that then uses the same string. Both sides
# are therefore ADMITTED through this one lock, and the decision is atomic:
#   * a container start (route(), the only place a container is started) is counted for its
#     whole life and is refused while a host terminal operation on that worktree is in flight;
#   * a host terminal operation holds the worktree from its validation until its command has
#     completed (tools/terminal.py) and is refused while a container is counted, while the
#     runner reports a running container of the task, or when occupancy is UNKNOWN.
# A runner status query alone would leave a start-up race (a container starting just after the
# query); the in-process count under the same lock closes it for containers this process starts.
_occ_lock = threading.Lock()
_containers: Dict[str, int] = {}   # normcased workspace -> sandbox runs in flight (this process)
_host_ops: Dict[str, int] = {}     # normcased workspace -> host terminal operations in flight


class WorktreeBusy(SandboxError):
    """The task worktree is owned by the other side (or its occupancy is unknown): refused."""


def _dec(table: Dict[str, int], key: str) -> None:
    n = table.get(key, 0) - 1
    if n > 0:
        table[key] = n
    else:
        table.pop(key, None)


@contextlib.contextmanager
def _container_admission(ws: str) -> Iterator[None]:
    key = os.path.normcase(ws)
    with _occ_lock:
        if _host_ops.get(key, 0) > 0:
            raise WorktreeBusy("a host terminal operation is using this task worktree; the "
                               "container was not started")
        _containers[key] = _containers.get(key, 0) + 1
    try:
        yield
    finally:
        with _occ_lock:
            _dec(_containers, key)


def container_occupied(path: Optional[str]) -> bool:
    """JV-ARCH-601 W4-I: True when the JV-SEC-204 tracker counts a writable container on a task
    worktree that contains `path` or lies inside it, or when `path` is unusable (fail closed).
    Read-only: admits nothing and asks no engine."""
    if not isinstance(path, str) or not path.strip():
        return True
    real = pc.resolve(path)
    with _occ_lock:
        held = [k for k, n in _containers.items() if n > 0]
    return any(pc.same_path(real, k) or pc.is_within(real, k) or pc.is_within(k, real)
               for k in held)


def _engine_occupancy(task_id: str) -> None:
    """Containers of the task that this process did not count (e.g. left by an earlier
    controller), as far as the runner can tell. A runner MAY offer
    `running_containers(task_id) -> int`; when it does, anything but a clean non-negative int is
    UNKNOWN occupancy and a refusal. No engine at all (get_runner() is None) means nothing can
    own the worktree. (DockerRunner does not offer the query yet: see RESULT.md.)"""
    try:
        runner = get_runner()
    except Exception as exc:
        raise WorktreeBusy("container occupancy of the task worktree is unknown (sandbox runner "
                           f"lookup failed: {type(exc).__name__})") from None
    query = getattr(runner, "running_containers", None) if runner is not None else None
    if query is None:
        return
    try:
        n = query(task_id)
    except Exception as exc:
        raise WorktreeBusy("container occupancy of the task worktree is unknown (runner query "
                           f"failed: {type(exc).__name__})") from None
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        raise WorktreeBusy("container occupancy of the task worktree is unknown (runner query "
                           "gave no usable count)")
    if n > 0:
        raise WorktreeBusy("a writable sandbox container of this task is running on the worktree")


@contextlib.contextmanager
def host_admission(cwd: Optional[str], paths: List[str]) -> Iterator[None]:
    """Hold, for a host terminal operation, every registered task worktree it uses: one that
    contains `cwd` or any of `paths` (already resolved), or that lies inside `cwd`. Raises
    WorktreeBusy (nothing admitted) if any of them is owned by a container or its occupancy is
    unknown. Keep the block open until the host command has completed."""
    with _lock:
        items = list(_workspaces.items())
    reals = [pc.resolve(p) for p in [cwd] + list(paths) if isinstance(p, str) and p.strip()]
    real_cwd = pc.resolve(cwd) if isinstance(cwd, str) and cwd.strip() else None
    hits = [(t, w) for t, w in items
            if any(pc.is_within(r, w) for r in reals)
            or (real_cwd is not None and pc.is_within(w, real_cwd))]
    keys: List[str] = []
    with _occ_lock:
        for task_id, ws in hits:
            if _containers.get(os.path.normcase(ws), 0) > 0:
                raise WorktreeBusy("a writable sandbox container owns this task worktree")
            _engine_occupancy(task_id)
        for _task_id, ws in hits:
            key = os.path.normcase(ws)
            _host_ops[key] = _host_ops.get(key, 0) + 1
            keys.append(key)
    try:
        yield
    finally:
        with _occ_lock:
            for key in keys:
                _dec(_host_ops, key)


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
        # JV-SEC-204: counted on the worktree for the container's whole life; refused
        # (WorktreeBusy is a SandboxError) while a host terminal operation holds it
        with _container_admission(ws):
            # JV-ARCH-601 W4-I (COUNCIL-fix1215-w11 item 3): the run is also counted per task in
            # sandbox.inflight; a timeout or exception leaves the task's container state unknown
            with _inflight.track(task_id) as tracked:
                r = runner.run(argv, workdir=ws, timeout_s=timeout, network=False, env=env,
                               task_id=task_id, **extra)
                tracked.done(r)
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
