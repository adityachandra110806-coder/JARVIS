"""security: static scan of a path under an authorized root only. Never touches networks."""
from __future__ import annotations

import os

from ._common import ToolError, need


def authorized_roots(params: dict) -> list:
    roots = params.get("authorized_roots")
    if roots is None:
        env = os.environ.get("JARVIS_SECURITY_AUTHORIZED", "")
        roots = [r for r in env.split(os.pathsep) if r]
    return [os.path.realpath(r) for r in roots]


def run(params: dict) -> dict:
    target = os.path.realpath(need(params, "path"))
    roots = authorized_roots(params)
    if not any(os.path.commonpath([r, target]) == r for r in roots if os.path.splitdrive(r)[0] == os.path.splitdrive(target)[0]):
        raise ToolError("target is not an authorized scan root: refused")
    if not os.path.exists(target):
        raise ToolError("target does not exist")
    from capabilities.security_assistant import scan_for_hardcoded_secrets
    found = scan_for_hardcoded_secrets(target)
    return {"ok": True, "count": len(found),
            "findings": [{"path": f.path, "line": f.line, "kind": f.kind} for f in found[:200]]}


TOOLS = [{"action": "security_scan", "tier": 1, "scopes": ["fs.read", "security.scan"], "run": run,
          "description": "Static secret scan of an authorized path (excerpts withheld)."}]
