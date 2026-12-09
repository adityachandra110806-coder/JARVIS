"""Minimal shared agent interface. Agents never act directly: they build steps and hand
them to an injected runner (MissionRunner.run_step), so every action meets the gates."""
from __future__ import annotations

import abc
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple

from jarvis_platform.registry import Registry, RegistryEntry, RegistryError


@dataclass
class AgentResult:
    ok: bool
    summary: str
    outcomes: List[Any] = field(default_factory=list)


class BaseAgent(abc.ABC):
    name: str = ""
    version: str = "0.1"
    tier: int = 3                       # highest tier of any action this agent may request
    capabilities: Tuple[str, ...] = ()
    tool_tiers: Dict[str, int] = {}     # action -> declared tier

    def __init__(self, runner: Any) -> None:
        self.runner = runner
        self._n = 0

    @abc.abstractmethod
    def handle(self, task: Dict[str, Any]) -> AgentResult: ...

    def _act(self, action: str, args: Dict[str, Any], description: str,
             **extra: Any) -> Any:
        if action not in self.tool_tiers:
            raise ValueError(f"{self.name}: action {action!r} not in this agent's tools")
        step = {"step_id": f"{self.name}-{self._n}", "action": action,
                "risk_tier": self.tool_tiers[action], "description": description, "args": args}
        step.update(extra)
        idx, self._n = self._n, self._n + 1
        return self.runner.run_step(step, idx)

    @staticmethod
    def _ok(outcome: Any) -> bool:
        return getattr(getattr(outcome, "status", None), "value", None) in ("dispatched", "skipped")


def register_agents(registry: Registry, agents: List[type]) -> None:
    """Register agent classes, plus their tools with the declared tiers (tools already
    present are left alone; the registry itself refuses a tier below the kernel's record)."""
    for cls in agents:
        registry.register(RegistryEntry(cls.name, "agent", cls.version, cls.tier,
                                        tuple(cls.capabilities)))
        for tool, tier in cls.tool_tiers.items():
            try:
                registry.register(RegistryEntry(tool, "tool", cls.version, tier, (f"{tool}",)))
            except RegistryError as exc:
                if "already registered" not in str(exc):
                    raise
