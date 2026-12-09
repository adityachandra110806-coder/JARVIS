"""Agent SDK (P5): lifecycle, capabilities, registry registration and bus helpers.

Extracted by the rule of three from BaseAgent / SoftwareEngineeringAgent / ResearchAgent
plus the Tier 3 build agents. It subclasses BaseAgent (the existing agent files are not
edited), so an SDK agent still acts only through ``self._act`` -> runner.run_step, i.e.
every action meets the gates. Bus handling is failure-isolated: an exception in one
agent's handler is turned into an ``agent.error`` event, never propagated to peers.
"""
from __future__ import annotations

import enum
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple

from jarvis_platform.bus import Bus, Envelope, new_correlation_id
from jarvis_platform.registry import Registry, RegistryError

from .base import AgentResult, BaseAgent, register_agents


class AgentState(str, enum.Enum):
    NEW = "new"
    RUNNING = "running"
    STOPPED = "stopped"


class SDKAgent(BaseAgent):
    """BaseAgent + lifecycle + bus helper. Subclasses set ``subscriptions`` (fnmatch
    patterns of event types) and implement ``on_event`` and/or ``handle``."""
    subscriptions: Tuple[str, ...] = ()

    def __init__(self, runner: Any = None, bus: Optional[Bus] = None,
                 registry: Optional[Registry] = None, scope: Optional[str] = None) -> None:
        super().__init__(runner)
        self.bus = bus
        self.registry = registry
        self.scope = scope              # correlation id this instance serves (None = all)
        self.state = AgentState.NEW
        self.errors: List[str] = []
        self._lock = threading.Lock()

    # ---- lifecycle
    def start(self) -> "SDKAgent":
        with self._lock:
            if self.state is AgentState.RUNNING:
                return self
            if self.registry is not None:
                try:
                    register_agents(self.registry, [type(self)])
                except RegistryError as exc:
                    if "already registered" not in str(exc):
                        raise
            if self.bus is not None:
                for pattern in self.subscriptions:
                    self.bus.subscribe(self.name, pattern)
            self.state = AgentState.RUNNING
        return self

    def stop(self) -> None:
        with self._lock:
            self.state = AgentState.STOPPED

    @property
    def running(self) -> bool:
        return self.state is AgentState.RUNNING

    def has_capability(self, cap: str) -> bool:
        return cap in self.capabilities

    # ---- bus helpers
    def publish(self, etype: str, payload: Dict[str, Any], *, cause: Optional[Envelope] = None,
                correlation_id: Optional[str] = None) -> Envelope:
        if self.bus is None:
            raise RuntimeError(f"{self.name}: no bus")
        if cause is not None:
            env = cause.child(etype, self.name, payload)
        else:
            env = Envelope(type=etype, source=self.name, payload=payload,
                           correlation_id=correlation_id or self.scope or new_correlation_id())
        self.bus.publish(env.validate())
        return env

    def pump(self, count: int = 10) -> int:
        """Deliver up to ``count`` queued events to this agent once. Returns handled count."""
        if self.bus is None or not self.running:
            return 0
        return self.bus.process(self.name, self._dispatch, count)

    def _dispatch(self, env: Envelope) -> None:
        if self.scope is not None and env.correlation_id != self.scope:
            return
        try:
            self.on_event(env)
        except Exception as exc:  # failure isolation: report, never propagate
            msg = f"{type(exc).__name__}: {exc}"
            self.errors.append(msg)
            try:
                self.publish("agent.error", {"agent": self.name, "event": env.type, "error": msg},
                             cause=env)
            except Exception:
                pass

    def on_event(self, env: Envelope) -> None:  # pragma: no cover - overridden
        return None

    def handle(self, task: Dict[str, Any]) -> AgentResult:
        return AgentResult(False, f"{self.name}: no direct task handling")

    # ---- gated action with result access
    def act_result(self, action: str, args: Dict[str, Any], description: str, **extra: Any):
        """Run one gated step; returns (ok, outcome, result_dict)."""
        o = self._act(action, args, description, **extra)
        res = getattr(o, "result", None)
        res = res if isinstance(res, dict) else {}
        ok = self._ok(o) and res.get("ok", True) is not False
        return ok, o, res
