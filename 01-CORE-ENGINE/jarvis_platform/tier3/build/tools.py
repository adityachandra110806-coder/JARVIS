"""Build tools (new tool specs; not auto-discovered by ToolDispatcher, see build_dispatcher).

app_write_files: write LLM-authored files into an app dir that app_scaffold created.
Confined to the workspace, relative .py/.md/.txt/.json paths only. Tier 1, same as app_scaffold.
"""
from __future__ import annotations

import os
from typing import List

from jarvis_platform.tools._common import ToolError, confine, need, workspace
from jarvis_platform.tools.dispatcher import ToolDispatcher, discover_tools

from .spec import BuildError, safe_path, MAX_FILE_BYTES, MAX_FILES, NAME_RE


def write_files(params: dict) -> dict:
    name = need(params, "name")
    if not NAME_RE.match(name):
        raise ToolError("name: lowercase letters, digits, underscore")
    files = need(params, "files", list)
    if not 0 < len(files) <= MAX_FILES:
        raise ToolError("1..12 files")
    root = confine(workspace(params), name)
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
        full = confine(root, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        written.append(rel)
    return {"ok": True, "dir": root, "files": written}


TOOLS = [
    {"action": "app_write_files", "tier": 1, "scopes": ["fs.workspace.write"], "run": write_files,
     "description": "Write generated source files into a scaffolded workspace app."},
]


def build_dispatcher() -> ToolDispatcher:
    """The production ToolDispatcher plus the build tools."""
    return ToolDispatcher(specs=discover_tools() + TOOLS)
