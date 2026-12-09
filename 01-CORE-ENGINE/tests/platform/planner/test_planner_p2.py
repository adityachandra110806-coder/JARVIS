import json
import pytest

from core.plan_safety import PlanBudget
from jarvis_platform.planner import (ClaudeProvider, FakeProvider, OllamaProvider, PlanRefused,
                                     ProviderError, build_system_prompt, decompose, get_provider,
                                     parse_plan_json, plan_and_validate)
from jarvis_platform.planner.decomposer import DecomposeError
from jarvis_platform.eval.harness import run_eval, write_report

TOOLS = ["a", "b", "c", "d"]
CTX = {"tools": TOOLS}


def test_fake_plan_valid():
    p = plan_and_validate(FakeProvider(max_steps=3), "g", CTX)
    assert [s["action"] for s in p["steps"]] == ["a", "b", "c"]


def test_unknown_tool_refused():
    with pytest.raises(PlanRefused):
        plan_and_validate(FakeProvider(plan={"steps": [{"step_id": "s", "action": "rm_rf"}]}), "g", CTX)


def test_cycle_and_oversize_refused():
    cyc = {"steps": [{"action": "a", "next": 1}, {"action": "b", "next": 0}]}
    with pytest.raises(PlanRefused):
        plan_and_validate(FakeProvider(plan=cyc), "g", CTX)
    big = {"steps": [{"action": "a"} for _ in range(26)]}
    with pytest.raises(PlanRefused):
        plan_and_validate(FakeProvider(plan=big), "g", CTX)


def test_high_risk_cap():
    p = {"steps": [{"action": "a"}] * 4}
    with pytest.raises(PlanRefused):
        plan_and_validate(FakeProvider(plan=p), "g", CTX, high_risk_actions={"a"})


def test_factory(monkeypatch):
    assert get_provider("fake").name == "fake"
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "ollama")
    assert get_provider().name == "ollama"
    with pytest.raises(PlanRefused):
        get_provider("gpt")
    monkeypatch.delenv("JARVIS_PLANNER_PROVIDER")
    with pytest.raises(PlanRefused):
        get_provider()


def test_prompt_lists_only_tools():
    s = build_system_prompt(["x", "y"])
    assert "- x" in s and "- y" in s and "rm_rf" not in s


def test_parse_strict():
    assert parse_plan_json('```\n{"steps": []}\n```') == {"steps": []}
    with pytest.raises(ProviderError):
        parse_plan_json("here is the plan: {}")


def test_claude_with_fake_client(monkeypatch):
    class B: text = '{"steps": [{"step_id": "s0", "action": "a"}]}'
    class R: content = [B()]
    class M:
        def create(self, **kw):
            assert "- a" in kw["system"]
            assert kw["model"] == "claude-sonnet-5-5"
            return R()
    class C: messages = M()
    monkeypatch.delenv("JARVIS_CLAUDE_MODEL", raising=False)
    p = plan_and_validate(ClaudeProvider(client=C()), "g", CTX)
    assert p["steps"][0]["action"] == "a"


def test_claude_no_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    import jarvis_platform.infra.secrets as sec
    monkeypatch.setattr(sec, "get_secret", lambda n: None)
    pytest.importorskip("anthropic")
    with pytest.raises(ProviderError):
        ClaudeProvider().plan("g", CTX)


def test_ollama_url_default(monkeypatch):
    monkeypatch.delenv("JARVIS_OLLAMA_URL", raising=False)
    assert OllamaProvider().url == "http://127.0.0.1:11434"


def test_ollama_unreachable():
    with pytest.raises(ProviderError):
        OllamaProvider(url="http://127.0.0.1:1", timeout=1).plan("g", CTX)


def test_decompose_chain_and_deps():
    plan = {"steps": [{"step_id": f"s{i}", "action": "a"} for i in range(5)]}
    tasks = decompose(plan, max_steps_per_task=2)
    assert [len(t.step_ids) for t in tasks] == [2, 2, 1]
    assert tasks[1].depends_on == ("task-0",) and tasks[0].depends_on == ()


def test_decompose_branch_keeps_dag():
    plan = {"steps": [{"action": "a", "on_success": 2, "on_failure": 1},
                      {"action": "b", "on_success": 3}, {"action": "c", "next": 3}, {"action": "d"}]}
    tasks = decompose(plan)
    assert tasks[-1].depends_on  # join node depends on both branches
    num = lambda tid: int(tid.split("-")[1])
    assert all(num(d) < num(t.task_id) for t in tasks for d in t.depends_on)  # deps are earlier tasks
    assert set(tasks[-1].depends_on) == {"task-1", "task-2"}


def test_decompose_rejects_bad_plan():
    with pytest.raises(DecomposeError):
        decompose({"steps": [{"action": "a", "next": 0}]})


def test_eval_harness(tmp_path):
    rep = run_eval({"fake": FakeProvider(max_steps=5)})
    r = rep["providers"]["fake"]
    assert r["validity"] == 1.0
    assert r["status"] == "SCORED" and r["tool_correctness"] == 1.0 and r["mean_steps"] == 5.0
    # 3 steps = the first three tools in sorted order: no task's expected tools are all present
    r3 = run_eval({"fake": FakeProvider(max_steps=3)})["providers"]["fake"]
    assert r3["validity"] == 1.0 and r3["tool_correctness"] == 0.0
    j, m = write_report(rep, str(tmp_path))
    assert json.load(open(j))["providers"]["fake"]["rows"] and "fake" in open(m).read()


def test_eval_cli(tmp_path):
    from jarvis_platform.eval.harness import main
    assert main(["--providers", "fake", "--out", str(tmp_path)]) == 0
    assert main(["--providers", "bogus", "--out", str(tmp_path)]) == 2


def test_eval_unavailable_provider_is_not_scored_as_zero(tmp_path, monkeypatch, capsys):
    """A provider that cannot be reached is UNAVAILABLE (n/a), never 0.00, and the CLI exits non-zero."""
    from jarvis_platform.eval import harness
    from jarvis_platform.planner.providers import ProviderUnavailable

    class Down(FakeProvider):
        def plan(self, goal, context=None):
            raise ProviderUnavailable("anthropic SDK not installed")

    class Garbage(FakeProvider):                # answered, but with a refused plan: a REAL zero
        def plan(self, goal, context=None):
            return {"steps": [{"action": "not_a_tool"}]}

    rep = run_eval({"down": Down(), "garbage": Garbage(), "fake": FakeProvider(max_steps=5)})
    down, garbage = rep["providers"]["down"], rep["providers"]["garbage"]
    assert down["status"] == "UNAVAILABLE" and down["validity"] is None and down["tool_correctness"] is None
    assert down["tasks_scored"] == 0 and all(r["unavailable"] for r in down["rows"])
    assert garbage["status"] == "SCORED" and garbage["validity"] == 0.0
    assert harness.not_scored(rep) == ["down"]
    md = harness.to_markdown(rep)
    assert "| down | UNAVAILABLE | 0/3 | n/a | n/a |" in md and "NOT SCORED" in md
    assert "| garbage | SCORED | 3/3 | 0.00 |" in md

    monkeypatch.setitem(harness.PROVIDERS, "down", Down)
    assert harness.main(["--providers", "fake,down", "--out", str(tmp_path)]) == harness.EXIT_NOT_SCORED != 0
    assert "NOT SCORED: down is UNAVAILABLE" in capsys.readouterr().out
    assert json.load(open(tmp_path / "eval-report.json"))["providers"]["down"]["validity"] is None


def test_eval_ollama_unreachable_is_unavailable():
    rep = run_eval({"ollama": OllamaProvider(url="http://127.0.0.1:1", timeout=1)})
    assert rep["providers"]["ollama"]["status"] == "UNAVAILABLE"


def test_prompt_lists_tool_tiers():
    s = build_system_prompt(["x", "y"], catalog={"x": {"tier": 3, "description": "Run the  app."},
                                                 "y": {"tier": 0, "description": ""}})
    assert "- x (tier 3): Run the app." in s and "- y (tier 0)" in s and "(none)" not in s


@pytest.mark.live
def test_live_claude():
    plan = plan_and_validate(ClaudeProvider(), "Check status", {"tools": ["probe_status", "summarize"]})
    assert plan["steps"]


@pytest.mark.live
def test_live_ollama():
    plan_and_validate(OllamaProvider(), "Check status", {"tools": ["probe_status"]})