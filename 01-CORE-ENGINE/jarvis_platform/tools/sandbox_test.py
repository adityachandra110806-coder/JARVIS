"""sandbox_test_run: allowlisted test commands, ONLY inside the no-network container sandbox.

Roadmap WP-09, AUD-1211-013, owner Decisions 39 and 41 (policy text:
jarvis_platform/permissions/sandboxed_test_run.py).

What this tool does, and the only thing it can do:
  1. re-validates the step's argv against SANDBOXED_TEST_COMMANDS (the step is planner-controlled);
  2. asks `jarvis_platform.sandbox.get_runner()` (WP-04) for the sandbox runner;
  3. if there is none (no docker/podman, or WP-04 not present): REFUSES. There is no host
     fallback: this module does not import subprocess and never calls `_common.run_cmd`;
  4. runs the argv through `runner.run(..., network=False)` with workdir = the task worktree
     bound by trusted wiring (`bound_task`). With no bound worktree it REFUSES: there is no
     fallback to JARVIS_WORKSPACE or to a step-chosen directory;
  5. requires the result to attest `sandboxed is True`.
  Before 4, the engine endpoint the runner will use must be VERIFIED rootless
  (`jarvis_platform.sandbox.verify_runner_rootless`; Council COUNCIL-m1-safety-r1 S2 (a)).
  ADVISORY / UNVERIFIED / NO_ENGINE / a failed check refuses; nothing is started.

Because of 3-5 the action is registered at tier 1 (unattended at APPROVE_TO_ACT and above; blocked
at OBSERVE / PROPOSE by the kernel). `terminal_admin` (`python -m pytest` on the host) is not
changed: tier 3, DENIED without an approver.

Label: the container is "sandbox-enforced (tested config)" (WP-04). The argv/path checks here are
best-effort, not a boundary. Tests run arbitrary workspace code; the container is the control.
"""
from __future__ import annotations

import contextlib
import contextvars
import importlib
import inspect
import os
import re
from typing import Any, Iterator, Optional

from jarvis_platform.permissions.sandboxed_test_run import (
    NotASandboxedTestRun, SANDBOXED_TEST_ACTION, SANDBOXED_TEST_SCOPE, SANDBOXED_TEST_TIER,
    is_sandboxed_test_run, validate_argv)

from ._common import ToolError, contained

try:    # W4-I: the per-task in-flight count (stdlib only); unavailable -> runs are refused
    from jarvis_platform.sandbox import inflight as _inflight
except Exception:   # noqa: BLE001
    _inflight = None

SANDBOX_MODULE = "jarvis_platform.sandbox"
DEFAULT_TIMEOUT = 600.0
MAX_TIMEOUT = 3600.0
OUTPUT_CAP = 8000
_ALLOWED_PARAMS = frozenset({"argv", "timeout", "cwd"})
# Same shape WP-04's DockerRunner accepts for the container task label (sandbox/docker.py _TASK_RE).
_TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
# Runner exceptions (matched by class name: no import dependency on WP-04) that mean NOTHING ran.
_NOTHING_RAN = frozenset({"SandboxRefused", "SandboxUnavailable"})


class _Binding:
    """One task's worktree + task id. `active` goes False when its `bound_task` block ends, so a
    context copied while the block was open (an asyncio task, `copy_context()`) cannot keep using
    it afterwards."""
    __slots__ = ("workdir", "task_id", "active")

    def __init__(self, workdir: str, task_id: str):
        self.workdir, self.task_id, self.active = workdir, task_id, True


# Trusted wiring only (bound_task); never read from a step. A ContextVar, not a module global:
# each thread / context has its own binding, so concurrent tasks cannot see each other's worktree.
# A new thread starts UNBOUND (and so refuses) unless the wiring binds inside that thread.
_BOUND: "contextvars.ContextVar[Optional[_Binding]]" = contextvars.ContextVar(
    "jarvis_sandbox_test_binding", default=None)


@contextlib.contextmanager
def bound_task(workdir: str, task_id: str) -> Iterator[None]:
    """Trusted wiring code only: for the duration of the `with` block, pin THIS context's task
    worktree (WP-03 `TaskWorkspace.path`) and task id (`TaskWorkspace.task_id`).

        with sandbox_test.bound_task(ws.path, ws.task_id):
            ... run the mission ...

    The binding is always removed when the block ends (also on an exception). Both values are
    required: an absolute path and a task id of the shape the sandbox can label containers with
    (so halt / `kill_task` can target them). Nesting is refused: one task per context.
    Outside such a block the tool REFUSES; there is no default workdir."""
    if not isinstance(workdir, str) or not workdir.strip() or "\x00" in workdir:
        raise ToolError("bound_task: workdir must be a non-empty string")
    if not os.path.isabs(workdir):
        raise ToolError("bound_task: workdir must be an absolute path")
    if not isinstance(task_id, str) or not _TASK_ID_RE.match(task_id):
        raise ToolError("bound_task: task_id must be a non-empty task id "
                        "(letters, digits, '_', '.', '-'; at most 64 characters)")
    current = _BOUND.get()
    if current is not None and current.active:
        raise ToolError("bound_task: a task is already bound in this context (no nesting)")
    binding = _Binding(workdir, task_id)
    token = _BOUND.set(binding)
    try:
        yield
    finally:
        binding.active = False
        _BOUND.reset(token)


def _binding() -> _Binding:
    b = _BOUND.get()
    if b is None or b.active is not True:
        # Fail closed (REVIEW-wp09 finding 1): never the workspace root, never a step-chosen dir.
        raise ToolError("sandbox_test_run refused: no task worktree is bound "
                        "(the task wiring must run the mission inside sandbox_test.bound_task)")
    return b


def _resolve_runner() -> Any:
    """`jarvis_platform.sandbox.get_runner()`, or None. Fail closed: a missing module, ANY
    import-time exception, a missing function, an exception or an object without a callable `run`
    all mean "no sandbox"."""
    try:
        mod = importlib.import_module(SANDBOX_MODULE)
    except Exception:
        return None
    get = getattr(mod, "get_runner", None)
    if not callable(get):
        return None
    try:
        runner = get()
    except Exception:
        return None
    return runner if callable(getattr(runner, "run", None)) else None


def _require_rootless(runner: Any) -> None:
    """Council COUNCIL-m1-safety-r1 S2 (a): a tier-1 test run needs a VERIFIED rootless engine
    for the endpoint THIS runner will use (`jarvis_platform.sandbox.verify_runner_rootless`).
    ADVISORY (rootful / docker group), UNVERIFIED, NO_ENGINE, a failed check, a missing checker
    or any exception all REFUSE before anything is started. Platform gate only: the kernel's own
    ENFORCED labels are not downgraded by it."""
    try:
        mod = importlib.import_module(SANDBOX_MODULE)
        check = getattr(mod, "verify_runner_rootless", None)
        rep = check(runner) if callable(check) else None
    except Exception as exc:
        rep = {"status": "CHECK_FAILED", "detail": type(exc).__name__}
    if not isinstance(rep, dict):
        rep = {"status": "CHECK_FAILED", "detail": "no engine verification is available"}
    status = rep.get("status")
    if status != "ROOTLESS" or rep.get("ok") is not True:
        raise ToolError("sandbox_test_run refused: the container engine is not verified rootless "
                        f"(status {status if isinstance(status, str) else 'CHECK_FAILED'}: "
                        f"{str(rep.get('detail', ''))[:300]}); tier-1 test runs need a verified "
                        "rootless engine. Nothing was started")


def _task_workdir(binding: _Binding) -> str:
    """The bound task worktree: the ONLY directory ever handed to the runner as the mount."""
    from security import path_containment as pc
    root = pc.resolve(binding.workdir)
    if not os.path.isdir(root):
        raise ToolError("sandbox_test_run refused: the bound task worktree does not exist")
    return root


def _cwd(params: dict, root: str) -> Optional[str]:
    """Optional step-chosen start directory: a RELATIVE path to an existing directory inside the
    bound worktree. It never changes what is mounted; it is passed as the runner's `cwd=`
    (WP-04's extension to the contract), which re-validates it against the mount."""
    if "cwd" not in params:
        return None
    req = params["cwd"]
    if not isinstance(req, str) or not req.strip() or "\x00" in req:
        raise ToolError("sandbox_test_run refused: cwd must be a non-empty relative path")
    norm = req.replace("\\", "/")
    if (os.path.isabs(req) or norm.startswith(("/", "~")) or ":" in norm
            or ".." in norm.split("/")):
        raise ToolError("sandbox_test_run refused: cwd must be a relative path inside the task "
                        "worktree (no absolute path, drive, '~' or '..')")
    full = contained(root, req, "cwd")
    if not os.path.isdir(full):
        raise ToolError("sandbox_test_run refused: cwd is not a directory in the task worktree")
    rel = os.path.relpath(full, root).replace(os.sep, "/")
    return None if rel == "." else rel


def _accepts_cwd(run: Any) -> bool:
    try:
        ps = inspect.signature(run).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(p.kind is p.VAR_KEYWORD or (p.name == "cwd" and p.kind is not p.POSITIONAL_ONLY)
               for p in ps)

def _timeout(params: dict) -> float:
    t = params.get("timeout", DEFAULT_TIMEOUT)
    if isinstance(t, bool) or not isinstance(t, (int, float)) or not 0 < t <= MAX_TIMEOUT:
        raise ToolError(f"timeout must be a number in (0, {int(MAX_TIMEOUT)}]")
    return float(t)


def _text(v: Any) -> str:
    return v[-OUTPUT_CAP:] if isinstance(v, str) else ""


def run_sandboxed_test(params: dict) -> dict:
    if not isinstance(params, dict):
        raise ToolError("params must be a dict")
    extra = sorted(str(k) for k in set(params) - _ALLOWED_PARAMS)
    if extra:
        # e.g. `network`, `env`, `runner`, `workspace`, `task_id`: nothing about the sandbox or
        # its mount is step-controlled
        raise ToolError(f"sandbox_test_run refused: unsupported params {extra}")
    try:
        argv = validate_argv(params.get("argv"))
    except NotASandboxedTestRun as exc:
        raise ToolError(f"sandbox_test_run refused: {exc}") from None
    timeout = _timeout(params)
    binding = _binding()
    runner = _resolve_runner()
    step = {"action": SANDBOXED_TEST_ACTION, "args": {"argv": argv}}
    if runner is None or not is_sandboxed_test_run(step, runner):
        raise ToolError("sandbox_test_run refused: no sandbox runner is available "
                        "(jarvis_platform.sandbox.get_runner() returned None or is not installed); "
                        "test commands never fall back to a host process. On the host this command "
                        "is terminal_admin (tier 3, human approval)")
    _require_rootless(runner)
    workdir = _task_workdir(binding)
    cwd = _cwd(params, workdir)
    extra_kw = {}
    if cwd is not None:
        if not _accepts_cwd(runner.run):
            raise ToolError("sandbox_test_run refused: this sandbox runner does not support cwd; "
                            "run from the task worktree root")
        extra_kw["cwd"] = cwd
    if _inflight is None:
        raise ToolError("sandbox_test_run refused: the in-flight sandbox tracker is unavailable; "
                        "nothing was run")
    try:
        # network is the literal False: no parameter, setting or step field can change it.
        # workdir (the mount) is always the bound task worktree; task_id is always the bound id.
        # JV-ARCH-601 W4-I (COUNCIL-fix1215-w11 item 3): counted per task in sandbox.inflight;
        # a timeout or exception leaves the task's container state unknown (repo tools refuse)
        with _inflight.track(binding.task_id) as tracked:
            res = runner.run(argv, workdir=workdir, timeout_s=timeout, network=False, env=None,
                             task_id=binding.task_id, **extra_kw)
            tracked.done(res)
    except Exception as exc:
        names = {c.__name__ for c in type(exc).__mro__}
        if names & _NOTHING_RAN:
            # The sandbox refused the request or could not start: nothing ran. Final (ToolError
            # is non-retriable): re-planning around it is pointless.
            raise ToolError("sandbox_test_run refused: the sandbox did not start the run "
                            f"({type(exc).__name__})") from None
        # Any other exception may have been raised mid-run: the outcome is unknown. `final` ->
        # ToolOutcomeUnknown at the dispatch boundary (never retried or re-planned).
        return {"ok": False, "final": True, "sandboxed": None, "network": False,
                "error": f"sandbox runner error, outcome unknown: {type(exc).__name__}"}
    if not is_sandboxed_test_run(step, res):
        # The runner did not attest sandboxed execution. Whatever ran is not trusted and must not
        # be retried or re-planned around (`final` -> ToolOutcomeUnknown at the dispatch boundary).
        return {"ok": False, "final": True, "sandboxed": False, "network": False,
                "error": "sandbox runner did not attest sandboxed execution; result discarded"}
    rc = getattr(res, "returncode", None)
    timed_out = getattr(res, "timed_out", None) is True
    ok = getattr(res, "ok", None) is True and rc == 0 and not timed_out
    label = getattr(res, "label", "")
    return {"ok": ok, "returncode": rc if isinstance(rc, int) and not isinstance(rc, bool) else None,
            "stdout": _text(getattr(res, "stdout", "")), "stderr": _text(getattr(res, "stderr", "")),
            "timed_out": timed_out, "sandboxed": True, "network": False,
            "label": label if isinstance(label, str) else ""}

TOOLS = [
    {"action": SANDBOXED_TEST_ACTION, "tier": SANDBOXED_TEST_TIER, "scopes": [SANDBOXED_TEST_SCOPE],
     "run": run_sandboxed_test,
     "description": "Run an allowlisted test command (python -m pytest, pytest, npm test, "
                    "npm run test, go test, cargo test) inside the no-network container sandbox "
                    "in the bound task worktree (optional `cwd`: a relative directory inside it). Refuses "
                    "when no sandbox is available or no task worktree is bound; never runs on "
                    "the host (owner Decision 41)."},
]
