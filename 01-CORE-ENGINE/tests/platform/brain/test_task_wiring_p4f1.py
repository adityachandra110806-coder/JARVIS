"""M1 Phase 4 lane F1 (Decisions 39/41/43/45): the one task key and the per-task runtime scope
(jarvis_platform/task_wiring.py), the planner never seeing context["task"], the mission-end diff
from isolation.last_result, the read-only budget read of the report, and the container-engine
check surfaced by the daemon.

Hermetic: fake runtime / runner / planner; real git for task worktrees; no container engine (the
sandbox runner is a recording stand-in or absent). App-level wiring: "best-effort, not a boundary"."""
import hashlib
import os
import subprocess
import threading
from types import SimpleNamespace

import pytest

from core.mission_runner import StepOutcome, StepStatus
from jarvis_platform import sandbox, task_wiring
from jarvis_platform.budget import BudgetGuard
from jarvis_platform.budget.hook import MissionBudgetHook
from jarvis_platform.daemon import DaemonRefused, JarvisDaemon, MissionQueue, procs
from jarvis_platform.evidence import store as evidence
from jarvis_platform.mission import MissionEngine, MissionState
from jarvis_platform.report import morning
from jarvis_platform.sandbox import routing
from jarvis_platform.tools import sandbox_test
from jarvis_platform.tools._common import ToolError
from jarvis_platform.workspace import isolation as iso
from tests._hermetic_git import hermetic_git_env


# ------------------------------------------------------------------ fakes / helpers
class Rt:
    def __init__(self):
        self.kill_switch, self.audit, self.halted = self, None, False

    def assert_running(self, ctx=""):
        return None

    def status(self):
        return SimpleNamespace(halted=self.halted, detail="")


class Planner:
    def __init__(self, n=2):
        self.n, self.contexts = n, []

    def plan(self, goal, context):
        self.contexts.append(context)
        return {"goal": goal, "steps": [
            {"step_id": f"step-{i}", "action": "read_file", "risk_tier": 1, "description": "d",
             "side_effect_free": True} for i in range(self.n)]}


class Runner:
    """Records, per dispatched step, what the wiring looks like in the dispatching thread."""

    def __init__(self, script=None, hook=None):
        self.script, self.hook, self.seen = script or {}, hook, []

    def run_step(self, step, index=0):
        ws = iso.active_workspace()
        binding = sandbox_test._BOUND.get()
        self.seen.append({
            "ws": ws.path if ws is not None else None,
            "attempt": ws.task_id if ws is not None else None,
            "procs_current": procs.current_task(),
            "container_tasks": sorted(t for t, e in procs.registered().items() if e["container"]),
            "routing": routing.task_for_path(ws.path) if ws is not None else None,
            "run_dir_base": routing.run_dir_base(None),
            "bound": (binding.workdir, binding.task_id) if binding is not None and binding.active else None,
            "budget_task": self.hook.current_task() if self.hook is not None else None,
            "thread": threading.current_thread()})
        st = self.script.get(len(self.seen), StepStatus.DISPATCHED)
        return StepOutcome(index, step["step_id"], "cor", st, f"fake-{st.value}")


def git(cwd, *args):
    p = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True,
                       env=hermetic_git_env())
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("JARVIS_DATA", str(data))
    path = tmp_path / "user_repo"
    path.mkdir()
    git(path, "init", "-q", "-b", "master")
    git(path, "config", "user.email", "user@example.invalid")
    git(path, "config", "user.name", "user")
    (path / "orig.txt").write_text("original\n")
    git(path, "add", "orig.txt")
    git(path, "commit", "-q", "-m", "fixture")
    # the operator's approved-repo list (lane F2's registry reads it; unused before that lands)
    monkeypatch.setenv("JARVIS_APPROVED_REPOS", os.path.realpath(str(path)))
    return path


@pytest.fixture(autouse=True)
def clean_registry():
    procs.kill_all()             # nothing registered by an earlier test module in this process
    procs.set_current_task(None)
    yield
    procs.kill_all()
    procs.set_current_task(None)
    assert task_wiring.active_tasks() == {} and routing._workspaces == {}


def build(tmp_path, *, n=2, script=None, budget=True):
    rt, planner = Rt(), Planner(n)
    hook = None
    if budget:
        hook = MissionBudgetHook(BudgetGuard(str(tmp_path / "platform_budget.db")), rt=rt, env={},
                                 kill=lambda t: 0)
    runner = Runner(script, hook)
    eng = MissionEngine(rt=rt, planner=planner, runner_factory=lambda m: runner)
    eng.budget = hook
    return SimpleNamespace(eng=eng, rt=rt, runner=runner, planner=planner, hook=hook)


# ------------------------------------------------------------------ 1. the one task key
@pytest.mark.parametrize("context,expected", [
    (None, "MID"), ({}, "MID"), ({"task": None}, "MID"), ({"task": {}}, "MID"),
    ({"task": {"budget": {"max_steps": 3}}}, "MID"), ({"task": {"id": ""}}, "MID"),
    ({"task": {"id": "7"}}, "7"), ({"task": {"id": 7}}, "7"), ({"task": {"task_id": "T-1"}}, "T-1"),
    ({"task": {"id": "7", "task_id": "other"}}, "7"), ({"task": {"id": None, "task_id": "T-2"}}, "T-2"),
])
def test_task_key_is_the_queue_task_id_else_the_mission_id(context, expected):
    assert task_wiring.task_key("MID", context) == expected
    assert MissionBudgetHook.task_id_for("MID", context) == expected          # WP-06: same rule


@pytest.mark.parametrize("bad", [True, 3.5, ["7"], {"n": 7}, "   "])
def test_an_unusable_task_id_is_refused_not_replaced(bad, repo, tmp_path):
    ctx = {"task": {"id": bad, "repo": str(repo)}}
    with pytest.raises(task_wiring.TaskKeyError):
        task_wiring.task_key("MID", ctx)
    with pytest.raises(iso.IsolationError):                                    # WP-03: same rule
        with iso.task_scope(ctx, "MID"):
            pass
    b = build(tmp_path)
    rec = b.eng.run(b.eng.create("g"), ctx)                                    # fail closed, nothing ran
    assert rec.state is MissionState.FAILED and "TaskKeyError" in rec.reason
    assert b.runner.seen == [] and not os.path.isdir(iso.worktrees_root())


def test_every_subsystem_sees_the_same_key_in_the_dispatching_thread(repo, tmp_path):
    b = build(tmp_path, n=2)
    mid = b.eng.create("g")
    rec = b.eng.run(mid, {"task": {"id": "42", "repo": str(repo), "budget": {"max_steps": 9}}})
    assert rec.state is MissionState.DONE
    for seen in b.runner.seen:
        assert seen["attempt"] == "42" and os.path.basename(seen["ws"]) == "42"     # WP-03
        assert seen["procs_current"] == "42" and seen["container_tasks"] == ["42"]  # WP-05
        assert seen["routing"] == ("42", seen["ws"]) and seen["run_dir_base"] == seen["ws"]   # WP-04
        assert seen["bound"] == (seen["ws"], "42")                                  # WP-09
        assert seen["budget_task"] == "42"                                          # WP-06
        assert seen["thread"] is threading.current_thread()
    assert b.hook.guard.usage("42")["steps"] == 2 and b.hook.guard.usage(mid)["state"] == "UNKNOWN"
    assert b.eng.store.mission_evidence(mid)["task_id"] == "42"                     # WP-07
    # everything is gone at mission end
    assert sandbox_test._BOUND.get() is None and "42" not in procs.registered()
    assert procs.current_task() == procs.UNTRACKED and iso.active_workspace() is None


def test_a_reused_name_only_renames_the_worktree_the_key_stays(repo, tmp_path):
    git(repo, "branch", "jarvis/night/9")                 # an earlier task 9 left its branch here
    b = build(tmp_path, n=1)
    mid = b.eng.create("g")
    assert b.eng.run(mid, {"task": {"id": "9", "repo": str(repo)}}).state is MissionState.DONE
    (seen,) = b.runner.seen
    assert seen["attempt"] == "9-r2" and os.path.basename(seen["ws"]) == "9-r2"
    assert seen["procs_current"] == "9" and seen["container_tasks"] == ["9"]
    assert seen["routing"] == ("9", seen["ws"]) and seen["bound"] == (seen["ws"], "9")
    assert seen["budget_task"] == "9"
    diff = b.eng.store.mission_evidence(mid)["diff"]
    assert diff["captured"] is True and diff["branch"] == "jarvis/night/9-r2"


def test_a_mission_without_a_task_repo_gets_no_runtime_scope(tmp_path):
    b = build(tmp_path, n=1)
    mid = b.eng.create("g")
    assert b.eng.run(mid, {"task": {"id": "T-5", "budget": {"max_steps": 3}}}).state is MissionState.DONE
    (seen,) = b.runner.seen
    assert seen["ws"] is None and seen["bound"] is None and seen["container_tasks"] == []
    assert seen["procs_current"] == "T-5" and seen["budget_task"] == "T-5"      # still one key
    assert b.eng.store.mission_evidence(mid)["diff"] is None
    b2 = build(tmp_path, n=1, budget=False)
    mid2 = b2.eng.create("g")
    b2.eng.run(mid2)
    assert b2.runner.seen[0]["procs_current"] == mid2                           # no task: the mission id


# ------------------------------------------------------------------ 2./3. the runtime scope
def test_runtime_scope_is_removed_on_an_exception_and_kills_what_is_left(repo, monkeypatch):
    kills = []
    real = procs.kill_task
    monkeypatch.setattr(procs, "kill_task", lambda t: (kills.append(t), real(t))[1])
    with pytest.raises(RuntimeError, match="boom"):
        with iso.task_scope({"task": {"id": "x1", "repo": str(repo)}}) as ws:
            with task_wiring.task_runtime(ws, "x1"):
                assert task_wiring.active_tasks() == {"x1": ws.path}
                assert procs.registered()["x1"] == {"processes": 0, "container": True}
                raise RuntimeError("boom")
    assert kills == ["x1"] and "x1" not in procs.registered() and sandbox_test._BOUND.get() is None
    with task_wiring.task_runtime(None, "x1"):                           # no worktree: a no-op
        assert task_wiring.active_tasks() == {} and "x1" not in procs.registered()


def test_the_binding_does_not_reach_another_thread(repo):
    out = {}

    def other():
        b = sandbox_test._BOUND.get()
        out["bound"] = b is not None and b.active
        out["run_dir_base"] = routing.run_dir_base(None)
    with iso.task_scope({"task": {"id": "th", "repo": str(repo)}}) as ws:
        with task_wiring.task_runtime(ws, "th"):
            t = threading.Thread(target=other)
            t.start()
            t.join()
    assert out == {"bound": False, "run_dir_base": None}     # a new thread starts unbound: it refuses


def test_a_scope_that_cannot_be_set_up_refuses_and_leaves_nothing(repo, tmp_path, monkeypatch):
    with iso.task_scope({"task": {"id": "dup", "repo": str(repo)}}) as ws:
        with task_wiring.task_runtime(ws, "dup"):
            with pytest.raises(task_wiring.TaskWiringError, match="already has an open runtime scope"):
                with task_wiring.task_runtime(ws, "dup"):
                    pass
            assert task_wiring.active_tasks() == {"dup": ws.path}       # the outer scope is intact
    with pytest.raises(task_wiring.TaskWiringError):
        with task_wiring.task_runtime(SimpleNamespace(path=str(tmp_path / "missing")), "k"):
            pass
    assert task_wiring.active_tasks() == {} and "k" not in procs.registered()

    # through the engine: a wiring failure FAILS the mission before any step, worktree released
    def refuse(task_id, path):
        raise ValueError("sandbox says no")
    monkeypatch.setattr(routing, "register_task_workspace", refuse)
    b = build(tmp_path, n=2)
    mid = b.eng.create("g")
    rec = b.eng.run(mid, {"task": {"id": "w1", "repo": str(repo)}})
    assert rec.state is MissionState.FAILED and rec.reason.startswith("task wiring failed: ValueError")
    assert b.runner.seen == [] and b.planner.contexts == []
    assert not os.path.isdir(os.path.join(iso.worktrees_root(), "w1"))
    assert git(repo, "status", "--porcelain") == ""


def test_with_no_container_engine_a_code_run_in_the_task_worktree_is_refused(repo, monkeypatch):
    monkeypatch.setattr(routing, "get_runner", lambda: None)             # this host: no engine
    monkeypatch.setattr(sandbox, "get_runner", lambda: None)
    with iso.task_scope({"task": {"id": "ne", "repo": str(repo)}}) as ws:
        with task_wiring.task_runtime(ws, "ne"):
            res = routing.route(["python", "-I", os.path.join(ws.path, "x.py")], cwd=ws.path, timeout=5)
            assert res["sandbox_refused"] is True and res["sandboxed"] is False and res["ok"] is False
            assert "nothing was run" in res["stderr"] and res["sandbox_task"] == "ne"
            with pytest.raises(ToolError, match="no sandbox runner is available"):
                sandbox_test.run_sandboxed_test({"argv": ["python", "-m", "pytest", "-q"]})
    # outside a task scope the test-run tool still refuses (nothing is bound)
    with pytest.raises(ToolError, match="no task worktree is bound"):
        sandbox_test.run_sandboxed_test({"argv": ["python", "-m", "pytest", "-q"]})


def test_halt_and_budget_kills_reach_the_task_containers_by_the_key(repo, tmp_path, monkeypatch):
    class Recorder:
        def __init__(self):
            self.stopped = []

        def run(self, argv, **kw):
            raise AssertionError("not used")

        def stop_task(self, task_id):
            self.stopped.append(task_id)
            return 1
    rec = Recorder()
    monkeypatch.setattr(sandbox, "get_runner", lambda: rec)
    with iso.task_scope({"task": {"id": "c1", "repo": str(repo)}}) as ws:
        with task_wiring.task_runtime(ws, "c1"):
            assert procs.kill_all() == 1 and rec.stopped == ["c1"]       # the halt path (HaltWatcher)
    # the budget path: MissionBudgetHook's default kill is the real procs.kill_task, ONE key
    guard = BudgetGuard(str(tmp_path / "b.db"))
    hook = MissionBudgetHook(guard, rt=Rt(), env={})
    eng = MissionEngine(rt=hook.rt, planner=Planner(3), runner_factory=lambda m: Runner(hook=hook))
    eng.budget = hook
    del rec.stopped[:]
    mid = eng.create("g")
    out = eng.run(mid, {"task": {"id": "c2", "repo": str(repo), "budget": {"max_steps": 1}}})
    assert out.reason.startswith("BUDGET_EXCEEDED:steps")
    assert rec.stopped == ["c2", "c2"] and mid not in rec.stopped        # budget kill, then end of task
    assert hook.kills == {"c2": 1}
    guard.close()


# ------------------------------------------------------------------ 6. the planner never sees the task
def test_planner_never_receives_the_task_on_the_first_plan_or_a_revision(repo, tmp_path):
    b = build(tmp_path, n=1, script={1: StepStatus.FAILED})
    ctx = {"task": {"id": "p1", "repo": str(repo), "budget": {"max_steps": 9}}, "lessons_block": "L"}
    assert b.eng.run(b.eng.create("g"), ctx).state is MissionState.DONE
    first, revision = b.planner.contexts
    assert first == {"lessons_block": "L"}
    assert "task" not in revision and revision["revision"] == 1 and revision["lessons_block"] == "L"
    assert "task" in ctx                                                 # the caller's dict is not changed
    assert task_wiring.planner_context(None) == {} and task_wiring.planner_context("x") == {}
    b2 = build(tmp_path, n=1, budget=False)
    mid = b2.eng.create("g")
    b2.eng.plan(mid, {"task": {"id": "p2"}, "tools": ["read_file"]})     # the public plan() too
    assert b2.planner.contexts == [{"tools": ["read_file"]}]


# ------------------------------------------------------------------ 5. mission-end diff + budget read
def test_isolation_diff_reads_only_this_attempts_record(repo, tmp_path):
    with iso.task_scope({"task": {"id": "d1", "repo": str(repo)}}) as ws:
        with open(os.path.join(ws.path, "new.txt"), "w") as f:
            f.write("n\n")
    d = evidence.isolation_diff(ws)
    assert d["captured"] is True and d["released"] is True and "new.txt" in d["stat"]
    with open(d["patch_path"], "rb") as f:
        assert d["patch_sha256"] == hashlib.sha256(f.read()).hexdigest()
    assert d["branch"] == "jarvis/night/d1" and d["original_repo"] == ws.original_repo
    # never another attempt's record, never a guess
    other = iso.TaskWorkspace("d1", ws.path + "-elsewhere", ws.branch, ws.base_commit, ws.original_repo)
    assert evidence.isolation_diff(other)["captured"] is False
    ghost = iso.TaskWorkspace("never-ran", ws.path, "jarvis/night/never-ran", "0" * 40, ws.original_repo)
    assert evidence.isolation_diff(ghost) == {"captured": False,
                                              "reason": "the task scope left no end-of-task record"}
    assert evidence.isolation_diff(object())["captured"] is False


def test_a_failed_setup_never_attributes_an_older_record(repo, tmp_path):
    b = build(tmp_path, n=1)
    first = b.eng.create("g")
    b.eng.run(first, {"task": {"id": "s1", "repo": str(repo)}})
    assert b.eng.store.mission_evidence(first)["diff"]["captured"] is True
    second = b.eng.create("g")
    rec = b.eng.run(second, {"task": {"id": "s1", "repo": str(tmp_path / "no-such-repo")}})
    assert rec.state is MissionState.FAILED and rec.reason.startswith("repo isolation failed")
    assert (b.eng.store.mission_evidence(second) or {}).get("diff") is None


def test_a_diff_that_could_not_be_captured_is_recorded_as_such(repo, tmp_path, monkeypatch):
    def broken(ws):
        raise iso.IsolationError("git diff failed: token=sk-test1234567890abcdefghijkl")
    monkeypatch.setattr(iso, "capture_diff", broken)
    b = build(tmp_path, n=1)
    mid = b.eng.create("g")
    assert b.eng.run(mid, {"task": {"id": "e1", "repo": str(repo)}}).state is MissionState.DONE
    diff = b.eng.store.mission_evidence(mid)["diff"]
    assert diff["captured"] is False and "diff not captured, task directory kept" in diff["reason"]
    assert "sk-test1234567890abcdefghijkl" not in diff["reason"]         # redacted before it is stored
    assert diff["released"] is False and os.path.isdir(os.path.join(iso.worktrees_root(), "e1"))


def test_the_report_reads_the_budget_record_read_only(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    db = data / "platform_budget.db"
    paths = morning.Sources(data_dir=str(data)).resolved()
    assert morning._usage(morning.Sources(), paths, ["7"]) == {
        "known": False, "why": "no budget database exists in the data directory"}
    assert not db.exists()                                               # never created by a report
    guard = BudgetGuard(str(db))
    from jarvis_platform.budget import default_budget
    guard.start("7", default_budget({}))
    guard.bind_mission("7", "mis_X")
    guard.check("7", "step")
    guard.finish("7")
    guard.close()
    before = db.read_bytes()

    def no_writer(self, *a, **kw):
        raise AssertionError("the report must not open a read-write BudgetGuard")
    monkeypatch.setattr(BudgetGuard, "__init__", no_writer)
    u = morning._usage(morning.Sources(), paths, ["unknown-id", "7"])
    assert u["known"] is True and u["task_id"] == "7" and u["usage"]["steps"] == 1
    assert u["usage"]["state"] == "FINISHED" and "found" not in u["usage"]
    by_mission = morning._usage(morning.Sources(), paths, ["mis_X"])     # found from the mission id too
    assert by_mission["known"] is True and by_mission["usage"]["task_id"] == "7"
    assert morning._usage(morning.Sources(), paths, ["nope"]) == {
        "known": False, "why": "no usage was recorded for this task"}
    assert db.read_bytes() == before
    db.write_bytes(b"not a database")
    assert morning._usage(morning.Sources(), paths, ["7"])["why"].startswith("budget usage unreadable")


# ------------------------------------------------------------------ 7. engine check surfaced
class Audit:
    def __init__(self):
        self.rows = []

    def record_authorization(self, corr, decision, reason, actor="x"):
        self.rows.append((decision, reason))


class DaemonRt(Rt):
    def __init__(self, halted=False):
        super().__init__()
        self.audit, self.halted = Audit(), halted

    def preflight(self):
        return {"blockers": []}


def daemon(rt, **kw):
    return JarvisDaemon(rt=rt, engine=None, queue=MissionQueue(), sleep=lambda s: None, **kw)


def started_row(rt):
    (row,) = [r for _d, r in rt.audit.rows if r.startswith("daemon.started")]
    return row


def test_a_rootful_engine_is_shown_as_advisory_in_state_and_the_started_row():
    calls = []
    rep = {"status": "ADVISORY", "advisory": True, "engine": "docker", "rootless": False,
           "docker_group": True, "label": sandbox.ROOTFUL_ENGINE_LABEL,
           "downgrades": ["kill_switch_os_enforced", "scope_guard_os_enforced"], "verdict": "ADVISORY - x"}
    rt = DaemonRt()
    d = daemon(rt, engine_report=lambda: (calls.append(1), dict(rep))[1])
    assert d.state.snapshot()["sandbox_engine"] is None                  # not run yet: says so
    d.start()
    snap = d.state.snapshot()["sandbox_engine"]
    assert snap["status"] == "ADVISORY" and snap["advisory"] is True and snap["engine"] == "docker"
    assert snap["downgrades"] == ["kill_switch_os_enforced", "scope_guard_os_enforced"]
    assert snap["os_enforcement"].startswith("ADVISORY on this host")
    row = started_row(rt)
    assert row == ("daemon.started: strict preflight passed; sandbox engine ADVISORY: OS enforcement "
                   f"ADVISORY on this host ({sandbox.ROOTFUL_ENGINE_LABEL})")
    assert rt.audit.rows[0][0] == "allow"                                # a report: it blocks nothing
    assert d.state.preflight_blockers == [] and calls == [1]            # run once per daemon object


def test_a_rootless_or_absent_engine_is_not_called_enforced():
    for status in ("ROOTLESS", "NO_ENGINE"):
        rt = DaemonRt()
        d = daemon(rt, engine_report=lambda s=status: {"status": s, "advisory": False, "label": "",
                                                       "downgrades": [], "verdict": "v"})
        d.start()
        assert started_row(rt) == f"daemon.started: strict preflight passed; sandbox engine {status}"
        text = d.state.snapshot()["sandbox_engine"]["os_enforcement"]
        assert "does not prove ENFORCED" in text and "ADVISORY" not in text


@pytest.mark.parametrize("probe", [
    lambda: (_ for _ in ()).throw(OSError("engine socket")), lambda: None, lambda: {"status": "ROOTLESS"},
    lambda: {"status": 5, "advisory": False}, lambda: {"status": "ROOTLESS", "advisory": "no"}])
def test_a_check_that_fails_or_is_malformed_is_reported_unverified_advisory(probe):
    rt = DaemonRt()
    d = daemon(rt, engine_report=probe)
    d.start()
    snap = d.state.snapshot()["sandbox_engine"]
    assert snap["status"] == "UNVERIFIED" and snap["advisory"] is True
    assert "sandbox engine UNVERIFIED: OS enforcement ADVISORY on this host" in started_row(rt)


def test_the_check_is_in_the_state_when_the_start_is_refused_and_for_the_standalone_api():
    rt = DaemonRt(halted=True)
    d = daemon(rt, engine_report=lambda: {"status": "ADVISORY", "advisory": True, "label": "L",
                                          "downgrades": [], "verdict": "v"})
    with pytest.raises(DaemonRefused):
        d.start()
    assert d.state.snapshot()["sandbox_engine"]["status"] == "ADVISORY"
    rt2 = DaemonRt()
    d2 = daemon(rt2, engine_report=lambda: {"status": "NO_ENGINE", "advisory": False, "label": "",
                                            "downgrades": [], "verdict": "v"})
    d2.authorize_missions()
    assert d2.state.snapshot()["sandbox_engine"]["status"] == "NO_ENGINE"


def test_the_default_check_is_the_sandbox_module_and_a_long_label_cannot_grow_the_row(monkeypatch):
    monkeypatch.setattr(sandbox, "engine_enforcement_report",
                        lambda: {"status": "ADVISORY", "advisory": True, "downgrades": [], "verdict": "v",
                                 "label": "x\nINTENT forged\x00" + "y" * 5000})
    rt = DaemonRt()

    def waiver():
        return {"blockers": []}
    waiver.waiver_name = "w" * 5000
    d = daemon(rt, preflight=waiver)
    d.start()
    row = started_row(rt)
    assert len(row) <= 500 and "\n" not in row and "\x00" not in row
    assert "PREFLIGHT WAIVER" in row and "sandbox engine ADVISORY: OS enforcement ADVISORY" in row
