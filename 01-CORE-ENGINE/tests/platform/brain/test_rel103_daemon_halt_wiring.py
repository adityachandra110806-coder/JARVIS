"""JV-REL-103 remainder (Council fix1215-w1 item 4; REVIEW-w1-w2-phaseB1 Low and Medium): what
build_daemon() really wires. The production provider sits in a HaltCheckedProvider under the
budget meter, and the process-wide meter read by the vision tool and the tier-3 roles carries THIS
runtime's kill switch, so those model calls are refused after a HALT with zero calls."""
import json
from types import SimpleNamespace

import pytest

from core.safety import SystemHalted
from jarvis_platform import __main__ as M
from jarvis_platform.budget.usage import MeteredProvider, active_meter, set_active_meter
from jarvis_platform.planner.providers import HaltCheckedProvider
from jarvis_platform.tier3.build import ProviderRoleLLM
from jarvis_platform.tools.batch2 import vision


@pytest.fixture
def d(env, monkeypatch):
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    daemon = M.build_daemon()
    yield daemon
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


def test_build_daemon_wraps_the_provider_in_halt_checked_provider(d):
    outer = d.engine.planner.provider
    assert isinstance(outer, MeteredProvider)                    # the meter is outermost
    halt_checked = outer.inner
    assert isinstance(halt_checked, HaltCheckedProvider)         # directly under the meter
    assert object.__getattribute__(halt_checked, "_kill_switch") is d.rt.kill_switch
    real = object.__getattribute__(halt_checked, "_inner")
    assert not isinstance(real, (HaltCheckedProvider, MeteredProvider))
    assert callable(getattr(real, "plan", None))


def test_build_daemon_gives_the_meters_this_runtimes_kill_switch(d):
    assert d.engine.planner.provider.meter.kill_switch is d.rt.kill_switch
    assert active_meter() is d.engine.budget.meter
    assert active_meter().kill_switch is d.rt.kill_switch


def test_no_vision_or_tier3_model_call_after_halt_through_the_daemon_meter(d):
    client, p = VisionClient(), RoleProvider()
    v, llm = vision.Vision(client=client), ProviderRoleLLM(p)
    assert v.ask([], "q") == "a cat"                             # running: both calls are made
    assert llm.plan("g", {"role": "requirements"})["name"] == "app"
    assert client.calls == 1 and p.calls == 1
    d.rt.kill_switch.trip("test: operator halt")
    with pytest.raises(SystemHalted):
        v.ask([], "q")
    with pytest.raises(SystemHalted):
        llm.plan("g", {"role": "requirements"})
    assert client.calls == 1 and p.calls == 1                    # zero model calls after the HALT
