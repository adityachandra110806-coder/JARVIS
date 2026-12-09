"""Build tools (new tool specs; not auto-discovered by ToolDispatcher, see build_dispatcher).

app_write_files: write LLM-authored files into an app dir that app_scaffold created.
TIER 2 (it writes model-authored content to disk; it was tier 1 before P7 -- decision pending
with the owner). Relative .py/.md/.txt/.json paths only, and path-contained under ONE
configured workspace root using the shared `security.path_containment` primitive (resolve +
is_within, component-aware, extended-prefix aware). A model/step-supplied `workspace` argument
can only narrow to a directory INSIDE the configured root; it can never widen it. Symlinks that
resolve outside the root (the app dir, an intermediate directory, or the target file itself),
`..` traversal and absolute paths are refused.
"""
from __future__ import annotations

import os
from typing import List, Optional

from security import path_containment as pc
from jarvis_platform.tools import _common
from jarvis_platform.tools._common import ToolError, need
from jarvis_platform.tools.dispatcher import ToolDispatcher, daemon_principal, discover_tools

from .spec import BuildError, safe_path, MAX_FILE_BYTES, MAX_FILES, NAME_RE


def configure(workspace_root: Optional[str] = None) -> None:
    """Pin the ONE workspace root shared by every file/app tool (None = JARVIS_WORKSPACE env,
    else a temp default). Delegates to `tools._common.configure_workspace_root`."""
    _common.configure_workspace_root(workspace_root)


def workspace_root() -> str:
    return _common.workspace_root()


def _contained(root: str, path: str, what: str) -> str:
    full = pc.resolve(path, root)
    if not pc.is_within(full, root):
        raise ToolError(f"{what} escapes the workspace root")
    return full


def write_files(params: dict) -> dict:
    name = need(params, "name")
    if not NAME_RE.match(name):
        raise ToolError("name: lowercase letters, digits, underscore")
    files = need(params, "files", list)
    if not 0 < len(files) <= MAX_FILES:
        raise ToolError("1..12 files")
    wroot = workspace_root()
    req = params.get("workspace")
    if req:
        if not isinstance(req, str):
            raise ToolError("workspace must be a string")
        wroot = _contained(wroot, req, "workspace")   # may only narrow inside the configured root
    root = _contained(wroot, name, "app dir")
    if not os.path.isdir(root):
        raise ToolError("app dir missing (scaffold first)")
    written: List[str] = []
    for f in files:
        try:
            rel = safe_path(f.get("path") if isinstance(f, dict) else None)
        except BuildError as exc:
            raise ToolError(str(exc)) from None
        content = f.get("content")
        if not isinstance(content, str) or len(content.encode()) > MAX_FILE_BYTES:
            raise ToolError(f"{rel}: content must be a string up to {MAX_FILE_BYTES} bytes")
        full = _contained(root, rel, f"{rel}")
        parent = os.path.dirname(full)
        if not pc.is_within(pc.resolve(parent), root):
            raise ToolError(f"{rel} escapes the app dir")
        os.makedirs(parent, exist_ok=True)
        with open(full, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        written.append(rel)
    return {"ok": True, "dir": root, "files": written}


TOOLS = [
    {"action": "app_write_files", "tier": 2, "scopes": ["fs.workspace.write"], "run": write_files,
     "description": "Write generated source files into a scaffolded workspace app."},
]


def build_dispatcher() -> ToolDispatcher:
    """The production ToolDispatcher plus the build tools."""
    return ToolDispatcher(specs=discover_tools() + TOOLS, principal=daemon_principal())
