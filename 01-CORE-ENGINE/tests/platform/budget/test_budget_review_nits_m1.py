"""REVIEW-safety N1 (nested mission inherits the enclosing task's budget row) and N3 (a budget row
keyed by a queue id is not inherited by a different queue row after a queue reset)."""
from types import SimpleNamespace

import pytest

from jarvis_platform.budget.guard import Budget, BudgetGuard, BudgetOwnerMismatch
from jarvis_platform.budget.hook import MissionBudgetHook
from jarvis_platform.mission.engine import MissionState

B = Budget(wall_clock_s=600.0, max_retries=1, max_steps=5, max_tokens=1000, max_cost_usd=1.0)


def test_budget_row_of_another_queue_row_is_refused(tmp_path):
    g = BudgetGuard(str(tmp_path / "b.db"))
    g.start("1", B, owner="1000.5")
    g.start("1", B, owner="1000.5")                       # same queue row (restart / requeue): ok
    with pytest.raises(BudgetOwnerMismatch):
        g.start("1", B, owner="2000.25")                  # queue DB reset, id 1 reused
    g.start("7", B)                                       # no owner (not a queue task): as before
    g.start("7", B, owner="3.0")                          # legacy row adopts its first owner
    with pytest.raises(BudgetOwnerMismatch):
        g.start("7", B, owner="4.0")
    g.stop_watchdog()


def test_hook_refuses_a_reused_queue_id_fail_closed(tmp_path):
    g = BudgetGuard(str(tmp_path / "b.db"))
    hook = MissionBudgetHook(g, rt=SimpleNamespace(audit=None), env={})
    hook.begin("m1", {"task": {"id": "1", "created_at": 1000.5}})
    with pytest.raises(BudgetOwnerMismatch):
        hook.begin("m2", {"task": {"id": "1", "created_at": 2000.0}})
    g.stop_watchdog()


def test_nested_mission_runs_under_the_enclosing_task_row(tmp_path):
    g = BudgetGuard(str(tmp_path / "b.db"))
    hook = MissionBudgetHook(g, rt=SimpleNamespace(audit=None), env={})
    engine = SimpleNamespace(store=SimpleNamespace(get=lambda mid: SimpleNamespace(state=MissionState.PLANNED)))
    seen = {}

    def inner(mid, ctx):
        seen["task_of"] = hook._task_of.get(mid)
        seen["current"] = hook.current_task()
        hook.check(mid, "step")                           # counted on the PARENT's row
        return "rec"

    hook.begin("parent-mid", {"task": {"id": "42"}})
    hook._tl.task = "42"
    try:
        assert hook.run(engine, "sub-mid", {"project": True}, inner) == "rec"
    finally:
        hook._tl.task = None
    assert seen == {"task_of": "42", "current": "42"}
    assert g._row("sub-mid") is None                      # no fresh row for the nested mission
    assert g._row("42")["steps"] == 1
    g.stop_watchdog()
