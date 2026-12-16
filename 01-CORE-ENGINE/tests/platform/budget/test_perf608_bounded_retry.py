"""JV-PERF-608 (Council fix1215-w3 item 21, w10 item 3(i)): a transient provider failure (rate
limit, timeout, server error, overload) is retried at most twice at the metered boundary, with a
jittered delay; cancellation, HALT and budget are re-checked before every attempt and every attempt
is metered once; authentication and validation errors stay a single attempt; the SDK's own implicit
retries are off. Hermetic: fake clients, no sleeping, no network."""
import sys
import types

import pytest

from core.safety import SystemHalted
from jarvis_platform.budget import Budget, BudgetExceeded, BudgetGuard
from jarvis_platform.budget import usage as U
from jarvis_platform.budget.usage import CallMeter, MeteredProvider, PriceTable, set_active_meter
from jarvis_platform.planner import providers as P
from jarvis_platform.planner.providers import ClaudeProvider, ProviderError, ProviderUnavailable


@pytest.fixture(autouse=True)
def _seams(monkeypatch):
    """No real sleeping; the delays asked for are recorded. Jitter fixed at its maximum."""
    delays = []
    monkeypatch.setattr(U, "_sleep", delays.append, raising=False)
    monkeypatch.setattr(U, "_jitter", lambda: 1.0, raising=False)
    set_active_meter(None)
    yield delays
    set_active_meter(None)


# SDK-shaped exception types: the provider classifies by type name / status, as with the real SDK
class RateLimitError(Exception):
    status_code = 429


class APITimeoutError(Exception):
    pass


class InternalServerError(Exception):
    status_code = 500


class OverloadedError(Exception):
    status_code = 529


class AuthenticationError(Exception):
    status_code = 401


class BadRequestError(Exception):
    status_code = 400


PLAN_TEXT = '{"goal": "g", "steps": []}'


class Client:
    """A fake Anthropic client: raises the scripted errors in turn, then answers with usage."""

    def __init__(self, *errors, on_call=None):
        self.errors, self.calls, self.on_call = list(errors), 0, on_call
        outer = self

        class messages:
            @staticmethod
            def create(**kw):
                outer.calls += 1
                if outer.on_call:
                    outer.on_call(outer.calls)
                if outer.errors:
                    raise outer.errors.pop(0)
                return types.SimpleNamespace(
                    content=[types.SimpleNamespace(text=PLAN_TEXT)],
                    usage=types.SimpleNamespace(input_tokens=100, output_tokens=50))
        self.messages = messages


class Switch:
    def __init__(self):
        self.halted, self.asked = False, 0

    def assert_running(self, context=""):
        self.asked += 1
        if self.halted:
            raise SystemHalted("halted")


def metered(tmp_path, client, *, task="T", max_tokens=10_000, ks=None, cancelled=None):
    g = BudgetGuard(str(tmp_path / "b.db"))
    if task:
        g.start(task, Budget(60, 5, 5, max_tokens, 1.0))
    inner = ClaudeProvider(model="claude-sonnet-5-5", client=client)
    return g, MeteredProvider(inner, g, lambda: task, PriceTable(), ks, cancelled)


# ------------------------------------------------------------------ retry, then success
@pytest.mark.parametrize("err", [RateLimitError, APITimeoutError, InternalServerError,
                                 OverloadedError, TimeoutError])
def test_transient_failure_is_retried_then_succeeds(tmp_path, _seams, err):
    client = Client(err("x"))
    g, mp = metered(tmp_path, client)
    assert mp.plan("g") == {"goal": "g", "steps": []}
    assert client.calls == 2 and _seams == [1.0]
    # COUNCIL-fix1215-w15 item 5: the failed (sent, usage unknown) attempt is charged its reserved
    # bound; the success is reconciled to its reported usage
    assert g.usage("T")["calls"] == 2 and g.usage("T")["tokens"] > 150


def test_two_transient_failures_then_success_uses_both_retries(tmp_path, _seams):
    client = Client(RateLimitError("a"), OverloadedError("b"))
    g, mp = metered(tmp_path, client)
    assert mp.complete("s", "u") == PLAN_TEXT
    assert client.calls == 3 and _seams == [1.0, 2.0]      # jittered backoff, growing
    assert g.usage("T")["calls"] == 3                      # w15 item 5: every attempt accounted


def test_retry_delay_is_jittered_and_bounded(monkeypatch):
    seen = []
    for j in (0.0, 0.25, 1.0, 7.0, -3.0):
        monkeypatch.setattr(U, "_jitter", lambda j=j: j)
        seen.append((U.retry_delay(1), U.retry_delay(2)))
    assert seen[0] == (0.5, 1.0) and seen[2] == (1.0, 2.0)
    assert seen[0] < seen[1] < seen[2]                     # the delay depends on the jitter
    assert seen[3] == seen[2] and seen[4] == seen[0]       # out-of-range jitter is clamped
    assert U.MAX_TRANSIENT_RETRIES == 2


# ------------------------------------------------------------------ exhaustion
def test_exhaustion_after_two_retries_raises_the_transient_error(tmp_path, _seams):
    client = Client(*[RateLimitError("x") for _ in range(9)])
    g, mp = metered(tmp_path, client)
    with pytest.raises(ProviderUnavailable, match="claude call failed: RateLimitError") as ei:
        mp.plan("g")
    assert type(ei.value).__name__ == "ProviderTransient"
    assert client.calls == 3 and _seams == [1.0, 2.0]      # 1 attempt + at most 2 retries
    assert g.usage("T")["calls"] == 3                      # w15 item 5: each sent attempt charged


def test_each_attempt_is_metered_once(tmp_path):
    class Recording(CallMeter):
        log = []

        def before(self, bound=None):
            task = super().before(bound)
            self.log.append("before")
            return task

        def record(self, task, provider, model, usage, sent=True):
            self.log.append(("record", usage))
            return super().record(task, provider, model, usage, sent=sent)

    client = Client(RateLimitError("a"), InternalServerError("b"))
    g, mp = metered(tmp_path, client)
    mp.meter = Recording(g, lambda: "T", PriceTable())
    mp.plan("g")
    assert mp.meter.log == ["before", ("record", None), "before", ("record", None), "before",
                            ("record", {"input_tokens": 100, "output_tokens": 50})]


# ------------------------------------------------------------------ non-retryable: one attempt
@pytest.mark.parametrize("err", [AuthenticationError, BadRequestError, ValueError, KeyError])
def test_authentication_and_validation_errors_are_a_single_attempt(tmp_path, _seams, err):
    client = Client(*[err("x") for _ in range(5)])
    _g, mp = metered(tmp_path, client)
    with pytest.raises(ProviderUnavailable) as ei:
        mp.plan("g")
    assert type(ei.value) is ProviderUnavailable           # not the transient type
    assert client.calls == 1 and _seams == []


def test_an_unusable_plan_is_not_retried(tmp_path, _seams):
    class Bad(Client):
        pass
    client = Bad()
    _g, mp = metered(tmp_path, client)
    mp.inner.complete = lambda system, user: (setattr(client, "calls", client.calls + 1), "no json")[1]
    with pytest.raises(ProviderError, match="not JSON"):
        mp.plan("g")
    assert client.calls == 1 and _seams == []


# ------------------------------------------------------------------ HALT, budget, cancellation
def test_retry_stops_on_halt(tmp_path, _seams):
    ks = Switch()
    client = Client(*[RateLimitError("x") for _ in range(5)],
                    on_call=lambda n: setattr(ks, "halted", True))   # HALT lands during attempt 1
    g, mp = metered(tmp_path, client, ks=ks)
    with pytest.raises(SystemHalted):
        mp.plan("g")
    assert client.calls == 1 and ks.asked == 2             # re-checked before the retry: no call


def test_retry_stops_when_the_kill_switch_becomes_unreadable(tmp_path):
    class Flaky(Switch):
        def assert_running(self, context=""):
            self.asked += 1
            if self.asked > 1:
                raise OSError("unreadable")
    client = Client(*[RateLimitError("x") for _ in range(5)])
    _g, mp = metered(tmp_path, client, ks=Flaky())
    with pytest.raises(SystemHalted, match="kill switch unreadable"):
        mp.plan("g")
    assert client.calls == 1


def test_retry_budget_checked_each_attempt(tmp_path, _seams):
    g, mp = None, None

    def spend(n):       # another call of the same task uses the budget up while attempt 1 runs
        g.record_usage("T", "claude", "m", 10_000, 0, 0.0)
    client = Client(*[RateLimitError("x") for _ in range(5)], on_call=spend)
    g, mp = metered(tmp_path, client, max_tokens=10_000)
    with pytest.raises(BudgetExceeded):
        mp.plan("g")
    assert client.calls == 1                               # the retry was refused before it was made


def test_retry_stops_on_cancellation(tmp_path, _seams):
    state = {"cancelled": False}
    client = Client(*[RateLimitError("x") for _ in range(5)],
                    on_call=lambda n: state.update(cancelled=True))
    _g, mp = metered(tmp_path, client, cancelled=lambda: state["cancelled"])
    with pytest.raises(ProviderUnavailable, match="RateLimitError"):
        mp.plan("g")
    assert client.calls == 1 and _seams == []              # no wait, no second attempt


def test_cancellation_during_the_wait_stops_the_retry(tmp_path, monkeypatch):
    state = {"cancelled": False}
    monkeypatch.setattr(U, "_sleep", lambda s: state.update(cancelled=True))
    client = Client(*[RateLimitError("x") for _ in range(5)])
    _g, mp = metered(tmp_path, client, cancelled=lambda: state["cancelled"])
    with pytest.raises(ProviderUnavailable, match="RateLimitError"):
        mp.plan("g")
    assert client.calls == 1


def test_a_cancellation_source_that_fails_stops_the_retry(tmp_path):
    def broken():
        raise RuntimeError("store gone")
    client = Client(*[RateLimitError("x") for _ in range(5)])
    _g, mp = metered(tmp_path, client, cancelled=broken)
    with pytest.raises(ProviderUnavailable):
        mp.plan("g")
    assert client.calls == 1


def test_engine_cancel_reaches_the_meter_through_attach_budget(tmp_path):
    from jarvis_platform.budget.hook import MissionBudgetHook
    g = BudgetGuard(str(tmp_path / "b.db"))
    hook = MissionBudgetHook(g)
    engine = types.SimpleNamespace(_cancel=set())
    cancelled = hook.cancelled_of(engine)
    assert cancelled() is False                            # no current task
    hook._tl.task = "T"
    hook._mission_of["T"] = "mis_1"
    assert cancelled() is False
    engine._cancel.add("mis_1")
    assert cancelled() is True


# ------------------------------------------------------------------ tier-3 path, SDK retries off
def test_metered_complete_retries_through_the_active_meter(tmp_path, _seams):
    g = BudgetGuard(str(tmp_path / "b.db"))
    g.start("T", Budget(60, 5, 5, 10_000, 1.0))
    set_active_meter(CallMeter(g, lambda: "T", PriceTable()))
    client = Client(OverloadedError("x"))
    assert U.metered_complete(ClaudeProvider(client=client), "s", "u") == PLAN_TEXT
    assert client.calls == 2 and g.usage("T")["calls"] == 2   # w15 item 5: failed attempt charged


def test_sdk_clients_are_built_with_implicit_retries_off(monkeypatch):
    made = []
    fake = types.ModuleType("anthropic")
    fake.Anthropic = lambda **kw: made.append(kw) or object()
    monkeypatch.setitem(sys.modules, "anthropic", fake)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    ClaudeProvider()._get_client()
    from jarvis_platform.tools.batch2 import vision
    monkeypatch.setattr(vision, "get_secret", lambda name: None)
    vision._default_client()
    assert len(made) == 2 and all(kw.get("max_retries") == 0 for kw in made)


def test_transient_classification():
    assert P.is_transient_error(RateLimitError()) and P.is_transient_error(OverloadedError())
    assert P.is_transient_error(APITimeoutError()) and P.is_transient_error(TimeoutError())

    class Status(Exception):
        def __init__(self, code):
            self.status_code = code
    assert [c for c in (400, 401, 403, 404, 422, 429, 500, 503, 529) if P.is_transient_error(Status(c))] \
        == [429, 500, 503, 529]
    assert not P.is_transient_error(ValueError()) and not P.is_transient_error(Status(True))
