"""Task intake (roadmap WP-02, AUD-1211-003; Owner Decision 39): submit / list / cancel / report.

One place for the rules the CLI verbs (`python -m jarvis_platform submit|list|cancel|report`) and the
API routes (`/api/tasks...`) share: input validation, the budget JSON shape, the audit rows and the
task view. Intake only writes rows to the durable queue; it never runs a tool, never starts a
mission and needs no running daemon. A queued task runs only when a daemon that passed the strict
preflight and is not halted claims it at a tick, and every step then goes through the kernel gates
as before. Nothing here authorizes anything.

Audit: every write (submit, cancel) records the actor in the kernel AuditLog BEFORE the queue row
changes. No audit row, no write.
"""
from __future__ import annotations

import getpass
import hashlib
import json
import math
import os
import sys
from typing import Any, Dict, List, Optional, Tuple

from .queue import MissionQueue, QState, QueueItem

MAX_GOAL = 8000
MAX_REPO_PATH = 4096
API_ACTOR = "api"
QUEUE_DB = "platform_queue.db"       # same file build_daemon() opens in the data dir

# CLI exit codes (same values as jarvis_platform.__main__).
EXIT_OK, EXIT_FAILED, EXIT_REFUSED, EXIT_HALTED, EXIT_USAGE, EXIT_CONFIG = 0, 1, 2, 3, 64, 78

USAGE = ('usage: python -m jarvis_platform submit "<goal>" --repo <path> [--max-minutes N] '
         "[--max-cost X] [--max-steps N]\n"
         "       python -m jarvis_platform list\n"
         "       python -m jarvis_platform cancel <id>\n"
         "       python -m jarvis_platform report <id>")
VERBS = ("submit", "list", "cancel", "report")

RUNNING_CANCEL_MESSAGE = (
    "task {id} is RUNNING: cancel only removes a task that has not started. To stop running work "
    "use the halt (kill switch): POST /api/halt or the operator HALT file. Nothing was changed.")


class IntakeError(ValueError):
    """Bad input from the person submitting (CLI: exit 64 / API: HTTP 400)."""


class AuditUnavailable(RuntimeError):
    """The audit row could not be written, so the queue was not changed."""


# ----------------------------------------------------------------- validation
def validate_goal(goal: Any) -> str:
    if not isinstance(goal, str) or not goal.strip():
        raise IntakeError("goal required")
    if len(goal) > MAX_GOAL:
        raise IntakeError(f"goal too long (max {MAX_GOAL} characters)")
    if "\x00" in goal:
        raise IntakeError("goal must not contain NUL")
    return goal.strip()


def validate_repo(repo: Any, require_absolute: bool = False) -> str:
    """The resolved (realpath) directory the task works in. It must exist. A git repository is
    expected; a plain directory is accepted (see is_git_repo)."""
    if not isinstance(repo, str) or not repo.strip():
        raise IntakeError("repo path required")
    if "\x00" in repo or len(repo) > MAX_REPO_PATH:
        raise IntakeError("repo path is not valid")
    if require_absolute and not os.path.isabs(repo):
        raise IntakeError("repo must be an absolute path")
    full = os.path.realpath(os.path.abspath(repo))
    if not os.path.isdir(full):
        raise IntakeError(f"repo path does not exist or is not a directory: {repo[:300]}")
    return full


def is_git_repo(path: str) -> bool:
    return os.path.exists(os.path.join(path, ".git"))


def _number(name: str, v: Any, lo: float, hi: float, integer: bool = False,
            lo_open: bool = False) -> Any:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise IntakeError(f"{name} must be a number")
    if integer:
        if isinstance(v, float) and not v.is_integer():
            raise IntakeError(f"{name} must be a whole number")
        v = int(v)
    if v > hi or v < lo or (lo_open and v == lo):
        raise IntakeError(f"{name} out of range ({'>' if lo_open else '>='} {lo:g}, <= {hi:g})")
    return v


def build_budget(max_minutes: Any = None, max_cost: Any = None, max_steps: Any = None) -> Dict[str, Any]:
    """The budget dict stored with the task. Only the limits that were given are present; the keys
    are the BudgetGuard field names (wall_clock_s, max_cost_usd, max_steps) so the budget owner
    (WP-06) can fill the rest from its defaults. This module stores limits; it enforces none."""
    out: Dict[str, Any] = {}
    if max_minutes is not None:
        out["wall_clock_s"] = float(_number("max-minutes", max_minutes, 0, 7 * 24 * 60, lo_open=True)) * 60.0
    if max_cost is not None:
        out["max_cost_usd"] = float(_number("max-cost", max_cost, 0, 100000))
    if max_steps is not None:
        out["max_steps"] = _number("max-steps", max_steps, 1, 100000, integer=True)
    return out


# ----------------------------------------------------------------- views
def task_view(item: QueueItem) -> Dict[str, Any]:
    return {"id": item.id, "goal": item.goal, "repo": item.repo, "budget": item.budget,
            "actor": item.actor, "state": item.state.value, "priority": item.priority,
            "mission_id": item.mission_id, "reason": item.reason, "created_at": item.created_at,
            "started_at": item.started_at, "finished_at": item.finished_at}


def task_context(item: QueueItem) -> Optional[Dict[str, Any]]:
    """context["task"] for the mission of a task that came through intake, else None (an internal
    enqueue() without repo/budget keeps the old no-context call)."""
    if not (item.repo or item.budget_json):
        return None
    return {"id": str(item.id), "repo": item.repo, "budget": item.budget}


# ----------------------------------------------------------------- audit + writes
def audit_task(audit: Any, actor: str, decision: str, detail: str,
               correlation_id: Optional[str] = None) -> Optional[str]:
    """One AUTHORIZATION row (no tool: intake runs none). Returns the correlation id, "" when the
    runtime has no audit log (in-process test doubles only), or None when the row could not be
    written."""
    if audit is None:
        return ""
    try:
        from core.identity import EntityType, new_id
        corr = correlation_id or new_id(EntityType.CORRELATION)
        audit.record_authorization(corr, decision, detail[:500], actor=actor)
        return corr
    except Exception:
        return None


def submit_task(queue: MissionQueue, audit: Any, *, goal: str, repo: str, budget: Dict[str, Any],
                actor: str) -> int:
    """Audit, then enqueue. goal/repo/budget must already be validated. Raises AuditUnavailable."""
    digest = hashlib.sha256(goal.encode("utf-8")).hexdigest()[:16]
    corr = audit_task(audit, actor, "allow",
                      f"task.submit: repo={repo[:160]}; budget={json.dumps(budget, sort_keys=True)}; "
                      f"goal_sha256={digest}; goal={goal[:120]}")
    if corr is None:
        raise AuditUnavailable("audit log not writable: task not queued")
    tid = queue.enqueue(goal, repo=repo, budget=budget, actor=actor)
    if corr:   # second row ties the queue id to the submit row (same correlation id); best effort
        audit_task(audit, actor, "info", f"task.queued: id={tid}; goal_sha256={digest}", corr)
    return tid


def cancel_task(queue: MissionQueue, audit: Any, task_id: int, actor: str) -> Tuple[str, str]:
    """(status, message). status: cancelled | unknown | running | not_queued | audit.
    Only a QUEUED task is cancelled. A RUNNING one is never touched here: halt is the stop path."""
    item = queue.get(task_id)
    if item is None:
        return "unknown", f"unknown task {task_id}"
    if item.state is QState.RUNNING:
        return "running", RUNNING_CANCEL_MESSAGE.format(id=task_id)
    if item.state is not QState.QUEUED:
        return "not_queued", f"task {task_id} is {item.state.value}: only a QUEUED task can be cancelled"
    corr = audit_task(audit, actor, "allow", f"task.cancel: id={task_id}")
    if corr is None:
        return "audit", "audit log not writable: task not cancelled"
    if queue.cancel(task_id):
        return "cancelled", f"task {task_id} cancelled"
    # the daemon claimed it between the check and the write
    now = queue.get(task_id)
    state = now.state if now is not None else None
    if corr:
        audit_task(audit, actor, "info", f"task.cancel: id={task_id} not cancelled; state="
                                         f"{state.value if state else 'gone'}", corr)
    if state is QState.RUNNING:
        return "running", RUNNING_CANCEL_MESSAGE.format(id=task_id)
    return "not_queued", f"task {task_id} is {state.value if state else 'gone'}: not cancelled"


# ----------------------------------------------------------------- CLI
def data_dir(env: Optional[dict] = None) -> str:
    """Same rule as core.bootstrap.Runtime: JARVIS_DATA, else <JARVIS_HOME or /srv/jarvis>/data."""
    e = os.environ if env is None else env
    return e.get("JARVIS_DATA") or os.path.join(e.get("JARVIS_HOME") or "/srv/jarvis", "data")


def cli_actor() -> str:
    try:
        return f"cli:{getpass.getuser()}"[:200]
    except Exception:
        return "cli:unknown"


def halt_file_present(env: Optional[dict] = None) -> bool:
    """Best-effort, not a boundary: only the halt FILE is looked at (the CLI builds no kill switch,
    so a halt held only in the safety DB is not seen here). The daemon's own kill-switch check is
    what stops work; this only lets `submit` say so early."""
    e = os.environ if env is None else env
    return os.path.lexists(e.get("JARVIS_HALT_FILE") or "/etc/jarvis/HALT")


def _open_audit(data: str) -> Any:
    from core.audit_log import AuditLog
    from core.bootstrap import _resolve_audit_db
    return AuditLog(db_path=_resolve_audit_db(data))


def _parse_id(text: str) -> Optional[int]:
    return int(text) if text.isascii() and text.isdigit() and len(text) <= 12 else None


def _usage(msg: str = "") -> int:
    if msg:
        print(f"refused: {msg}")
    print(USAGE)
    return EXIT_USAGE


def _parse_submit(args: List[str]) -> Tuple[Optional[dict], str]:
    """Strict: one goal, known flags only, each flag once and with a value."""
    flags = {"--repo": None, "--max-minutes": None, "--max-cost": None, "--max-steps": None}
    goal: Optional[str] = None
    i = 0
    while i < len(args):
        a = args[i]
        if a in flags:
            if flags[a] is not None or i + 1 >= len(args):
                return None, f"{a} needs exactly one value"
            flags[a] = args[i + 1]
            i += 2
            continue
        if a.startswith("-"):
            return None, f"unknown flag {a[:40]}"
        if goal is not None:
            return None, "exactly one goal is expected (quote it)"
        goal = a
        i += 1
    if goal is None:
        return None, "goal required"
    if flags["--repo"] is None:
        return None, "--repo <path> is required"
    nums: Dict[str, Any] = {}
    for flag, conv in (("--max-minutes", float), ("--max-cost", float), ("--max-steps", int)):
        if flags[flag] is not None:
            try:
                nums[flag] = conv(flags[flag])
            except ValueError:
                return None, f"{flag} must be a number"
    return {"goal": goal, "repo": flags["--repo"], "max_minutes": nums.get("--max-minutes"),
            "max_cost": nums.get("--max-cost"), "max_steps": nums.get("--max-steps")}, ""


def _line(item: QueueItem) -> str:
    goal = " ".join(item.goal.split())
    return (f"{item.id}\t{item.state.value}\t{item.actor or '-'}\t{item.repo or '-'}\t"
            f"{goal[:80]}{'...' if len(goal) > 80 else ''}")


def main(argv: List[str]) -> int:
    """The intake verbs. Works on the queue DB in the data dir; no daemon is needed or contacted."""
    cmd, args = argv[0], list(argv[1:])
    parsed: Optional[dict] = None
    tid: Optional[int] = None
    if cmd == "submit":
        parsed, why = _parse_submit(args)
        if parsed is None:
            return _usage(why)
        try:
            goal = validate_goal(parsed["goal"])
            repo = validate_repo(parsed["repo"])
            budget = build_budget(parsed["max_minutes"], parsed["max_cost"], parsed["max_steps"])
        except IntakeError as exc:
            return _usage(str(exc))
    elif cmd == "list":
        if args:
            return _usage("list takes no arguments")
    elif cmd in ("cancel", "report"):
        tid = _parse_id(args[0]) if len(args) == 1 else None
        if tid is None:
            return _usage(f"{cmd} needs one task id (a number)")
    else:
        return _usage()

    data = data_dir()
    if not os.path.isdir(data):
        print(f"config error: data directory not found: {data} (set JARVIS_DATA)")
        return EXIT_CONFIG
    try:
        queue = MissionQueue(os.path.join(data, QUEUE_DB))
    except Exception as exc:
        print(f"failed: cannot open the task queue in {data}: {type(exc).__name__}: {exc}")
        return EXIT_FAILED
    try:
        if cmd == "list":
            items = sorted(queue.list(limit=1000), key=lambda it: it.id)
            if not items:
                print("no tasks")
            else:
                print("id\tstate\tactor\trepo\tgoal")
                for it in items:
                    print(_line(it))
            return EXIT_OK
        if cmd == "report":
            return _report(queue, tid)
        if cmd == "submit" and halt_file_present():
            print("refused: the HALT file is present, so nothing will run; task not queued. "
                  "Submit again after the operator clears the halt.")
            return EXIT_HALTED
        try:
            audit = _open_audit(data)
        except Exception as exc:
            print(f"failed: audit log not available ({type(exc).__name__}): nothing was changed")
            return EXIT_FAILED
        actor = cli_actor()
        if cmd == "submit":
            try:
                new_id = submit_task(queue, audit, goal=goal, repo=repo, budget=budget, actor=actor)
            except AuditUnavailable as exc:
                print(f"failed: {exc}")
                return EXIT_FAILED
            print(new_id)
            note = "" if is_git_repo(repo) else " Note: the repo path is a directory, not a git repository."
            print(f"queued task {new_id} for {repo} (actor {actor}). It runs when a started, "
                  f"not-halted daemon reaches it; this command started nothing.{note}", file=sys.stderr)
            return EXIT_OK
        status, message = cancel_task(queue, audit, tid, actor)
        print(message if status != "audit" else f"failed: {message}")
        return {"cancelled": EXIT_OK, "unknown": EXIT_FAILED, "audit": EXIT_FAILED}.get(status, EXIT_REFUSED)
    finally:
        queue.close()


def _report(queue: MissionQueue, tid: int) -> int:
    item = queue.get(tid)
    if item is None:
        print(f"unknown task {tid}")
        return EXIT_FAILED
    try:
        from jarvis_platform.report import morning
    except ImportError:
        print(f"report unavailable: the Morning Report module (jarvis_platform.report.morning) is not "
              f"in this build. Task {tid} is {item.state.value}"
              f"{' (' + item.reason + ')' if item.reason else ''}"
              f"{'; mission ' + item.mission_id if item.mission_id else ''}.")
        return EXIT_FAILED
    try:
        print(morning.render(str(tid)))
    except Exception as exc:
        print(f"failed: report for task {tid}: {type(exc).__name__}: {exc}")
        return EXIT_FAILED
    return EXIT_OK
