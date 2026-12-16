"""Task wiring (M1 Phase 4 lane F1; owner Decisions 39, 41, 43, 45): the ONE task key, and the
per-task runtime scope that makes the M1 work packages act on the same task.

THE TASK KEY (`task_key`)
-------------------------
One string names a running task in every M1 subsystem:

    the QUEUE TASK ID (`str(queue row id)`, carried as context["task"]["id"]) when the daemon
    started the mission for a queued task; otherwise the MISSION ID.

Why the queue id and not the mission id: it is the id the operator already has (`submit` prints
it; `list`, `cancel`, `report <id>` and /api/tasks/<id> take it), the budget row must survive a
re-queue of the same task (a new mission must not reset the budget), and it is short enough for a
container label. A mission with no queue task (chat, tests) has no such id, so its mission id is
the key; the two id spaces cannot collide (queue ids are decimal numbers, mission ids are
prefixed Crockford ids).

Where the key is used (each call site resolves it through this module, never by its own rule):

    WP-03 isolation   task_scope: worktree `<data>/task_worktrees/<key>`, branch
                      `jarvis/night/<key>`. If that name was used before (the same repository saw
                      an earlier task with this id), isolation appends `-r2`, `-r3`, ... to the
                      DIRECTORY AND BRANCH NAME ONLY (`TaskWorkspace.task_id` is that attempt
                      name). Everything below still uses the plain key.
    WP-05 procs       set_current_task(key) at every step boundary; register(key,
                      container_task=True); kill_task(key).
    WP-06 budget      BudgetGuard.start/check/usage(key); MissionBudgetHook.current_task() == key;
                      the BUDGET_EXCEEDED kill is procs.kill_task(key), once.
    WP-04 sandbox     routing.register_task_workspace(key, worktree); routing.active_task(key);
                      containers are labelled with the key, so runner.stop_task(key) finds them.
    WP-09 test runs   sandbox_test.bound_task(worktree, key).
    WP-07/08 report   mission_evidence.task_id == key; read_budget_record(key).

THE RUNTIME SCOPE (`task_runtime`)
----------------------------------
Entered by MissionEngine._run_scoped INSIDE the WP-03 task scope, in the thread that dispatches
the mission's steps (the sandbox and test-run bindings are ContextVars: a binding made in another
thread would not be seen by the tools). It exists only for a task that has a worktree. On exit,
in this order: the test-run binding and the active sandbox task are removed, every process tree
and container still registered to the key is killed (nothing of a task may outlive its worktree,
which isolation removes next), and the worktree is unregistered from sandbox routing.

Labels (unchanged by this module): the process-tree kill and the app-level bindings are
"best-effort, not a boundary"; the container is "sandbox-enforced (tested config)". With no usable
container engine a code/test run inside a task worktree is REFUSED, never run on the host.

Fail closed: a task id that is present but unusable, or a scope that cannot be set up, raises
TaskWiringError; the engine then ends the mission FAILED before any step runs.
"""
from __future__ import annotations

import contextlib
import contextvars
import threading
from typing import Any, Dict, Iterator, List, Mapping, Optional


class TaskWiringError(RuntimeError):
    """The per-task wiring could not be set up. Callers fail closed (no step runs)."""


class TaskKeyError(TaskWiringError, ValueError):
    """context["task"] carries an id that is present but not usable as a task key."""


def task_key(mission_id: str, context: Any = None) -> str:
    """The one task key: context["task"]["id"] (or "task_id") when the caller supplied one, else
    `mission_id`. An int id (a queue row id) is used as its decimal text. An id that is present but
    is not a non-blank string or an int raises TaskKeyError: it is never silently replaced."""
    task = context.get("task") if isinstance(context, Mapping) else None
    tid = None
    if isinstance(task, Mapping):
        tid = task.get("id")
        if tid in (None, ""):
            tid = task.get("task_id")
    if tid in (None, ""):
        return mission_id
    if isinstance(tid, int) and not isinstance(tid, bool):
        return str(tid)
    if not isinstance(tid, str) or not tid.strip():
        raise TaskKeyError("context task id must be a non-blank string or an integer: refused")
    return tid


def planner_context(context: Any) -> Dict[str, Any]:
    """The context a planner may see: a copy WITHOUT "task". context["task"] (task id, repository
    path, budget limits, workspace) is operator/daemon data for the tools' scopes; the model is
    never shown it, on the first plan or on a revision."""
    if not isinstance(context, Mapping):
        return {}
    return {k: v for k, v in context.items() if k != "task"}


# ------------------------------------------------------------------ queue-mission action bound
# JV-GOV-101 (Council fix1215-w1 item 2, option (a)): a mission the daemon runs for a QUEUED item
# may use these six actions and no others. The set is fixed here, in trusted code. It is never
# read from a step, a plan, the mission context or the queue row, and nothing can widen it at run
# time. It only narrows what DAEMON_SCOPES already allows; chat missions are not bound by it.
NIGHT_SHIFT_ACTIONS = frozenset({
    "app_write_files", "terminal_read", "terminal_exec", "sandbox_test_run", "code_write",
    "memory_recall",
})
# Bound actions that also need an active task worktree (their git verbs are then limited to
# workspace.isolation.TASK_GIT_VERBS by isolation.check_task_git).
WORKTREE_ONLY_ACTIONS = frozenset({"terminal_exec"})

_QUEUE_ACTIONS: contextvars.ContextVar = contextvars.ContextVar(
    "jarvis_queue_mission_actions", default=None)


@contextlib.contextmanager
def queue_mission_scope() -> Iterator[None]:
    """Entered by the daemon around ONE queued mission (JarvisDaemon._run_item), before the first
    plan; it stays in force through every revision and every dispatch of that mission, with or
    without a task worktree, and is removed when the mission ends (also on an error). It takes no
    argument on purpose: a caller cannot name a different action set."""
    token = _QUEUE_ACTIONS.set(NIGHT_SHIFT_ACTIONS)
    try:
        yield
    finally:
        _QUEUE_ACTIONS.reset(token)


def bound_actions() -> Optional[frozenset]:
    """The action set in force in the calling thread: NIGHT_SHIFT_ACTIONS inside a queued mission,
    None outside one (no queue bound: chat, tests, direct calls)."""
    return _QUEUE_ACTIONS.get()


def action_refusal(action: Any) -> str:
    """'' when `action` may be dispatched in the calling thread, else the reason it is refused.
    Outside a queued mission nothing is refused here. Inside one, an action outside the bound set
    is refused, and `terminal_exec` is refused unless a task worktree is active."""
    bound = _QUEUE_ACTIONS.get()
    if bound is None:
        return ""
    if not isinstance(action, str) or action not in bound:
        return f"action {action!r} is outside the queued-mission action set"
    if action in WORKTREE_ONLY_ACTIONS:
        try:
            from jarvis_platform.workspace import isolation
            active = isolation.active_workspace() is not None
        except Exception:   # noqa: BLE001 - cannot tell: fail closed
            active = False
        if not active:
            return f"{action} needs an active task worktree in a queued mission"
    return ""


def bound_catalog(catalog: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The planner's tool catalog as a queued mission may see it: only the bound actions (and
    `terminal_exec` only with an active task worktree). Outside a queued mission, or with no
    catalog at all (a test/sim planner without a dispatcher): unchanged. The dispatcher check
    (`action_refusal`) is the enforcement; this keeps the plan inside the same bound."""
    if catalog is None or _QUEUE_ACTIONS.get() is None:
        return catalog
    return {a: v for a, v in catalog.items() if not action_refusal(a)}


_lock = threading.Lock()
_active: Dict[str, str] = {}     # task key -> worktree path, while its runtime scope is open
_errors: List[str] = []          # problems noted while closing a scope (bounded)


def active_tasks() -> Dict[str, str]:
    """Read-only view for status / tests: task key -> worktree of every open runtime scope."""
    with _lock:
        return dict(_active)


def last_errors() -> List[str]:
    with _lock:
        return list(_errors)


def _note(msg: str) -> None:
    with _lock:
        _errors.append(msg[:200])
        del _errors[:-20]


def _end_task_processes(key: str) -> None:
    """End of a task scope: kill what is still registered to the key (process trees and
    containers). Never raises: the mission's outcome is already decided; a problem is noted."""
    try:
        from jarvis_platform.daemon import procs
        procs.kill_task(key)
    except Exception as exc:   # noqa: BLE001
        _note(f"task {key}: end-of-task kill failed: {type(exc).__name__}: {exc}")


def _forget(key: str) -> None:
    with _lock:
        _active.pop(key, None)


@contextlib.contextmanager
def task_runtime(ws: Any, key: str) -> Iterator[None]:
    """Bind the calling thread's sandbox routing, sandboxed test runs and process registry to the
    task `key` working in the worktree `ws` (a WP-03 TaskWorkspace) for the duration of the block.
    `ws` None (a mission without a task repository): a no-op, exactly the old behaviour.
    Setup failures raise TaskWiringError BEFORE the block runs, with nothing left registered."""
    if ws is None:
        yield
        return
    path = getattr(ws, "path", None)
    if not isinstance(key, str) or not key.strip() or not isinstance(path, str) or not path.strip():
        raise TaskWiringError("task runtime needs a task key and a task worktree: refused")
    with contextlib.ExitStack() as stack:
        try:
            from jarvis_platform.daemon import procs
            from jarvis_platform.sandbox import routing
            from jarvis_platform.tools import sandbox_test
            with _lock:
                if key in _active:
                    raise TaskWiringError(f"task {key!r} already has an open runtime scope")
                _active[key] = path
            stack.callback(_forget, key)
            routing.register_task_workspace(key, path)
            stack.callback(routing.unregister_task_workspace, key)
            # WP-05: the task runs containers, so halt (kill_all) and a budget stop (kill_task)
            # ask the sandbox runner to stop them by this key
            procs.register(key, container_task=True)
            stack.callback(_end_task_processes, key)
            stack.enter_context(routing.active_task(key))
            stack.enter_context(sandbox_test.bound_task(path, key))
        except TaskWiringError:
            raise
        except Exception as exc:   # noqa: BLE001 - any setup failure is a refusal
            raise TaskWiringError(f"{type(exc).__name__}: {exc}"[:300]) from None
        yield
