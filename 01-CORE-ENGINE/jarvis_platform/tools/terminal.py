"""terminal: allowlisted commands only. No shell. Higher-risk commands need higher-tier actions.

Every command runs with a scrubbed, allowlisted environment (`terminal_env`): the daemon's own
variables (API keys, tokens, JARVIS_* paths) are never inherited by a spawned command.

`python -m pytest` is TIER 3 (terminal_admin) only. pytest imports conftest.py and test modules from
the workspace, i.e. it runs arbitrary workspace code; without a real sandbox (not built) that cannot
be made safe at tier 2, so it is raised to the human-approved tier (fail closed). It is run as
`<this python> -I -S <containment bootstrap> <policy> -m pytest -p no:cacheprovider --rootdir <cwd>
-c <config in cwd, or an empty one in the private dir> ...` (so no pytest.ini/tox.ini/setup.cfg/
pyproject.toml above the working directory is ever read) with the scrubbed env (HOME/TMP pointed at
a private per-run dir inside the workspace) under tools/containment.py -- best-effort,
NOT a security sandbox: OS resource limits on the whole child tree (fail closed), network refused at the
Python level, no reads outside the workspace (or of other runs' private dirs), writes only in the
private run dir and the step's working directory, no process start, no ctypes (audit-hook policy:
defence-in-depth, bypassable by determined code; os.stat-style probing is not blocked).
COUNCIL-fix1215-w2 item 1 (owner Decision 71): that best-effort host run happens ONLY behind the
default-off trusted opt-in `_common.configure_host_containment(True)` (tests, the simulator). In
production the approved pytest runs in the container sandbox when its working directory lies in a
registered task workspace, and is otherwise REFUSED (no registered workspace, no usable engine,
or an active task whose worktree does not contain the working directory): untrusted code runs
only in the sandbox.
`python -m pip` is not allowed through `python -m` at any tier: installing is `pip install`
(tier 3).
"""
from __future__ import annotations

import os
import shutil
from typing import Dict, List, Tuple

from security import path_containment as pc

from ._common import (ToolError, contained_python, need, pytest_config_args, run_cmd, run_dir,
                      workspace, workspace_root)

_runner = None
_containment = True  # trusted wiring only (configure); never read from a step

# (program, first-arg or None) -> allowed; separate tables per tier
READ: Dict[Tuple[str, str], int] = {
    ("ls", ""): 1, ("pwd", ""): 1, ("cat", ""): 1, ("echo", ""): 1,
    ("git", "status"): 1, ("git", "log"): 1, ("git", "diff"): 1,
}
EXEC: Dict[Tuple[str, str], int] = {
    ("pip", "list"): 2, ("pip", "show"): 2, ("git", "add"): 2,
    ("git", "commit"): 2, ("mkdir", ""): 2, ("touch", ""): 2,
}
ADMIN: Dict[Tuple[str, str], int] = {
    ("git", "push"): 3, ("pip", "install"): 3, ("python", "-m"): 3, ("systemctl", "status"): 3,
    # JV-GOV-206 (COUNCIL-fix1215-w3 item 11): ("systemctl", "restart") removed. A restart through
    # the terminal bypassed the kernel's RecoveryAuthorizer and BlastRadius; it is refused at
    # every tier ("not in allowlist"), with nothing run.
}
_BAD = set(";&|`$<>\n\r")
_ENV_KEEP = ("PATH", "PATHEXT", "HOME", "USERPROFILE", "SYSTEMROOT", "SYSTEMDRIVE", "COMSPEC", "WINDIR",
             "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "TZ")
MAX_TIMEOUT = 120.0


def terminal_env() -> Dict[str, str]:
    """Allowlisted environment for spawned commands: nothing secret-bearing is inherited."""
    env = {k: os.environ[k] for k in _ENV_KEEP if os.environ.get(k)}
    env.update({"PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1", "GIT_TERMINAL_PROMPT": "0"})
    return env


def _timeout(params: dict) -> float:
    t = params.get("timeout", 30)
    if isinstance(t, bool) or not isinstance(t, (int, float)) or not 0 < t <= MAX_TIMEOUT:
        raise ToolError(f"timeout must be a number in (0, {int(MAX_TIMEOUT)}]")
    return float(t)


def configure(runner=None, containment: bool = True) -> None:
    """containment=False disables the pytest child's limits and policy: trusted wiring code only."""
    global _runner, _containment
    _runner, _containment = runner, containment is not False


def _check_path_args(args: List[str], cwd: str) -> None:
    """Best-effort: an argument (or `--opt=value` value) that resolves outside the workspace root is
    refused, so `cat /etc/passwd` or `ls ../..` cannot read outside the confined folder. Arguments
    are not parsed per program; a path hidden in a short-option cluster (`-o/x`) is not detected."""
    root = workspace_root()
    for a in args:
        val = a.split("=", 1)[1] if a.startswith("--") and "=" in a else a
        if not val or (val.startswith("-") and val is a):
            continue
        full = pc.resolve(os.path.expanduser(val), cwd)
        if not pc.is_within(full, root):
            raise ToolError(f"argument resolves outside the workspace root: {a!r} refused")
        try:    # task repo in force: nothing inside a `.git` entry of the task worktree (WP-03)
            _isolation().refuse_git_internal(full)
        except _isolation().IsolationError as exc:
            raise ToolError(f"argument {a!r}: {exc}") from None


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
            if prog == "python" and first == "-m":
                raise ToolError("python -m (pytest) runs workspace code: refused below tier 3; "
                                "use terminal_admin (human approval)")
            raise ToolError(f"command not in allowlist for this tier: {prog} {first}".strip())
        if prog == "python" and first == "-m":
            mod = argv[2] if len(argv) > 2 else ""
            if mod == "pip":
                raise ToolError("python -m pip refused: installing packages is `pip install` "
                                "(terminal_admin, tier 3) only")
            if mod != "pytest":
                raise ToolError("python -m is allowed for pytest only (terminal_admin, tier 3)")
        timeout = _timeout(params)
        if not (prog == "python" and first == "-m"):
            return _host_command(params, argv, prog, timeout)
        cwd = workspace(params)
        _check_path_args(argv[1:], cwd)
        if prog == "python" and first == "-m":
            # runs workspace code (conftest.py / tests): tier 3 only, isolated mode, no cache writes,
            # contained (best-effort, NOT a security sandbox) in a private run dir
            private = run_dir("jarvis_pytest_", near=cwd)   # WP-04 F2: inside the task worktree
            try:
                env = terminal_env()
                env.update({"HOME": private, "USERPROFILE": private, "TEMP": private, "TMP": private,
                            "TMPDIR": private})
                # --rootdir/-c: pytest never reads a config file above the working directory
                # (REVIEW-FIX-P4-38f7479 #7)
                target = (["-m", "pytest", "-p", "no:cacheprovider"] +
                          pytest_config_args(cwd, private) + argv[3:])
                argv = contained_python(target, private, extra_write=[cwd],
                                        containment=_containment)
                return run_cmd(argv, cwd=cwd, timeout=timeout, runner=_runner, env=env, isolate=True,
                               containment=_containment,
                               sandbox_argv=["python", "-I"] + target)   # WP-04 container form
            finally:
                shutil.rmtree(private, ignore_errors=True)
        raise ToolError("command not in allowlist for this tier")   # unreachable: fail closed
    return run


def _arg_values(args: List[str]) -> List[str]:
    """The argument values _check_path_args treats as paths (same extraction rule)."""
    out = []
    for a in args:
        val = a.split("=", 1)[1] if a.startswith("--") and "=" in a else a
        if val and not (val.startswith("-") and val is a):
            out.append(val)
    return out


def _host_command(params: dict, argv: List[str], prog: str, timeout: float) -> dict:
    """An allowlisted command run ON THE HOST (everything except the approved pytest).

    JV-SEC-204 (COUNCIL-fix1215-w3 item 28): the path check below and the command that then uses
    the same strings are a check-then-use pair, and a sandbox container mounts the task worktree
    read-write, so code in it could swap a path in between. The whole operation, from validation
    to command completion, therefore runs inside the worktree exclusion shared with container
    start-up (sandbox.routing.host_admission): it is REFUSED, nothing run, while a writable
    container owns a task worktree this command uses (its working directory or an argument lies
    in it, or the worktree lies under the working directory) or when that occupancy is unknown,
    and no container can start on that worktree until the command has completed. The working
    directory is resolved WITHOUT creating it for the admission; it is created only once
    admitted."""
    from ..sandbox import routing as _sandbox_routing
    root = workspace_root()
    req = params.get("workspace")
    if req in (None, ""):
        pre_cwd = root
    elif isinstance(req, str):
        pre_cwd = pc.resolve(req, root)
    else:
        raise ToolError("workspace must be a non-empty string")
    paths = [pc.resolve(os.path.expanduser(v), pre_cwd) for v in _arg_values(argv[1:])]
    try:
        admission = _sandbox_routing.host_admission(pre_cwd, paths)
        admission.__enter__()
    except _sandbox_routing.WorktreeBusy as exc:
        raise ToolError(f"terminal command refused ({exc}): nothing was run") from None
    try:
        cwd = workspace(params)
        _check_path_args(argv[1:], cwd)
        env = terminal_env()
        if prog == "git":
            argv, extra = _harden_git(argv, cwd)
            env.update(extra)
        return run_cmd(argv, cwd=cwd, timeout=timeout, runner=_runner, env=env)
    finally:
        admission.__exit__(None, None, None)


def _isolation():
    from jarvis_platform.workspace import isolation
    return isolation


_DIFF_VERBS = ("diff", "log", "show")


def _harden_git(argv: List[str], cwd: str) -> Tuple[List[str], Dict[str, str]]:
    """Every git invocation (AUD-1211-029; REVIEW-wp03 finding 9): no repository-configured hooks /
    fsmonitor / pager / editor / clean-smudge filter / diff or merge driver / credential helper /
    askpass / gpg program / ssh command (isolation.hardened_git_args; app-level, best-effort),
    no system config, no external diff / textconv program for diff-producing verbs, and
    repository discovery capped at the workspace root (the task worktree when a task repo is in
    force). FAIL CLOSED: if the hardening cannot be built (e.g. the empty hooks directory is not
    empty) the command is refused.

    While a task repo is in force (`isolation.check_task_git`), additionally: `git push` and every
    verb outside `isolation.TASK_GIT_VERBS` are refused at every tier (a linked worktree shares its
    refs with the user's repository, so a push could move the user's own branches; an approver
    would see only "git push"); the command must resolve to the task worktree and its expected
    git dir from `cwd`; `git commit` only while HEAD is the task's own `jarvis/night/<id>` branch."""
    isolation = _isolation()
    try:
        isolation.check_task_git(argv[1] if len(argv) > 1 else "", cwd)
        rest = argv[1:]
        if rest and rest[0] in _DIFF_VERBS:
            rest = [rest[0], "--no-ext-diff", "--no-textconv"] + rest[1:]
        # the working directory is named, so the filters / drivers configured for it are
        # switched off too; only a `git push` (tier 3, refused inside a task above) keeps https/ssh
        hard = isolation.hardened_git_args(cwd, network=bool(rest) and rest[0] == "push")
        return (["git"] + hard + rest,
                isolation.hardened_git_env(workspace_root()))
    except isolation.IsolationError as exc:
        raise ToolError(f"git refused ({exc})") from None


TOOLS = [
    {"action": "terminal_read", "tier": 1, "scopes": ["proc.spawn.read"], "run": _make(READ),
     "description": "Read-only allowlisted commands."},
    {"action": "terminal_exec", "tier": 2, "scopes": ["proc.spawn"], "run": _make(EXEC),
     "description": "Allowlisted state-changing commands in the workspace."},
    {"action": "terminal_admin", "tier": 3, "scopes": ["proc.spawn.admin"], "run": _make(ADMIN),
     "description": "Allowlisted high-risk commands (push, install, service control, python -m pytest; "
                    "pytest runs only in the container sandbox of a registered task workspace "
                    "and is otherwise refused; its host path is test-only and best-effort, NOT "
                    "a security sandbox)."},
]
