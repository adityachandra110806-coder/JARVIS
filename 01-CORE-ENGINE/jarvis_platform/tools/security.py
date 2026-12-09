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
from typing import List, Optional

from security import path_containment as pc

from ._common import ToolError, need

_ROOTS: Optional[List[str]] = None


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
    from capabilities.security_assistant import scan_for_hardcoded_secrets
    found = scan_for_hardcoded_secrets(target)
    return {"ok": True, "count": len(found),
            "findings": [{"path": f.path, "line": f.line, "kind": f.kind} for f in found[:200]]}


TOOLS = [{"action": "security_scan", "tier": 1, "scopes": ["fs.read", "security.scan"], "run": run,
          "description": "Static secret scan of a path inside a configured authorized root (excerpts withheld)."}]
