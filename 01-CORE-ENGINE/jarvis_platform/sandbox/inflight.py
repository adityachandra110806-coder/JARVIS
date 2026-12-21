"""inflight: per-task count of sandbox runs in flight, and a sticky "container state unknown".

JV-ARCH-601 (wave W4), ruling COUNCIL-fix1215-w4 items 3 and 4 ("refuse access while the task has
a live container"); design DESIGN-ARCH-601-r2 section 2.7.

`track(task_id)` is meant to wrap each `runner.run(...)` call of the platform (the two call sites
are sandbox/routing.py and tools/sandbox_test.py):

    with inflight.track(task_id) as t:
        res = runner.run(...)
        t.done(res)

  * entering increments the task's count;
  * leaving decrements it. Unless `done()` was given a result whose `timed_out` is exactly False,
    the task is marked `unknown` for the rest of the mission: after a timeout or an exception the
    runner may have returned while a container is not confirmed gone.

`blocked(task_id)` is what the repo tools ask before any I/O. `reset(task_id)` clears `unknown`
when the task's step-wise binding closes (tools/repo.py `bound_task` exit), and only when no run is
in flight.

This module starts nothing and asks no container engine: a failed `docker ps` answers "none
running", which would fail open.
"""
from __future__ import annotations

import contextlib
import threading
from typing import Any, Callable, Dict, Iterator

UNKEYED = "<no task id>"       # a run tracked without a usable task id blocks every task

_lock = threading.Lock()
_count: Dict[str, int] = {}
_unknown: Dict[str, bool] = {}


def _key(task_id: Any) -> str:
    return task_id if isinstance(task_id, str) and task_id.strip() else UNKEYED


class _Run:
    __slots__ = ("clean",)

    def __init__(self) -> None:
        self.clean = False

    def done(self, result: Any) -> None:
        """Report the runner's result. Only `timed_out is False` counts as a confirmed end."""
        self.clean = getattr(result, "timed_out", None) is False


@contextlib.contextmanager
def track(task_id: Any) -> Iterator[_Run]:
    key = _key(task_id)
    run = _Run()
    with _lock:
        _count[key] = _count.get(key, 0) + 1
    try:
        yield run
    finally:
        with _lock:
            left = _count.get(key, 1) - 1
            if left > 0:
                _count[key] = left
            else:
                _count.pop(key, None)
            if run.clean is not True:
                _unknown[key] = True


def run_tracked(task_id: Any, call: Callable[[], Any]) -> Any:
    """`call()` (a `runner.run(...)` thunk) inside `track(task_id)`; returns its result."""
    with track(task_id) as t:
        res = call()
        t.done(res)
        return res


def state(task_id: Any) -> Dict[str, Any]:
    key = _key(task_id)
    with _lock:
        return {"count": _count.get(key, 0), "unknown": _unknown.get(key, False)}


def blocked(task_id: Any) -> str:
    """'' when the task has no run in flight and no unknown container state; else the reason."""
    key = _key(task_id)
    with _lock:
        for k in (key, UNKEYED):
            if _count.get(k, 0) > 0:
                return "a sandbox run of this task is in flight"
            if _unknown.get(k, False):
                return ("container state unknown after a sandbox timeout or error "
                        "(not confirmed gone)")
    return ""


def reset(task_id: Any) -> bool:
    """End of the task's scope: forget `unknown`. Refused (False) while a run is in flight."""
    key = _key(task_id)
    with _lock:
        if _count.get(key, 0) > 0:
            return False
        _unknown.pop(key, None)
        return True
