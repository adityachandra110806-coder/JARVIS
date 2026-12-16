"""JV-REL-103 remainder (Council fix1215-w1 item 4; REVIEW-w1-w2-phaseB1 Medium and Low): the
production kill-switch check sits IN the metered boundary, so a model call made through
CallMeter.before() (the vision tool) or usage.metered_complete() (the tier-3 ProviderRoleLLM) is
refused after a HALT with ZERO model calls, and an unreadable kill switch counts as halted.
Hermetic: real KillSwitch on temp files, fake model clients."""
import json
from types import SimpleNamespace

import pytest

from core.safety import KillSwitch, SystemHalted
from jarvis_platform.budget import Budget, BudgetGuard
from jarvis_platform.budget.usage import (UNATTRIBUTED, CallMeter, MeteredProvider, PriceTable,
                                          active_meter, metered_complete, set_active_meter)
from jarvis_platform.tier3.build import ProviderRoleLLM
from jarvis_platform.tools.batch2 import vision


@pytest.fixture(autouse=True)
def _no_leftover_meter():
    set_active_meter(None)
    yield
    set_active_meter(None)


class VisionClient:
    def __init__(self):
        self.calls = 0
        outer = self

        class messages:
            @staticmethod
            def create(**kw):
                outer.calls += 1
                return SimpleNamespace(content=[SimpleNamespace(text="a cat")],
                                       usage=SimpleNamespace(input_tokens=4, output_tokens=1))
        self.messages = messages


class RoleProvider:
    name, model = "claude", "claude-opus-5-5"

    def __init__(self):
        self.calls, self.last_usage = 0, None

    def complete(self, system, user):
        self.calls += 1
        self.last_usage = {"input_tokens": 3, "output_tokens": 2}
        return json.dumps({"name": "app", "title": "t", "description": "d", "features": []})

    def plan(self, goal, context=None):
        self.calls += 1
        return {"goal": goal, "steps": []}


class UnreadableSwitch:
    """A kill switch whose state cannot be read at all."""
    def __init__(self):
        self.asked = 0

    def assert_running(self, context=""):
        self.asked += 1
        raise OSError("safety db unreadable")


class GuardSpy:
    """Counts budget checks, so the order (halt check first) is visible."""
    def __init__(self):
        self.checks, self.rows = 0, 0

    def check(self, task, what):
        self.checks += 1

    def record_usage(self, *a):
        self.rows += 1


@pytest.fixture
def ks(tmp_path, b6_binding):
    """A real, running KillSwitch on temp files (test binding; the process latch is reset for
    this test only and restored afterwards)."""
    (tmp_path / "data").mkdir()
    (tmp_path / "halt").mkdir()
    db, halt = tmp_path / "data" / "jarvis_safety.db", tmp_path / "halt" / "HALT"
    b6_binding(db, halt)
    k = KillSwitch(str(db), str(halt))
    k.assert_running("fixture")
    return k


def meter_for(tmp_path, ks, task=None):
    g = BudgetGuard(str(tmp_path / "b.db"))
    if task:
        g.start(task, Budget(60, 5, 5, 10_000, 1.0))
    return g, CallMeter(g, lambda: task, PriceTable(), kill_switch=ks)


# ------------------------------------------------------------------ vision (CallMeter.before)
@pytest.mark.parametrize("task", [None, "T"])
def test_vision_makes_no_model_call_after_halt(tmp_path, ks, task):
    g, meter = meter_for(tmp_path, ks, task)
    set_active_meter(meter)
    client = VisionClient()
    v = vision.Vision(client=client)
    assert v.ask([], "q") == "a cat" and client.calls == 1          # running: the call is made
    ks.trip("test halt", by="test")
    with pytest.raises(SystemHalted):
        v.ask([], "q")
    assert client.calls == 1                                         # zero calls after the HALT
    assert g.usage(task or UNATTRIBUTED)["calls"] == 1               # and nothing more recorded


def test_vision_makes_no_model_call_when_the_kill_switch_is_unreadable(tmp_path):
    ks = UnreadableSwitch()
    _g, meter = meter_for(tmp_path, ks)
    set_active_meter(meter)
    client = VisionClient()
    with pytest.raises(SystemHalted, match="kill switch unreadable \\(OSError\\)"):
        vision.Vision(client=client).ask([], "q")
    assert client.calls == 0 and ks.asked == 1


def test_real_kill_switch_with_an_unreadable_safety_db_refuses_the_call(tmp_path, monkeypatch):
    from core import safety
    monkeypatch.setattr(safety, "_LATCH_REASON", safety._LATCH_REASON)   # restore after the test
    bad = tmp_path / "safety-db-is-a-directory"
    bad.mkdir()
    ks = KillSwitch(str(bad), str(tmp_path / "HALT"))               # the DB cannot be opened
    _g, meter = meter_for(tmp_path, ks)
    set_active_meter(meter)
    client, p = VisionClient(), RoleProvider()
    with pytest.raises(SystemHalted):
        vision.Vision(client=client).ask([], "q")
    with pytest.raises(SystemHalted):
        metered_complete(p, "s", "u")
    assert client.calls == 0 and p.calls == 0


# ------------------------------------------------------------------ tier 3 (metered_complete)
@pytest.mark.parametrize("task", [None, "T"])
def test_metered_complete_makes_no_model_call_after_halt(tmp_path, ks, task):
    g, meter = meter_for(tmp_path, ks, task)
    set_active_meter(meter)
    p = RoleProvider()
    llm = ProviderRoleLLM(p)
    assert llm.plan("g", {"role": "requirements"})["name"] == "app" and p.calls == 1
    ks.trip("test halt", by="test")
    with pytest.raises(SystemHalted):
        llm.plan("g", {"role": "requirements"})
    with pytest.raises(SystemHalted):
        metered_complete(p, "s", "u")
    assert p.calls == 1
    assert g.usage(task or UNATTRIBUTED)["calls"] == 1


def test_metered_complete_makes_no_model_call_when_the_kill_switch_is_unreadable(tmp_path):
    ks = UnreadableSwitch()
    _g, meter = meter_for(tmp_path, ks, "T")
    set_active_meter(meter)
    p = RoleProvider()
    with pytest.raises(SystemHalted, match="kill switch unreadable"):
        ProviderRoleLLM(p).plan("g", {"role": "requirements"})
    assert p.calls == 0 and ks.asked == 1


def test_metered_provider_checks_halt_before_the_budget_and_before_the_call():
    ks, spy, p = UnreadableSwitch(), GuardSpy(), RoleProvider()
    mp = MeteredProvider(p, spy, lambda: "T", PriceTable(), kill_switch=ks)
    for call in (lambda: mp.plan("g"), lambda: mp.complete("s", "u")):
        with pytest.raises(SystemHalted):
            call()
    assert p.calls == 0 and spy.checks == 0 and spy.rows == 0 and ks.asked == 2


def test_a_kill_switch_without_assert_running_is_refused_at_construction():
    with pytest.raises(TypeError):
        CallMeter(GuardSpy(), lambda: None, PriceTable(), kill_switch=object())


def test_running_calls_are_unchanged_and_no_switch_means_no_check(tmp_path, ks):
    g, meter = meter_for(tmp_path, ks, "T")
    assert meter.before() == "T"                                     # running: budget check only
    p = RoleProvider()
    set_active_meter(meter)
    assert json.loads(metered_complete(p, "s", "u"))["name"] == "app"
    assert g.usage("T")["calls"] == 1 and g.usage("T")["tokens"] == 5
    # in-process library / unit-test use without a daemon: no switch was injected, no check
    assert CallMeter(g, lambda: None, PriceTable()).before() is None
