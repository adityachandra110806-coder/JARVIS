"""JV-ARCH-601 A (Council fix1215-w4 item 2; DESIGN-ARCH-601-r2 section 4.6; review note R2-N3).

Claude and Ollama planner responses: a response cut off by the output-token limit (`max_tokens` /
`length`) is refused BEFORE parsing, also when the cut text happens to be valid JSON; its reported
usage is still metered; the mission reason names the truncation (first plan and revision). The
raw `complete()` contract is unchanged. Token and timeout limits come from trusted environment
only, inside fixed ranges. The Claude destination descriptor comes from the client actually built.
"""
import json
import sys
import types

import pytest

from core.mission_runner import StepOutcome, StepStatus
from jarvis_platform.budget import Budget, BudgetGuard
from jarvis_platform.budget.usage import MeteredProvider, PriceTable
from jarvis_platform.mission import MissionEngine, MissionState
from jarvis_platform.planner import providers as P
from jarvis_platform.planner.providers import ClaudeProvider, OllamaProvider, ProviderError


class _NotThere(Exception):
    """Stand-in so this file still collects on code without the fix (fail-first evidence)."""


ProviderTruncated = getattr(P, "ProviderTruncated", _NotThere)
ProviderConfigError = getattr(P, "ProviderConfigError", _NotThere)
MAX_TOKENS_ENV = getattr(P, "MAX_TOKENS_ENV", "JARVIS_PLANNER_MAX_TOKENS")
TIMEOUT_ENV = getattr(P, "TIMEOUT_ENV", "JARVIS_PLANNER_TIMEOUT_S")

# Complete, valid JSON: only the stop reason says the model was cut off.
PLAN_TEXT = '{"goal": "g", "steps": [{"step_id": "step-0", "action": "probe_status", "args": {}}]}'
CTX = {"tools": ["probe_status"]}
TRUNCATED = {"claude": "max_tokens", "ollama": "length"}
NORMAL = {"claude": "end_turn", "ollama": "stop"}
KINDS = ("claude", "ollama")


class Wire:
    """One provider plus a record of what reached the wire. `script` = [(text, stop_reason)],
    the last entry repeats."""

    def __init__(self, kind, monkeypatch, script):
        self.kind, self.script, self.sent = kind, list(script), []
        if kind == "claude":
            outer = self

            class messages:
                @staticmethod
                def create(**kw):
                    outer.sent.append(kw)
                    text, stop = outer._next()
                    return types.SimpleNamespace(
                        content=[types.SimpleNamespace(text=text)], stop_reason=stop,
                        usage=types.SimpleNamespace(input_tokens=100, output_tokens=50))
            self.provider = ClaudeProvider(model="claude-sonnet-5-5",
                                           client=types.SimpleNamespace(messages=messages))
        else:
            outer = self

            class Resp:
                def __init__(self, body):
                    self.body = body

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

                def read(self):
                    return self.body

            def urlopen(req, timeout=None):
                outer.sent.append({"timeout": timeout, **json.loads(req.data.decode())})
                text, stop = outer._next()
                data = {"message": {"content": text}, "prompt_eval_count": 100, "eval_count": 50}
                if stop is not None:
                    data["done_reason"] = stop
                return Resp(json.dumps(data).encode())
            monkeypatch.setattr(P.urllib.request, "urlopen", urlopen)
            self.provider = OllamaProvider(model="llama3.1", url="http://127.0.0.1:1")

    def _next(self):
        return self.script.pop(0) if len(self.script) > 1 else self.script[0]

    def max_tokens_sent(self):
        last = self.sent[-1]
        return last["max_tokens"] if self.kind == "claude" else last["options"]["num_predict"]


@pytest.fixture
def clean_env(monkeypatch):
    monkeypatch.delenv(MAX_TOKENS_ENV, raising=False)
    monkeypatch.delenv(TIMEOUT_ENV, raising=False)
    return monkeypatch


# ------------------------------------------------------------------ truncation detection
@pytest.mark.parametrize("kind", KINDS)
def test_valid_looking_truncated_json_raises_provider_truncated(kind, clean_env):
    w = Wire(kind, clean_env, [(PLAN_TEXT, TRUNCATED[kind])])
    with pytest.raises(ProviderTruncated) as err:
        w.provider.plan("g", CTX)
    assert str(err.value) == (f"provider output truncated (stop_reason={TRUNCATED[kind]}, "
                              "max_tokens=4096)")
    assert isinstance(err.value, ProviderError) and not isinstance(err.value, P.ProviderTransient)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("stop", ["max_tokens", "length"])
def test_both_stop_reasons_are_refused_before_parsing(kind, stop, clean_env, monkeypatch):
    parsed = []
    real = P.parse_plan_json
    monkeypatch.setattr(P, "parse_plan_json", lambda text: parsed.append(text) or real(text))
    w = Wire(kind, clean_env, [('{"goal": "g", "steps": [{"step_id": "st', stop)])
    with pytest.raises(ProviderTruncated):
        w.provider.plan("g", CTX)
    assert parsed == []                                      # detected before any parsing


@pytest.mark.parametrize("kind", KINDS)
def test_normal_completion_parses(kind, clean_env):
    w = Wire(kind, clean_env, [(PLAN_TEXT, NORMAL[kind])])
    assert w.provider.plan("g", CTX) == json.loads(PLAN_TEXT)
    assert w.provider.last_stop_reason == NORMAL[kind]
    w2 = Wire(kind, clean_env, [(PLAN_TEXT, None)])          # no stop reason reported at all
    assert w2.provider.plan("g", CTX) == json.loads(PLAN_TEXT)
    assert w2.provider.last_stop_reason is None


@pytest.mark.parametrize("kind", KINDS)
def test_complete_still_returns_text_on_truncation(kind, clean_env):
    w = Wire(kind, clean_env, [("half an answ", TRUNCATED[kind]), ("whole", NORMAL[kind])])
    assert w.provider.complete("s", "u") == "half an answ"   # the raw contract: text, no raise
    assert w.provider.last_stop_reason == TRUNCATED[kind]
    assert w.provider.last_usage == {"input_tokens": 100, "output_tokens": 50}
    assert w.provider.complete("s", "u") == "whole"          # the stop reason is per call
    assert w.provider.last_stop_reason == NORMAL[kind]


@pytest.mark.parametrize("kind", KINDS)
def test_usage_is_recorded_for_a_truncated_response(kind, clean_env, tmp_path):
    w = Wire(kind, clean_env, [(PLAN_TEXT, TRUNCATED[kind])])
    g = BudgetGuard(str(tmp_path / "b.db"))
    g.start("T", Budget(60, 5, 5, 10_000, 1.0))
    mp = MeteredProvider(w.provider, g, lambda: "T", PriceTable())
    with pytest.raises(ProviderTruncated):
        mp.plan("g", CTX)
    assert len(w.sent) == 1                                  # not retried: it is not transient
    assert g.usage("T")["calls"] == 1 and g.usage("T")["tokens"] == 150


# ------------------------------------------------------------------ trusted limits
@pytest.mark.parametrize("kind", KINDS)
def test_max_tokens_default_and_boundaries(kind, clean_env):
    w = Wire(kind, clean_env, [(PLAN_TEXT, NORMAL[kind])])
    w.provider.plan("g", CTX)
    assert w.provider.max_tokens == 4096 and w.max_tokens_sent() == 4096
    for ok in ("1024", "16384", " 2048 "):
        clean_env.setenv(MAX_TOKENS_ENV, ok)
        w = Wire(kind, clean_env, [(PLAN_TEXT, NORMAL[kind])])
        w.provider.plan("g", CTX)
        assert w.max_tokens_sent() == int(ok)
    for bad in ("1023", "16385", "abc", "0", "-4096", "4096.5", "1e4", "True"):
        clean_env.setenv(MAX_TOKENS_ENV, bad)
        with pytest.raises(ProviderConfigError, match=MAX_TOKENS_ENV):
            Wire(kind, clean_env, [(PLAN_TEXT, NORMAL[kind])])
        assert MAX_TOKENS_ENV in P.planner_limits_error()
    clean_env.setenv(MAX_TOKENS_ENV, "")                   # empty = unset = the default
    assert Wire(kind, clean_env, [(PLAN_TEXT, NORMAL[kind])]).provider.max_tokens == 4096
    assert P.planner_limits_error() is None


def test_max_tokens_argument_is_held_to_the_same_range():
    for bad in (1023, 16385, True, 2048.0, "abc", []):
        with pytest.raises(ProviderConfigError):
            ClaudeProvider(client=object(), max_tokens=bad)
    assert ClaudeProvider(client=object(), max_tokens=1024).max_tokens == 1024
    assert OllamaProvider(url="http://127.0.0.1:1", max_tokens=16384).max_tokens == 16384


@pytest.mark.parametrize("kind", KINDS)
def test_timeout_reaches_the_call_and_is_capped(kind, clean_env):
    w = Wire(kind, clean_env, [(PLAN_TEXT, NORMAL[kind])])
    w.provider.plan("g", CTX)
    assert w.provider.timeout == 120.0 and w.sent[-1]["timeout"] == 120.0
    for ok, want in (("300", 300.0), ("45", 45.0), ("0.5", 0.5)):
        clean_env.setenv(TIMEOUT_ENV, ok)
        w = Wire(kind, clean_env, [(PLAN_TEXT, NORMAL[kind])])
        w.provider.plan("g", CTX)
        assert w.sent[-1]["timeout"] == want                 # messages.create / urlopen saw it
    for bad in ("301", "300.5", "0", "-1", "abc", "nan", "inf"):
        clean_env.setenv(TIMEOUT_ENV, bad)
        with pytest.raises(ProviderConfigError, match=TIMEOUT_ENV):
            Wire(kind, clean_env, [(PLAN_TEXT, NORMAL[kind])])
        assert TIMEOUT_ENV in P.planner_limits_error()


def test_timeout_argument_is_held_to_the_same_range():
    assert OllamaProvider(url="http://127.0.0.1:1", timeout=1).timeout == 1.0
    assert ClaudeProvider(client=object(), timeout=300).timeout == 300.0
    for bad in (301, 0, -5, True, "abc", float("nan")):
        with pytest.raises(ProviderConfigError):
            OllamaProvider(url="http://127.0.0.1:1", timeout=bad)


def test_a_bad_limit_refuses_the_provider_at_build_time(clean_env):
    from jarvis_platform.planner.factory import get_provider
    clean_env.setenv(MAX_TOKENS_ENV, "999999")
    for name in KINDS:
        with pytest.raises(ProviderConfigError):
            get_provider(name)
    assert get_provider("fake").name == "fake"               # the offline provider has no limits


# ------------------------------------------------------------------ mission reason text
class _Rt:
    def __init__(self):
        self.kill_switch = self

    def assert_running(self, ctx=""):
        return None


class _Runner:
    def __init__(self, fail=()):
        self.fail, self.calls = set(fail), 0

    def run_step(self, st, index=0):
        self.calls += 1
        status = StepStatus.FAILED if self.calls in self.fail else StepStatus.DISPATCHED
        return StepOutcome(index, st.get("step_id", f"step-{index}"), "cor", status, "fake")


def _engine(provider, runner):
    from jarvis_platform.__main__ import _PlannerAdapter
    return MissionEngine(rt=_Rt(), planner=_PlannerAdapter(provider), runner_factory=lambda m: runner)


@pytest.mark.parametrize("kind", KINDS)
def test_mission_reason_for_a_truncated_first_plan(kind, clean_env):
    w = Wire(kind, clean_env, [(PLAN_TEXT, TRUNCATED[kind])])
    r = _Runner()
    eng = _engine(w.provider, r)
    rec = eng.run(eng.create("g"))
    assert rec.state is MissionState.FAILED and r.calls == 0
    assert rec.reason == ("planning failed: ProviderTruncated: provider output truncated "
                          f"(stop_reason={TRUNCATED[kind]}, max_tokens=4096)")


@pytest.mark.parametrize("kind", KINDS)
def test_mission_reason_for_a_truncated_revision(kind, clean_env):
    w = Wire(kind, clean_env, [(PLAN_TEXT, NORMAL[kind]), (PLAN_TEXT, TRUNCATED[kind])])
    r = _Runner(fail={1})
    eng = _engine(w.provider, r)
    rec = eng.run(eng.create("g"))
    assert rec.state is MissionState.FAILED and r.calls == 1
    assert rec.reason == ("revision failed: ProviderTruncated: provider output truncated "
                          f"(stop_reason={TRUNCATED[kind]}, max_tokens=4096)")


# ------------------------------------------------------------------ R2-N3: provider descriptor
def _fake_sdk(monkeypatch, base_url):
    built = []

    class Anthropic:
        def __init__(self, **kw):
            self.kw, self.base_url = kw, base_url
            built.append(self)
    monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(Anthropic=Anthropic))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-a-real-key")
    return built


def test_claude_descriptor_is_the_base_url_of_the_client_actually_built(clean_env):
    built = _fake_sdk(clean_env, "https://api.anthropic.com/")
    p = ClaudeProvider()
    assert p.descriptor() == "claude:https://api.anthropic.com"
    assert len(built) == 1 and p._get_client() is built[0]   # the SAME client makes the calls
    # the SDK's own resolution wins: a separate reading of the environment is never used
    built2 = _fake_sdk(clean_env, "https://proxy.example.test/v1/")
    clean_env.setenv("ANTHROPIC_BASE_URL", "https://api.anthropic.com")
    assert ClaudeProvider().descriptor() == "claude:https://proxy.example.test/v1"
    assert len(built2) == 1


def test_claude_descriptor_refuses_an_injected_client(clean_env):
    client = types.SimpleNamespace(base_url="https://api.anthropic.com")
    with pytest.raises(ProviderError, match="injected"):
        ClaudeProvider(client=client).descriptor()
    # a client swapped in after construction is not the one this provider built either
    _fake_sdk(clean_env, "https://api.anthropic.com")
    p = ClaudeProvider()
    p.descriptor()
    p._client = client
    with pytest.raises(ProviderError, match="injected"):
        p.descriptor()
    # the test-only seam (never an environment setting)
    clean_env.setattr(P, "_ALLOW_INJECTED_CLIENT_DESCRIPTOR", True)
    assert ClaudeProvider(client=client).descriptor() == "claude:https://api.anthropic.com"


def test_claude_descriptor_refuses_a_client_with_no_usable_base_url(clean_env):
    for bad in (None, "", "ftp://x", 7):
        _fake_sdk(clean_env, bad)
        with pytest.raises(ProviderError, match="base URL"):
            ClaudeProvider().descriptor()


def test_ollama_descriptor_is_the_url_it_calls(clean_env):
    clean_env.setenv("JARVIS_OLLAMA_URL", "http://127.0.0.1:11434/")
    assert OllamaProvider().descriptor() == "ollama:http://127.0.0.1:11434"
    assert OllamaProvider(url="http://10.0.0.5:11434").descriptor() == "ollama:http://10.0.0.5:11434"
