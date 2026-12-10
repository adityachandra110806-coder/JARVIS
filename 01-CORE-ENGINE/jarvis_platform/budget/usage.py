"""Model-usage capture (roadmap WP-06; AUD-1211-014): a provider wrapper that checks the task budget
before every model call and records the tokens the provider's API reported, with an estimated cost.

Cost is an ESTIMATE from a CONFIGURED price table (USD per million tokens). The built-in table holds
published list prices as written down on 2026-11-03; it is configuration, not a measurement and not
billing data. Override or extend it with JARVIS_BUDGET_PRICES_FILE (path to a JSON file) or
JARVIS_BUDGET_PRICES_JSON (inline JSON), shape:
    {"claude": {"claude-sonnet-5-5": {"input_per_mtok": 2.0, "output_per_mtok": 10.0}},
     "ollama": {"*": {"input_per_mtok": 0, "output_per_mtok": 0}}}
"""
from __future__ import annotations

import json
import os
from typing import Any, Callable, Dict, Mapping, Optional

from .guard import BudgetGuard

PRICE_BASIS = "configured (list prices recorded 2026-11-03; not measured, not billing data)"
UNATTRIBUTED = "unattributed"   # a model call made outside any budgeted task


def _p(i: float, o: float) -> Dict[str, float]:
    return {"input_per_mtok": i, "output_per_mtok": o}


DEFAULT_PRICES: Dict[str, Dict[str, Dict[str, float]]] = {
    "claude": {
        "claude-fable-5-2": _p(8.0, 40.0), "claude-fable-5-1": _p(10.0, 50.0),
        "claude-fable-5": _p(10.0, 50.0),
        "claude-opus-5-5": _p(4.0, 20.0), "claude-opus-5": _p(5.0, 25.0),
        "claude-opus-4-8": _p(5.0, 25.0), "claude-opus-4-7": _p(5.0, 25.0),
        "claude-opus-4-6": _p(5.0, 25.0),
        "claude-sonnet-5-5": _p(2.0, 10.0), "claude-sonnet-5": _p(2.0, 10.0),
        "claude-sonnet-4-6": _p(3.0, 15.0),
        "claude-haiku-5-5": _p(0.10, 0.50), "claude-haiku-4-5": _p(1.0, 5.0),
    },
    # Local inference: no per-token charge is configured (electricity/hardware are not modelled).
    "ollama": {"*": _p(0.0, 0.0)},
}


def _valid_entry(e: Any) -> bool:
    if not isinstance(e, Mapping):
        return False
    for k in ("input_per_mtok", "output_per_mtok"):
        v = e.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 or v != v or v == float("inf"):
            return False
    return True


class PriceTable:
    """{provider: {model | "*": {"input_per_mtok", "output_per_mtok"}}}. `error` names a configured
    override that could not be used (the built-in table is then used unchanged, never a partial one)."""

    def __init__(self, table: Optional[Mapping[str, Any]] = None, error: str = "") -> None:
        self.table = {p: dict(m) for p, m in (DEFAULT_PRICES if table is None else table).items()}
        self.error = error
        self.basis = PRICE_BASIS

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "PriceTable":
        e = os.environ if env is None else env
        raw, src = None, ""
        try:
            if e.get("JARVIS_BUDGET_PRICES_FILE"):
                src = "JARVIS_BUDGET_PRICES_FILE"
                with open(e["JARVIS_BUDGET_PRICES_FILE"], encoding="utf-8") as f:
                    raw = json.load(f)
            elif e.get("JARVIS_BUDGET_PRICES_JSON"):
                src = "JARVIS_BUDGET_PRICES_JSON"
                raw = json.loads(e["JARVIS_BUDGET_PRICES_JSON"])
        except (OSError, ValueError) as exc:
            return cls(error=f"{src} unusable: {type(exc).__name__}")
        if raw is None:
            return cls()
        if not isinstance(raw, Mapping) or not all(
                isinstance(m, Mapping) and all(_valid_entry(x) for x in m.values())
                for m in raw.values()):
            return cls(error=f"{src} unusable: bad shape")
        merged = {p: dict(m) for p, m in DEFAULT_PRICES.items()}
        for prov, models in raw.items():
            merged.setdefault(str(prov), {}).update(
                {str(k): {"input_per_mtok": float(v["input_per_mtok"]),
                          "output_per_mtok": float(v["output_per_mtok"])} for k, v in models.items()})
        return cls(merged)

    def entry(self, provider: str, model: str) -> Optional[Dict[str, float]]:
        models = self.table.get(provider)
        if not models:
            return None
        if model in models:
            return models[model]
        if "*" in models:
            return models["*"]
        # Unknown model of a known provider: the provider's HIGHEST configured prices, so an
        # unlisted model can only be over-estimated against the cost limit, never under-estimated.
        return {"input_per_mtok": max(m["input_per_mtok"] for m in models.values()),
                "output_per_mtok": max(m["output_per_mtok"] for m in models.values())}

    def cost(self, provider: str, model: str, input_tokens: int, output_tokens: int) -> Optional[float]:
        """Estimated USD, or None when the provider has no configured price at all."""
        e = self.entry(provider, model)
        if e is None:
            return None
        return (input_tokens * e["input_per_mtok"] + output_tokens * e["output_per_mtok"]) / 1_000_000.0


class MeteredProvider:
    """Wraps a planner provider (ClaudeProvider / OllamaProvider / any with plan()/complete()).

    Before each call: BudgetGuard.check(task, "model_call") for the task current on this thread
    (`current_task()`; None = a call outside any budgeted task: recorded as "unattributed", not
    checked). After each call: the provider's `last_usage` (token counts read from the API response)
    is recorded with the estimated cost. A provider that reports no usage (the offline FakeProvider)
    records nothing. The task's budget is removed from the context handed to the provider: the model
    is never shown its limits."""

    def __init__(self, inner: Any, guard: BudgetGuard, current_task: Callable[[], Optional[str]],
                 prices: Optional[PriceTable] = None) -> None:
        self.inner, self.guard, self.current_task = inner, guard, current_task
        self.prices = prices or PriceTable.from_env()

    def __getattr__(self, name: str) -> Any:   # name, model, ... of the wrapped provider
        return getattr(self.inner, name)

    def _metered(self, call: Callable[[], Any]) -> Any:
        task = self.current_task()
        if task:
            self.guard.check(task, "model_call")   # raises BudgetExceeded: the call is never made
        try:
            self.inner.last_usage = None
        except Exception:
            pass
        try:
            return call()
        finally:
            u = getattr(self.inner, "last_usage", None)
            if isinstance(u, Mapping):
                tin, tout = int(u.get("input_tokens") or 0), int(u.get("output_tokens") or 0)
                prov = str(getattr(self.inner, "name", "unknown"))
                model = str(getattr(self.inner, "model", "") or "unknown")
                self.guard.record_usage(task or UNATTRIBUTED, prov, model, tin, tout,
                                        self.prices.cost(prov, model, tin, tout))

    @staticmethod
    def _without_budget(context: Any) -> Any:
        if isinstance(context, dict) and isinstance(context.get("task"), dict) \
                and "budget" in context["task"]:
            context = dict(context)
            context["task"] = {k: v for k, v in context["task"].items() if k != "budget"}
        return context

    def plan(self, goal: str, context: Optional[Dict[str, Any]] = None) -> dict:
        ctx = self._without_budget(context)
        return self._metered(lambda: self.inner.plan(goal, ctx))

    def complete(self, system: str, user: str) -> str:
        return self._metered(lambda: self.inner.complete(system, user))
