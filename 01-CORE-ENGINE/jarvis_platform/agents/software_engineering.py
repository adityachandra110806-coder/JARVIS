from __future__ import annotations

from typing import Any, Dict

from .base import AgentResult, BaseAgent


class SoftwareEngineeringAgent(BaseAgent):
    """Write/read files and run a test command, each as a gated step."""
    name = "software_engineering"
    tier = 3
    capabilities = ("code.write", "code.read", "code.test")
    tool_tiers = {"read_file": 1, "write_file": 2, "run_python": 3}

    def handle(self, task: Dict[str, Any]) -> AgentResult:
        kind = task.get("kind")
        if kind == "write_code":
            o = self._act("write_file", {"path": task["path"], "content": task["content"]},
                          f"write {task['path']}", write_paths=[task["path"]],
                          side_effect_free=False)
        elif kind == "read_code":
            o = self._act("read_file", {"path": task["path"]}, f"read {task['path']}",
                          side_effect_free=True)
        elif kind == "run_tests":
            o = self._act("run_python", {"code": task["code"]}, "run python for tests",
                          side_effect_free=False)
        else:
            return AgentResult(False, f"unsupported task kind {kind!r}")
        return AgentResult(self._ok(o), f"{kind}: {o.status.value}", [o])
