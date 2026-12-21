"""W4-I (COUNCIL-fix1215-w11 item 3, P2): the engine's per-step gate record passes the outcome's
error to mission.gates, so a repo_apply_patch step refused by the tool-level ScopeGuard is recorded
as `scope: deny (tool-level)` and a dispatched one as `not_evaluated (tool-level ...)`.
Scripted runner only (no kernel, no tool runs)."""
from core.mission_runner import StepOutcome, StepStatus
from jarvis_platform.mission import MissionEngine

from conftest import FakeRt

DENY_ERR = ("ToolSafetyRefused: repo_apply_patch: scope_violation (tool-level ScopeGuard): "
            "scope_violation: write to core/safety.py is unconditionally denied")


class Runner:
    def __init__(self, status, error=None):
        self.status, self.error = status, error

    def run_step(self, st, index=0):
        return StepOutcome(index, st.get("step_id", f"s{index}"), "cor", self.status,
                           "dispatch raised" if self.error else "ok", risk_tier=2, error=self.error)


class Planner:
    def plan(self, goal, context):
        return {"steps": [{"action": "repo_apply_patch", "risk_tier": 2, "description": "d",
                           "step_id": "p1"}]}


def recorded_scope(status, error=None):
    eng = MissionEngine(rt=FakeRt(), planner=Planner(), runner_factory=lambda m: Runner(status, error),
                        max_retries=0)
    mid = eng.create("g")
    eng.run(mid)
    (g,) = eng.store.step_gates(mid)
    return g


def test_engine_records_tool_level_scope_deny():
    g = recorded_scope(StepStatus.FAILED, DENY_ERR)
    assert g["scope"]["result"] == "deny" and g["scope"]["reason"].startswith("tool-level: ")
    assert g["killswitch"]["result"] == "pass" and g["autonomy"]["result"] == "pass"


def test_engine_records_tool_level_not_evaluated():
    g = recorded_scope(StepStatus.DISPATCHED)
    assert g["scope"] == {"result": "not_evaluated",
                          "reason": "tool-level ScopeGuard on the task worktree"}
