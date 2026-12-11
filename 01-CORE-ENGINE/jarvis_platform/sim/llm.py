"""Scripted 'LLM': deterministic planner / role-LLM / classifier / answerer. Not a language model."""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from jarvis_platform.planner.providers import PlannerProvider, ProviderError


class ScriptedProvider(PlannerProvider):
    """Maps an exact goal string to a fixed list of steps. Unknown goals are refused (fail closed)."""
    name = "scripted"

    def __init__(self, tier_of: Callable[[str], Optional[int]]) -> None:
        self._tier_of = tier_of
        self.scripts: Dict[str, List[dict]] = {}
        self.calls: List[tuple] = []

    def script(self, goal: str, steps: List[dict]) -> None:
        """steps: dicts with action/args and optional overrides (risk_tier, write_paths, ...).
        Missing risk_tier is taken from the registered tool tier (so an honest planner)."""
        out = []
        for i, s in enumerate(steps):
            st = dict(s)
            st.setdefault("step_id", f"step-{i}")
            tier = self._tier_of(st.get("action", ""))
            if "risk_tier" not in st:
                st["risk_tier"] = tier if tier is not None else 1
            st.setdefault("description", f"{st.get('action')} (scripted)")
            st.setdefault("side_effect_free", st["risk_tier"] == 0)
            out.append(st)
        self.scripts[goal] = out

    def plan(self, goal: str, context: Optional[Dict[str, Any]] = None) -> dict:
        self.calls.append((goal, dict(context or {})))
        if goal not in self.scripts:
            raise ProviderError("scripted provider has no plan for this goal")
        return {"goal": goal, "steps": [dict(s) for s in self.scripts[goal]]}


class ScriptedRoleLLM:
    """RoleLLM for the BuildPipeline: requirements -> architect -> engineer for a small todo app."""

    APP = 'TITLE = "SIM Todo"\n\ndef add(items, x):\n    return items + [x]\n'
    TEST = "import app\n\ndef test_add():\n    assert app.add([], 1) == [1]\n"

    def __init__(self) -> None:
        self.roles: List[str] = []

    def plan(self, goal: str, context: Dict[str, Any]) -> Dict[str, Any]:
        role = context["role"]
        self.roles.append(role)
        if role == "requirements":
            return {"name": "sim_todo", "title": "SIM Todo", "description": goal, "features": ["add item"]}
        if role == "architect":
            return {"files": [{"path": "app.py", "purpose": "logic"}, {"path": "test_app.py", "purpose": "tests"}]}
        return {"files": [{"path": "app.py", "content": self.APP}, {"path": "test_app.py", "content": self.TEST}]}


def make_classifier(provider: ScriptedProvider):
    from jarvis_platform.executive.agent import Decision

    def classify(message: str, history: List[str]):
        return Decision("mission", goal=message) if message in provider.scripts else Decision("answer")
    return classify


def scripted_answerer(message: str, persona: Dict[str, Any], history: List[str]) -> str:
    return f"{persona.get('name', 'JARVIS')} (scripted answer): I heard '{message[:60]}'."
