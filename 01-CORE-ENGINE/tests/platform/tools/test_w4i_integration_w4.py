"""W4-I (COUNCIL-fix1215-w11 item 3, option (a); DESIGN-ARCH-601-r2 sections 2.7 and 3.6).

  * both production `runner.run` sites (sandbox/routing.py inside `_container_admission`, and
    tools/sandbox_test.py) are counted in `sandbox.inflight`: the repo tools are refused while the
    run is in flight, usable again after a confirmed clean exit, and stay refused after a timeout
    or an exception until the step-wise binding closes (the ruled reset, R2-N4);
  * the repo tools refuse when EITHER tracker reports occupancy (the JV-SEC-204 worktree count in
    routing, or the per-task inflight count), and when the answer is unknown;
  * `mission.gates.gates_for` records a repo_apply_patch step as `scope: not_evaluated
    (tool-level ScopeGuard on the task worktree)`, or `deny (tool-level)`, on top of GOV-104,
    keeping earlier refusals and every other scope outcome.

Fake runners only: nothing here starts a process or a container.
"""
import sys
import types
from dataclasses import dataclass

import pytest

from jarvis_platform.daemon import procs
from jarvis_platform.mission import gates
from jarvis_platform.sandbox import SANDBOX_LABEL, inflight, routing
from jarvis_platform.tools import repo, sandbox_test
from jarvis_platform.tools._common import ToolError
from jarvis_platform.workspace import isolation as iso
from security.scope_guard import ScopeGuard

KEY = "w4i1"
PYTEST = ["python", "-m", "pytest", "-q"]


class KillSwitch:
    def assert_running(self, context=""):
        return None


@dataclass(frozen=True)
class Result:                 # the SandboxResult fields both call sites read
    ok: bool = True
    returncode: int = 0
    stdout: str = "1 passed"
    stderr: str = ""
    timed_out: bool = False
    sandboxed: bool = True
    label: str = SANDBOX_LABEL


class ProbeRunner:
    """TEST-ONLY: from inside run(), asks both repo read tools and records what they answered."""

    def __init__(self, result=None, raise_exc=None):
        self.result, self.raise_exc = result or Result(), raise_exc
        self.seen = []

    def run(self, argv, *, workdir, timeout_s, network=False, env=None, task_id=None, cwd=None):
        answers = {}
        for name, call in (("repo_read", lambda: repo.repo_read({"paths": ["a.txt"]})),
                           ("repo_list", lambda: repo.repo_list({}))):
            try:
                call()
                answers[name] = "allowed"
            except ToolError as exc:
                answers[name] = str(exc)
        self.seen.append({"state": inflight.state(KEY), **answers})
        if self.raise_exc is not None:
            raise self.raise_exc
        return self.result


@pytest.fixture
def wt(tmp_path):
    root = tmp_path / "data" / "task_worktrees" / KEY
    root.mkdir(parents=True)
    (root / "a.txt").write_text("hello\n")
    token = iso._ACTIVE.set(iso.TaskWorkspace(task_id=KEY, path=str(root), branch="jarvis/night/" + KEY,
                                              base_commit="0" * 40, original_repo=str(root) + "-orig"))
    procs.set_current_task(KEY)
    routing.register_task_workspace(KEY, str(root))
    yield root
    routing.unregister_task_workspace(KEY)
    procs.set_current_task(None)
    iso._ACTIVE.reset(token)
    inflight.reset(KEY)


@pytest.fixture
def bound(wt):
    with repo.bound_task(KEY, str(wt), ScopeGuard(repo_root=str(wt)), KillSwitch()) as b:
        yield b


def read_ok():
    return repo.repo_read({"paths": ["a.txt"]})["files"][0]["sha256"]


def route_with(monkeypatch, wt, runner):
    monkeypatch.setattr(routing, "get_runner", lambda: runner)
    return routing.route(["pytest", "-q"], cwd=str(wt), timeout=5)


# ------------------------------------------------------------------ P1: sandbox/routing.py
def test_routing_run_is_counted_and_refuses_repo_tools_while_in_flight(monkeypatch, wt, bound):
    runner = ProbeRunner()
    res = route_with(monkeypatch, wt, runner)
    assert res["sandboxed"] is True and res["ok"] is True
    (seen,) = runner.seen
    assert seen["state"] == {"count": 1, "unknown": False}          # the inflight count was held
    assert "in flight" in seen["repo_read"] and "in flight" in seen["repo_list"]
    # confirmed clean exit (timed_out is False): access resumes
    assert inflight.state(KEY) == {"count": 0, "unknown": False}
    assert read_ok()


@pytest.mark.parametrize("kind", ["timeout", "exception"])
def test_routing_timeout_or_exception_keeps_refusal_until_reset(monkeypatch, wt, kind):
    with repo.bound_task(KEY, str(wt), ScopeGuard(repo_root=str(wt)), KillSwitch()):
        if kind == "timeout":
            res = route_with(monkeypatch, wt, ProbeRunner(Result(ok=False, timed_out=True)))
            assert res["timed_out"] is True
        else:
            with pytest.raises(RuntimeError):
                route_with(monkeypatch, wt, ProbeRunner(raise_exc=RuntimeError("engine died")))
        assert inflight.state(KEY) == {"count": 0, "unknown": True}
        with pytest.raises(ToolError, match="container state unknown"):
            read_ok()
        # a later clean run does not clear it
        route_with(monkeypatch, wt, ProbeRunner())
        with pytest.raises(ToolError, match="container state unknown"):
            read_ok()
    # the ruled reset: the binding's exit (R2-N4)
    assert inflight.state(KEY) == {"count": 0, "unknown": False}
    with repo.bound_task(KEY, str(wt), ScopeGuard(repo_root=str(wt)), KillSwitch()):
        assert read_ok()


# ------------------------------------------------------------------ P1: tools/sandbox_test.py
def install_sandbox(monkeypatch, runner):
    """TEST-ONLY, as in test_sandbox_test_run_m1.py: get_runner() returns `runner`."""
    mod = types.ModuleType("jarvis_platform.sandbox")
    mod.get_runner = lambda: runner
    mod.verify_runner_rootless = lambda r: {"status": "ROOTLESS", "ok": True, "cached": False,
                                            "detail": "test"}
    mod.inflight, mod.routing, mod.SANDBOX_LABEL = inflight, routing, SANDBOX_LABEL
    monkeypatch.setitem(sys.modules, "jarvis_platform.sandbox", mod)


def test_sandbox_test_run_is_counted_and_refuses_repo_tools(monkeypatch, wt, bound):
    runner = ProbeRunner()
    install_sandbox(monkeypatch, runner)
    with sandbox_test.bound_task(str(wt), KEY):
        out = sandbox_test.run_sandboxed_test({"argv": PYTEST})
    assert out["ok"] is True and out["sandboxed"] is True
    (seen,) = runner.seen
    assert seen["state"] == {"count": 1, "unknown": False}
    assert "in flight" in seen["repo_read"] and "in flight" in seen["repo_list"]
    assert inflight.state(KEY) == {"count": 0, "unknown": False}
    assert read_ok()


@pytest.mark.parametrize("kind", ["timeout", "exception"])
def test_sandbox_test_run_timeout_or_exception_keeps_refusal_until_reset(monkeypatch, wt, kind):
    runner = (ProbeRunner(Result(ok=False, returncode=1, timed_out=True)) if kind == "timeout"
              else ProbeRunner(raise_exc=RuntimeError("engine died")))
    install_sandbox(monkeypatch, runner)
    with repo.bound_task(KEY, str(wt), ScopeGuard(repo_root=str(wt)), KillSwitch()):
        with sandbox_test.bound_task(str(wt), KEY):
            out = sandbox_test.run_sandboxed_test({"argv": PYTEST})
        assert out["ok"] is False
        assert inflight.state(KEY) == {"count": 0, "unknown": True}
        with pytest.raises(ToolError, match="container state unknown"):
            read_ok()
    assert inflight.state(KEY) == {"count": 0, "unknown": False}


def test_sandbox_test_run_refused_without_tracker(monkeypatch, wt):
    runner = ProbeRunner()
    install_sandbox(monkeypatch, runner)
    monkeypatch.setattr(sandbox_test, "_inflight", None)
    with sandbox_test.bound_task(str(wt), KEY):
        with pytest.raises(ToolError, match="tracker is unavailable"):
            sandbox_test.run_sandboxed_test({"argv": PYTEST})
    assert runner.seen == []                                            # nothing was run


# ------------------------------------------------------------------ either tracker refuses
def test_worktree_container_count_alone_refuses(wt, bound):
    """The JV-SEC-204 tracker holds the worktree; the inflight count is zero."""
    with routing._container_admission(str(wt)):
        assert inflight.state(KEY) == {"count": 0, "unknown": False}
        for call in (lambda: repo.repo_read({"paths": ["a.txt"]}), lambda: repo.repo_list({}),
                     lambda: repo.repo_apply_patch({"path": "a.txt", "mode": "write",
                                                    "content": "x\n", "expected_sha256": "absent"})):
            with pytest.raises(ToolError, match="sandbox container holds the task worktree"):
                call()
    assert read_ok()


def test_inflight_count_alone_refuses(wt, bound):
    with inflight.track(KEY) as t:
        assert not routing.container_occupied(str(wt))
        with pytest.raises(ToolError, match="in flight"):
            read_ok()
        t.done(Result())                                                # confirmed clean exit
    assert read_ok()


def test_unknown_worktree_occupancy_refuses(monkeypatch, wt, bound):
    def boom(path):
        raise RuntimeError("tracker broken")
    monkeypatch.setattr(routing, "container_occupied", boom)
    with pytest.raises(ToolError, match="occupancy is unknown"):
        read_ok()
    monkeypatch.setattr(routing, "container_occupied", lambda path: None)   # not a clean False
    with pytest.raises(ToolError, match="occupancy is unknown"):
        read_ok()


def test_container_occupied_matches_only_held_worktrees(tmp_path, wt):
    other = tmp_path / "other"
    other.mkdir()
    assert routing.container_occupied(str(wt)) is False
    with routing._container_admission(str(wt)):
        assert routing.container_occupied(str(wt)) is True
        assert routing.container_occupied(str(wt / "a.txt")) is True
        assert routing.container_occupied(str(other)) is False
    assert routing.container_occupied("") is True                       # unusable path: fail closed


# ------------------------------------------------------------------ P2: recorded scope status
PATCH = {"action": "repo_apply_patch", "risk_tier": 2}
DENY_ERR = ("ToolSafetyRefused: repo_apply_patch: scope_violation (tool-level ScopeGuard): "
            "scope_violation: write to core/safety.py is unconditionally denied")


@pytest.mark.parametrize("wp", [None, []])
def test_patch_step_without_declared_paths_records_tool_level_not_evaluated(wp):
    st = dict(PATCH) if wp is None else {**PATCH, "write_paths": wp}
    for status, err in (("dispatched", None), ("failed", "ToolError: no receipt")):
        g = gates.gates_for(status, "ok" if status == "dispatched" else "dispatch raised", st, err)
        assert g["scope"] == {"result": "not_evaluated",
                              "reason": "tool-level ScopeGuard on the task worktree"}
        assert all(g[k]["result"] == "pass" for k in g if k != "scope")


def test_tool_level_scope_violation_recorded_as_deny():
    g = gates.gates_for("failed", "dispatch raised", dict(PATCH), DENY_ERR)
    assert g["scope"]["result"] == "deny" and g["scope"]["reason"].startswith("tool-level: ")
    assert all(g[k]["result"] == "pass" for k in g if k != "scope")


def test_earlier_refusals_and_other_scope_outcomes_are_preserved():
    # an earlier gate refused: scope not_reached, the refusing gate keeps its deny
    g = gates.gates_for("blocked", "blocked_by_autonomy: level too low", dict(PATCH), DENY_ERR)
    assert g["autonomy"]["result"] == "deny" and g["scope"]["result"] == "not_reached"
    # the kernel scope gate denied: its reason stands
    g = gates.gates_for("denied", "scope_violation on /etc/x: governance file", dict(PATCH))
    assert g["scope"] == {"result": "deny", "reason": "scope_violation on /etc/x: governance file"}
    # declared write_paths: the kernel check ran, `pass` stands
    g = gates.gates_for("dispatched", "ok", {**PATCH, "write_paths": ["a.txt"]})
    assert g["scope"] == {"result": "pass", "reason": ""}
    # other actions keep the GOV-104 label
    g = gates.gates_for("dispatched", "ok", {"action": "repo_read"})
    assert g["scope"] == gates.NOT_EVALUATED_SCOPE
    # skipped (idempotent replay): GOV-104 label, no tool-level claim
    g = gates.gates_for("skipped", "already done", dict(PATCH))
    assert g["scope"] == gates.NOT_EVALUATED_SCOPE
