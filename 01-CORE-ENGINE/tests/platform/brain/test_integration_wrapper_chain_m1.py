"""M1 integration (Decision 45): the ONE MissionEngine.run() wrapper chain.

run() -> budget hook (outermost, WP-06) -> task scope / repo isolation (WP-03) -> _run() loop, and at
each step boundary: 1. halt check, 2. budget check, 3. dispatch.

Hermetic: fake runtime / runner / planner, a real BudgetGuard on a temp DB, real git for the task
worktree. App-level controls only ("best-effort, not a boundary")."""
import os
import subprocess
from types import SimpleNamespace

import pytest

from core.mission_runner import StepOutcome, StepStatus
from core.safety import SystemHalted
from jarvis_platform.budget import BudgetGuard
from jarvis_platform.budget.hook import MissionBudgetHook
from jarvis_platform.mission import MissionEngine, MissionState
from jarvis_platform.workspace import isolation as iso
from tests._hermetic_git import hermetic_git_env


class Rt:
    def __init__(self):
        self.kill_switch = self
        self.audit = None
        self.halt_at = None      # 1-based number of the assert_running call that raises
        self.asserts = 0

    def assert_running(self, ctx=""):
        self.asserts += 1
        if self.halt_at is not None and self.asserts >= self.halt_at:
            raise SystemHalted("halted (test)")

    def status(self):
        return SimpleNamespace(halted=self.halt_at is not None and self.asserts >= self.halt_at)


class Runner:
    def __init__(self):
        self.seen = []           # (index, active task worktree path or None) per dispatched step

    def run_step(self, step, index=0):
        ws = iso.active_workspace()
        self.seen.append((index, ws.path if ws is not None else None))
        return StepOutcome(index, step["step_id"], "cor", StepStatus.DISPATCHED, "ok")


class Planner:
    def __init__(self, n):
        self.n = n

    def plan(self, goal, context):
        return {"goal": goal, "steps": [
            {"step_id": f"step-{i}", "action": "read_file", "risk_tier": 1, "description": "d",
             "side_effect_free": True} for i in range(self.n)]}


class CountingHook(MissionBudgetHook):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.kinds = []

    def check(self, mid, kind):
        self.kinds.append(kind)
        return super().check(mid, kind)


def build(tmp_path, n_steps):
    rt, runner = Rt(), Runner()
    guard = BudgetGuard(str(tmp_path / "platform_budget.db"))
    hook = CountingHook(guard, rt=rt, env={}, kill=lambda t: 0)
    eng = MissionEngine(rt=rt, planner=Planner(n_steps), runner_factory=lambda m: runner)
    eng.budget = hook
    return SimpleNamespace(eng=eng, rt=rt, runner=runner, guard=guard, hook=hook)


def git(cwd, *args):
    p = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True,
                       env=hermetic_git_env())
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def make_repo(path):
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "master")
    git(path, "config", "user.email", "user@example.invalid")
    git(path, "config", "user.name", "user")
    (path / "orig.txt").write_text("original\n")
    git(path, "add", "orig.txt")
    git(path, "commit", "-q", "-m", "fixture")
    return path


@pytest.fixture(autouse=True)
def _approve_the_fixture_repo(tmp_path, monkeypatch):
    """Phase 4: `user_repo` is approved the way an operator does it (approved-repo registry)."""
    monkeypatch.setenv("JARVIS_APPROVED_REPOS", str(tmp_path / "user_repo"))


def test_halt_is_checked_before_the_budget_and_counts_no_budget_step(tmp_path):
    b = build(tmp_path, 3)
    # JV-REL-103 added two earlier kill-switch reads (before worktree setup, before the first
    # plan), so the step-1 read is the 4th: step 0 runs; the halt is seen at step 1
    b.rt.halt_at = 4
    mid = b.eng.create("g")
    rec = b.eng.run(mid, {"task": {"id": "T-halt", "budget": {"max_steps": 10}}})
    assert rec.state is MissionState.FAILED and rec.reason == "halted by kill switch"
    assert [i for i, _ in b.runner.seen] == [0]        # nothing dispatched after the halt
    assert b.hook.kinds == ["step"]                    # no budget check for the halted step
    assert b.guard.usage("T-halt")["steps"] == 1       # and no budget step counted for it
    assert b.eng.store.steps(mid)[-1][2] == "blocked"


def test_a_budget_stop_is_not_reported_as_a_runner_error(tmp_path):
    b = build(tmp_path, 3)
    mid = b.eng.create("g")
    rec = b.eng.run(mid, {"task": {"id": "T-steps", "budget": {"max_steps": 1}}})
    assert rec.state is MissionState.FAILED
    assert rec.reason.startswith("BUDGET_EXCEEDED:steps"), rec.reason
    assert "runner error" not in rec.reason
    assert [i for i, _ in b.runner.seen] == [0]        # the second step was never dispatched
    # the halt check still ran first for step 1 (reads: worktree setup, first plan, step 0, step 1)
    assert b.rt.asserts == 4


def test_budget_is_outside_the_task_scope_and_a_budget_stop_releases_the_worktree(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("JARVIS_DATA", str(data))
    repo = make_repo(tmp_path / "user_repo")
    head = git(repo, "rev-parse", "HEAD")
    b = build(tmp_path, 3)
    order = []
    real_begin = b.hook.begin
    b.hook.begin = lambda mid, context: (order.append(("budget.begin", iso.active_workspace())),
                                         real_begin(mid, context))[1]
    mid = b.eng.create("g")
    rec = b.eng.run(mid, {"task": {"id": "T-scope", "repo": str(repo), "budget": {"max_steps": 1}}})
    assert order == [("budget.begin", None)]           # the budget starts before (outside) the scope
    assert rec.state is MissionState.FAILED and rec.reason.startswith("BUDGET_EXCEEDED:steps")
    # the one dispatched step ran INSIDE the task worktree, not the user's repository
    (index, path), = b.runner.seen
    assert index == 0 and path is not None
    assert os.path.normcase(os.path.dirname(path)) == os.path.normcase(iso.worktrees_root())
    # the budget stop left the scope first: nothing active, worktree released, result recorded
    assert iso.active_workspace() is None
    assert not os.path.isdir(path)
    res = iso.last_result("T-scope")
    assert res is not None and res["released"] is True and res["branch"] == "jarvis/night/T-scope"
    # the user's repository is where it was
    assert git(repo, "rev-parse", "HEAD") == head and git(repo, "status", "--porcelain") == ""
    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD") == "master"


def test_no_budget_hook_still_runs_inside_the_task_scope(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("JARVIS_DATA", str(data))
    repo = make_repo(tmp_path / "user_repo")
    b = build(tmp_path, 2)
    b.eng.budget = None
    rec = b.eng.run(b.eng.create("g"), {"task": {"id": "T-nobudget", "repo": str(repo)}})
    assert rec.state is MissionState.DONE
    assert [p is not None for _, p in b.runner.seen] == [True, True]
    assert iso.active_workspace() is None
