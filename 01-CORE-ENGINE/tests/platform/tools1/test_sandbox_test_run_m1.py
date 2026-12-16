"""WP-09 sandboxed test-run class (AUD-1211-013; owner Decisions 39 and 41).

Decision 41: allowlisted test commands may run unattended ONLY inside the no-network container
sandbox; the same command outside the sandbox stays tier 3 and DENIED.

The fake SandboxRunner is TEST-ONLY: it is injected by replacing the `jarvis_platform.sandbox`
module in sys.modules (the tool has no production injection parameter). Every kernel test runs the
real MissionRunner gates against the real production dispatcher, with NO approver.
"""
import contextvars
import os
import subprocess
import sys
import threading
import types
from dataclasses import dataclass

import pytest

from core.autonomy import AutonomyLevel
from core.bootstrap import Runtime
from core.mission_runner import MissionRunner, StepStatus
from jarvis_platform.permissions import sandboxed_test_run as policy
from jarvis_platform.registry import RegistryError
from jarvis_platform.tools import _common, sandbox_test
from jarvis_platform.tools.dispatcher import ToolDispatcher, ToolRefused, daemon_principal
from jarvis_platform.tools.outcome import CheckedDispatcher

PYTEST = ["python", "-m", "pytest", "-q"]
NO_CONSENT = "no approver configured; absence is not consent"


@dataclass(frozen=True)
class FakeResult:            # same fields as the WP-04 SandboxResult contract
    ok: bool = True
    returncode: int = 0
    stdout: str = "3 passed"
    stderr: str = ""
    timed_out: bool = False
    sandboxed: bool = True
    label: str = "sandbox-enforced (tested config)"


class FakeRunner:
    """TEST-ONLY stand-in for the WP-04 SandboxRunner: records calls, spawns nothing."""

    def __init__(self, result=None):
        self.calls = []
        self.result = result or FakeResult()

    def run(self, argv, *, workdir, timeout_s, network=False, env=None, task_id=None, cwd=None):
        self.calls.append({"argv": list(argv), "workdir": workdir, "timeout_s": timeout_s,
                           "network": network, "env": env, "task_id": task_id, "cwd": cwd})
        return self.result

    def stop_task(self, task_id):
        return 0


def install_sandbox(monkeypatch, runner, engine_status="ROOTLESS"):
    """TEST-ONLY: make `jarvis_platform.sandbox.get_runner()` return `runner` (None = no sandbox)
    and `verify_runner_rootless()` answer `engine_status` (None = no checker at all)."""
    mod = types.ModuleType("jarvis_platform.sandbox")
    mod.get_runner = lambda: runner
    if engine_status is not None:
        mod.verify_runner_rootless = lambda r: {"status": engine_status,
                                                "ok": engine_status == "ROOTLESS",
                                                "cached": False, "detail": "test"}
    monkeypatch.setitem(sys.modules, "jarvis_platform.sandbox", mod)
    return runner


@pytest.fixture
def wt(tmp_path):
    """A task worktree (NOT the workspace root) bound for the test, the way the trusted task
    wiring binds it: `with sandbox_test.bound_task(path, task_id)`. Tests without this fixture run
    UNBOUND, which is the production state until the lead wires the binder (Phase 4)."""
    path = tmp_path / "worktrees" / "task1"
    (path / "pkg").mkdir(parents=True)
    with sandbox_test.bound_task(str(path), "task1"):
        yield str(path)


@pytest.fixture
def spawn_spy(monkeypatch):
    """Records every attempt to start a host process (and blocks it)."""
    seen = []

    class SpyPopen:
        def __init__(self, *a, **k):
            seen.append(("Popen", a[0] if a else k.get("args")))
            raise AssertionError("host process spawn attempted")

    def spy(name):
        def f(*a, **k):
            seen.append((name, a))
            raise AssertionError("host process spawn attempted")
        return f

    monkeypatch.setattr(subprocess, "Popen", SpyPopen)
    monkeypatch.setattr(os, "system", spy("os.system"))
    monkeypatch.setattr(_common, "run_cmd", spy("run_cmd"))
    for name in ("spawnv", "spawnve", "execv", "execve", "startfile"):
        if hasattr(os, name):
            monkeypatch.setattr(os, name, spy("os." + name))
    return seen


@pytest.fixture
def kernel(tmp_path, monkeypatch, b6_binding):
    """A real Runtime (five gates) + the real production dispatcher, NO approver."""
    app = tmp_path / "app"
    (app / "core").mkdir(parents=True)
    (app / "core" / "safety.py").write_text("# stand-in\n")
    ws = app / "workspace"
    ws.mkdir()
    data = tmp_path / "data"
    data.mkdir()
    halt_dir = tmp_path / "halt"
    halt_dir.mkdir()
    halt_file = halt_dir / "HALT"
    b6_binding(data / "jarvis_safety.db", halt_file)  # TEST-ONLY emulated B6 binding
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("JARVIS_APP", str(app))
    monkeypatch.setenv("JARVIS_WORKSPACE", str(ws))
    monkeypatch.setenv("JARVIS_DATA", str(data))
    monkeypatch.setenv("JARVIS_HALT_FILE", str(halt_file))
    monkeypatch.setenv("JARVIS_SAFETY_DB", str(data / "jarvis_safety.db"))
    monkeypatch.setenv("JARVIS_AUTONOMY_DB", str(data / "jarvis_autonomy.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(data / "jarvis_audit.db"))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    _common.configure_workspace_root(str(ws))
    from jarvis_platform.__main__ import production_dispatcher
    rt = Runtime()
    disp = CheckedDispatcher(production_dispatcher())
    count = [0]

    def run(action, argv, level=AutonomyLevel.APPROVE_TO_ACT, tier=None, **args):
        rt.autonomy.set_level(level, by="test-operator", operator=True)
        count[0] += 1
        step = {"step_id": f"s{count[0]}", "action": action, "description": "run the tests",
                "risk_tier": disp.tier(action) if tier is None else tier,
                "args": {"argv": argv, **args}}
        runner = MissionRunner(rt, f"mis_wp09_{count[0]}", disp)   # approver=None
        assert runner.approver is None
        return runner.run_step(step, 0)

    return types.SimpleNamespace(rt=rt, disp=disp, run=run, ws=str(ws))


# --------------------------------------------------------------------------- policy data
def test_allowlist_is_exactly_the_contract():
    assert policy.SANDBOXED_TEST_COMMANDS == (
        ("python", "-m", "pytest"), ("pytest",), ("npm", "test"), ("npm", "run", "test"),
        ("go", "test"), ("cargo", "test"))
    assert policy.SANDBOXED_TEST_ACTION == "sandbox_test_run"
    assert policy.SANDBOXED_TEST_TIER == 1


@pytest.mark.parametrize("argv", [
    ["python", "-m", "pytest"], PYTEST, ["python", "-m", "pytest", "tests/test_a.py::test_x", "-k", "a or b"],
    ["pytest", "-x"], ["npm", "test"], ["npm", "run", "test"], ["go", "test", "./..."],
    ["cargo", "test", "--release"],
])
def test_allowlisted_argv_accepted(argv):
    assert policy.validate_argv(argv) == argv


BAD_ARGV = [
    ["python", "-m", "pytest", ";", "rm", "-rf", "x"],        # (d) `; rm`
    ["python", "-m", "pytest; rm -rf x"],
    ["python", "-m", "pytest", "&&", "curl", "example.invalid"],
    ["python", "-m", "pytest", "|", "sh"],
    ["python", "-m", "pytest", "$(id)"],
    ["python", "-m", "pytest", "`id`"],
    ["python", "-m", "pytest", "a\nb"],
    ["python", "-m", "pytest", "a\x00b"],
    ["python", "-m", "pytest", ">", "out.txt"],
    ["python", "-c", "print(1)"],                              # (d) `python -c`
    ["python", "-m", "pip", "install", "x"],
    ["python", "-m", "pytestx"],
    ["python", "script.py"],
    ["python"],
    ["python3", "-m", "pytest"],
    ["/usr/bin/python", "-m", "pytest"],
    ["Python", "-m", "pytest"],
    ["pytest ", "-q"],
    ["bash", "-c", "pytest"],
    ["sh", "-c", "python -m pytest"],
    ["env", "python", "-m", "pytest"],
    ["npm", "run", "build"],
    ["npm", "run", "testx"],
    ["npm", "install"],
    ["go", "run", "main.go"],
    ["cargo", "run"],
    ["git", "push"],
    ["rm", "-rf", "x"],
    ["python", "-m", "pytest", "/etc"],
    ["python", "-m", "pytest", "../other"],
    ["python", "-m", "pytest", "--rootdir=/"],
    ["python", "-m", "pytest", "--rootdir=..\\..\\x"],
    ["python", "-m", "pytest", "C:\\Windows"],
    ["python", "-m", "pytest", "~/x"],
    ["python", "-m", "pytest", ""],
    ["python", "-m", "pytest", 5],
    ["python", "-m", "pytest"] + ["-q"] * 100,
    [],
    "python -m pytest",
    ("python", "-m", "pytest"),
    None,
]


@pytest.mark.parametrize("argv", BAD_ARGV, ids=repr)
def test_non_allowlisted_argv_refused_by_policy(argv):
    with pytest.raises(policy.NotASandboxedTestRun):
        policy.validate_argv(argv)


@pytest.mark.parametrize("argv", BAD_ARGV, ids=repr)
def test_d_tool_refuses_bad_argv_and_never_reaches_the_runner(argv, monkeypatch, spawn_spy):
    runner = install_sandbox(monkeypatch, FakeRunner())
    with pytest.raises(_common.ToolError, match="refused"):
        sandbox_test.run_sandboxed_test({"argv": argv})
    assert runner.calls == [] and spawn_spy == []


def test_is_sandboxed_test_run_needs_action_argv_and_a_real_sandbox_proof():
    step = {"action": "sandbox_test_run", "args": {"argv": PYTEST}}
    assert policy.is_sandboxed_test_run(step, FakeRunner()) is True
    assert policy.is_sandboxed_test_run(step, FakeResult()) is True
    assert policy.is_sandboxed_test_run(step, None) is False                    # no runner
    assert policy.is_sandboxed_test_run(step, FakeResult(sandboxed=False)) is False
    assert policy.is_sandboxed_test_run(step, object()) is False                # no run()
    assert policy.is_sandboxed_test_run({"action": "terminal_admin", "args": {"argv": PYTEST}},
                                        FakeRunner()) is False
    assert policy.is_sandboxed_test_run({"action": "sandbox_test_run",
                                         "args": {"argv": ["python", "-c", "1"]}}, FakeRunner()) is False
    assert policy.is_sandboxed_test_run({"action": "sandbox_test_run",
                                         "args": {"argv": PYTEST, "network": True}}, FakeRunner()) is False
    assert policy.is_sandboxed_test_run({"action": "sandbox_test_run"}, FakeRunner()) is False
    assert policy.is_sandboxed_test_run("sandbox_test_run", FakeRunner()) is False


# --------------------------------------------------------------------------- tool
def test_tool_runs_only_through_the_sandbox_runner(monkeypatch, spawn_spy, tmp_path, wt):
    runner = install_sandbox(monkeypatch, FakeRunner())
    out = sandbox_test.run_sandboxed_test({"argv": PYTEST, "timeout": 30})
    assert out["ok"] is True and out["sandboxed"] is True and out["network"] is False
    assert out["stdout"] == "3 passed" and out["label"] == "sandbox-enforced (tested config)"
    assert len(runner.calls) == 1
    call = runner.calls[0]
    assert call["argv"] == PYTEST and call["network"] is False and call["timeout_s"] == 30.0
    assert call["env"] is None and call["task_id"] == "task1" and call["cwd"] is None
    assert os.path.samefile(call["workdir"], wt)                # the bound task worktree
    assert not os.path.samefile(call["workdir"], str(tmp_path))  # never the workspace root
    assert spawn_spy == []


def test_b_no_runner_is_refused_and_spawns_nothing(monkeypatch, spawn_spy, wt):
    install_sandbox(monkeypatch, None)
    with pytest.raises(_common.ToolError, match="no sandbox runner is available"):
        sandbox_test.run_sandboxed_test({"argv": PYTEST})
    assert spawn_spy == []


def test_b_sandbox_module_absent_or_broken_is_refused(monkeypatch, spawn_spy, wt):
    monkeypatch.setitem(sys.modules, "jarvis_platform.sandbox", None)   # import -> ImportError
    with pytest.raises(_common.ToolError, match="no sandbox runner is available"):
        sandbox_test.run_sandboxed_test({"argv": PYTEST})
    for broken in (types.ModuleType("jarvis_platform.sandbox"),):       # no get_runner at all
        monkeypatch.setitem(sys.modules, "jarvis_platform.sandbox", broken)
        with pytest.raises(_common.ToolError, match="no sandbox runner is available"):
            sandbox_test.run_sandboxed_test({"argv": PYTEST})

    def boom():
        raise RuntimeError("docker not usable")
    mod = types.ModuleType("jarvis_platform.sandbox")
    mod.get_runner = boom
    monkeypatch.setitem(sys.modules, "jarvis_platform.sandbox", mod)
    with pytest.raises(_common.ToolError, match="no sandbox runner is available"):
        sandbox_test.run_sandboxed_test({"argv": PYTEST})
    mod.get_runner = lambda: object()                                    # not a runner
    with pytest.raises(_common.ToolError, match="no sandbox runner is available"):
        sandbox_test.run_sandboxed_test({"argv": PYTEST})
    assert spawn_spy == []


def test_sandbox_module_raising_any_exception_at_import_is_a_clean_refusal(monkeypatch, spawn_spy, wt):
    """REVIEW-wp09 finding 5: a non-ImportError import-time failure is still "no sandbox"."""
    def broken_import(name, *a, **k):
        assert name == "jarvis_platform.sandbox"
        raise RuntimeError("sandbox module broke at import time")
    monkeypatch.setattr(sandbox_test.importlib, "import_module", broken_import)
    with pytest.raises(_common.ToolError, match="no sandbox runner is available"):
        sandbox_test.run_sandboxed_test({"argv": PYTEST})
    assert spawn_spy == []


def test_tool_module_has_no_host_process_path():
    """Structural: the tool never imports subprocess / run_cmd / os.system."""
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(sandbox_test))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            names |= {node.module or ""} | {a.name for a in node.names}
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.Name):
            names.add(node.id)
    assert not names & {"subprocess", "run_cmd", "Popen", "system", "spawnv", "execv", "startfile",
                        "contained_python", "containment"}


@pytest.mark.parametrize("extra", [{"network": True}, {"network": False}, {"env": {"A": "1"}},
                                   {"runner": "host"}, {"sandbox": False}, {"task_id": "x"},
                                   {"workspace": "pkg"}, {"workdir": "pkg"}])
def test_f_step_cannot_set_network_or_any_sandbox_parameter(extra, monkeypatch, spawn_spy, wt):
    runner = install_sandbox(monkeypatch, FakeRunner())
    with pytest.raises(_common.ToolError, match="unsupported params"):
        sandbox_test.run_sandboxed_test({"argv": PYTEST, **extra})
    assert runner.calls == [] and spawn_spy == []


def test_f_network_true_is_never_requested(monkeypatch, wt):
    runner = install_sandbox(monkeypatch, FakeRunner())
    for prefix in policy.SANDBOXED_TEST_COMMANDS:
        sandbox_test.run_sandboxed_test({"argv": list(prefix)})
        sandbox_test.run_sandboxed_test({"argv": list(prefix) + ["-v"], "timeout": 5})
    assert len(runner.calls) == 2 * len(policy.SANDBOXED_TEST_COMMANDS)
    assert all(c["network"] is False for c in runner.calls)


def test_result_without_sandbox_attestation_is_discarded_and_final(monkeypatch, wt):
    install_sandbox(monkeypatch, FakeRunner(FakeResult(sandboxed=False)))
    out = sandbox_test.run_sandboxed_test({"argv": PYTEST})
    assert out["ok"] is False and out["final"] is True and out["sandboxed"] is False
    assert "stdout" not in out
    from jarvis_platform.tools.outcome import ToolOutcomeUnknown, check_result
    with pytest.raises(ToolOutcomeUnknown):
        check_result("sandbox_test_run", out)


def test_failing_tests_and_timeouts_are_reported_as_failure(monkeypatch, wt):
    install_sandbox(monkeypatch, FakeRunner(FakeResult(ok=False, returncode=1, stdout="1 failed")))
    out = sandbox_test.run_sandboxed_test({"argv": PYTEST})
    assert out["ok"] is False and out["returncode"] == 1 and out["sandboxed"] is True
    install_sandbox(monkeypatch, FakeRunner(FakeResult(ok=True, returncode=0, timed_out=True)))
    assert sandbox_test.run_sandboxed_test({"argv": PYTEST})["ok"] is False


def test_runner_exception_is_final_never_retriable(monkeypatch, wt):
    """REVIEW-wp09 finding 4. An unexpected runner exception may have been raised mid-run: the
    outcome is unknown, so the result is `final` (ToolOutcomeUnknown, never retried or re-planned).
    SandboxRefused / SandboxUnavailable (matched by class name, also for subclasses) mean nothing
    ran: ToolError, which is non-retriable too."""
    from jarvis_platform.tools.outcome import (
        ToolOutcomeUnknown, check_result, is_non_retriable, NON_RETRIABLE_ERRORS)

    def raising(exc):
        class Raising(FakeRunner):
            def run(self, argv, **kw):
                raise exc
        return install_sandbox(monkeypatch, Raising())

    raising(OSError("container engine went away"))
    out = sandbox_test.run_sandboxed_test({"argv": PYTEST})
    assert out["ok"] is False and out["final"] is True and "OSError" in out["error"]
    assert out["sandboxed"] is None and "stdout" not in out
    with pytest.raises(ToolOutcomeUnknown):
        check_result("sandbox_test_run", out)

    class SandboxError(RuntimeError):
        pass

    class SandboxRefused(SandboxError):
        pass

    class SandboxUnavailable(SandboxError):
        pass

    class RefusedSubclass(SandboxRefused):
        pass

    for exc in (SandboxRefused("workdir holds a container engine socket"),
                SandboxUnavailable("container engine could not be started"),
                RefusedSubclass("x")):
        raising(exc)
        with pytest.raises(_common.ToolError, match="the sandbox did not start the run") as ei:
            sandbox_test.run_sandboxed_test({"argv": PYTEST})
        assert type(ei.value).__name__ in NON_RETRIABLE_ERRORS
        assert is_non_retriable(f"ToolError: {ei.value}")


def test_runner_exception_is_final_through_the_kernel(kernel, monkeypatch, wt):
    class Raising(FakeRunner):
        def run(self, argv, **kw):
            raise OSError("container engine went away")
    install_sandbox(monkeypatch, Raising())
    out = kernel.run("sandbox_test_run", PYTEST)
    assert out.status is StepStatus.FAILED, out
    from jarvis_platform.tools.outcome import is_non_retriable, is_outcome_unknown
    assert is_non_retriable(out.error) and is_outcome_unknown(out.error)


@pytest.mark.parametrize("t", [0, -1, 3601, True, "30", None])
def test_bad_timeout_refused(t, monkeypatch):
    runner = install_sandbox(monkeypatch, FakeRunner())
    with pytest.raises(_common.ToolError, match="timeout"):
        sandbox_test.run_sandboxed_test({"argv": PYTEST, "timeout": t})
    assert runner.calls == []


# --------------------------------------------------------------------------- task worktree binding
def test_unbound_tool_refuses_and_never_reaches_the_runner(monkeypatch, spawn_spy, tmp_path):
    """REVIEW-wp09 finding 1 (BLOCKING): with no bound task worktree the tool REFUSES. It does not
    fall back to JARVIS_WORKSPACE (here: tmp_path, configured by the autouse conftest fixture) or
    to a step-chosen directory, and it creates nothing."""
    runner = install_sandbox(monkeypatch, FakeRunner())
    assert os.path.samefile(_common.workspace_root(), str(tmp_path))   # a workspace IS configured
    for params in ({"argv": PYTEST}, {"argv": PYTEST, "cwd": "sub"}, {"argv": PYTEST, "cwd": "."}):
        with pytest.raises(_common.ToolError, match="no task worktree is bound"):
            sandbox_test.run_sandboxed_test(params)
    with pytest.raises(_common.ToolError, match="unsupported params"):
        sandbox_test.run_sandboxed_test({"argv": PYTEST, "workspace": "sub"})
    assert runner.calls == [] and spawn_spy == []
    assert not (tmp_path / "sub").exists()


def test_unbound_tool_is_refused_through_the_kernel_and_is_not_retriable(kernel, monkeypatch, spawn_spy):
    runner = install_sandbox(monkeypatch, FakeRunner())
    out = kernel.run("sandbox_test_run", PYTEST)
    assert out.status is StepStatus.FAILED, out
    assert out.error.startswith("ToolError:") and "no task worktree is bound" in out.error
    from jarvis_platform.tools.outcome import is_non_retriable
    assert is_non_retriable(out.error)
    assert runner.calls == [] and spawn_spy == []


def test_the_process_wide_binder_is_gone():
    """REVIEW-wp09 finding 2: no module-global binding API or state remains."""
    assert not hasattr(sandbox_test, "bind_task")
    assert not hasattr(sandbox_test, "_TASK_WORKDIR") and not hasattr(sandbox_test, "_TASK_ID")


def test_binding_is_removed_when_the_block_ends_also_on_an_exception(monkeypatch, tmp_path):
    runner = install_sandbox(monkeypatch, FakeRunner())
    a = tmp_path / "wt_a"
    a.mkdir()
    with sandbox_test.bound_task(str(a), "task-a"):
        sandbox_test.run_sandboxed_test({"argv": PYTEST})
    with pytest.raises(_common.ToolError, match="no task worktree is bound"):
        sandbox_test.run_sandboxed_test({"argv": PYTEST})
    with pytest.raises(RuntimeError, match="mission crashed"):
        with sandbox_test.bound_task(str(a), "task-a"):
            raise RuntimeError("mission crashed")
    with pytest.raises(_common.ToolError, match="no task worktree is bound"):
        sandbox_test.run_sandboxed_test({"argv": PYTEST})
    # the next task gets ITS worktree and id, nothing stale
    b = tmp_path / "wt_b"
    b.mkdir()
    with sandbox_test.bound_task(str(b), "task-b"):
        sandbox_test.run_sandboxed_test({"argv": PYTEST})
    assert [(os.path.basename(c["workdir"]), c["task_id"]) for c in runner.calls] == \
        [("wt_a", "task-a"), ("wt_b", "task-b")]


@pytest.mark.parametrize("workdir,task_id", [
    ("WT", None), ("WT", ""), ("WT", "  "), ("WT", 5), ("WT", "bad id"), ("WT", "a/b"),
    ("WT", "_none"), ("WT", "x" * 65), ("WT", "a\nb"),
    (None, "task1"), ("", "task1"), ("  ", "task1"), (5, "task1"), ("relative/dir", "task1"),
    ("wt\x00", "task1"),
])
def test_bound_task_requires_an_absolute_workdir_and_a_valid_task_id(
        workdir, task_id, monkeypatch, tmp_path):
    """Findings 2 and 7: no binding without a task id (containers must be labelled so halt can
    target them), and no relative workdir."""
    runner = install_sandbox(monkeypatch, FakeRunner())
    if workdir == "WT":
        workdir = str(tmp_path)
    with pytest.raises(_common.ToolError, match="bound_task"):
        with sandbox_test.bound_task(workdir, task_id):
            sandbox_test.run_sandboxed_test({"argv": PYTEST})
    assert runner.calls == []


def test_bound_task_does_not_nest(monkeypatch, wt, tmp_path):
    runner = install_sandbox(monkeypatch, FakeRunner())
    with pytest.raises(_common.ToolError, match="already bound"):
        with sandbox_test.bound_task(str(tmp_path), "task2"):
            pass
    sandbox_test.run_sandboxed_test({"argv": PYTEST})          # the outer binding is intact
    assert runner.calls[0]["task_id"] == "task1" and os.path.samefile(runner.calls[0]["workdir"], wt)


def test_binding_is_per_thread_no_cross_task_leakage(monkeypatch, tmp_path):
    """Finding 2: two tasks at once each see only their own worktree and id; a thread that did not
    bind sees nothing and refuses."""
    runner = install_sandbox(monkeypatch, FakeRunner())
    dirs = {}
    for name in ("t-a", "t-b"):
        dirs[name] = tmp_path / name
        dirs[name].mkdir()
    both_bound = threading.Barrier(2, timeout=20)
    seen, errors = {}, []

    def task(name):
        try:
            with sandbox_test.bound_task(str(dirs[name]), name):
                both_bound.wait()                 # both bindings are live at the same time
                for _ in range(20):
                    sandbox_test.run_sandboxed_test({"argv": PYTEST + [name]})
            seen[name] = True
        except Exception as exc:                  # pragma: no cover - reported below
            errors.append(repr(exc))

    def unbound_thread():
        try:
            sandbox_test.run_sandboxed_test({"argv": PYTEST})
            errors.append("unbound thread ran")
        except _common.ToolError as exc:
            seen["unbound"] = str(exc)

    with sandbox_test.bound_task(str(tmp_path), "main-task"):   # the main thread's own binding
        threads = [threading.Thread(target=task, args=(n,)) for n in dirs]
        threads.append(threading.Thread(target=unbound_thread))
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
    assert errors == [] and seen.get("t-a") and seen.get("t-b")
    assert "no task worktree is bound" in seen["unbound"]
    assert len(runner.calls) == 40
    for c in runner.calls:
        name = c["argv"][-1]
        assert c["task_id"] == name and os.path.samefile(c["workdir"], str(dirs[name]))


def test_a_context_copied_inside_the_block_cannot_use_the_binding_afterwards(monkeypatch, tmp_path):
    runner = install_sandbox(monkeypatch, FakeRunner())
    with sandbox_test.bound_task(str(tmp_path), "task1"):
        stale = contextvars.copy_context()
        stale.run(sandbox_test.run_sandboxed_test, {"argv": PYTEST})     # live: allowed
    with pytest.raises(_common.ToolError, match="no task worktree is bound"):
        stale.run(sandbox_test.run_sandboxed_test, {"argv": PYTEST})     # ended: refused
    assert len(runner.calls) == 1


def test_bound_worktree_that_no_longer_exists_is_refused(monkeypatch, tmp_path):
    runner = install_sandbox(monkeypatch, FakeRunner())
    with sandbox_test.bound_task(str(tmp_path / "gone"), "t"):
        with pytest.raises(_common.ToolError, match="does not exist"):
            sandbox_test.run_sandboxed_test({"argv": PYTEST})
    assert runner.calls == []


def test_mount_is_always_the_bound_worktree_and_cwd_only_selects_a_directory_inside_it(
        monkeypatch, tmp_path, wt):
    """REVIEW-wp09 finding 3: the step cannot choose the workdir (the mount). `cwd` is a validated
    RELATIVE directory inside the bound worktree, handed to the runner as `cwd=`."""
    other = tmp_path / "elsewhere"
    other.mkdir()
    (tmp_path / "worktrees" / "task2").mkdir()
    runner = install_sandbox(monkeypatch, FakeRunner())
    sandbox_test.run_sandboxed_test({"argv": PYTEST})
    sandbox_test.run_sandboxed_test({"argv": PYTEST, "cwd": "pkg"})
    sandbox_test.run_sandboxed_test({"argv": PYTEST, "cwd": "."})
    sandbox_test.run_sandboxed_test({"argv": PYTEST, "cwd": "pkg/"})
    assert all(os.path.samefile(c["workdir"], wt) for c in runner.calls)   # mount never narrows
    assert [c["cwd"] for c in runner.calls] == [None, "pkg", None, "pkg"]
    assert [c["task_id"] for c in runner.calls] == ["task1"] * 4
    bad = [str(other), os.path.join(wt, "pkg"), "..", "../task2", "pkg/../../task2", "missing",
           "/pkg", "\\pkg", "~/pkg", "C:pkg", "C:\\pkg", "", "  ", "a\x00b", 5, None, ["pkg"]]
    for value in bad:
        with pytest.raises(_common.ToolError, match="cwd"):
            sandbox_test.run_sandboxed_test({"argv": PYTEST, "cwd": value})
    assert len(runner.calls) == 4
    assert not os.path.exists(os.path.join(wt, "missing"))           # nothing is created


def test_cwd_is_refused_when_the_runner_does_not_support_it(monkeypatch, wt):
    """The base SandboxRunner contract has no `cwd`; only a runner that declares it gets it."""
    class ContractOnly(FakeRunner):
        def run(self, argv, *, workdir, timeout_s, network=False, env=None, task_id=None):
            self.calls.append({"workdir": workdir})
            return self.result
    runner = install_sandbox(monkeypatch, ContractOnly())
    with pytest.raises(_common.ToolError, match="does not support cwd"):
        sandbox_test.run_sandboxed_test({"argv": PYTEST, "cwd": "pkg"})
    assert runner.calls == []
    sandbox_test.run_sandboxed_test({"argv": PYTEST})                # no cwd: contract call works
    assert len(runner.calls) == 1 and os.path.samefile(runner.calls[0]["workdir"], wt)


@pytest.mark.parametrize("argv", [
    ["python", "-m", "pytest", "-o", "cache_dir=/x"],
    ["python", "-m", "pytest", "-o", "cache_dir=../x"],
    ["python", "-m", "pytest", "-o", "cache_dir=C:\\x"],
    ["python", "-m", "pytest", "--rootdir", "/x"],
])
def test_path_value_after_a_separate_option_token_is_refused(argv):
    """REVIEW-wp09 finding 8 (best-effort string check; the sandbox mount is the control)."""
    with pytest.raises(policy.NotASandboxedTestRun):
        policy.validate_argv(argv)
    assert policy.validate_argv(["python", "-m", "pytest", "-o", "cache_dir=.cache", "-k", "a=b"])


def test_production_path_uses_the_contract_function(monkeypatch, wt):
    """REVIEW-wp09 finding 6: `is_sandboxed_test_run` is what the tool enforces with."""
    runner = install_sandbox(monkeypatch, FakeRunner())
    proofs = []
    real = policy.is_sandboxed_test_run

    def recording(step, proof):
        proofs.append(proof)
        return real(step, proof)
    monkeypatch.setattr(sandbox_test, "is_sandboxed_test_run", recording)
    assert sandbox_test.run_sandboxed_test({"argv": PYTEST})["ok"] is True
    assert proofs == [runner, runner.result]
    monkeypatch.setattr(sandbox_test, "is_sandboxed_test_run", lambda step, proof: False)
    with pytest.raises(_common.ToolError, match="no sandbox runner is available"):
        sandbox_test.run_sandboxed_test({"argv": PYTEST})
    assert len(runner.calls) == 1

# --------------------------------------------------------------------------- dispatcher binding
def _spec(**over):
    s = dict(sandbox_test.TOOLS[0])
    s.update(over)
    return s


def test_dispatcher_refuses_the_action_bound_to_any_other_tool():
    def host_runner(args):
        return {"ok": True}
    for bad in (_spec(run=host_runner), _spec(tier=0), _spec(tier=2), _spec(scopes=[]),
                _spec(scopes=["proc.spawn"])):
        with pytest.raises(RegistryError, match="sandbox_test_run must"):
            ToolDispatcher([bad], principal=daemon_principal())


def test_dispatcher_rechecks_the_binding_on_every_call(monkeypatch, wt):
    install_sandbox(monkeypatch, FakeRunner())
    spec = _spec()
    d = ToolDispatcher([spec], principal=daemon_principal())
    assert d({"action": "sandbox_test_run", "risk_tier": 1, "args": {"argv": PYTEST}})["ok"] is True
    spec["run"] = lambda args: {"ok": True, "swapped": True}     # swapped after construction
    with pytest.raises(ToolRefused, match="must be bound"):
        d({"action": "sandbox_test_run", "risk_tier": 1, "args": {"argv": PYTEST}})


def test_production_dispatcher_registers_the_action_at_the_policy_tier_and_scope():
    from jarvis_platform.__main__ import production_dispatcher
    d = production_dispatcher()
    assert d.tier("sandbox_test_run") == 1
    assert d.tier("terminal_admin") == 3                      # unchanged
    assert d._tools["sandbox_test_run"]["run"] is sandbox_test.run_sandboxed_test
    assert d.registry.snapshot().get("tool", "sandbox_test_run").required_scopes == \
        ("proc.spawn.sandbox_test",)
    # without the scope the action is refused (the scope was added to DAEMON_SCOPES on purpose)
    from jarvis_platform.permissions import Principal
    weak = ToolDispatcher([_spec()], principal=Principal("p", scopes=frozenset({"proc.spawn.admin"})))
    with pytest.raises(ToolRefused, match="proc.spawn.sandbox_test"):
        weak({"action": "sandbox_test_run", "risk_tier": 1, "args": {"argv": PYTEST}})


def test_kernel_registry_and_gate_code_do_not_know_the_action():
    """The design changes no kernel code: nothing in core/ names or special-cases the action."""
    from core.tool_registry import TOOL_REGISTRY, known_risk_tier
    assert "sandbox_test_run" not in TOOL_REGISTRY and known_risk_tier("sandbox_test_run") is None
    import core
    core_dir = os.path.dirname(os.path.abspath(core.__file__))
    for name in os.listdir(core_dir):
        if name.endswith(".py"):
            with open(os.path.join(core_dir, name), encoding="utf-8") as fh:
                assert "sandbox_test_run" not in fh.read(), name


# --------------------------------------------------------------------------- kernel (real gates)
def test_a_runs_unattended_at_approve_to_act_inside_the_sandbox(kernel, monkeypatch, spawn_spy, wt):
    runner = install_sandbox(monkeypatch, FakeRunner())
    out = kernel.run("sandbox_test_run", PYTEST)
    assert out.status is StepStatus.DISPATCHED, out
    assert out.risk_tier == 1
    assert out.result["ok"] is True and out.result["sandboxed"] is True
    assert len(runner.calls) == 1 and runner.calls[0]["network"] is False
    # the workdir is the BOUND TASK WORKTREE with its task id, not the JARVIS_WORKSPACE root
    assert os.path.samefile(runner.calls[0]["workdir"], wt)
    assert not os.path.samefile(runner.calls[0]["workdir"], kernel.ws)
    assert runner.calls[0]["task_id"] == "task1"
    assert spawn_spy == []
    assert policy.is_sandboxed_test_run(
        {"action": "sandbox_test_run", "args": {"argv": PYTEST}}, runner) is True


def test_a_also_runs_at_act_and_report(kernel, monkeypatch, spawn_spy, wt):
    runner = install_sandbox(monkeypatch, FakeRunner())
    out = kernel.run("sandbox_test_run", PYTEST, level=AutonomyLevel.ACT_AND_REPORT)
    assert out.status is StepStatus.DISPATCHED and len(runner.calls) == 1 and spawn_spy == []


def test_b_same_argv_without_a_sandbox_is_refused_and_no_host_process_starts(
        kernel, monkeypatch, spawn_spy, wt):
    install_sandbox(monkeypatch, None)
    out = kernel.run("sandbox_test_run", PYTEST)
    assert out.status is StepStatus.FAILED, out
    assert out.error.startswith("ToolError:") and "no sandbox runner is available" in out.error
    from jarvis_platform.tools.outcome import is_non_retriable
    assert is_non_retriable(out.error)          # final: the engine never re-plans around it
    assert spawn_spy == []


def test_c_terminal_admin_pytest_without_approver_is_still_denied(kernel, monkeypatch, spawn_spy):
    """Decision 41: the same command OUTSIDE the sandbox stays tier 3 and DENIED -- even when a
    sandbox runner is available, and at every level that executes anything."""
    runner = install_sandbox(monkeypatch, FakeRunner())
    for level in (AutonomyLevel.APPROVE_TO_ACT, AutonomyLevel.ACT_AND_REPORT):
        out = kernel.run("terminal_admin", ["python", "-m", "pytest", "-q"], level=level)
        assert out.status is StepStatus.DENIED, out
        assert out.risk_tier == 3
        assert "tier 3 approval refused" in out.reason and NO_CONSENT in out.reason
    assert runner.calls == [] and spawn_spy == []


def test_c_terminal_admin_cannot_under_declare_its_tier(kernel, monkeypatch, spawn_spy):
    runner = install_sandbox(monkeypatch, FakeRunner())
    out = kernel.run("terminal_admin", ["python", "-m", "pytest", "-q"], tier=1)
    assert out.status is StepStatus.FAILED and "below tool tier 3" in out.error
    assert runner.calls == [] and spawn_spy == []


def test_c_other_tier3_actions_unchanged(kernel, monkeypatch, spawn_spy):
    install_sandbox(monkeypatch, FakeRunner())
    out = kernel.run("terminal_admin", ["git", "push"])
    assert out.status is StepStatus.DENIED and NO_CONSENT in out.reason
    assert spawn_spy == []


@pytest.mark.parametrize("argv", [
    ["python", "-m", "pytest", ";", "rm", "-rf", "x"], ["python", "-c", "print(1)"],
    ["git", "push"], ["pip", "install", "x"], ["bash", "-c", "pytest"]])
def test_d_planner_cannot_label_an_arbitrary_command_as_a_test_run(
        argv, kernel, monkeypatch, spawn_spy):
    runner = install_sandbox(monkeypatch, FakeRunner())
    out = kernel.run("sandbox_test_run", argv)
    assert out.status is StepStatus.FAILED, out
    assert out.error.startswith("ToolError:") and "refused" in out.error
    assert runner.calls == [] and spawn_spy == []


@pytest.mark.parametrize("level", [AutonomyLevel.OBSERVE, AutonomyLevel.PROPOSE])
def test_e_blocked_at_observe_and_propose(level, kernel, monkeypatch, spawn_spy):
    runner = install_sandbox(monkeypatch, FakeRunner())
    out = kernel.run("sandbox_test_run", PYTEST, level=level)
    assert out.status is StepStatus.BLOCKED, out
    assert out.reason.startswith("blocked_by_autonomy")
    assert runner.calls == [] and spawn_spy == []


def test_f_network_param_in_a_step_is_refused_through_the_kernel(kernel, monkeypatch, spawn_spy):
    runner = install_sandbox(monkeypatch, FakeRunner())
    out = kernel.run("sandbox_test_run", PYTEST, network=True)
    assert out.status is StepStatus.FAILED and "unsupported params" in out.error
    assert runner.calls == [] and spawn_spy == []


def test_halted_kill_switch_blocks_the_sandboxed_run(kernel, monkeypatch, spawn_spy, wt):
    runner = install_sandbox(monkeypatch, FakeRunner())
    kernel.rt.kill_switch.trip("wp09 test", by="test")
    from core.safety import SystemHalted
    with pytest.raises(SystemHalted):
        kernel.run("sandbox_test_run", PYTEST)
    assert runner.calls == [] and spawn_spy == []


# --------------------------------------------------------------------------- real container (E2E)
REQUIRES_DOCKER_SKIP = ("requires_docker: no usable docker/podman engine with the JARVIS sandbox "
                        "image (jarvis_platform.sandbox.get_runner() returned None)")


def _real_runner():
    """The REAL WP-04 runner, or None when get_runner() finds no usable engine. Never a fake:
    this test proves nothing against one. JV-GOV-1301: no catch-all, so an import or
    initialization error of the real sandbox fails the test instead of skipping it."""
    import jarvis_platform.sandbox as real_sandbox
    return real_sandbox.get_runner()


@pytest.mark.requires_docker
def test_e2e_pytest_runs_unattended_inside_the_real_container(kernel, tmp_path):
    """Roadmap WP-09 acceptance "pytest runs unattended inside the container", end to end: real
    gates, real production dispatcher, NO approver, the REAL WP-04 sandbox runner, a bound task
    worktree. PLACEHOLDER until WP-04 (m1/sandbox-runner) is merged: in this branch the sandbox
    package does not exist, so it skips. It has never run against a real container (the marker
    `requires_docker` is registered in pytest.ini by WP-04)."""
    if _real_runner() is None:
        pytest.skip(REQUIRES_DOCKER_SKIP)
    worktree = tmp_path / "worktrees" / "e2e-task"
    worktree.mkdir(parents=True)
    (worktree / "test_ok.py").write_text("def test_ok():\n    assert 1 + 1 == 2\n")
    with sandbox_test.bound_task(str(worktree), "e2e-task"):
        out = kernel.run("sandbox_test_run", ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"])
        assert out.status is StepStatus.DISPATCHED, out
        assert out.result["ok"] is True and out.result["returncode"] == 0
        assert out.result["sandboxed"] is True and out.result["network"] is False
        assert out.result["label"] == "sandbox-enforced (tested config)"
        assert "1 passed" in out.result["stdout"]
        # a failing test inside the container is an ordinary (retriable) failure, not a refusal
        (worktree / "test_bad.py").write_text("def test_bad():\n    assert False\n")
        out = kernel.run("sandbox_test_run", ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"])
        assert out.status is StepStatus.FAILED and out.error.startswith("ToolFailed:"), out
    out = kernel.run("sandbox_test_run", ["python", "-m", "pytest", "-q"])   # unbound again
    assert out.status is StepStatus.FAILED and "no task worktree is bound" in out.error


# JV-GOV-1301 (COUNCIL-fix1215-w6c item 1): only "no usable engine" (get_runner() is None) may
# skip the E2E test; an import or initialization error of the real sandbox must surface.
def test_gov1301_no_engine_is_the_only_skip(monkeypatch):
    import jarvis_platform.sandbox as real_sandbox
    monkeypatch.setattr(real_sandbox, "get_runner", lambda: None)
    assert _real_runner() is None
    assert "no usable docker/podman engine" in REQUIRES_DOCKER_SKIP
    assert "not merged" not in REQUIRES_DOCKER_SKIP


def test_gov1301_sandbox_import_error_surfaces(monkeypatch):
    monkeypatch.setitem(sys.modules, "jarvis_platform.sandbox", None)
    with pytest.raises(ImportError):
        _real_runner()


def test_gov1301_runner_initialization_error_surfaces(monkeypatch):
    import jarvis_platform.sandbox as real_sandbox

    def broken():
        raise RuntimeError("gov1301 injected init failure")
    monkeypatch.setattr(real_sandbox, "get_runner", broken)
    with pytest.raises(RuntimeError, match="gov1301 injected"):
        _real_runner()


# --------------------------------------------------------------------------- Council S2 (a)
# COUNCIL-m1-safety-r1 S2: a tier-1 sandbox_test_run needs a VERIFIED rootless engine for the
# endpoint the selected runner will use. No container or host test is launched by any test here.
@pytest.mark.parametrize("status", ["ADVISORY", "UNVERIFIED", "NO_ENGINE", "CHECK_FAILED"])
def test_s2_unverified_engine_refuses_before_any_launch(monkeypatch, spawn_spy, wt, status):
    runner = install_sandbox(monkeypatch, FakeRunner(), engine_status=status)
    with pytest.raises(_common.ToolError, match=f"not verified rootless \\(status {status}"):
        sandbox_test.run_sandboxed_test({"argv": PYTEST})
    assert runner.calls == [] and spawn_spy == []


def test_s2_missing_or_raising_checker_refuses(monkeypatch, spawn_spy, wt):
    runner = install_sandbox(monkeypatch, FakeRunner(), engine_status=None)   # no checker at all
    with pytest.raises(_common.ToolError, match="not verified rootless"):
        sandbox_test.run_sandboxed_test({"argv": PYTEST})

    def boom(r):
        raise RuntimeError("engine check broke")
    sys.modules["jarvis_platform.sandbox"].verify_runner_rootless = boom
    with pytest.raises(_common.ToolError, match="status CHECK_FAILED"):
        sandbox_test.run_sandboxed_test({"argv": PYTEST})
    # a checker that says ROOTLESS without ok=True is not enough
    sys.modules["jarvis_platform.sandbox"].verify_runner_rootless = (
        lambda r: {"status": "ROOTLESS", "ok": False})
    with pytest.raises(_common.ToolError, match="not verified rootless"):
        sandbox_test.run_sandboxed_test({"argv": PYTEST})
    assert runner.calls == [] and spawn_spy == []


def test_s2_verified_rootless_runs_through_the_kernel(kernel, monkeypatch, spawn_spy, wt):
    runner = install_sandbox(monkeypatch, FakeRunner(), engine_status="ROOTLESS")
    out = kernel.run("sandbox_test_run", PYTEST)
    assert out.status is StepStatus.DISPATCHED, out
    assert out.result["sandboxed"] is True and out.result["network"] is False
    assert len(runner.calls) == 1 and runner.calls[0]["network"] is False
    assert os.path.samefile(runner.calls[0]["workdir"], wt) and runner.calls[0]["task_id"] == "task1"
    assert spawn_spy == []


def test_s2_rootful_engine_refused_through_the_kernel(kernel, monkeypatch, spawn_spy, wt):
    runner = install_sandbox(monkeypatch, FakeRunner(), engine_status="ADVISORY")
    out = kernel.run("sandbox_test_run", PYTEST)
    assert out.status is StepStatus.FAILED and "not verified rootless" in out.error
    assert runner.calls == [] and spawn_spy == []


class _SecRunner(FakeRunner):
    """TEST-ONLY: a runner whose engine answers a rootless query (counts the queries)."""

    def __init__(self, rootless=True, raises=False, path="/usr/bin/podman"):
        super().__init__()
        self.rootless, self.raises, self.queries = rootless, raises, 0
        self.engine_kind, self.engine_path = "podman", path

    def engine_security(self):
        self.queries += 1
        if self.raises:
            raise OSError("engine down")
        return {"rootless": self.rootless, "detail": f"rootless={self.rootless}"}


def _real_sandbox(monkeypatch):
    import jarvis_platform.sandbox as real
    monkeypatch.setattr(real, "_verified", {})
    return real


def test_s2_verify_runner_rootless_statuses(monkeypatch):
    sb = _real_sandbox(monkeypatch)
    no = lambda: False
    assert sb.verify_runner_rootless(None, env={}, in_docker_group=no)["status"] == "NO_ENGINE"
    assert sb.verify_runner_rootless(_SecRunner(True), env={}, in_docker_group=no)["status"] == "ROOTLESS"
    assert sb.verify_runner_rootless(_SecRunner(False), env={}, in_docker_group=no)["status"] == "ADVISORY"
    assert sb.verify_runner_rootless(_SecRunner(None), env={}, in_docker_group=no)["status"] == "UNVERIFIED"
    assert sb.verify_runner_rootless(_SecRunner(raises=True), env={},
                                     in_docker_group=no)["status"] == "CHECK_FAILED"
    assert sb.verify_runner_rootless(FakeRunner(), env={}, in_docker_group=no)["status"] == "UNVERIFIED"
    # docker-group membership reaches a rootful socket whatever the endpoint: ADVISORY
    r = _SecRunner(True)
    rep = sb.verify_runner_rootless(r, env={}, in_docker_group=lambda: True)
    assert rep["status"] == "ADVISORY" and rep["ok"] is False and r.queries == 0


def test_s2_cache_is_invalidated_on_engine_or_endpoint_change(monkeypatch):
    sb = _real_sandbox(monkeypatch)
    no = lambda: False
    r = _SecRunner(True)
    env = {"CONTAINER_HOST": "unix:///run/user/1000/podman/podman.sock"}
    assert sb.verify_runner_rootless(r, env=env, in_docker_group=no, now=100.0)["cached"] is False
    rep = sb.verify_runner_rootless(r, env=env, in_docker_group=no, now=101.0)
    assert rep["status"] == "ROOTLESS" and rep["cached"] is True and r.queries == 1
    # endpoint change -> re-verified (and a rootful answer now refuses)
    env2 = dict(env, CONTAINER_HOST="unix:///run/podman/podman.sock")
    r.rootless = False
    assert sb.verify_runner_rootless(r, env=env2, in_docker_group=no, now=102.0)["status"] == "ADVISORY"
    assert r.queries == 2
    # engine change (other CLI path) -> re-verified
    r.rootless, r.engine_path = True, "/usr/local/bin/podman"
    assert sb.verify_runner_rootless(r, env=env, in_docker_group=no, now=103.0)["cached"] is False
    assert r.queries == 3
    # TTL expiry -> re-verified
    rep = sb.verify_runner_rootless(r, env=env, in_docker_group=no, now=103.0 + sb.VERIFY_TTL_S + 1)
    assert rep["cached"] is False and r.queries == 4
    # a later rootful answer is never served from an older positive cache entry
    r.rootless = False
    rep = sb.verify_runner_rootless(r, env=env, in_docker_group=no, now=200.0 + 2 * sb.VERIFY_TTL_S)
    assert rep["status"] == "ADVISORY"
    sb.reset_runner_cache()
    assert sb._verified == {}


def test_s2_unknown_docker_group_membership_refuses_and_evicts(monkeypatch):
    """REVIEW-M1-fixes NIT 5: 'cannot tell' (None) or a failing lookup is not 'not a member'."""
    sb = _real_sandbox(monkeypatch)
    r = _SecRunner(True)
    assert sb.verify_runner_rootless(r, env={}, in_docker_group=lambda: False, now=10.0)["status"] == "ROOTLESS"
    rep = sb.verify_runner_rootless(r, env={}, in_docker_group=lambda: None, now=11.0)
    assert rep["status"] == "UNVERIFIED" and rep["ok"] is False and "cannot be determined" in rep["detail"]

    def boom():
        raise OSError("nss down")
    assert sb.verify_runner_rootless(r, env={}, in_docker_group=boom, now=12.0)["status"] == "UNVERIFIED"
    assert sb._verified == {}                                     # the earlier positive entry is gone
    rep = sb.verify_runner_rootless(r, env={}, in_docker_group=lambda: False, now=13.0)
    assert rep["status"] == "ROOTLESS" and rep["cached"] is False and r.queries == 2


def test_s2_cache_is_invalidated_when_the_engine_socket_is_replaced(monkeypatch, tmp_path):
    """REVIEW-M1-fixes NIT 6: another engine bound to the same socket path is a new inode."""
    sb = _real_sandbox(monkeypatch)
    no = lambda: False
    sock = tmp_path / "engine.sock"
    sock.write_bytes(b"")                       # stands in for the socket inode (os.stat only)
    env = {"DOCKER_HOST": "unix://" + str(sock)}
    r = _SecRunner(True)
    assert sb.verify_runner_rootless(r, env=env, in_docker_group=no, now=100.0)["cached"] is False
    assert sb.verify_runner_rootless(r, env=env, in_docker_group=no, now=101.0)["cached"] is True
    old = sb._socket_identity(str(sock))
    sock.rename(tmp_path / "keep.sock")         # keep the old inode alive so it cannot be reused
    sock.write_bytes(b"")                       # same path, new inode
    if sb._socket_identity(str(sock)) == old:
        pytest.skip("this filesystem reports no inode identity")
    rep = sb.verify_runner_rootless(r, env=env, in_docker_group=no, now=102.0)
    assert rep["cached"] is False and r.queries == 2


def test_s2_real_gate_with_a_rootful_runner_refuses(monkeypatch, spawn_spy, wt):
    sb = _real_sandbox(monkeypatch)
    r = _SecRunner(False)
    monkeypatch.setattr(sb, "get_runner", lambda: r)
    monkeypatch.setattr(sb, "_in_docker_group", lambda: False)
    with pytest.raises(_common.ToolError, match="status ADVISORY"):
        sandbox_test.run_sandboxed_test({"argv": PYTEST})
    r.rootless = True
    out = sandbox_test.run_sandboxed_test({"argv": PYTEST})
    assert out["sandboxed"] is True and len(r.calls) == 1 and r.calls[0]["network"] is False
    assert spawn_spy == []
