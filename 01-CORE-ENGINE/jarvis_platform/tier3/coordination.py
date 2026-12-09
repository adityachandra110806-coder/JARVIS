"""Multi-agent coordination: the Executive delegates sub-tasks to registered agents over
the bus, aggregates results, enforces timeouts, and isolates failures.

Protocol: ``coord.task`` {task_id, target, task} -> worker -> ``coord.result``
{task_id, target, ok, summary, error}. Workers run BaseAgent.handle (which acts only via
gated steps) in a thread so a hung agent costs only its own timeout.
"""
from __future__ import annotations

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


class Worker:
    """Bus adapter around any registered SDKAgent: receives coord.task addressed to it."""

    def __init__(self, agent: SDKAgent, default_timeout: float = 30.0) -> None:
        self.agent, self.default_timeout = agent, default_timeout
        self.group = f"worker_{agent.name}"

    def start(self) -> "Worker":
        self.agent.start()
        self.agent.bus.subscribe(self.group, TASK)
        return self

    def pump(self, count: int = 10) -> int:
        return self.agent.bus.process(self.group, self._on_task, count)

    def _on_task(self, env: Envelope) -> None:
        p = env.payload
        if p.get("target") != self.agent.name:
            return
        box: Dict[str, Any] = {}

        def run() -> None:
            try:
                box["res"] = self.agent.handle(p["task"])
            except Exception as exc:  # failure isolation
                box["err"] = f"{type(exc).__name__}: {exc}"

        t = threading.Thread(target=run, daemon=True)
        t.start()
        t.join(p.get("timeout") or self.default_timeout)
        out: Dict[str, Any] = {"task_id": p["task_id"], "target": self.agent.name}
        if t.is_alive():
            out.update(ok=False, summary="", error="timeout", timed_out=True)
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
        while pending and self.clock() < deadline:
            moved = sum(w.pump() for w in workers)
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
            report.results.append(TaskResult(tid, target, False, error="timeout", timed_out=True))
        report.results.sort(key=lambda r: int(r.task_id.split("-")[1]))
        return report

