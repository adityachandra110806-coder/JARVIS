"""fix1215 W6a K2 item 38 (JV-GOV-1059): delete_file and move_file carry a
recorded tier 3; an unrelated undeclared entry stays undeclared."""

import pytest

from core import tool_registry as registry
from core.mission_runner import MalformedStep, validate_step


@pytest.mark.parametrize("action", ["delete_file", "move_file"])
def test_gov1059_recorded_tier_three(action):
    assert registry.TOOL_REGISTRY[action].risk_tier == 3
    assert registry.known_risk_tier(action) == 3


@pytest.mark.parametrize("action", ["delete_file", "move_file"])
@pytest.mark.parametrize("declared", [0, 1, 2])
def test_gov1059_tier_three_gating_refuses_a_lower_self_declared_tier(action, declared):
    with pytest.raises(MalformedStep) as info:
        validate_step({"action": action, "risk_tier": declared}, 4)
    message = str(info.value)
    assert "independently-recorded risk_tier=3" in message
    assert "COUNCIL-fix1215-w6a item 38 (JV-GOV-1059)" in message


@pytest.mark.parametrize("action", ["delete_file", "move_file"])
def test_gov1059_tier_three_declaration_accepted(action):
    validate_step({"action": action, "risk_tier": 3}, 0)


def test_gov1059_unrelated_undeclared_entry_unchanged():
    assert registry.TOOL_REGISTRY["write_file"].risk_tier is None
    validate_step({"action": "write_file", "risk_tier": 1}, 0)
