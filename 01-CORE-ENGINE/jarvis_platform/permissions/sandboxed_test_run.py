"""Policy class "sandboxed_test_run" (roadmap WP-09; AUD-1211-013; owner Decisions 39 and 41).

Owner Decision 41 (Aditya, 2026-12-10; second-person check pending): allowlisted test commands
may run unattended ONLY inside the no-network container sandbox. The same command outside the
sandbox stays tier 3 and DENIED ("absence is not consent"). Nothing else changes.

This module is policy DATA plus pure checks. It grants nothing by itself:

  * The kernel (core/, security/, infrastructure/) is NOT modified. `core.autonomy` already lets
    a tier <= 1 step run unattended at APPROVE_TO_ACT and above, and blocks every tool call at
    OBSERVE / PROPOSE. The dedicated action `sandbox_test_run` is registered at tier 1
    (SANDBOXED_TEST_TIER) for exactly one reason: its only implementation
    (jarvis_platform/tools/sandbox_test.py) cannot execute anything except through
    `jarvis_platform.sandbox.get_runner()` with `network=False`, and refuses when no sandbox
    runner exists. It has no host-subprocess path.
  * `terminal_admin` (`python -m pytest` on the host) is untouched: still tier 3, still DENIED
    without an approver.
  * The step is planner-controlled, so the tool re-validates argv with `validate_argv()` on every
    call; naming this action does not make an arbitrary command a test run.

Label (brief rule 6): the container is "sandbox-enforced (tested config)" (WP-04's label). This
module never claims "OS-enforced".
"""
from __future__ import annotations

from typing import Any, List, Sequence, Tuple

#: The one action name that belongs to this class.
SANDBOXED_TEST_ACTION = "sandbox_test_run"

#: Registered tool tier. 1 = the highest tier `core.autonomy` admits unattended at APPROVE_TO_ACT
#: (tier 2 would need ACT_AND_REPORT, so it would not meet Decision 41's "APPROVE_TO_ACT and above").
SANDBOXED_TEST_TIER = 1

#: The scope the daemon principal must hold (added on purpose to DAEMON_SCOPES, Decision 41).
SANDBOXED_TEST_SCOPE = "proc.spawn.sandbox_test"

#: Exact argv prefixes (token by token, case-sensitive). `python3`, `/usr/bin/python`,
#: `python -c`, `python -m pip`, `npm run build` ... do not match.
SANDBOXED_TEST_COMMANDS: Tuple[Tuple[str, ...], ...] = (
    ("python", "-m", "pytest"),
    ("pytest",),
    ("npm", "test"),
    ("npm", "run", "test"),
    ("go", "test"),
    ("cargo", "test"),
)

MAX_ARGS = 64
MAX_ARG_LEN = 512
# No shell is ever used; these are refused anyway so an argv can never read as a command chain.
_BAD_CHARS = frozenset(";&|`$<>\n\r\x00")


class NotASandboxedTestRun(ValueError):
    """The argv / step does not belong to the sandboxed test-run class."""


def _path_values(arg: str) -> Tuple[str, ...]:
    """The strings in one argv token that may name a path: the token itself, and the value after
    `=` for both `--opt=value` and a bare `name=value` (e.g. the `cache_dir=/x` of `-o cache_dir=/x`).
    Best-effort only: an option's value in a form this does not recognise is not caught. The
    sandbox mount (only the task worktree is visible in the container) is the control."""
    return (arg, arg.split("=", 1)[1]) if "=" in arg else (arg,)


def _escapes_workdir(value: str) -> bool:
    """Best-effort string check (not a boundary: the sandbox mount is): absolute paths, drive
    paths, home expansion and `..` components are refused."""
    if not value or value.startswith("-"):
        return False
    v = value.replace("\\", "/")
    if v.startswith("/") or v.startswith("~") or (len(v) > 1 and v[1] == ":" and v[0].isalpha()):
        return True
    return ".." in v.split("/")


def matched_prefix(argv: Sequence[str]) -> Tuple[str, ...]:
    """The allowlisted prefix `argv` starts with, or () when there is none."""
    for prefix in SANDBOXED_TEST_COMMANDS:
        if tuple(argv[:len(prefix)]) == prefix:
            return prefix
    return ()


def validate_argv(argv: Any) -> List[str]:
    """Return a copy of `argv` if it is an allowlisted test command, else raise.

    Rules: a list of 1..MAX_ARGS non-empty strings; no shell metacharacters, NUL or newlines in any
    token; the leading tokens equal one SANDBOXED_TEST_COMMANDS entry exactly; no later argument
    (or `--opt=value` value) is an absolute path or contains a `..` component."""
    if not isinstance(argv, list) or not argv or len(argv) > MAX_ARGS:
        raise NotASandboxedTestRun(f"argv must be a list of 1..{MAX_ARGS} strings")
    for a in argv:
        if not isinstance(a, str) or not a or len(a) > MAX_ARG_LEN:
            raise NotASandboxedTestRun("argv must contain only non-empty strings "
                                       f"(max {MAX_ARG_LEN} characters each)")
        if _BAD_CHARS & set(a):
            raise NotASandboxedTestRun("shell metacharacters refused")
    prefix = matched_prefix(argv)
    if not prefix:
        raise NotASandboxedTestRun(
            "command not in SANDBOXED_TEST_COMMANDS: " + " ".join(argv[:3])[:80])
    for a in argv[len(prefix):]:
        if any(_escapes_workdir(v) for v in _path_values(a)):
            raise NotASandboxedTestRun(f"argument points outside the task worktree: {a[:80]!r}")
    return list(argv)


def is_sandboxed_test_run(step: Any, sandbox_result_or_runner: Any) -> bool:
    """True only when `step` is a `sandbox_test_run` step with an allowlisted argv AND the second
    argument shows the sandbox is really involved:

      * a SandboxRunner (as returned by `jarvis_platform.sandbox.get_runner()`): it must not be
        None and must have a callable `run`; or
      * a SandboxResult: its `sandboxed` attribute must be exactly True.

    None (no runner available) is always False: the same argv with no sandbox does not qualify.
    Pure check: it runs nothing and authorizes nothing.

    The tool (tools/sandbox_test.py `run_sandboxed_test`) calls this on the production path, once
    with the runner before the run and once with the result after it. The contract's third
    condition, "the workdir is the task worktree", cannot be seen from these two arguments: the
    tool enforces it itself (the mount is always the worktree bound by `bound_task`, and the tool
    refuses when none is bound). So True here is necessary, not sufficient."""
    if not isinstance(step, dict) or step.get("action") != SANDBOXED_TEST_ACTION:
        return False
    args = step.get("args")
    if not isinstance(args, dict):
        return False
    if args.get("network") not in (None, False):
        return False
    try:
        validate_argv(args.get("argv"))
    except NotASandboxedTestRun:
        return False
    proof = sandbox_result_or_runner
    if proof is None:
        return False
    if hasattr(proof, "sandboxed"):
        return getattr(proof, "sandboxed") is True
    return callable(getattr(proof, "run", None))
