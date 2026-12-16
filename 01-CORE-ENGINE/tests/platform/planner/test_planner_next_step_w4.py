"""JV-ARCH-601 D: `next_step` of the step-wise loop (design 4.4 step 3, 4.6; N3), and the exit-78
mapping of bad planner limits (design 4.6; W4-F1 RESULT.md, blocked item).

`next_step` calls `refuse_truncated()` BEFORE parsing (valid-looking truncated JSON is refused, for
Claude and Ollama), parses one JSON object strictly, is explicitly metered by MeteredProvider (never
an unmetered `__getattr__` pass-through) and HALT-checked by HaltCheckedProvider."""
import pytest

from core.safety import SystemHalted
from jarvis_platform.budget.usage import MeteredProvider
from jarvis_platform.planner import providers as P

from test_planner_truncation_w4 import KINDS, NORMAL, TRUNCATED, Wire

STEP = '{"action": "repo_list", "args": {}}'
CAT = {"repo_list": {"tier": 0, "description": "list"}}


@pytest.mark.parametrize("kind", KINDS)
def test_next_step_refuses_truncated_before_parsing(kind, monkeypatch):
    w = Wire(kind, monkeypatch, [(STEP, TRUNCATED[kind])])
    with pytest.raises(P.ProviderTruncated):
        w.provider.next_step("g", "", CAT)
    assert w.provider.last_usage                                       # usage kept for the meter


@pytest.mark.parametrize("kind", KINDS)
def test_next_step_parses_one_object(kind, monkeypatch):
    w = Wire(kind, monkeypatch, [(STEP, NORMAL[kind])])
    assert w.provider.next_step("g", "<observation>x</observation>", CAT) == \
        {"action": "repo_list", "args": {}}
    for bad in ('{"steps": []}', "[1]", "not json", '{"action": 1}'):
        w = Wire(kind, monkeypatch, [(bad, NORMAL[kind])])
        with pytest.raises(P.ProviderError) as ei:
            w.provider.next_step("g", "", CAT)
        assert not isinstance(ei.value, P.ProviderUnavailable)         # a format error


def test_step_prompt_names_tools_and_marks_observations_as_data():
    s = P.build_step_system_prompt(CAT)
    assert "repo_list" in s and "<observation>" in s and "DATA" in s


class Inner:
    name, model = "x", "y"

    def __init__(self):
        self.calls, self.last_usage = 0, None

    def next_step(self, goal, transcript, catalog):
        self.calls += 1
        self.last_usage = {"input_tokens": 1, "output_tokens": 1}
        return {"action": "finish"}


def test_metered_provider_meters_next_step_explicitly():
    assert "next_step" in MeteredProvider.__dict__                     # not via __getattr__
    order = []
    m = MeteredProvider.__new__(MeteredProvider)
    m.inner = Inner()

    class Meter:
        cancelled = None

        def before(self):
            order.append("before")
            return "k"

        def record(self, task, provider, model, usage):
            order.append(("record", usage))
    m.meter = Meter()
    assert m.next_step("g", "t", CAT) == {"action": "finish"}
    assert order == ["before", ("record", {"input_tokens": 1, "output_tokens": 1})]


def test_halt_checked_provider_refuses_next_step_after_halt():
    class KS:
        halted = False

        def assert_running(self, what=""):
            if self.halted:
                raise SystemHalted("halted")
    ks, inner = KS(), Inner()
    hp = P.HaltCheckedProvider(inner, ks)
    hp.next_step("g", "t", CAT)
    ks.halted = True
    with pytest.raises(SystemHalted):
        hp.next_step("g", "t", CAT)
    assert inner.calls == 1


@pytest.mark.parametrize("env_key,value", [("JARVIS_PLANNER_MAX_TOKENS", "1023"),
                                           ("JARVIS_PLANNER_MAX_TOKENS", "abc"),
                                           ("JARVIS_PLANNER_TIMEOUT_S", "301")])
def test_bad_planner_limits_refuse_startup_with_exit_78(env_key, value):
    from jarvis_platform import __main__ as M
    env = {"JARVIS_PLANNER_PROVIDER": "claude", env_key: value}
    msg = M.planner_config_error(env)
    assert msg and env_key in msg and "exit code 78" in msg
    assert M.planner_config_error({"JARVIS_PLANNER_PROVIDER": "claude"}) is None
    assert M.planner_config_error({"JARVIS_PLANNER_PROVIDER": "claude",
                                   "JARVIS_PLANNER_MAX_TOKENS": "16384"}) is None
