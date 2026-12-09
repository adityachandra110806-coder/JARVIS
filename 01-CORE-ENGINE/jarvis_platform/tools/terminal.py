"""terminal: allowlisted commands only. No shell. Higher-risk commands need higher-tier actions."""
from __future__ import annotations

import os
from typing import Dict, List, Tuple

from security import path_containment as pc

from ._common import ToolError, need, run_cmd, workspace, workspace_root

_runner = None

# (program, first-arg or None) -> allowed; separate tables per tier
READ: Dict[Tuple[str, str], int] = {
    ("ls", ""): 1, ("pwd", ""): 1, ("cat", ""): 1, ("echo", ""): 1,
    ("git", "status"): 1, ("git", "log"): 1, ("git", "diff"): 1,
}
EXEC: Dict[Tuple[str, str], int] = {
    ("python", "-m"): 2, ("pip", "list"): 2, ("pip", "show"): 2, ("git", "add"): 2,
    ("git", "commit"): 2, ("mkdir", ""): 2, ("touch", ""): 2,
}
ADMIN: Dict[Tuple[str, str], int] = {
    ("git", "push"): 3, ("pip", "install"): 3, ("systemctl", "status"): 3,
    ("systemctl", "restart"): 3,
}
_BAD = set(";&|`$<>\n\r")


def configure(runner=None) -> None:
    global _runner
    _runner = runner


def _check_path_args(args: List[str], cwd: str) -> None:
    """Best-effort: an argument (or `--opt=value` value) that resolves outside the workspace root is
    refused, so `cat /etc/passwd` or `ls ../..` cannot read outside the confined folder. Arguments
    are not parsed per program; a path hidden in a short-option cluster (`-o/x`) is not detected."""
    root = workspace_root()
    for a in args:
        val = a.split("=", 1)[1] if a.startswith("--") and "=" in a else a
        if not val or (val.startswith("-") and val is a):
            continue
        if not pc.is_within(pc.resolve(os.path.expanduser(val), cwd), root):
            raise ToolError(f"argument resolves outside the workspace root: {a!r} refused")


def _make(table):
    def run(params: dict) -> dict:
        argv = need(params, "argv", list)
        if not argv or not all(isinstance(a, str) for a in argv):
            raise ToolError("argv must be a list of strings")
        if any(set(a) & _BAD for a in argv):
            raise ToolError("shell metacharacters refused")
        prog = argv[0]
        first = argv[1] if len(argv) > 1 else ""
        if (prog, first) not in table and (prog, "") not in table:
            raise ToolError(f"command not in allowlist for this tier: {prog} {first}".strip())
        if prog == "python" and first == "-m" and (len(argv) < 3 or argv[2] not in ("pytest", "pip")):
            raise ToolError("python -m only for pytest")
        cwd = workspace(params)
        _check_path_args(argv[1:], cwd)
        return run_cmd(argv, cwd=cwd, timeout=float(min(params.get("timeout", 30), 120)),
                       runner=_runner)
    return run


TOOLS = [
    {"action": "terminal_read", "tier": 1, "scopes": ["proc.spawn.read"], "run": _make(READ),
     "description": "Read-only allowlisted commands."},
    {"action": "terminal_exec", "tier": 2, "scopes": ["proc.spawn"], "run": _make(EXEC),
     "description": "Allowlisted state-changing commands in the workspace."},
    {"action": "terminal_admin", "tier": 3, "scopes": ["proc.spawn.admin"], "run": _make(ADMIN),
     "description": "Allowlisted high-risk commands (push, install, service control)."},
]
