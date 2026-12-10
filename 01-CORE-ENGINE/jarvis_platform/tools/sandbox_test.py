"""sandbox_test_run: allowlisted test commands, ONLY inside the no-network container sandbox.

Roadmap WP-09, AUD-1211-013, owner Decisions 39 and 41 (policy text:
jarvis_platform/permissions/sandboxed_test_run.py).

What this tool does, and the only thing it can do:
  1. re-validates the step's argv against SANDBOXED_TEST_COMMANDS (the step is planner-controlled);
  2. asks `jarvis_platform.sandbox.get_runner()` (WP-04) for the sandbox runner;
  3. if there is none (no docker/podman, or WP-04 not present): REFUSES. There is no host
     fallback: this module does not import subprocess and never calls `_common.run_cmd`;
  4. runs the argv through `runner.run(..., network=False)` with workdir = the task worktree;
  5. requires the result to attest `sandboxed is True`.

Because of 3-5 the action is registered at tier 1 (unattended at APPROVE_TO_ACT and above; blocked
at OBSERVE / PROPOSE by the kernel). `terminal_admin` (`python -m pytest` on the host) is not
changed: tier 3, DENIED without an approver.

Label: the container is "sandbox-enforced (tested config)" (WP-04). The argv/path checks here are
best-effort, not a boundary. Tests run arbitrary workspace code; the container is the control.
"""
from __future__ import annotations

import importlib
from typing import Any, Optional

from jarvis_platform.permissions.sandboxed_test_run import (
    NotASandboxedTestRun, SANDBOXED_TEST_ACTION, SANDBOXED_TEST_SCOPE, SANDBOXED_TEST_TIER,
    validate_argv)

from ._common import ToolError, contained, workspace

SANDBOX_MODULE = "jarvis_platform.sandbox"
DEFAULT_TIMEOUT = 600.0
MAX_TIMEOUT = 3600.0
OUTPUT_CAP = 8000
_ALLOWED_PARAMS = frozenset({"argv", "timeout", "workspace"})

# Trusted wiring only (bind_task); never read from a step.
_TASK_WORKDIR: Optional[str] = None
_TASK_ID: Optional[str] = None


def bind_task(workdir: Optional[str] = None, task_id: Optional[str] = None) -> None:
    """Trusted wiring code only: pin the current task's worktree (WP-03 TaskWorkspace.path) and its
    task id. With no binding the tool uses the configured workspace root (`_common.workspace`,
    whose resolution WP-03 owns). A step can only narrow inside either, never widen."""
    global _TASK_WORKDIR, _TASK_ID
    if workdir is not None and (not isinstance(workdir, str) or not workdir.strip()):
        raise ToolError("bind_task: workdir must be a non-empty string or None")
    if task_id is not None and (not isinstance(task_id, str) or not task_id.strip()):
        raise ToolError("bind_task: task_id must be a non-empty string or None")
    _TASK_WORKDIR, _TASK_ID = workdir, task_id


def _resolve_runner() -> Any:
    """`jarvis_platform.sandbox.get_runner()`, or None. Fail closed: a missing module, a missing
    function, an exception or an object without a callable `run` all mean "no sandbox"."""
    try:
        mod = importlib.import_module(SANDBOX_MODULE)
    except ImportError:
        return None
    get = getattr(mod, "get_runner", None)
    if not callable(get):
        return None
    try:
        runner = get()
    except Exception:
        return None
    return runner if callable(getattr(runner, "run", None)) else None


def _task_workdir(params: dict) -> str:
    if _TASK_WORKDIR is None:
        return workspace(params)
    import os
    from security import path_containment as pc
    root = pc.resolve(_TASK_WORKDIR)
    if not os.path.isdir(root):
        raise ToolError("sandbox_test_run refused: the bound task worktree does not exist")
    req = params.get("workspace")
    if req in (None, ""):
        return root
    full = contained(root, req, "workspace")
    if not os.path.isdir(full):
        raise ToolError("sandbox_test_run refused: workspace is not a directory in the task worktree")
    return full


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
        # e.g. `network`, `env`, `runner`: nothing about the sandbox is step-controlled
        raise ToolError(f"sandbox_test_run refused: unsupported params {extra}")
    try:
        argv = validate_argv(params.get("argv"))
    except NotASandboxedTestRun as exc:
        raise ToolError(f"sandbox_test_run refused: {exc}") from None
    timeout = _timeout(params)
    runner = _resolve_runner()
    if runner is None:
        raise ToolError("sandbox_test_run refused: no sandbox runner is available "
                        "(jarvis_platform.sandbox.get_runner() returned None or is not installed); "
                        "test commands never fall back to a host process. On the host this command "
                        "is terminal_admin (tier 3, human approval)")
    workdir = _task_workdir(params)
    try:
        # network is the literal False: no parameter, setting or step field can change it.
        res = runner.run(argv, workdir=workdir, timeout_s=timeout, network=False, env=None,
                         task_id=_TASK_ID)
    except Exception as exc:
        return {"ok": False, "error": f"sandbox runner error: {type(exc).__name__}",
                "sandboxed": None, "network": False}
    if getattr(res, "sandboxed", None) is not True:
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
                    "in the task worktree. Refuses when no sandbox is available; never runs on "
                    "the host (owner Decision 41)."},
]
