"""deploy: build and publish to a local dir or an SSH target (tier 3). No shell."""
from __future__ import annotations

import os
import re
import shutil

from security import path_containment as pc

from ._common import (CHILD_ENV_SSH, ToolError, check_tree, child_env, confine, contained, need, run_cmd,
                      workspace, workspace_root)

_runner = None
_HOST = re.compile(r"^[A-Za-z0-9._-]+@[A-Za-z0-9.-]+$")
_RPATH = re.compile(r"^/[A-Za-z0-9._/-]+$")


def configure(runner=None) -> None:
    global _runner
    _runner = runner


def local(params: dict) -> dict:
    """Copy a workspace dir to a destination that must ALSO lie inside the configured workspace
    root (owner decision 2026-12-09: file/app tools are confined to one workspace folder)."""
    ws = workspace(params)
    src = confine(ws, need(params, "source_dir"))
    if not os.path.isdir(src):
        raise ToolError("source_dir is not a directory")
    check_tree(src, "source_dir")
    dest = contained(workspace_root(), need(params, "dest_dir"), "dest_dir")
    if pc.is_within(dest, src) or pc.is_within(src, dest):
        raise ToolError("dest overlaps source")
    if os.path.isdir(dest):
        check_tree(dest, "dest_dir")   # pre-planted symlinks in dest must not redirect writes
    shutil.copytree(src, dest, dirs_exist_ok=True)
    n = sum(len(f) for _, _, f in os.walk(dest))
    return {"ok": True, "dest": dest, "files": n}


def ssh(params: dict) -> dict:
    src = confine(workspace(params), need(params, "source_dir"))
    if not os.path.isdir(src):
        raise ToolError("source_dir is not a directory")
    check_tree(src, "source_dir")   # scp -r follows symlinks
    target, rpath = need(params, "target"), need(params, "remote_path")
    # JV-SEC-506 (CWE-88): the WHOLE target and the WHOLE remote path must match (fullmatch: `$`
    # alone also accepts a trailing newline); a user or host part beginning with `-` is refused
    # (scp/ssh would read it as an option), and `--` ends option parsing before the operands.
    if (not _HOST.fullmatch(target) or not _RPATH.fullmatch(rpath) or ".." in rpath
            or target.startswith("-") or target.split("@", 1)[1].startswith("-")):
        raise ToolError("bad ssh target or remote path")
    argv = ["scp", "-r", "-o", "BatchMode=yes", "--", src + os.sep + ".", f"{target}:{rpath}"]
    # JV-SEC-210: scp gets the allowlisted env plus the SSH agent socket, never the API key
    return run_cmd(argv, timeout=float(min(params.get("timeout", 120), 600)), runner=_runner,
                   env=child_env(CHILD_ENV_SSH))


TOOLS = [
    {"action": "deploy_local", "tier": 3, "scopes": ["deploy.local"], "run": local,
     "description": "Publish a workspace dir to another directory inside the workspace root."},
    {"action": "deploy_ssh", "tier": 3, "scopes": ["deploy.ssh"], "run": ssh,
     "description": "Publish a workspace dir to user@host:/path via scp."},
]
