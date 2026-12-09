"""deploy: build and publish to a local dir or an SSH target (tier 3). No shell."""
from __future__ import annotations

import os
import re
import shutil

from ._common import ToolError, confine, need, run_cmd, workspace

_runner = None
_HOST = re.compile(r"^[A-Za-z0-9._-]+@[A-Za-z0-9.-]+$")
_RPATH = re.compile(r"^/[A-Za-z0-9._/-]+$")


def configure(runner=None) -> None:
    global _runner
    _runner = runner


def local(params: dict) -> dict:
    src = confine(workspace(params), need(params, "source_dir"))
    dest = need(params, "dest_dir")
    if not os.path.isdir(src):
        raise ToolError("source_dir is not a directory")
    dest = os.path.realpath(dest)
    if os.path.commonpath([dest, src]) in (dest, src):
        raise ToolError("dest overlaps source")
    shutil.copytree(src, dest, dirs_exist_ok=True)
    n = sum(len(f) for _, _, f in os.walk(dest))
    return {"ok": True, "dest": dest, "files": n}


def ssh(params: dict) -> dict:
    src = confine(workspace(params), need(params, "source_dir"))
    target, rpath = need(params, "target"), need(params, "remote_path")
    if not _HOST.match(target) or not _RPATH.match(rpath) or ".." in rpath:
        raise ToolError("bad ssh target or remote path")
    argv = ["scp", "-r", "-o", "BatchMode=yes", src + os.sep + ".", f"{target}:{rpath}"]
    return run_cmd(argv, timeout=float(min(params.get("timeout", 120), 600)), runner=_runner)


TOOLS = [
    {"action": "deploy_local", "tier": 3, "scopes": ["deploy.local"], "run": local,
     "description": "Publish a workspace dir to a local directory."},
    {"action": "deploy_ssh", "tier": 3, "scopes": ["deploy.ssh"], "run": ssh,
     "description": "Publish a workspace dir to user@host:/path via scp."},
]
