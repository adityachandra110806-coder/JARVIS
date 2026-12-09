"""Shared helpers for tool modules (no side effects at import)."""
from __future__ import annotations

import os
import subprocess
import tempfile
from typing import Any, Dict, List, Optional


class ToolError(RuntimeError):
    pass


def need(params: Any, key: str, typ: type = str):
    if not isinstance(params, dict):
        raise ToolError("params must be a dict")
    v = params.get(key)
    if not isinstance(v, typ) or (typ is str and not v.strip()):
        raise ToolError(f"param {key!r} required ({typ.__name__})")
    return v


def workspace(params: Optional[dict] = None) -> str:
    base = (params or {}).get("workspace") or os.environ.get("JARVIS_WORKSPACE") \
        or os.path.join(tempfile.gettempdir(), "jarvis_ws")
    os.makedirs(base, exist_ok=True)
    return os.path.realpath(base)


def confine(root: str, path: str) -> str:
    """Resolve path under root; refuse escape (component-aware)."""
    root = os.path.realpath(root)
    full = os.path.realpath(os.path.join(root, path))
    if os.path.commonpath([root, full]) != root:
        raise ToolError(f"path escapes workspace: {path!r}")
    return full


def run_cmd(argv: List[str], cwd: Optional[str] = None, timeout: float = 30.0,
            runner=None) -> Dict[str, Any]:
    """subprocess without a shell, with timeout. `runner` is injectable for tests."""
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
        raise ToolError("argv must be a non-empty list of strings")
    run = runner or subprocess.run
    try:
        p = run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout, shell=False)
    except subprocess.TimeoutExpired:
        return {"ok": False, "returncode": None, "stdout": "", "stderr": "timeout",
                "timed_out": True}
    return {"ok": p.returncode == 0, "returncode": p.returncode,
            "stdout": (p.stdout or "")[-8000:], "stderr": (p.stderr or "")[-8000:],
            "timed_out": False}
