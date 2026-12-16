"""JV-ARCH-601 (wave W4), ruling COUNCIL-fix1215-w4 item 8: the dispatcher and the catalog enforce
the effective tiers of the step-wise repo tools. `core/tool_registry.py` is NOT edited in W4 (its
floor entries are deferred to a kernel wave), so the tiers checked here are the ones the platform
registry, the ToolDispatcher and `tool_catalog` actually apply.

The specs are not in the production catalog yet (the loop is not built: mode off). These tests
build the production spec list plus `repo.SPECS`, and stay valid after the specs join it.
"""
import pytest

from jarvis_platform.tools import repo
from jarvis_platform.tools.dispatcher import (
    DAEMON_SCOPES, ToolDispatcher, ToolRefused, daemon_principal, discover_tools)
from jarvis_platform.tools.outcome import CheckedDispatcher, tool_catalog

EXPECTED = {"repo_list": (0, ["fs.read"]), "repo_read": (0, ["fs.read"]),
            "repo_apply_patch": (2, ["fs.workspace.write"])}


def production_specs_with_repo_tools():
    from jarvis_platform.tier3.build.tools import TOOLS as build_tools
    from jarvis_platform.tier3.ops import ops_specs
    specs = discover_tools() + ops_specs() + list(build_tools)
    have = {s["action"] for s in specs}
    return specs + [s for s in repo.SPECS if s["action"] not in have]


@pytest.fixture(scope="module")
def dispatcher():
    return ToolDispatcher(production_specs_with_repo_tools(), principal=daemon_principal())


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


def test_mode_off_repo_tools_join_the_catalog_only_with_the_one_shot_exclusion():
    """Mode off: the specs are not auto-discovered (`repo.TOOLS` does not exist). If a later
    change adds them to the production catalog, the one-shot planner must exclude them in the
    same tree (ruling item 5; design 4.1 STEPWISE_ONLY_ACTIONS)."""
    from jarvis_platform.__main__ import production_dispatcher
    live = set(production_dispatcher().actions) & set(repo.STEPWISE_ONLY_ACTIONS)
    if not live:
        assert not hasattr(repo, "TOOLS")
        return
    from jarvis_platform.planner import factory
    assert live <= set(getattr(factory, "STEPWISE_ONLY_ACTIONS", ()))
