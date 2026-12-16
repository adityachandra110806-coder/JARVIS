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


# JV-ARCH-601 (COUNCIL-fix1215-w4 item 5; COUNCIL-fix1215-w11 item 2; design 4.1, B3): tools that
# exist only inside the step-wise loop's task binding. The one-shot planner is never shown them
# and refuses a plan that names one. Same set as jarvis_platform.tools.repo.STEPWISE_ONLY_ACTIONS
# (a test pins the equality; the planner does not import the tool module).
STEPWISE_ONLY_ACTIONS = frozenset({"repo_list", "repo_read", "repo_apply_patch"})


def _without_stepwise_only(context: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The one-shot context with every step-wise-only tool removed from `tools` and
    `tool_catalog` (a caller-supplied list cannot put them back)."""
    if not isinstance(context, dict):
        return context
    ctx = dict(context)
    tools = ctx.get("tools")
    if isinstance(tools, (list, tuple, set, frozenset)):
        ctx["tools"] = [t for t in tools if t not in STEPWISE_ONLY_ACTIONS]
    cat = ctx.get("tool_catalog")
    if isinstance(cat, dict):
        ctx["tool_catalog"] = {k: v for k, v in cat.items() if k not in STEPWISE_ONLY_ACTIONS}
    return ctx


def plan_and_validate(provider: PlannerProvider, goal: str,
                      context: Optional[Dict[str, Any]] = None,
                      high_risk_actions=(), budget: Optional[PlanBudget] = None) -> dict:
    """Return a plan only if it passes core.plan_safety and uses only allowed tools.
    One-shot only: step-wise-only tools are neither shown nor accepted."""
    context = _without_stepwise_only(context)
    plan = provider.plan(goal, context)
    if not isinstance(plan, dict) or not isinstance(plan.get("steps"), list):
        raise PlanRefused("malformed plan")
    steps = plan["steps"]
    if not all(isinstance(s, dict) for s in steps):
        raise PlanRefused("malformed step")
    for i, s in enumerate(steps):
        a = s.get("action")
        if isinstance(a, str) and a in STEPWISE_ONLY_ACTIONS:
            raise PlanRefused(f"step {i}: tool {a!r} is step-wise only")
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
    names = set(catalog) - STEPWISE_ONLY_ACTIONS      # never shown to the one-shot model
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