"""security: static scan of a path under an authorized root only. Never touches networks.

Authorized roots come from CONFIG ONLY: `configure(authorized_roots=[...])`, else the
`JARVIS_SECURITY_AUTHORIZED` env var (os.pathsep-separated). A step can never supply or widen them:
a step-supplied `authorized_roots` param is refused, and the step's `path` may only name a location
inside a configured root (relative paths resolve against the first configured root). Containment
uses the shared kernel primitive `security.path_containment` (realpath + component-aware is_within),
so traversal and symlinks resolving outside every root are refused.
"""
from __future__ import annotations

import os
import re
from typing import List, Optional

from security import path_containment as pc

from ._common import ToolError, need

_ROOTS: Optional[List[str]] = None
_SCAN_SUFFIXES = (".py", ".env", ".yaml", ".yml", ".json", ".md", ".txt", ".toml", ".ini", ".cfg", ".sh")


def configure(authorized_roots: Optional[List[str]] = None) -> None:
    """Pin the authorized scan roots (None = JARVIS_SECURITY_AUTHORIZED env)."""
    global _ROOTS
    _ROOTS = list(authorized_roots) if authorized_roots is not None else None


def authorized_roots(params: Optional[dict] = None) -> list:
    """Configured roots only. `params` is accepted for backward compatibility but a step-supplied
    `authorized_roots` is refused rather than honoured."""
    if params and "authorized_roots" in params:
        raise ToolError("authorized_roots comes from configuration only; step-supplied roots refused")
    roots = _ROOTS
    if roots is None:
        env = os.environ.get("JARVIS_SECURITY_AUTHORIZED", "")
        roots = [r for r in env.split(os.pathsep) if r]
    return [pc.resolve(r) for r in roots if isinstance(r, str) and r.strip()]


def run(params: dict) -> dict:
    roots = authorized_roots(params)
    req = need(params, "path")
    if not roots:
        raise ToolError("no authorized scan root configured: refused")
    target = pc.resolve(req, roots[0])
    if not any(pc.is_within(target, r) for r in roots):
        raise ToolError("target is not inside an authorized scan root: refused")
    if not os.path.exists(target):
        raise ToolError("target does not exist")
    if os.path.isdir(target):   # a symlinked file inside the tree must not pull outside content in
        for cur, dirs, files in os.walk(target):
            for n in dirs + files:
                p = pc.resolve(os.path.join(cur, n))
                if not any(pc.is_within(p, r) for r in roots):
                    raise ToolError("target tree contains an entry resolving outside the authorized roots: refused")
    found = scan(target)
    return {"ok": True, "count": len(found), "findings": found[:200]}


# Extra patterns on top of capabilities.security_assistant's (that module is reused, not edited):
#  * its generic pattern needs a word boundary before `token`/`secret`/..., so `GITHUB_TOKEN="..."`
#    or `DB_PASSWORD = '...'` (keyword after an underscore) was missed;
#  * well-known token shapes are reported wherever they appear.
_EXTRA_PATTERNS = [
    ("generic_assigned_secret", re.compile(
        r"(?i)[A-Za-z0-9_\-]*(?:api[_-]?key|secret|password|passwd|token)[A-Za-z0-9_\-]*['\"]?\s*[:=]\s*"
        r"['\"][^'\"\s]{12,}['\"]")),
    ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")),
]
_MAX_FILE_BYTES = 5 * 1024 * 1024


def _scan_file(full: str, shown: str, patterns, out: list) -> None:
    try:
        if os.path.getsize(full) > _MAX_FILE_BYTES:
            return
        with open(full, "r", encoding="utf-8", errors="ignore") as f:
            for lineno, line in enumerate(f, start=1):
                kinds = []
                for kind, pattern in patterns:
                    if kind not in kinds and pattern.search(line):
                        kinds.append(kind)
                out.extend({"path": shown, "line": lineno, "kind": k} for k in kinds)
    except OSError:
        return


def scan(target: str) -> list:
    """Secret findings ({path, line, kind}; excerpts withheld) for a directory tree OR a single file.
    A single file is scanned whatever its extension (os.walk on a file yields nothing, which used to
    report a secret-bearing file as clean)."""
    from capabilities import security_assistant as sa
    patterns = list(sa._SECRET_PATTERNS) + _EXTRA_PATTERNS
    out: list = []
    if os.path.isfile(target):
        _scan_file(target, os.path.basename(target), patterns, out)
        return out
    for dirpath, dirnames, filenames in os.walk(target):
        dirnames[:] = [d for d in dirnames
                       if not d.startswith(sa._SKIP_DIR_PREFIXES) and d not in sa._SKIP_DIR_NAMES
                       and not d.startswith(".pytest_tmp")]
        for name in sorted(filenames):
            if name.endswith(_SCAN_SUFFIXES):
                full = os.path.join(dirpath, name)
                _scan_file(full, os.path.relpath(full, target), patterns, out)
    return out


TOOLS = [{"action": "security_scan", "tier": 1, "scopes": ["fs.read", "security.scan"], "run": run,
          "description": "Static secret scan of a path inside a configured authorized root (excerpts withheld)."}]
