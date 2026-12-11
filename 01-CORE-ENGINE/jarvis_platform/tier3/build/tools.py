"""Build tools (new tool specs; not auto-discovered by ToolDispatcher, see build_dispatcher).

app_write_files: write LLM-authored files into an app dir that app_scaffold created.
TIER 2 (it writes model-authored content to disk; it was tier 1 before P7 -- decision pending
with the owner). Relative .py/.md/.txt/.json paths only, and path-contained under ONE
configured workspace root using the shared `security.path_containment` primitive (resolve +
is_within, component-aware, extended-prefix aware). A model/step-supplied `workspace` argument
can only narrow to a directory INSIDE the configured root; it can never widen it. Symlinks that
resolve outside the root (the app dir, an intermediate directory, or the target file itself),
`..` traversal and absolute paths are refused.

app_test_bound / deploy_local_bound (TIER 3): the build flow's test and deploy steps. Each takes a
required `content_sha256` argument -- the SHA-256 of the whole app tree (tree_digest) -- so the
digest is part of the step args the kernel shows to, and binds to, the human approval. The tool
recomputes the digest immediately before it runs and refuses if the tree changed after approval.
The plain `app_test` / `deploy_local` tools (jarvis_platform/tools) are unchanged and unbound.
"""
from __future__ import annotations

import hashlib
import os
import re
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
    return {"ok": True, "dir": root, "files": written, "content_sha256": tree_digest(root)}


_SHA256 = re.compile(r"\A[0-9a-f]{64}\Z")


def tree_digest(root: str) -> str:
    """SHA-256 over every file in the tree: sorted relative path, size and bytes. Nothing is
    excluded (a stray .pyc would be executed or deployed too). A tree containing a symlink, or
    anything that is not a regular file or directory, is refused: its content could change
    without the digest changing."""
    if not os.path.isdir(root) or os.path.islink(root):
        raise ToolError("app dir missing or not a plain directory")
    entries: List[str] = []
    for cur, dirs, files in os.walk(root, followlinks=False):
        for n in dirs:
            if os.path.islink(os.path.join(cur, n)):
                raise ToolError("app tree contains a symlink: refused")
        for n in files:
            full = os.path.join(cur, n)
            if os.path.islink(full) or not os.path.isfile(full):
                raise ToolError("app tree contains a symlink or special file: refused")
            entries.append(os.path.relpath(full, root).replace(os.sep, "/"))
        if not dirs and not files and cur != root:
            entries.append(os.path.relpath(cur, root).replace(os.sep, "/") + "/")
    h = hashlib.sha256()
    for rel in sorted(entries):
        h.update(rel.encode("utf-8", "surrogatepass") + b"\0")
        if rel.endswith("/"):
            continue
        with open(os.path.join(root, *rel.split("/")), "rb") as fh:
            data = fh.read()
        h.update(str(len(data)).encode() + b"\0" + data)
    return h.hexdigest()


def _app_dir(params: dict, key: str) -> str:
    name = need(params, key)
    if not NAME_RE.match(name):
        raise ToolError(f"{key}: lowercase letters, digits, underscore")
    return _common.confine(_common.workspace(params), name)


def _verify(params: dict, key: str) -> None:
    """Refuse unless the app tree still has exactly the approved digest. Fail closed on a
    missing or malformed digest and on any error while reading the tree."""
    want = params.get("content_sha256") if isinstance(params, dict) else None
    if not isinstance(want, str) or not _SHA256.match(want):
        raise ToolError("content_sha256 (full sha256 hex of the app tree) is required")
    try:
        have = tree_digest(_app_dir(params, key))
    except OSError as exc:
        raise ToolError(f"app tree unreadable: {type(exc).__name__}") from None
    if have != want:
        raise ToolError("app content changed after approval: approved "
                        f"{want[:16]}, on disk {have[:16]}; refused")


def test_bound(params: dict) -> dict:
    """app_test, but only on the exact tree whose digest was approved."""
    from jarvis_platform.tools import app_builder
    _verify(params, "name")
    rest = {k: v for k, v in params.items() if k != "content_sha256"}
    out = app_builder.test(rest)
    _verify(params, "name")   # the tree must also be unchanged once the scratch copy was taken
    return out


def deploy_bound(params: dict) -> dict:
    """deploy_local, but only of the exact tree whose digest was approved; the deployed copy
    is checked against the same digest afterwards."""
    from jarvis_platform.tools import deploy
    _verify(params, "source_dir")
    want = params["content_sha256"]
    dest_before = _common.contained(_common.workspace_root(), need(params, "dest_dir"), "dest_dir")
    fresh = not os.path.exists(dest_before)
    out = deploy.local({k: v for k, v in params.items() if k != "content_sha256"})
    if fresh and isinstance(out, dict) and out.get("ok"):
        if tree_digest(out["dest"]) != want:
            return {"ok": False, "dest": out["dest"],
                    "error": "deployed content does not match the approved digest"}
    if isinstance(out, dict):
        out = {**out, "content_sha256": want}
    return out


test_bound.__test__ = False  # not a pytest test

TOOLS = [
    {"action": "app_write_files", "tier": 2, "scopes": ["fs.workspace.write"], "run": write_files,
     "description": "Write generated source files into a scaffolded workspace app."},
    {"action": "app_test_bound", "tier": 3, "scopes": ["proc.spawn"], "run": test_bound,
     "description": "Run the app's tests only if the app tree matches the approved content_sha256."},
    {"action": "deploy_local_bound", "tier": 3, "scopes": ["deploy.local"], "run": deploy_bound,
     "description": "Publish the app dir only if it matches the approved content_sha256."},
]


def build_dispatcher() -> ToolDispatcher:
    """The production ToolDispatcher plus the build tools."""
    return ToolDispatcher(specs=discover_tools() + TOOLS, principal=daemon_principal())
