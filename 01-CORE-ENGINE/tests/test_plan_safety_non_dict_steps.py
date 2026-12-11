"""AUD-1211-019: validate_plan_graph rejects non-object steps with PlanRejected.

Before the fix a list/str/int/None step reached ``step.get`` / ``key in step``
and raised AttributeError or TypeError, which callers that catch PlanRejected
did not handle. Owner Decision 39 (2026-12-10).
"""
from types import MappingProxyType

import pytest

from core.plan_safety import PlanBudget, PlanRejected, validate_plan_graph

GOOD = {"action": "noop"}


@pytest.mark.parametrize(
    "bad",
    [None, "run", 7, 1.5, True, ["action", "noop"], ("action", "noop"), {"action"}, b"x", object()],
    ids=lambda v: type(v).__name__,
)
@pytest.mark.parametrize("position", [0, 1, 2])
def test_non_dict_step_is_rejected_not_crashed(bad, position):
    steps = [dict(GOOD), dict(GOOD), dict(GOOD)]
    steps[position] = bad
    with pytest.raises(PlanRejected) as exc:
        validate_plan_graph(steps)
    assert f"step {position}: must be an object" in str(exc.value)
    assert type(bad).__name__ in str(exc.value)


def test_all_steps_non_dict_is_rejected():
    with pytest.raises(PlanRejected):
        validate_plan_graph(["a", "b"])


def test_plan_given_as_a_string_is_rejected():
    # A str is a sequence of 1-char strs: each "step" is a non-object.
    with pytest.raises(PlanRejected):
        validate_plan_graph("abc")


def test_non_dict_step_rejected_under_permissive_budget_too():
    budget = PlanBudget(fallthrough_on_unhandled_branch=True, allow_backward_edges=True)
    with pytest.raises(PlanRejected):
        validate_plan_graph([dict(GOOD), None], budget)


def test_step_count_budget_is_still_checked_first():
    with pytest.raises(PlanRejected) as exc:
        validate_plan_graph([None] * 26)
    assert "26 steps" in str(exc.value)


def test_valid_dict_plans_are_unchanged():
    validate_plan_graph([dict(GOOD), dict(GOOD), dict(GOOD)])
    validate_plan_graph([{"action": "a", "next": 1}, {"action": "b"}])


def test_read_only_mapping_steps_are_still_accepted():
    # The check is "is a mapping", so a frozen view of a dict keeps working.
    validate_plan_graph([MappingProxyType(dict(GOOD)), MappingProxyType(dict(GOOD))])


def test_high_risk_cap_still_applies():
    steps = [{"action": "deploy"} for _ in range(4)]
    with pytest.raises(PlanRejected) as exc:
        validate_plan_graph(steps, high_risk_actions={"deploy"})
    assert "high-risk" in str(exc.value)
