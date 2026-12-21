"""JV-ARCH-601 (wave W4), ruling COUNCIL-fix1215-w4 item 8: the dispatcher and the catalog enforce
the effective tiers of the step-wise repo tools. `core/tool_registry.py` is NOT edited in W4 (its
floor entries are deferred to a kernel wave), so the tiers checked here are the ones the platform
registry, the ToolDispatcher and `tool_catalog` actually apply.

W4 item 8 close (COUNCIL-fix1215-w11 item 2): `repo.TOOLS = SPECS` puts the tools in the live
production dispatcher, in the same commit as the one-shot planner exclusion
(planner/factory.py). The tier tests use `production_dispatcher()` itself. The exclusion tests are
behavioural: the one-shot model's `tools` and `tool_catalog` omit the three tools and a one-shot
plan naming any of them is refused (they fail when the factory exclusion is reverted).
"""
import pytest

from jarvis_platform.tools import repo
from jarvis_platform.tools.dispatcher import DAEMON_SCOPES, ToolDispatcher, ToolRefused
from jarvis_platform.tools.outcome import CheckedDispatcher, tool_catalog

EXPECTED = {"repo_list": (0, ["fs.read"]), "repo_read": (0, ["fs.read"]),
            "repo_apply_patch": (2, ["fs.workspace.write"])}


@pytest.fixture(scope="module")
def dispatcher():
    """The LIVE production dispatcher (COUNCIL-fix1215-w11 item 2: no copied composition)."""
    from jarvis_platform.__main__ import production_dispatcher
    return production_dispatcher()


def test_specs_declare_the_ruled_tiers_and_scopes():
    got = {s["action"]: (s["tier"], list(s["scopes"])) for s in repo.SPECS}
    assert got == EXPECTED
    assert set(EXPECTED) <= repo.STEPWISE_ONLY_ACTIONS
    for _tier, scopes in EXPECTED.values():
        assert set(scopes) <= DAEMON_SCOPES            # no new scope: both are already held


@pytest.mark.parametrize("action", sorted(EXPECTED))
def test_dispatcher_and_catalog_report_the_effective_tier(dispatcher, action):
    tier = EXPECTED[action][0]
    assert dispatcher.tier(action) == tier
    assert tool_catalog(CheckedDispatcher(dispatcher))[action]["tier"] == tier
    entry = dispatcher.registry.snapshot().get("tool", action)
    assert entry.risk_tier == tier and list(entry.required_scopes) == EXPECTED[action][1]


def test_declared_tier_below_the_tool_tier_is_refused_at_dispatch(dispatcher):
    """dispatcher.py: a step that declares a tier below the tool's is refused before the tool
    runs (the tool would refuse anyway: there is no step-wise binding here)."""
    for declared in (0, 1):
        with pytest.raises(ToolRefused, match=f"repo_apply_patch: step tier {declared} below tool tier 2"):
            dispatcher({"action": "repo_apply_patch", "risk_tier": declared, "args": {}})
    checked = CheckedDispatcher(dispatcher)
    with pytest.raises(ToolRefused, match="step tier 1 below tool tier 2"):
        checked({"action": "repo_apply_patch", "risk_tier": 1, "args": {}})
    # at the right tier the call reaches the tool, which refuses for lack of the binding
    from jarvis_platform.tools._common import ToolError
    for action, (tier, _scopes) in EXPECTED.items():
        with pytest.raises(ToolError, match="repo tools require the step-wise task binding"):
            dispatcher({"action": action, "risk_tier": tier, "args": {}})


def test_specs_are_bound_to_the_repo_functions():
    """No kernel floor exists for these names yet (core/tool_registry.py is deferred, ruling
    item 8), so the effective tier is the spec's own: pin the binding of each name to its
    function, so a look-alike spec at another tier cannot stand in unnoticed."""
    spec = {s["action"]: s for s in repo.SPECS}
    assert spec["repo_list"]["run"] is repo.repo_list and spec["repo_read"]["run"] is repo.repo_read
    assert spec["repo_apply_patch"]["run"] is repo.repo_apply_patch and len(repo.SPECS) == 3

def test_scopes_are_enforced_at_dispatch():
    for action in sorted(EXPECTED):
        with pytest.raises(ToolRefused, match="missing required scopes"):
            ToolDispatcher(list(repo.SPECS))({"action": action, "risk_tier": 3, "args": {}})


def test_repo_tools_are_registered_in_the_live_dispatcher(dispatcher):
    assert set(EXPECTED) <= set(dispatcher.actions)
    cat = tool_catalog(CheckedDispatcher(dispatcher))
    assert {a: cat[a]["tier"] for a in EXPECTED} == {a: t for a, (t, _s) in EXPECTED.items()}


class RecProvider:
    """TEST-ONLY planner provider: records the context it is shown, returns a fixed plan."""

    def __init__(self, plan):
        self.plan_obj, self.contexts = plan, []

    def plan(self, goal, context):
        self.contexts.append(context)
        return self.plan_obj


def benign_step(dispatcher):
    cat = tool_catalog(CheckedDispatcher(dispatcher))
    name = sorted(a for a, e in cat.items() if e.get("tier") == 0 and a not in EXPECTED)[0]
    return {"action": name, "risk_tier": 0, "description": "d"}


@pytest.mark.parametrize("caller_tools", [None, "names the repo tools"])
def test_one_shot_model_is_not_shown_the_repo_tools(dispatcher, caller_tools):
    from jarvis_platform.__main__ import _PlannerAdapter
    st = benign_step(dispatcher)
    prov = RecProvider({"steps": [st]})
    ctx = {} if caller_tools is None else {"tools": sorted(EXPECTED) + [st["action"]]}
    out = _PlannerAdapter(prov, dispatcher).plan("g", ctx)
    assert out["steps"][0]["action"] == st["action"]
    (shown,) = prov.contexts
    assert st["action"] in shown["tools"] and st["action"] in shown["tool_catalog"]
    assert not set(EXPECTED) & set(shown["tools"])
    assert not set(EXPECTED) & set(shown["tool_catalog"])


@pytest.mark.parametrize("action", sorted(EXPECTED))
def test_one_shot_plan_naming_a_repo_tool_is_refused(dispatcher, action):
    from jarvis_platform.__main__ import _PlannerAdapter
    from jarvis_platform.planner.factory import PlanRefused, plan_and_validate
    tier = EXPECTED[action][0]
    plan = {"steps": [benign_step(dispatcher), {"action": action, "risk_tier": tier, "args": {}}]}
    with pytest.raises(PlanRefused, match=f"step 1: tool '{action}' is step-wise only"):
        _PlannerAdapter(RecProvider(plan), dispatcher).plan("g", {})
    # the catalog-less path (test / sim callers) refuses too, even if the caller lists the tool
    prov = RecProvider(plan)
    with pytest.raises(PlanRefused, match="is step-wise only"):
        plan_and_validate(prov, "g", {"tools": [action, plan["steps"][0]["action"]]})
    assert action not in prov.contexts[0]["tools"]


def test_planner_and_tool_module_name_the_same_step_wise_set():
    from jarvis_platform.planner import factory
    assert factory.STEPWISE_ONLY_ACTIONS == repo.STEPWISE_ONLY_ACTIONS == frozenset(EXPECTED)
