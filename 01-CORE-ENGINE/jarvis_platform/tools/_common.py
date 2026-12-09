"""Shared helpers for tool modules (no side effects at import)."""
from __future__ import annotations

import os
import subprocess
import sys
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


# ---- workspace containment (owner decision 2026-12-09) ----
# Every file/app tool is confined to ONE configured workspace root: configure_workspace_root(),
# else JARVIS_WORKSPACE. With neither set the tools REFUSE (fail closed): there is no shared-temp
# default any more (a world-writable /tmp/jarvis_ws could be pre-created or symlinked by another
# local user). A step-supplied `workspace` (or any path param) may
# only name a location INSIDE that root; it can never widen it. Containment uses the shared kernel
# primitive `security.path_containment` (realpath + component-aware is_within), so `..` traversal,
# absolute paths outside the root and symlinks resolving outside the root are all refused.
_WS_ROOT: Optional[str] = None


def configure_workspace_root(root: Optional[str] = None) -> None:
    """Pin the single workspace root (None = JARVIS_WORKSPACE env; neither set = tools refuse)."""
    global _WS_ROOT
    _WS_ROOT = root


def workspace_root() -> str:
    from security import path_containment as pc
    base = _WS_ROOT or os.environ.get("JARVIS_WORKSPACE")
    if not isinstance(base, str) or not base.strip():
        raise ToolError("no workspace configured (JARVIS_WORKSPACE is unset): refused")
    os.makedirs(base, exist_ok=True)
    return pc.resolve(base)


def contained(root: str, path: str, what: str = "path") -> str:
    """Resolve `path` (relative paths join onto `root`) and refuse anything outside `root`."""
    from security import path_containment as pc
    if not isinstance(path, str) or not path.strip() or "\x00" in path:
        raise ToolError(f"{what} must be a non-empty string")
    root = pc.resolve(root)
    full = pc.resolve(path, root)
    if not pc.is_within(full, root):
        raise ToolError(f"{what} escapes the workspace root: {path!r} refused")
    return full


def workspace(params: Optional[dict] = None) -> str:
    """The configured workspace root, or a step-named directory INSIDE it (never outside)."""
    root = workspace_root()
    req = (params or {}).get("workspace")
    if req in (None, ""):
        return root
    full = contained(root, req, "workspace")
    os.makedirs(full, exist_ok=True)
    return contained(root, full, "workspace")   # re-check after creation


def check_tree(d: str, what: str = "dir") -> None:
    """Refuse a directory tree containing any entry (file, dir or symlink) that resolves outside the
    configured workspace root -- used before copying/serving a tree, since copytree follows links."""
    from security import path_containment as pc
    root = workspace_root()
    for cur, dirs, files in os.walk(d):
        for n in dirs + files:
            p = os.path.join(cur, n)
            if not pc.is_within(pc.resolve(p), root):
                raise ToolError(f"{what} contains an entry resolving outside the workspace root: "
                                f"{os.path.relpath(p, d)!r} refused")


def confine(root: str, path: str) -> str:
    """Resolve path under root; refuse escape (component-aware, symlink-aware). Kept for callers;
    additionally re-checks that the result lies inside the configured workspace root."""
    full = contained(root, path, "path")
    from security import path_containment as pc
    if not pc.is_within(full, workspace_root()):
        raise ToolError(f"path escapes the workspace root: {path!r} refused")
    return full


# ---- best-effort isolation for model-authored code (code_run / code_fix_loop / app_test) ----
# NOT A FULL SANDBOX. This reduces accident blast radius only: it does not stop a hostile program
# from opening sockets, reading files the daemon user can read, or (on Windows) using unlimited
# CPU/memory. Real containment (namespaces/seccomp/containers) is not built. The tier-3 approval
# gate remains the real control.
CPU_SECONDS = 20
ADDRESS_SPACE = 512 * 1024 * 1024
FILE_SIZE = 8 * 1024 * 1024
MAX_PROCS = 32
MAX_OPEN_FILES = 64
OUTPUT_CAP = 8000


def isolated_env(home: str) -> Dict[str, str]:
    """Minimal environment: no inherited secrets/tokens, HOME/TMP pinned to the scratch dir,
    proxy vars pointed at a dead local port (best-effort 'no network env'; sockets are NOT blocked)."""
    env = {"PATH": os.path.dirname(os.path.abspath(sys.executable)), "HOME": home, "USERPROFILE": home,
           "TMPDIR": home, "TEMP": home, "TMP": home, "PYTHONDONTWRITEBYTECODE": "1",
           "PYTHONNOUSERSITE": "1", "LANG": "C.UTF-8",
           "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9",
           "ALL_PROXY": "http://127.0.0.1:9", "NO_PROXY": ""}
    for k in ("SYSTEMROOT", "SYSTEMDRIVE", "COMSPEC"):   # Windows needs these to start python
        if os.environ.get(k):
            env[k] = os.environ[k]
    return env


def posix_limits() -> Optional[Any]:
    """preexec_fn applying resource limits on POSIX; None on Windows (no equivalent used)."""
    if os.name != "posix":
        return None
    import resource

    def apply() -> None:
        for res, val in ((resource.RLIMIT_CPU, CPU_SECONDS), (resource.RLIMIT_AS, ADDRESS_SPACE),
                         (resource.RLIMIT_FSIZE, FILE_SIZE), (resource.RLIMIT_NOFILE, MAX_OPEN_FILES),
                         (getattr(resource, "RLIMIT_NPROC", None), MAX_PROCS)):
            if res is None:
                continue
            try:
                resource.setrlimit(res, (val, val))
            except (ValueError, OSError):
                pass
        os.setsid()
    return apply


def scratch_dir(prefix: str = "jarvis_iso_") -> str:
    return tempfile.mkdtemp(prefix=prefix)


def run_cmd(argv: List[str], cwd: Optional[str] = None, timeout: float = 30.0,
            runner=None, env: Optional[Dict[str, str]] = None, isolate: bool = False) -> Dict[str, Any]:
    """subprocess without a shell, with timeout. `runner` is injectable for tests.
    isolate=True: minimal `env` is required and POSIX resource limits are applied (real runs only).
    Output is truncated to OUTPUT_CAP chars per stream (the pipe itself is not capped)."""
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
        raise ToolError("argv must be a non-empty list of strings")
    run = runner or subprocess.run
    kw: Dict[str, Any] = dict(cwd=cwd, capture_output=True, text=True, timeout=timeout, shell=False)
    if env is not None:
        kw["env"] = env
    if isolate and runner is None:
        pre = posix_limits()
        if pre is not None:
            kw["preexec_fn"] = pre
        kw["errors"] = "replace"
    try:
        p = run(argv, **kw)
    except subprocess.TimeoutExpired:
        return {"ok": False, "returncode": None, "stdout": "", "stderr": "timeout",
                "timed_out": True}
    return {"ok": p.returncode == 0, "returncode": p.returncode,
            "stdout": (p.stdout or "")[-OUTPUT_CAP:], "stderr": (p.stderr or "")[-OUTPUT_CAP:],
            "timed_out": False}