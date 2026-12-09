from __future__ import annotations

from typing import Any, Dict

from .base import AgentResult, BaseAgent


class ResearchAgent(BaseAgent):
    """Fetch sources and record notes, each as a gated step."""
    name = "research"
    tier = 2
    capabilities = ("research.fetch", "research.note")
    tool_tiers = {"web_fetch": 2, "memory_write": 1}

    def handle(self, task: Dict[str, Any]) -> AgentResult:
        kind = task.get("kind")
        if kind == "fetch":
            o = self._act("web_fetch", {"url": task["url"]}, f"fetch {task['url']}",
                          side_effect_free=True)
        elif kind == "note":
            o = self._act("memory_write", {"key": task["key"], "value": task["value"]},
                          "record research note", side_effect_free=False)
        else:
            return AgentResult(False, f"unsupported task kind {kind!r}")
        return AgentResult(self._ok(o), f"{kind}: {o.status.value}", [o])
