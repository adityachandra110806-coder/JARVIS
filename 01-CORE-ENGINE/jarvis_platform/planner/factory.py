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


HIGH_RISK_TIER = 3

# JV-REL-852 (Council fix1215-w1 item 9): step keys that GOVERN kernel gates and that a model
# plan must never set. MissionRunner reads `side_effect_free` and `verifier` for the "never
# silently re-run" resume decision, and `service` / `dependencies_healthy` for the recovery
# path. They are dropped from every model step at this boundary (initial and revision plans go
# through plan_with_catalog), so the kernel sees its fail-closed defaults instead of a claim.
# Trusted, non-model callers that build steps themselves (agents) do not pass through here.
MODEL_GATE_KEYS = frozenset({"side_effect_free", "verifier", "dependencies_healthy", "service"})


def plan_with_catalog(provider: PlannerProvider, goal: str, context: Optional[Dict[str, Any]],
                      catalog: Dict[str, Dict[str, Any]], budget: Optional[PlanBudget] = None) -> dict:
    """Production planning against the dispatcher's real tool catalog {action: {"tier", "description"}}.

    * The planner is told the tools (and their tiers); a caller-supplied `tools` list may only narrow.
    * A step naming an action outside the catalog is refused here, at planning.
    * Tools registered at tier >= 3 are the high-risk set, so the plan_safety high-risk cap applies.
    * Each step's `risk_tier` becomes max(declared, registered tier): the registered tier is a FLOOR,
      whatever the planner declared (or omitted). This stamped tier is what the kernel gates, the
      approval prompt and the audit trail see. A non-integer declared tier is refused.
    * MODEL_GATE_KEYS are removed from every step (JV-REL-852): a model cannot claim its own
      step is side-effect free, verified, a service recovery or dependency-healthy.
    """
    if not isinstance(catalog, dict):
        raise PlanRefused("no tool catalog: planning refused")
    ctx = dict(context or {})
    names = set(catalog)
    if "tools" in ctx:
        try:
            names &= set(ctx["tools"])
        except TypeError:
            raise PlanRefused("context tools must be a list of names") from None
    ctx["tools"] = sorted(names)
    ctx.pop("snapshot", None)
    ctx["tool_catalog"] = {n: catalog[n] for n in ctx["tools"]}
    high = {n for n in names if catalog[n].get("tier", HIGH_RISK_TIER) >= HIGH_RISK_TIER}
    plan = plan_and_validate(provider, goal, ctx, high_risk_actions=high, budget=budget)
    steps = []
    for i, s in enumerate(plan["steps"]):
        floor = catalog[s["action"]].get("tier", HIGH_RISK_TIER)
        declared = s.get("risk_tier", floor)
        if isinstance(declared, bool) or not isinstance(declared, int):
            raise PlanRefused(f"step {i}: risk_tier must be an integer")
        st = {k: v for k, v in s.items() if k not in MODEL_GATE_KEYS}
        st["risk_tier"] = max(declared, floor)
        steps.append(st)
    out = dict(plan)
    out["steps"] = steps
    return out