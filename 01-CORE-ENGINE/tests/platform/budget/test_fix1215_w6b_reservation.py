"""fix1215 W6b round 3: JV-GOV-406 (ruling item 12) and the rest of JV-REL-408 (item 14).

Each metered attempt reserves a conservative bound before dispatch; the reservation is settled
with the reported usage, charged pessimistically when a sent attempt's usage is unknown, and
released when the failure is known to precede dispatch."""
from __future__ import annotations

import sys
import threading
import types

import pytest

from jarvis_platform.budget.guard import Budget, BudgetExceeded, BudgetGuard
from jarvis_platform.budget.usage import MeteredProvider, PriceTable
from jarvis_platform.planner import providers
from jarvis_platform.planner.providers import ClaudeProvider, ProviderUnavailable

ProviderNotSent = getattr(providers, "ProviderNotSent", None) or type("ProviderNotSent", (ProviderUnavailable,), {})

TASK = "T-406"


@pytest.fixture
def guard(tmp_path):
    g = BudgetGuard(str(tmp_path / "b.db"))
    yield g
    g.close()


def start(guard, tokens=100_000, cost=2.0):
    guard.start(TASK, Budget(wall_clock_s=3600, max_retries=2, max_steps=50, max_tokens=tokens,
                             max_cost_usd=cost))


class Double:
    """A provider double: sonnet-5-5 at the configured $2 / $10 per MTok."""
    name, model = "claude", "claude-sonnet-5-5"

    def __init__(self, max_tokens=1000, usage=None, raises=None, usage_then_raise=False):
        self.max_tokens, self.usage, self.raises = max_tokens, usage, raises
        self.usage_then_raise = usage_then_raise
        self.last_usage, self.calls = None, 0

    def complete(self, system, user):
        self.calls += 1
        if self.usage_then_raise:
            self.last_usage = self.usage
        if self.raises:
            raise self.raises
        self.last_usage = self.usage
        return "ok"


def metered(guard, inner):
    return MeteredProvider(inner, guard, lambda: TASK, PriceTable())


# ---------------------------------------------------------------- JV-GOV-406
def test_gov406_a_call_that_could_overshoot_is_refused_before_dispatch(guard):
    start(guard, cost=1.0)
    guard.record_usage(TASK, "claude", "claude-sonnet-5-5", 0, 0, 0.95)
    inner = Double(max_tokens=10_000, usage={"input_tokens": 1, "output_tokens": 1})  # out <= $0.10
    with pytest.raises(BudgetExceeded) as ei:
        metered(guard, inner).complete("s", "u")
    assert ei.value.limit == "cost" and inner.calls == 0
    assert guard.usage(TASK)["state"] == "BUDGET_EXCEEDED"


def test_gov406_concurrent_reservations_admit_only_what_fits(guard):
    start(guard, tokens=1000)
    barrier, admitted, refused = threading.Barrier(2), [], []

    def go():
        barrier.wait()
        try:
            admitted.append(guard.reserve(TASK, 300, 300, 0.0))
        except BudgetExceeded:
            refused.append(1)

    ts = [threading.Thread(target=go) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(10)
    assert len(admitted) == 1 and len(refused) == 1


def test_gov406_successful_attempt_is_reconciled_with_its_reported_usage(guard):
    start(guard)
    m = metered(guard, Double(usage={"input_tokens": 10, "output_tokens": 5}))
    assert m.complete("s", "u") == "ok"
    u = guard.usage(TASK)
    assert (u["input_tokens"], u["output_tokens"], u["calls"]) == (10, 5, 1)
    assert guard.reserved(TASK) == (0, 0)
    assert m.complete("s", "u") == "ok"                      # the released bound is reusable
    assert guard.usage(TASK)["calls"] == 2


# ---------------------------------------------------------------- JV-REL-408
def test_rel408_a_sent_attempt_with_unknown_usage_is_charged_the_reserved_bound(guard):
    start(guard)
    inner = Double(max_tokens=1000, raises=ProviderUnavailable("claude call failed: APIError"))
    with pytest.raises(ProviderUnavailable):
        metered(guard, inner).complete("s", "u")
    u = guard.usage(TASK)
    assert u["calls"] == 1 and u["output_tokens"] == 1000 and u["input_tokens"] > 0
    assert u["cost_usd"] > 0 and guard.reserved(TASK) == (0, 0)


def test_rel408_no_double_charge_when_usage_is_known(guard):
    start(guard)
    inner = Double(usage={"input_tokens": 7, "output_tokens": 3}, usage_then_raise=True,
                   raises=ProviderUnavailable("claude call failed: ParseError"))
    with pytest.raises(ProviderUnavailable):
        metered(guard, inner).complete("s", "u")
    u = guard.usage(TASK)
    assert (u["calls"], u["input_tokens"], u["output_tokens"]) == (1, 7, 3)
    rid = guard.reserve(TASK, 1, 1, 0.0)
    guard.settle(rid, "claude", "m", (1, 1, 0.0))
    guard.settle(rid, "claude", "m", None)                  # a second settle charges nothing
    assert guard.usage(TASK)["calls"] == 2


def test_rel408_a_failure_known_to_precede_dispatch_releases_the_reservation(guard):
    start(guard)
    inner = Double(raises=ProviderNotSent("no Anthropic API key available"))
    with pytest.raises(ProviderNotSent):
        metered(guard, inner).complete("s", "u")
    assert guard.usage(TASK)["calls"] == 0 and guard.reserved(TASK) == (0, 0)


@pytest.fixture
def fake_anthropic(monkeypatch):
    made = []

    class Anthropic:
        def __init__(self, **kw):
            made.append(kw)

    monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(Anthropic=Anthropic))
    return made


def test_rel408_metered_claude_client_has_a_finite_timeout_and_no_sdk_retries(fake_anthropic,
                                                                              monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    ClaudeProvider()._get_client()
    kw = fake_anthropic[0]
    assert kw["max_retries"] == 0
    assert isinstance(kw["timeout"], float) and 0 < kw["timeout"] <= 600
    assert kw["timeout"] == providers.CLAUDE_TIMEOUT_S


def test_rel408_missing_key_is_not_sent_and_not_charged(fake_anthropic, monkeypatch, guard):
    import jarvis_platform.infra.secrets as secrets_mod
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(secrets_mod, "get_secret", lambda name: None)
    start(guard)
    with pytest.raises(ProviderNotSent):
        metered(guard, ClaudeProvider()).complete("s", "u")
    assert guard.usage(TASK)["calls"] == 0 and guard.reserved(TASK) == (0, 0)
