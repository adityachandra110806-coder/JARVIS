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
import random
import threading
import time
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

    def ceiling_cost(self, input_tokens: int, output_tokens: int) -> float:
        """Estimated USD at the HIGHEST prices configured anywhere in the table. Used for a call
        inside a budgeted task whose provider has no configured price, so that an unpriced provider
        cannot escape the cost limit (it is over-estimated, never counted as $0)."""
        entries = [e for models in self.table.values() for e in models.values()]
        if not entries:
            return 0.0
        return (input_tokens * max(e["input_per_mtok"] for e in entries)
                + output_tokens * max(e["output_per_mtok"] for e in entries)) / 1_000_000.0


# JV-GOV-406: reservation bounds for a provider that does not declare max_tokens, and the fixed
# per-request overhead added to the input bound (role markers, message framing).
DEFAULT_OUTPUT_BOUND = 8192
REQUEST_OVERHEAD_TOKENS = 64


def _plan_system_prompt(ctx: Any) -> str:
    """The system prompt a planner provider builds for `ctx` (for the input bound only)."""
    try:
        from jarvis_platform.planner.providers import (allowed_tools, build_system_prompt,
                                                       tool_catalog_of)
        return build_system_prompt(allowed_tools(ctx), (ctx or {}).get("lessons_block", ""),
                                   tool_catalog_of(ctx))
    except Exception:   # noqa: BLE001 - the context dump below still bounds the request text
        return ""


class CallMeter:
    """Budget check + usage record for ONE model call, wherever the call is made (the planner
    provider, the vision tool's direct Claude call, the tier-3 build roles).

    before(): BudgetGuard.check(task, "model_call") for the task current on this thread; returns
    that task id. None = a call outside any budgeted task: no per-task limit, but it is admitted
    against the UTC-day ceiling of the whole store (JV-GOV-402). Raises BudgetExceeded, and
    then the call must not be made.
    record(): one usage row with the estimated cost. Inside a task a provider with no configured
    price is charged at the table's highest prices (never $0), and a failure to record is raised
    (fail closed: unrecorded usage would be unbudgeted usage). Outside a task the row goes to
    "unattributed" with cost NULL when unpriced; a failure to record there is kept in
    `last_record_error` and does not break the caller (no budget applies outside a task).

    JV-REL-103 (Council fix1215-w1 item 4): `kill_switch` is the production kill switch, injected
    by attach_budget(). before() asks it FIRST, inside or outside a task: after a HALT it raises
    core.safety.SystemHalted and the call must not be made. Fail closed: a kill switch that cannot
    be read counts as halted. None (no daemon: unit tests, library use) = no halt check here."""

    def __init__(self, guard: BudgetGuard, current_task: Callable[[], Optional[str]],
                 prices: Optional[PriceTable] = None, kill_switch: Any = None,
                 cancelled: Optional[Callable[[], bool]] = None) -> None:
        if kill_switch is not None and not callable(getattr(kill_switch, "assert_running", None)):
            raise TypeError("CallMeter kill_switch needs assert_running()")
        self.guard, self.current_task = guard, current_task
        self.prices = prices or PriceTable.from_env()
        self.kill_switch = kill_switch
        # () -> True when the mission running on this thread was cancelled (JV-PERF-608: read
        # before a retry attempt). None = no cancellation source (no daemon).
        self.cancelled = cancelled
        self.last_record_error = ""
        self._tl = threading.local()             # JV-GOV-406: this thread's open reservation

    def assert_running(self) -> None:
        """Raises core.safety.SystemHalted when halted or when the kill switch cannot be read."""
        ks = self.kill_switch
        if ks is None:
            return
        from core.safety import SystemHalted
        try:
            ks.assert_running("metered model call")
        except SystemHalted:
            raise
        except Exception as exc:
            raise SystemHalted(f"kill switch unreadable ({type(exc).__name__}): metered model "
                               "call refused") from None

    def _task_cost(self, provider: str, model: str, tin: int, tout: int) -> float:
        cost = self.prices.cost(provider, model, tin, tout)
        return self.prices.ceiling_cost(tin, tout) if cost is None else cost

    def before(self, bound: Optional[tuple] = None) -> Optional[str]:
        """`bound` (JV-GOV-406) = (provider, model, input token bound, output token bound) of the
        attempt about to be sent: inside a task it is RESERVED atomically (BudgetGuard.reserve,
        which also runs the "model_call" check and the UTC-day admission) and the attempt is
        refused before dispatch when it might overshoot a ceiling. None = the caller cannot bound
        its call: only the plain check (as before)."""
        self.assert_running()                      # HALT: no budget check, no call, no record
        task = self.current_task() or None
        self._tl.rid = None
        if task:
            if bound is None:
                self.guard.check(task, "model_call")   # raises BudgetExceeded: the call is never made
            else:
                prov, model, tin, tout = str(bound[0]), str(bound[1]), int(bound[2]), int(bound[3])
                self._tl.rid = self.guard.reserve(task, tin, tout,
                                                  self._task_cost(prov, model, tin, tout))
        else:
            # JV-GOV-402 (Council fix1215 W10 item 3(iv)): a paid call with no current task gets
            # the same durable UTC-day admission and reservation. BudgetExceeded("daily_cost"):
            # the call is never made.
            self.guard.admit_daily(UNATTRIBUTED)
        return task

    def record(self, task: Optional[str], provider: str, model: str, usage: Any,
               sent: bool = True) -> None:
        """`usage` = {"input_tokens", "output_tokens"} as the API reported them; anything else
        (a provider that reports no usage) records nothing, unless this thread holds a
        reservation (JV-GOV-406 / JV-REL-408): then a reported usage settles it, an attempt that
        was sent with unknown usage is charged the reserved bound once, and an attempt known not
        to have been sent (`sent=False`) releases it.

        JV-GOV-402 (W10 item 3(iv)): a usage row reconciles the day's reservation of this call
        (BudgetGuard.record_usage). An attempt that completed with no usable usage (it failed, or
        the provider reported none) and was not charged gives back its OWN day reservation only:
        the one this thread holds for this task (or for "unattributed"), never a concurrent
        call's."""
        prov, model = str(provider or "unknown"), str(model or "unknown")
        rid, self._tl.rid = getattr(self._tl, "rid", None), None
        if rid is not None:
            if isinstance(usage, Mapping):
                tin, tout = int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0)
                self.guard.settle(rid, prov, model, (tin, tout, self._task_cost(prov, model, tin, tout)))
            elif sent:
                self.guard.settle(rid, prov, model, None)
            else:
                self.guard.release(rid)
                try:                       # not sent: no usage row, so give the day slot back
                    self.guard.release_own_daily(task or UNATTRIBUTED)
                except Exception as exc:   # the reservation then stays until its TTL (over-counted)
                    self.last_record_error = type(exc).__name__
            return
        if not isinstance(usage, Mapping):
            try:
                self.guard.release_own_daily(task or UNATTRIBUTED)
            except Exception as exc:   # the reservation then stays until its TTL (over-counted)
                self.last_record_error = type(exc).__name__
            return
        tin, tout = int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0)
        cost = self.prices.cost(prov, model, tin, tout)
        if task:
            if cost is None:
                cost = self.prices.ceiling_cost(tin, tout)
            self.guard.record_usage(task, prov, model, tin, tout, cost)
            return
        try:
            self.guard.record_usage(UNATTRIBUTED, prov, model, tin, tout, cost)
        except Exception as exc:
            self.last_record_error = type(exc).__name__


# The meter of the running daemon (set by attach_budget; the latest daemon in the process wins).
# Model callers that have no provider object of their own to wrap (tools/batch2/vision.py) and
# callers built outside build_daemon (tier3 ProviderRoleLLM) read it at call time. None = no budget
# supervision in this process (unit tests, tools used outside a daemon): calls are not metered.
_ACTIVE: Optional[CallMeter] = None


def set_active_meter(meter: Optional[CallMeter]) -> None:
    global _ACTIVE
    _ACTIVE = meter


def active_meter() -> Optional[CallMeter]:
    return _ACTIVE


# JV-PERF-608 (Council fix1215-w3 item 21): a transient provider failure is retried at most
# MAX_TRANSIENT_RETRIES times, with a jittered delay. Fixed in code, not configurable.
MAX_TRANSIENT_RETRIES = 2
RETRY_BASE_S = 1.0          # delay before retry n: RETRY_BASE_S * 2**(n-1), times 0.5..1.0 (jitter)
_sleep = time.sleep         # module seams, replaced in tests only
_jitter = random.random


def retry_delay(n: int) -> float:
    """Seconds to wait before retry `n` (1-based): 0.5-1.0 s, then 1.0-2.0 s."""
    return RETRY_BASE_S * (2 ** (n - 1)) * (0.5 + 0.5 * min(1.0, max(0.0, float(_jitter()))))


def _is_transient(exc: BaseException) -> bool:
    try:
        from jarvis_platform.planner.providers import ProviderTransient
    except ImportError:
        return False
    return isinstance(exc, ProviderTransient)


def price_table_status(env: Optional[Mapping[str, str]] = None) -> Dict[str, Any]:
    """JV-MNT-411: whether cost estimates use the configured price table or fell back to the
    built-in prices. The running meter's table when there is one, else the environment's.
    {"fallback": bool, "error": safe diagnostic ('' when none)}. Never raises."""
    try:
        meter = active_meter() if env is None else None
        prices = meter.prices if meter is not None else PriceTable.from_env(env)
        err = str(getattr(prices, "error", "") or "")
    except Exception as exc:   # noqa: BLE001
        err = f"price table unreadable: {type(exc).__name__}"
    return {"fallback": bool(err), "error": err[:200]}


class MeteredProvider:
    """Wraps a planner provider (ClaudeProvider / OllamaProvider / any with plan()/complete()).

    Before each call: BudgetGuard.check(task, "model_call") for the task current on this thread
    (`current_task()`; None = a call outside any budgeted task: recorded as "unattributed", and
    admitted against the UTC-day ceiling only, JV-GOV-402). After each call: the provider's
    `last_usage` (token counts read from the API response)
    is recorded with the estimated cost. A provider that reports no usage (the offline FakeProvider)
    records nothing. The task's budget is removed from the context handed to the provider: the model
    is never shown its limits.

    JV-PERF-608: a call that fails with planner.providers.ProviderTransient (rate limit, timeout,
    server error, overload) is tried again, at most MAX_TRANSIENT_RETRIES more times, after a
    jittered delay. EVERY attempt goes through meter.before() (HALT, fail closed; then the task's
    budget) and is recorded once; a cancelled mission is not retried. Any other failure, and a
    transient one after the last retry, is raised unchanged."""

    def __init__(self, inner: Any, guard: BudgetGuard, current_task: Callable[[], Optional[str]],
                 prices: Optional[PriceTable] = None, kill_switch: Any = None,
                 cancelled: Optional[Callable[[], bool]] = None) -> None:
        self.inner, self.guard, self.current_task = inner, guard, current_task
        # JV-REL-103 halt check; JV-PERF-608 cancellation source
        self.meter = CallMeter(guard, current_task, prices, kill_switch, cancelled)
        self.prices = self.meter.prices

    def __getattr__(self, name: str) -> Any:   # name, model, ... of the wrapped provider
        return getattr(self.inner, name)

    def _is_cancelled(self) -> bool:
        fn = self.meter.cancelled
        if fn is None:
            return False
        try:
            return bool(fn())
        except Exception:
            return True      # cannot tell: do not spend another call

    def _bound(self, *texts: Any) -> Optional[tuple]:
        """JV-GOV-406: a conservative bound of one attempt: input = UTF-8 bytes of everything the
        request can carry (a token is at least one byte) plus a fixed overhead; output = the
        provider's max_tokens, else DEFAULT_OUTPUT_BOUND. None for a provider that declares it
        makes no model call (the offline FakeProvider): nothing to reserve or charge."""
        if getattr(self.inner, "calls_a_model", True) is False:
            return None
        size = sum(len(json.dumps(t, default=str, ensure_ascii=False).encode("utf-8"))
                   for t in texts)
        out = getattr(self.inner, "max_tokens", None)
        if isinstance(out, bool) or not isinstance(out, int) or out <= 0:
            out = DEFAULT_OUTPUT_BOUND
        return (getattr(self.inner, "name", "unknown"), getattr(self.inner, "model", "") or "unknown",
                size + REQUEST_OVERHEAD_TOKENS, out)

    def _metered(self, call: Callable[[], Any], bound: Optional[tuple] = None) -> Any:
        """COUNCIL-fix1215-w15 item 5 (JV-GOV-406 x JV-PERF-608): the bounded retry loop, with
        each attempt reserved and accounted on its own. Per attempt: HALT, then the budget and
        the attempt's own reservation (meter.before(bound)); a cancelled mission makes no further
        attempt; then exactly one meter.record(..., sent=) for the admitted attempt (known usage
        reconciled, a sent attempt with unknown usage charged its reserved bound, a known
        pre-dispatch failure released). A refused reservation raises before any call or record;
        earlier attempts keep their charge. SDK retries stay off (providers.CLAUDE_SDK_MAX_RETRIES)."""
        from jarvis_platform.planner.providers import ProviderNotSent   # lazy: no import cycle
        retries = 0
        while True:
            task = self.meter.before(bound)   # HALT, then budget + reservation: EVERY attempt
            try:
                self.inner.last_usage = None
            except Exception:
                pass
            sent = True
            try:
                return call()
            except ProviderNotSent:
                sent = False   # JV-REL-408: failed before dispatch: the reservation is released
                raise
            except Exception as exc:
                if retries >= MAX_TRANSIENT_RETRIES or not _is_transient(exc) \
                        or self._is_cancelled():
                    raise
                failure = exc
            finally:                          # each admitted attempt is accounted once
                self.meter.record(task, getattr(self.inner, "name", "unknown"),
                                  getattr(self.inner, "model", "") or "unknown",
                                  getattr(self.inner, "last_usage", None), sent=sent)
            retries += 1
            _sleep(retry_delay(retries))
            if self._is_cancelled():          # cancelled while waiting: no further attempt
                raise failure

    @staticmethod
    def _without_budget(context: Any) -> Any:
        if isinstance(context, dict) and isinstance(context.get("task"), dict) \
                and "budget" in context["task"]:
            context = dict(context)
            context["task"] = {k: v for k, v in context["task"].items() if k != "budget"}
        return context

    def plan(self, goal: str, context: Optional[Dict[str, Any]] = None) -> dict:
        ctx = self._without_budget(context)
        bound = self._bound(_plan_system_prompt(ctx), goal, ctx)
        return self._metered(lambda: self.inner.plan(goal, ctx), bound)

    def complete(self, system: str, user: str) -> str:
        return self._metered(lambda: self.inner.complete(system, user), self._bound(system, user))


def metered_complete(provider: Any, system: str, user: str) -> str:
    """provider.complete(system, user), budget-checked and recorded through the active meter when
    the provider is not already a MeteredProvider. No active meter = a plain call. The active
    meter's kill switch goes with it (JV-REL-103): after a HALT the call is refused, not made."""
    meter = active_meter()
    if meter is None or isinstance(provider, MeteredProvider):
        return provider.complete(system, user)
    return MeteredProvider(provider, meter.guard, meter.current_task, meter.prices,
                           meter.kill_switch, meter.cancelled).complete(system, user)
