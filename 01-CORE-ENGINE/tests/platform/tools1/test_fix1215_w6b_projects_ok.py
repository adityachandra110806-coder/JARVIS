"""fix1215 W6b item 15 (COUNCIL-fix1215-w6b-RULING), JV-BUG-409: project_run's `ok` follows the
sub-mission (DONE when execution was requested, PLANNED for execute=False), not a constant True."""
import types

import pytest

from jarvis_platform.mission import MissionState
from jarvis_platform.tools import projects


class Engine:
    def __init__(self, plan_state, run_state):
        self.plan_state, self.run_state, self.ran = plan_state, run_state, 0

    def create(self, goal):
        return "m1"

    def plan(self, mid, ctx):
        return types.SimpleNamespace(state=self.plan_state)

    def run(self, mid, ctx):
        self.ran += 1
        return types.SimpleNamespace(state=self.run_state)


@pytest.fixture
def use():
    def set_engine(e):
        projects.configure(lambda: e)
        return e
    yield set_engine
    projects.configure()


@pytest.mark.parametrize("state", [MissionState.FAILED, MissionState.CANCELLED, MissionState.RUNNING,
                                   "failed", None])
def test_failed_execution_is_not_ok(use, state):
    e = use(Engine(MissionState.PLANNED, state))
    res = projects.run({"goal": "g"})
    assert res["ok"] is False and e.ran == 1 and res["mission_id"] == "m1"


def test_completed_execution_is_ok(use):
    use(Engine(MissionState.PLANNED, MissionState.DONE))
    res = projects.run({"goal": "g"})
    assert res["ok"] is True and res["state"] == "done"


def test_plan_only_is_ok_when_planned_and_not_ok_when_planning_failed(use):
    e = use(Engine(MissionState.PLANNED, MissionState.DONE))
    res = projects.run({"goal": "g", "execute": False})
    assert res["ok"] is True and res["state"] == "planned" and e.ran == 0
    e = use(Engine(MissionState.FAILED, MissionState.DONE))
    res = projects.run({"goal": "g", "execute": False})
    assert res["ok"] is False and res["state"] == "failed" and e.ran == 0
