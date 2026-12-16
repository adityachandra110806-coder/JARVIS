"""COUNCIL-fix1215-w15 item 5 (JV-GOV-406 x JV-PERF-608 merge rule), on the merged code: the
bounded retry loop in MeteredProvider._metered reserves each attempt on its own
(meter.before(bound)), and each admitted attempt is accounted exactly once (meter.record(...,
sent=)). Hermetic: fake client, no sleeping, no network."""
from __future__ import annotations

import types

import pytest

from jarvis_platform.budget import usage as U
from jarvis_platform.budget.guard import Budget, BudgetExceeded, BudgetGuard
from jarvis_platform.budget.usage import MeteredProvider, PriceTable
from jarvis_platform.planner.providers import ClaudeProvider

TASK = "T-W15-5"
TEXT = "ok"


class RateLimitError(Exception):        # SDK-shaped transient errors (classified by name/status)
    status_code = 429


class OverloadedError(Exception):
    status_code = 529


class Client:
    def __init__(self, *errors):
        self.errors, self.calls = list(errors), 0
        outer = self

        class messages:
            @staticmethod
            def create(**kw):
                outer.calls += 1
                if outer.errors:
                    raise outer.errors.pop(0)
                return types.SimpleNamespace(
                    content=[types.SimpleNamespace(text=TEXT)],
                    usage=types.SimpleNamespace(input_tokens=100, output_tokens=50))
        self.messages = messages


class SpyGuard(BudgetGuard):
    """Logs every reservation and its accounting outcome."""

    def __init__(self, path):
        super().__init__(path)
        self.log = []

    def reserve(self, task_id, input_tokens, output_tokens, cost_usd):
        rid = super().reserve(task_id, input_tokens, output_tokens, cost_usd)
        self.log.append(("reserve", rid))
        return rid

    def settle(self, rid, provider, model, actual=None):
        self.log.append(("settle", rid, "usage" if actual is not None else "bound"))
        return super().settle(rid, provider, model, actual)

    def release(self, rid):
        self.log.append(("release", rid))
        return super().release(rid)


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(U, "_sleep", lambda s: None)
    monkeypatch.setattr(U, "_jitter", lambda: 1.0)


def setup(tmp_path, client, max_tokens):
    g = SpyGuard(str(tmp_path / "b.db"))
    g.start(TASK, Budget(wall_clock_s=3600, max_retries=5, max_steps=50, max_tokens=max_tokens,
                         max_cost_usd=5.0))
    mp = MeteredProvider(ClaudeProvider(model="claude-sonnet-5-5", client=client), g,
                         lambda: TASK, PriceTable())
    return g, mp


def test_two_transient_failures_then_success_three_reservations_three_outcomes(tmp_path):
    client = Client(RateLimitError("a"), OverloadedError("b"))
    g, mp = setup(tmp_path, client, 1_000_000)
    assert mp.complete("s", "u") == TEXT
    assert client.calls == 3
    rids = [e[1] for e in g.log if e[0] == "reserve"]
    assert len(rids) == 3 and len(set(rids)) == 3                     # three distinct reservations
    outcomes = [e for e in g.log if e[0] in ("settle", "release")]
    assert outcomes == [("settle", rids[0], "bound"), ("settle", rids[1], "bound"),
                        ("settle", rids[2], "usage")]                 # one outcome per attempt
    # strictly interleaved: reserve, outcome, reserve, outcome, reserve, outcome
    assert [e[0] for e in g.log] == ["reserve", "settle"] * 3
    u = g.usage(TASK)
    assert u["calls"] == 3 and g.reserved(TASK) == (0, 0)


def test_first_reservation_refused_no_call_no_record(tmp_path):
    client = Client()
    g, mp = setup(tmp_path, client, 1_000)                           # below one attempt's bound
    with pytest.raises(BudgetExceeded):
        mp.complete("s", "u")
    assert client.calls == 0
    assert g.usage(TASK)["calls"] == 0 and g.log == []


def test_retry_reservation_refused_no_extra_call_or_record_earlier_charge_kept(tmp_path):
    client = Client(RateLimitError("a"), RateLimitError("b"))
    probe = MeteredProvider(ClaudeProvider(model="claude-sonnet-5-5", client=client), None,
                            lambda: TASK, PriceTable())
    bound = probe._bound("s", "u")
    one = bound[2] + bound[3]
    g, mp = setup(tmp_path, client, one + one // 2)                  # room for ONE attempt only
    with pytest.raises(BudgetExceeded):
        mp.complete("s", "u")
    assert client.calls == 1                                          # the retry was never sent
    rids = [e[1] for e in g.log if e[0] == "reserve"]
    assert len(rids) == 1 and g.log == [("reserve", rids[0]), ("settle", rids[0], "bound")]
    u = g.usage(TASK)
    assert u["calls"] == 1 and u["tokens"] == one                     # the earlier charge stays
    assert g.reserved(TASK) == (0, 0)
