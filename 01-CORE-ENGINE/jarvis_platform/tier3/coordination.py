"""Multi-agent coordination: the Executive delegates sub-tasks to registered agents over
the bus, aggregates results, enforces timeouts, and isolates failures.

Protocol: ``coord.task`` {task_id, target, task} -> worker -> ``coord.result``
{task_id, target, ok, summary, error}. Workers run BaseAgent.handle (which acts only via
gated steps) in a thread so a hung agent costs only its own timeout.

Cancellation is cooperative and is checked before EVERY action: Worker.start() wraps the
agent's runner once, and each task thread carries its own cancel state. When a task times
out the state is cancelled first, so no further `run_step` from that task can start, and
only then is "timeout" reported. An action already inside the kernel when the deadline hits
is waited for (bounded by `cancel_grace`); if it is still running after that, the report
says so. A thread cannot be killed: an abandoned handler may keep computing, but it can no
longer act through the runner. Limits: the check covers actions made through the agent's
runner from the task's own thread; a handler that starts further threads must pass
`current_cancel()` to them itself.
"""
from __future__ import annotations

import contextvars
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from jarvis_platform.agents.sdk import SDKAgent
from jarvis_platform.bus import Bus, Envelope, new_correlation_id
from jarvis_platform.registry import Registry

TASK, RESULT = "coord.task", "coord.result"


@dataclass(frozen=True)
class Delegation:
    task: Dict[str, Any]
    agent: Optional[str] = None         # agent name, or
    capability: Optional[str] = None    # resolve through the registry
    timeout: Optional[float] = None


@dataclass
class TaskResult:
    task_id: str
    target: str
    ok: bool
    summary: str = ""
    error: str = ""
    timed_out: bool = False


@dataclass
class CoordinationReport:
    correlation_id: str
    results: List[TaskResult] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.results) and all(r.ok for r in self.results)

    @property
    def failed(self) -> List[TaskResult]:
        return [r for r in self.results if not r.ok]


class TaskCancelled(RuntimeError):
    """Raised inside a task thread that tries to act after its task was cancelled."""


class CancelState:
    """Cancel flag for one task, plus a count of its actions currently inside the runner."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._cancelled = False
        self._in_flight = 0

    def is_set(self) -> bool:
        with self._cond:
            return self._cancelled

    def enter(self) -> None:
        """Called before every action. Check and count are one atomic step, so an action
        either started before cancel() (and is counted) or never starts."""
        with self._cond:
            if self._cancelled:
                raise TaskCancelled("task cancelled (timeout): action refused")
            self._in_flight += 1

    def leave(self) -> None:
        with self._cond:
            self._in_flight -= 1
            self._cond.notify_all()

    def cancel(self) -> int:
        """Cancel; returns how many actions were already in flight at that moment."""
        with self._cond:
            self._cancelled = True
            return self._in_flight

    def wait_idle(self, timeout: float) -> bool:
        with self._cond:
            return self._cond.wait_for(lambda: self._in_flight == 0, timeout)


_TLS = threading.local()


def current_cancel() -> Optional[CancelState]:
    """The cancel state of the coordinated task running on this thread, if any. Long-running
    handlers may poll `.is_set()`; handlers that start threads must hand it on themselves."""
    return getattr(_TLS, "cancel", None)


class _CancellableRunner:
    """Runner proxy: refuses `run_step` once the calling task has been cancelled."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def run_step(self, *a: Any, **kw: Any) -> Any:
        state = current_cancel()
        if state is None:                 # not inside a coordinated task: unchanged behaviour
            return self._inner.run_step(*a, **kw)
        state.enter()
        try:
            return self._inner.run_step(*a, **kw)
        finally:
            state.leave()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


class Worker:
    """Bus adapter around any registered SDKAgent: receives coord.task addressed to it."""

    def __init__(self, agent: SDKAgent, default_timeout: float = 30.0,
                 cancel_grace: float = 5.0) -> None:
        self.agent, self.default_timeout, self.cancel_grace = agent, default_timeout, cancel_grace
        self.group = f"worker_{agent.name}"
        self._cancelled: set = set()
        self._lock = threading.Lock()
        # JV-PERF-1061: the Coordinator's overall deadline (time.monotonic) for the pump in
        # progress; None outside a coordinated pump (then only the per-task timeout applies).
        self._deadline: Optional[float] = None

    def start(self) -> "Worker":
        runner = getattr(self.agent, "runner", None)
        if runner is not None and not isinstance(runner, _CancellableRunner):
            self.agent.runner = _CancellableRunner(runner)
        self.agent.start()
        self.agent.bus.subscribe(self.group, TASK)
        return self

    def pump(self, count: int = 10, deadline: Optional[float] = None) -> int:
        """Process up to `count` queued tasks. `deadline` (time.monotonic seconds, JV-PERF-1061)
        is the Coordinator's ONE overall deadline: every wait in this pump (the join on a task
        thread and the cancellation grace) is bounded by the time left to it as well as by the
        per-task timeout, and a task that arrives with no time left is not started."""
        self._deadline = deadline
        try:
            return self.agent.bus.process(self.group, self._on_task, count)
        finally:
            self._deadline = None

    def _left(self) -> Optional[float]:
        """Seconds left to the overall deadline (>= 0), or None when there is none."""
        return None if self._deadline is None else max(0.0, self._deadline - time.monotonic())

    def cancel(self, correlation_id: str, task_id: str) -> None:
        """Mark a task that has NOT started as cancelled: it is skipped when it arrives.
        The Coordinator calls this for every task still pending at its overall deadline."""
        with self._lock:
            self._cancelled.add((correlation_id, task_id))

    def _on_task(self, env: Envelope) -> None:
        p = env.payload
        if p.get("target") != self.agent.name:
            return
        with self._lock:
            if (env.correlation_id, p.get("task_id")) in self._cancelled:
                self._cancelled.discard((env.correlation_id, p.get("task_id")))
                return                    # already reported as timed out: never run it late
        left = self._left()
        if left is not None and left <= 0.0:
            # JV-PERF-1061: the overall deadline passed while earlier tasks ran. Not started.
            self.agent.bus.publish(env.child(RESULT, self.agent.name, {
                "task_id": p["task_id"], "target": self.agent.name, "ok": False, "summary": "",
                "error": "timeout (overall deadline reached before the task started; not run)",
                "timed_out": True}).validate())
            return
        box: Dict[str, Any] = {}
        state = CancelState()

        def run() -> None:
            _TLS.cancel = state
            try:
                box["res"] = self.agent.handle(p["task"])
            except Exception as exc:  # failure isolation
                box["err"] = f"{type(exc).__name__}: {exc}"

        # WP-03 hook (repo isolation): a new thread starts with an EMPTY context, which would drop
        # the active task workspace and let this agent's tools resolve the global workspace.
        # Run the handler in a copy of the caller's context so the task scope travels with it.
        t = threading.Thread(target=contextvars.copy_context().run, args=(run,), daemon=True)
        t.start()
        wait = p.get("timeout") or self.default_timeout
        t.join(wait if left is None else min(wait, left))   # JV-PERF-1061: both bounds
        out: Dict[str, Any] = {"task_id": p["task_id"], "target": self.agent.name}
        if t.is_alive():
            # Order matters: cancel BEFORE reporting, so nothing can start after the report.
            error = "timeout"
            left = self._left()
            grace = self.cancel_grace if left is None else min(self.cancel_grace, left)
            if state.cancel() and not state.wait_idle(grace):
                error = ("timeout (one action that started before the deadline is still "
                         "running; no further action can start)")
            out.update(ok=False, summary="", error=error, timed_out=True)
        elif "err" in box:
            out.update(ok=False, summary="", error=box["err"])
        else:
            res = box["res"]
            out.update(ok=bool(res.ok), summary=str(res.summary)[:500], error="" if res.ok else str(res.summary)[:500])
        self.agent.bus.publish(env.child(RESULT, self.agent.name, out).validate())


class Coordinator:
    def __init__(self, bus: Bus, registry: Optional[Registry] = None, source: str = "executive",
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.bus, self.registry, self.source, self.clock = bus, registry, source, clock
        self.group = f"coord_{source}"
        bus.subscribe(self.group, RESULT)

    def _resolve(self, d: Delegation) -> Optional[str]:
        if d.agent:
            return d.agent
        if d.capability and self.registry is not None:
            for e in self.registry.snapshot().by_capability(d.capability):
                if e.kind == "agent":
                    return e.name
        return None

    def run(self, delegations: List[Delegation], workers: List[Worker],
            timeout: float = 30.0) -> CoordinationReport:
        """Delegate, pump the in-process workers, aggregate. Never raises for agent failure."""
        corr = new_correlation_id()
        report = CoordinationReport(corr)
        pending: Dict[str, str] = {}
        for i, d in enumerate(delegations):
            tid = f"task-{i}"
            target = self._resolve(d)
            if target is None or all(w.agent.name != target for w in workers):
                report.results.append(TaskResult(tid, target or "?", False, error="no such agent"))
                continue
            pending[tid] = target
            self.bus.publish(Envelope(type=TASK, source=self.source, correlation_id=corr, payload={
                "task_id": tid, "target": target, "task": d.task, "timeout": d.timeout}).validate())
        deadline = self.clock() + timeout
        # JV-PERF-1061: ONE monotonic deadline, handed to every worker pump, so serial joins on
        # slow delegates cannot add up past the overall timeout. (self.clock is injectable and
        # only steers this loop; the waits inside the workers are real time.)
        mono_deadline = time.monotonic() + max(0.0, float(timeout))
        while pending and self.clock() < deadline:
            moved = sum(w.pump(deadline=mono_deadline) for w in workers)
            for dv in self.bus.poll(self.group, 50):
                p = dv.envelope.payload
                if dv.envelope.correlation_id == corr and p.get("task_id") in pending:
                    pending.pop(p["task_id"])
                    report.results.append(TaskResult(p["task_id"], p["target"], p["ok"], p.get("summary", ""),
                                                     p.get("error", ""), bool(p.get("timed_out"))))
                self.bus.ack(dv)
            if not moved and pending:
                time.sleep(0.005)
        for tid, target in pending.items():  # overall deadline hit
            for w in workers:                # cancel first, then report: never run it late
                if w.agent.name == target:
                    w.cancel(corr, tid)
            report.results.append(TaskResult(tid, target, False, error="timeout", timed_out=True))
        report.results.sort(key=lambda r: int(r.task_id.split("-")[1]))
        return report

