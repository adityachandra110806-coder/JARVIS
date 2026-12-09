from __future__ import annotations

import os
from typing import Any, Dict, Optional

from core.plan_safety import PlanBudget, PlanRejected, validate_plan_graph

from .providers import (ClaudeProvider, FakeProvider, OllamaProvider, PlannerProvider,
                        allowed_tools)

PROVIDERS = {"claude": ClaudeProvider, "ollama": OllamaProvider, "fake": FakeProvider}


class PlanRefused(Exception):
    """Plan rejected by validation; the plan is never returned."""


def get_provider(name: Optional[str] = None) -> PlannerProvider:
    name = (name if name is not None else os.environ.get("JARVIS_PLANNER_PROVIDER", "")).strip().lower()
    if name not in PROVIDERS:
        raise PlanRefused(f"unknown planner provider {name!r}; expected one of {sorted(PROVIDERS)}")
    return PROVIDERS[name]()


def plan_and_validate(provider: PlannerProvider, goal: str,
                      context: Optional[Dict[str, Any]] = None,
                      high_risk_actions=(), budget: Optional[PlanBudget] = None) -> dict:
    """Return a plan only if it passes core.plan_safety and uses only allowed tools."""
    plan = provider.plan(goal, context)
    if not isinstance(plan, dict) or not isinstance(plan.get("steps"), list):
        raise PlanRefused("malformed plan")
    steps = plan["steps"]
    if not all(isinstance(s, dict) for s in steps):
        raise PlanRefused("malformed step")
    allowed = allowed_tools(context)
    if "tools" in (context or {}) or "snapshot" in (context or {}):
        for i, s in enumerate(steps):
            if s.get("action") not in allowed:
                raise PlanRefused(f"step {i}: tool {s.get('action')!r} not in allowed tools")
    try:
        validate_plan_graph(steps, budget, high_risk_actions)
    except PlanRejected as exc:
        raise PlanRefused(str(exc)) from None
    return plan