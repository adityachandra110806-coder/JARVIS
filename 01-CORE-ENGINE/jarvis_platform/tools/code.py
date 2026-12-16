"""code: write / run / read-error / fix loop in a private per-run directory.

CONTAINMENT: best-effort, NOT a security sandbox (not a full sandbox). Each run gets a private
directory inside the workspace root (<root>/.jarvis_runs/jarvis_code_*; also HOME/TMP), a minimal
environment (no inherited secrets), `python -I`, a timeout, an output cap, OS resource limits on
the whole child tree (Windows Job Object: memory, active processes, CPU time, kill-on-close;
POSIX rlimits: AS, CPU, NPROC, FSIZE, NOFILE) applied FAIL CLOSED, and a child-side audit-hook
policy (tools/_containment_boot.py): network refused at the Python level (no socket objects), no
reads outside the workspace or of other runs' private dirs, no writes outside the private dir, no
process start, no ctypes, no unmarshalling of hand-made bytecode. NOT blocked: os.stat-style
probing of any path (no audit event). The audit hook is defence-in-depth, NOT a boundary: code in
the same process can bypass it (CPython bugs, memory corruption, native code); real isolation
(OS level) is a named resource gap.

COUNCIL-fix1215-w2 item 1 (owner Decision 71): the host path above runs ONLY behind the
default-off trusted opt-in `_common.configure_host_containment(True)` (tests, the simulator). In
production code_run / code_fix_loop run in the container sandbox when a registered task workspace
applies, and are otherwise REFUSED (no registered workspace, or no usable engine): untrusted code
runs only in the sandbox.
"""
from __future__ import annotations

import ast
import os
import shutil
from typing import Callable, Optional

from ._common import ToolError, contained_python, isolated_env, need, run_cmd, run_dir

_fixer: Optional[Callable] = None  # fixer(source, error_text) -> new source
_runner = None  # injectable subprocess.run
_containment = True  # trusted wiring only (configure); never read from a step
MAX_ITERS = 5


def configure(fixer: Optional[Callable] = None, runner=None, containment: bool = True) -> None:
    """containment=False disables the OS limits and child policy: trusted wiring code only."""
    global _fixer, _runner, _containment
    _fixer, _runner, _containment = fixer, runner, containment is not False


def _exec(src: str, timeout: float) -> dict:
    d = run_dir("jarvis_code_")
    try:
        p = os.path.join(d, "main.py")
        with open(p, "w", encoding="utf-8") as f:
            f.write(src)
        return run_cmd(contained_python([p], d, containment=_containment), cwd=d, timeout=timeout,
                       runner=_runner, env=isolated_env(d), isolate=True, containment=_containment,
                       sandbox_argv=["python", "-I", p])   # WP-04: container form of the same run
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _timeout(params: dict) -> float:
    t = params.get("timeout", 10)
    if isinstance(t, bool) or not isinstance(t, (int, float)) or not 0 < t <= 60:
        raise ToolError("timeout must be in (0, 60]")
    return float(t)


def write(params: dict) -> dict:
    src = need(params, "source")
    try:
        ast.parse(src, "<code_write>")  # syntax check only: parse to an AST, no code object, never executes
    except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
        raise ToolError(f"source does not parse: {type(exc).__name__}") from None
    return {"ok": True, "bytes": len(src)}


def run(params: dict) -> dict:
    return _exec(need(params, "source"), _timeout(params))


def loop(params: dict) -> dict:
    src, t = need(params, "source"), _timeout(params)
    iters = params.get("max_iterations", 3)
    if isinstance(iters, bool) or not isinstance(iters, int) or iters < 1:
        raise ToolError("max_iterations must be an integer >= 1")
    iters = min(iters, MAX_ITERS)
    history = []
    for i in range(1, iters + 1):
        r = _exec(src, t)
        history.append({"iteration": i, "returncode": r["returncode"], "stderr": r["stderr"][-500:]})
        if r["ok"]:
            return {"ok": True, "source": src, "result": r, "history": history,
                    "containment": r.get("containment")}
        if _fixer is None or i == iters:
            break
        src = _fixer(src, r["stderr"])
    return {"ok": False, "source": src, "history": history, "containment": r.get("containment"),
            "result": r}


TOOLS = [
    {"action": "code_write", "tier": 1, "scopes": ["code.check"], "run": write,
     "description": "Syntax-check source without running it."},
    {"action": "code_run", "tier": 3, "scopes": ["proc.spawn"], "run": run,
     "description": "Run Python source. Production: only in the container sandbox of a "
                    "registered task workspace, otherwise refused. Under the trusted test "
                    "opt-in only: a private run dir with resource limits; network and "
                    "reads outside the workspace refused at the Python level only (bypassable: "
                    "native extensions do I/O without audit events, so only allowlisted stdlib "
                    "extensions load; containment: best-effort, NOT a security sandbox)."},
    {"action": "code_fix_loop", "tier": 3, "scopes": ["proc.spawn"], "run": loop,
     "description": "Run, read the error, fix, retry (bounded); same rule as code_run: only in "
                    "the container sandbox of a registered task workspace, otherwise refused "
                    "(the host path is best-effort, NOT a security sandbox, and test-only)."},
]
