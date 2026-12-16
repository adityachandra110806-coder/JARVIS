"""Task intake (roadmap WP-02, AUD-1211-003; Owner Decision 39): submit / list / cancel / report.

One place for the rules the CLI verbs (`python -m jarvis_platform submit|list|cancel|report`) and the
API routes (`/api/tasks...`) share: input validation, the budget JSON shape, the audit rows and the
task view. Intake only writes rows to the durable queue; it never runs a tool, never starts a
mission and needs no running daemon. A queued task runs only when a daemon that passed the strict
preflight and is not halted claims it at a tick, and every step then goes through the kernel gates
as before. Nothing here authorizes anything.

Audit: every write (submit, cancel) records the actor in the kernel AuditLog BEFORE the queue row
changes. No audit row, no write. A runtime with no audit log at all (audit is None: the kernel
leaves it unopened on a store blocker) is "audit unavailable" and is refused the same way.
"""
from __future__ import annotations

import getpass
import hashlib
import json
import math
import os
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

from .queue import (MissionQueue, QState, QueueItem, prepare_queue_db, stored_submission,
                    submit_binding)

MAX_GOAL = 8000
MAX_REPO_PATH = 4096
API_ACTOR = "api"
QUEUE_DB = "platform_queue.db"       # file name; it lives in <data>/queue/ (queue.queue_db_path)
LIST_LIMIT = 1000                    # most rows `list` prints

# CLI exit codes (same values as jarvis_platform.__main__).
EXIT_OK, EXIT_FAILED, EXIT_REFUSED, EXIT_HALTED, EXIT_USAGE, EXIT_CONFIG = 0, 1, 2, 3, 64, 78

USAGE = ('usage: python -m jarvis_platform submit "<goal>" --repo <path> [--max-minutes N] '
         "[--max-cost X] [--max-steps N]\n"
         "       python -m jarvis_platform list\n"
         "       python -m jarvis_platform cancel <id>\n"
         "       python -m jarvis_platform report <id> [--out FILE | --verify [--report FILE]]")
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


def repo_refusal(repo: str) -> Optional[str]:
    """Why this (already validated) repo may not be a task repository, or None when it is approved:
    the always-deny list (JARVIS's own trees, roots, home roots), then the approved-repo registry
    (jarvis_platform.workspace.approved_repos; Decisions 39/45, REVIEW-wp02 F2). FAIL CLOSED: a
    check that cannot be made is a refusal. The same check runs again when the task starts
    (isolation.prepare_task_worktree)."""
    try:
        from jarvis_platform.workspace import approved_repos
        return approved_repos.refusal(repo)
    except Exception as exc:
        return f"repo refused: the approved-repo check could not be made ({type(exc).__name__})"


def audit_repo_refusal(audit: Any, actor: str, message: str) -> None:
    """One `deny` row for a refused task repo. Best effort: the refusal stands with or without it."""
    audit_task(audit, actor, "deny", f"task.submit refused: {message}"[:500])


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


def budget_ceiling_notes(budget: Any, env: Optional[dict] = None) -> List[str]:
    """REVIEW-features N2: a submitted limit above the configured ceiling is clamped by the budget
    guard (budget.guard.clamp). Say so instead of storing it silently. [] = nothing clamped."""
    if not isinstance(budget, dict) or not budget:
        return []
    try:
        from jarvis_platform.budget.guard import max_budget
        ceil = max_budget(env)
    except Exception:
        return ["the configured budget ceilings could not be read; the guard still clamps to them"]
    out = []
    for key, flag, cap, unit in (("wall_clock_s", "max-minutes", ceil.wall_clock_s / 60.0, "minutes"),
                                 ("max_cost_usd", "max-cost", ceil.max_cost_usd, "USD"),
                                 ("max_steps", "max-steps", ceil.max_steps, "steps")):
        v = budget.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            shown = v / 60.0 if key == "wall_clock_s" else v
            if shown > cap:
                out.append(f"--{flag} {shown:g} is above the configured ceiling {cap:g} {unit}; "
                           f"the task runs with at most {cap:g} {unit}")
    return out


# ----------------------------------------------------------------- views
def task_view(item: QueueItem) -> Dict[str, Any]:
    # REVIEW-features S5: goal and reason are shown redacted (the report redacts them the same way)
    return {"id": item.id, "goal": redact_text(item.goal), "repo": item.repo, "budget": item.budget,
            "actor": item.actor, "state": item.state.value, "priority": item.priority,
            "mission_id": item.mission_id,
            "reason": redact_text(item.reason) if item.reason is not None else None,
            "budget_notes": budget_ceiling_notes(item.budget),
            "created_at": item.created_at,
            "started_at": item.started_at, "finished_at": item.finished_at}


def task_context(item: QueueItem) -> Optional[Dict[str, Any]]:
    """context["task"] for the mission of a task that came through intake, else None (an internal
    enqueue() without repo/budget keeps the old no-context call)."""
    if not (item.repo or item.budget_json):
        return None
    # created_at: owner check of the budget row (review N3); never shown to the planner
    return {"id": str(item.id), "repo": item.repo, "budget": item.budget,
            "created_at": item.created_at}


# ----------------------------------------------------------------- audit + writes
def audit_task(audit: Any, actor: str, decision: str, detail: str,
               correlation_id: Optional[str] = None) -> Optional[str]:
    """One AUTHORIZATION row (no tool: intake runs none). Returns the correlation id, or None when
    the row was not written: the write raised, or there is no audit log at all (audit is None).
    None means "audit unavailable": the caller must change nothing. There is no success value for
    a missing audit log (review F1); a test that wants no real log passes a recording fake."""
    if audit is None:
        return None
    try:
        from core.identity import EntityType, new_id
        corr = correlation_id or new_id(EntityType.CORRELATION)
        audit.record_authorization(corr, decision, detail[:500], actor=actor)
        return corr
    except Exception:
        return None


SUBMIT_PREFIX = "task.submit: binding="
_QUEUED_ROW = re.compile(r"^task\.queued: id=(\d+);")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def submit_task(queue: MissionQueue, audit: Any, *, goal: str, repo: str, budget: Dict[str, Any],
                actor: str, priority: int = 5, strategy: str = "") -> int:
    """Audit, then enqueue. goal/repo/budget must already be validated. Raises AuditUnavailable.

    JV-SEC-107: the submit row (AUTHORIZATION, allow, this actor) starts with
    `task.submit: binding=<sha256>;`, the hash of its correlation id and the row's immutable
    fields as stored (queue.submit_binding); the queue row keeps the correlation id. The daemon
    checks both before it creates a mission (submit_provenance_refusal)."""
    from core.identity import EntityType, new_id
    fields = stored_submission(goal, priority, strategy, repo, budget, actor)
    corr = new_id(EntityType.CORRELATION)
    binding = submit_binding(corr, fields)
    digest = hashlib.sha256(goal.encode("utf-8")).hexdigest()[:16]
    corr = audit_task(audit, actor, "allow",
                      f"{SUBMIT_PREFIX}{binding}; repo={repo[:160]}; "
                      f"budget={json.dumps(budget, sort_keys=True)}; "
                      f"goal_sha256={digest}; goal={goal[:120]}", corr)
    if not corr:
        raise AuditUnavailable(f"{_audit_problem(audit)}: task not queued")
    tid = queue.enqueue(goal, priority, strategy, repo=repo, budget=budget, actor=actor,
                        submit_corr=corr)
    # second row ties the queue id to the submit row (same correlation id); best effort
    audit_task(audit, actor, "info", f"task.queued: id={tid}; goal_sha256={digest}; "
                                     f"binding={binding}", corr)
    return tid


def _provenance_rows(audit: Any, corr: str) -> List[Dict[str, Any]]:
    """The audit rows of one correlation id as dicts (phase, actor, decision, reason). R1: the
    state writer's AUDIT_READ_BY_CORRELATION; legacy: the kernel AuditLog's own table. Raises
    when the read fails."""
    from jarvis_platform import r1_audit
    if r1_audit.is_r1_audit(audit):
        rows, _cut = r1_audit.read_by_correlation(audit, corr)
        return [r for r in rows if isinstance(r, dict)]
    got = audit.conn.execute(
        "SELECT phase, actor, decision, reason FROM audit_log WHERE correlation_id=? ORDER BY seq",
        (corr,)).fetchall()
    return [dict(zip(("phase", "actor", "decision", "reason"), r)) for r in got]


def submit_provenance_refusal(audit: Any, item: QueueItem) -> Optional[str]:
    """JV-SEC-107: why the daemon must NOT create a mission for this queue row, or None when a
    trusted submit authorization binds it. Checked before mission creation:
      - the row carries a submit correlation id (else: provenance missing);
      - the audit log is readable (else: provenance unreadable);
      - an AUTHORIZATION `allow` row of that correlation id, written for the row's actor, starts
        with `task.submit: binding=<h>;` where <h> is recomputed from the row's current goal,
        priority, strategy, repo, budget and actor (else: provenance mismatch). A matching
        correlation id alone is not enough;
      - no `task.queued` row of that correlation id names another queue id (else: mismatch).
    Fail closed: any error is a refusal."""
    corr = item.submit_corr
    if not corr:
        return ("provenance missing: this task has no audited submit authorization; submit it "
                "again (python -m jarvis_platform submit or POST /api/tasks)")
    if audit is None:
        return "provenance unreadable: audit log unavailable"
    try:
        rows = _provenance_rows(audit, corr)
    except Exception as exc:
        return f"provenance unreadable: the audit log could not be read ({type(exc).__name__})"
    try:
        from jarvis_platform import r1_audit
        from .queue import item_binding
        expected = item_binding(item)
        actors = {item.actor}
        if r1_audit.is_r1_audit(audit):
            from core.state_protocol import ACTOR_PREFIX
            actors = {ACTOR_PREFIX + item.actor}       # the state writer stamps its peer prefix
        submit_ok = truncated = False
        for r in rows:
            reason = r.get("reason")
            if isinstance(reason, dict):        # R1 reply-side truncation (F-4): not checkable
                truncated = True
            if str(r.get("phase", "")).lower() != "authorization" or not isinstance(reason, str):
                continue
            m = _QUEUED_ROW.match(reason)
            if m and int(m.group(1)) != item.id:
                return (f"provenance mismatch: the submit authorization belongs to queue id "
                        f"{m.group(1)}, not {item.id}")
            if (reason.startswith(SUBMIT_PREFIX) and r.get("decision") == "allow"
                    and r.get("actor") in actors):
                h = reason[len(SUBMIT_PREFIX):len(SUBMIT_PREFIX) + 64]
                if _HEX64.match(h) and reason[len(SUBMIT_PREFIX) + 64:].startswith(";") \
                        and h == expected:
                    submit_ok = True
    except Exception as exc:
        return f"provenance unreadable: the audit rows could not be checked ({type(exc).__name__})"
    if not submit_ok and truncated:
        return "provenance unreadable: an audit row was truncated in the state writer's reply"
    if not submit_ok:
        return ("provenance mismatch: no audited submit authorization matches this task's "
                "submitted fields")
    return None


def _audit_problem(audit: Any) -> str:
    return "audit log unavailable" if audit is None else "audit log not writable"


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
    if not corr:
        return "audit", f"{_audit_problem(audit)}: task not cancelled"
    if queue.cancel(task_id):
        return "cancelled", f"task {task_id} cancelled"
    # the daemon claimed it between the check and the write
    now = queue.get(task_id)
    state = now.state if now is not None else None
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


def halt_state() -> Tuple[bool, str]:
    """(halted, detail) from the real kill switch: core.safety.KillSwitch.status(), so every halt
    source the API and the daemon see (HALT file, safety DB, witness, binding) is seen here too.
    The switch is built the way core.bootstrap.Runtime builds it (same path rules; only an
    explicit JARVIS_SAFETY_DB / JARVIS_HALT_FILE is passed as an override). status() only reads.

    Fail closed: any error (bad path, unreadable file or directory, no permission, binding not
    verifiable for this user) counts as halted. The daemon's own check at every tick is still the
    boundary that stops work; this makes `submit` refuse on the same answer the API gives."""
    try:
        from core.bootstrap import _resolve_state_path, env as _env
        from core.safety_reader import switch_for_environment
        data = _resolve_state_path("JARVIS_DATA", data_dir(), "DATA")
        safety_db = _resolve_state_path(
            "JARVIS_SAFETY_DB", _env("JARVIS_SAFETY_DB", os.path.join(data, "jarvis_safety.db")),
            "SAFETY_DB")
        halt_file = _resolve_state_path(
            "JARVIS_HALT_FILE", _env("JARVIS_HALT_FILE", "/etc/jarvis/HALT"), "HALT_FILE")
        # F-093 R1 (CONTRACT-B6-R1 W16/W22): SafetyReader in R1 mode, KillSwitch in legacy mode;
        # R1 required without JARVIS_STATE (or an undetermined mode) reads as halted.
        switch = switch_for_environment(
            safety_db if "JARVIS_SAFETY_DB" in os.environ else None,
            halt_file if "JARVIS_HALT_FILE" in os.environ else None)
        status = switch.status()
        if status.halted is False:
            return False, ""
        return True, str(getattr(status, "detail", "") or "halted")
    except Exception as exc:
        return True, f"the halt state could not be read ({type(exc).__name__}); treated as halted"


def _open_audit(data: str) -> Any:
    """The audit log for an intake row. F-093 R1 (CONTRACT-B6-R1 W3/W22): in R1 mode the rows go
    through the state writer (core.state_client.open_audit); R1 required without JARVIS_STATE, or
    an undetermined mode, raises (the caller changes nothing) and no local database is ever
    created. Legacy mode: the local AuditLog, unchanged."""
    from core import state_client
    if state_client.r1_required():        # raises R1Undetermined: refuse
        return state_client.open_audit()  # raises R1StateMissing without JARVIS_STATE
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
    goal = " ".join(redact_text(item.goal).split())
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
    elif cmd == "cancel":
        tid = _parse_id(args[0]) if len(args) == 1 else None
        if tid is None:
            return _usage(f"{cmd} needs one task id (a number)")
    elif cmd == "report":
        # `report <id> [--out FILE | --verify [--report FILE]]`: the flags go to the report
        # module (jarvis_platform.report), with THIS command's data directory (REVIEW-features S3)
        tid = _parse_id(args[0]) if args else None
        if tid is None or "--data-dir" in args[1:]:
            return _usage("report needs one task id (a number), then optionally --verify, "
                          "--report FILE or --out FILE (the data directory is JARVIS_DATA)")
    else:
        return _usage()

    data = data_dir()
    if not os.path.isdir(data):
        print(f"config error: data directory not found: {data} (set JARVIS_DATA)")
        return EXIT_CONFIG
    try:
        # JV-SEC-107: the same dedicated (0700 on POSIX) directory build_daemon() uses
        queue = MissionQueue(prepare_queue_db(data))
    except Exception as exc:
        print(f"failed: cannot open the task queue in {data}: {type(exc).__name__}: {exc}")
        return EXIT_FAILED
    try:
        if cmd == "list":
            items = sorted(queue.list(limit=LIST_LIMIT), key=lambda it: it.id)
            if not items:
                print("no tasks")
            else:
                print("id\tstate\tactor\trepo\tgoal")
                for it in items:
                    print(_line(it))
                if len(items) >= LIST_LIMIT:
                    print(f"(showing the first {LIST_LIMIT} tasks in queue order; there may be more)")
            return EXIT_OK
        if cmd == "report":
            return _report(queue, tid, args[1:], data)
        if cmd == "submit":
            halted, why = halt_state()
            if halted:
                print(f"refused: JARVIS is halted ({' '.join(why.split())[:300]}), so nothing will "
                      "run; task not queued. Submit again after the operator clears the halt.")
                return EXIT_HALTED
        try:
            audit = _open_audit(data)
        except Exception as exc:
            print(f"failed: audit log not available ({type(exc).__name__}): nothing was changed")
            return EXIT_FAILED
        if audit is None:
            print("failed: audit log unavailable: nothing was changed")
            return EXIT_FAILED
        actor = cli_actor()
        if cmd == "submit":
            refused = repo_refusal(repo)
            if refused:
                audit_repo_refusal(audit, actor, refused)
                print(f"refused: {refused} Task not queued.")
                return EXIT_REFUSED
            try:
                new_id = submit_task(queue, audit, goal=goal, repo=repo, budget=budget, actor=actor)
            except AuditUnavailable as exc:
                print(f"failed: {exc}")
                return EXIT_FAILED
            print(new_id)
            note = "" if is_git_repo(repo) else " Note: the repo path is a directory, not a git repository."
            print(f"queued task {new_id} for {repo} (actor {actor}). It runs when a started, "
                  f"not-halted daemon reaches it; this command started nothing.{note}", file=sys.stderr)
            for clamp_note in budget_ceiling_notes(budget):
                print(f"note: {clamp_note}", file=sys.stderr)
            return EXIT_OK
        status, message = cancel_task(queue, audit, tid, actor)
        print(message if status != "audit" else f"failed: {message}")
        return {"cancelled": EXIT_OK, "unknown": EXIT_FAILED, "audit": EXIT_FAILED}.get(status, EXIT_REFUSED)
    finally:
        queue.close()


def _report(queue: MissionQueue, tid: int, flags: Optional[List[str]] = None,
            data: Optional[str] = None) -> int:
    """`report <id> [flags]`: delegates to jarvis_platform.report (morning.main) with the data dir
    this command checked and core.bootstrap's audit DB for it. Exit codes are the report module's:
    0 ok / verify matches, 1 MISMATCH, 2 no mission record yet (e.g. still QUEUED), 64 usage."""
    item = queue.get(tid)
    if item is None:
        print(f"unknown task {tid}")
        return EXIT_FAILED
    try:
        from jarvis_platform.report import morning
    except Exception:      # absent, or broken at import time: either way there is no report
        print(f"report unavailable: the Morning Report module (jarvis_platform.report.morning) is not "
              f"in this build. Task {tid} is {item.state.value}"
              f"{' (' + redact_text(item.reason) + ')' if item.reason else ''}"
              f"{'; mission ' + item.mission_id if item.mission_id else ''}.")
        return EXIT_FAILED
    try:
        data = data or data_dir()
        from core.bootstrap import _resolve_audit_db
        src = morning.Sources(data_dir=data, audit_db=_resolve_audit_db(data))
        return morning.main([str(tid)] + list(flags or []), sources=src)
    except Exception as exc:
        print(f"failed: report for task {tid}: {type(exc).__name__}: {redact_text(str(exc))[:300]}")
        return EXIT_FAILED


def redact_text(text: Any) -> str:
    """Secret-pattern redaction for queue text shown outside the report (REVIEW-features S5).
    Fail closed: if redaction itself fails, the text is withheld."""
    if text is None:
        return ""
    try:
        from jarvis_platform.evidence.redact import redact
        return redact(str(text))   # patterns + secret-looking environment values
    except Exception:
        return "[withheld: redaction unavailable]"
