"""code: write / run / read-error / fix loop in a scratch temp dir.

BEST-EFFORT ISOLATION, NOT A FULL SANDBOX: separate temp dir (also HOME/TMP), minimal environment
(no inherited secrets), proxy vars pointed at a dead port, `python -I`, timeout, output cap, and
POSIX resource limits (CPU, memory, file size, processes, open files; setsid). It does NOT block
sockets or reads of other files the daemon user can read, and Windows gets no resource limits.
The tier-3 approval gate is the real control; real containment is not built.
"""
from __future__ import annotations

import ast
import os
import shutil
import sys
import tempfile
from typing import Callable, Optional

from ._common import ToolError, isolated_env, need, run_cmd

_fixer: Optional[Callable] = None  # fixer(source, error_text) -> new source
_runner = None  # injectable subprocess.run
MAX_ITERS = 5


def configure(fixer: Optional[Callable] = None, runner=None) -> None:
    global _fixer, _runner
    _fixer, _runner = fixer, runner


def _exec(src: str, timeout: float) -> dict:
    d = tempfile.mkdtemp(prefix="jarvis_code_")
    try:
        p = os.path.join(d, "main.py")
        with open(p, "w", encoding="utf-8") as f:
            f.write(src)
        return run_cmd([sys.executable, "-I", p], cwd=d, timeout=timeout, runner=_runner,
                       env=isolated_env(d), isolate=True)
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
            return {"ok": True, "source": src, "result": r, "history": history}
        if _fixer is None or i == iters:
            break
        src = _fixer(src, r["stderr"])
    return {"ok": False, "source": src, "history": history}


TOOLS = [
    {"action": "code_write", "tier": 1, "scopes": ["code.check"], "run": write,
     "description": "Syntax-check source without running it."},
    {"action": "code_run", "tier": 3, "scopes": ["proc.spawn"], "run": run,
     "description": "Run Python source in a scratch dir, minimal env, limits (best-effort; not a full sandbox)."},
    {"action": "code_fix_loop", "tier": 3, "scopes": ["proc.spawn"], "run": loop,
     "description": "Run, read the error, fix, retry (bounded)."},
]
