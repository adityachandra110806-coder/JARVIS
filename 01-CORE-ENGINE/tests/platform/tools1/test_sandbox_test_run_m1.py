"""WP-09 sandboxed test-run class (AUD-1211-013; owner Decisions 39 and 41).

Decision 41: allowlisted test commands may run unattended ONLY inside the no-network container
sandbox; the same command outside the sandbox stays tier 3 and DENIED.

The fake SandboxRunner is TEST-ONLY: it is injected by replacing the `jarvis_platform.sandbox`
module in sys.modules (the tool has no production injection parameter). Every kernel test runs the
real MissionRunner gates against the real production dispatcher, with NO approver.
"""
import os
import subprocess
import sys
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

    def run(self, argv, *, workdir, timeout_s, network=False, env=None, task_id=None):
        self.calls.append({"argv": list(argv), "workdir": workdir, "timeout_s": timeout_s,
                           "network": network, "env": env, "task_id": task_id})
        return self.result

    def stop_task(self, task_id):
        return 0


def install_sandbox(monkeypatch, runner):
    """TEST-ONLY: make `jarvis_platform.sandbox.get_runner()` return `runner` (None = no sandbox)."""
    mod = types.ModuleType("jarvis_platform.sandbox")
    mod.get_runner = lambda: runner
    monkeypatch.setitem(sys.modules, "jarvis_platform.sandbox", mod)
    return runner


@pytest.fixture(autouse=True)
def _unbound_task():
    sandbox_test.bind_task(None, None)
    yield
    sandbox_test.bind_task(None, None)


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
def test_tool_runs_only_through_the_sandbox_runner(monkeypatch, spawn_spy, tmp_path):
    runner = install_sandbox(monkeypatch, FakeRunner())
    out = sandbox_test.run_sandboxed_test({"argv": PYTEST, "timeout": 30})
    assert out["ok"] is True and out["sandboxed"] is True and out["network"] is False
    assert out["stdout"] == "3 passed" and out["label"] == "sandbox-enforced (tested config)"
    assert len(runner.calls) == 1
    call = runner.calls[0]
    assert call["argv"] == PYTEST and call["network"] is False and call["timeout_s"] == 30.0
    assert call["env"] is None
    assert os.path.samefile(call["workdir"], str(tmp_path))     # the configured workspace root
    assert spawn_spy == []


def test_b_no_runner_is_refused_and_spawns_nothing(monkeypatch, spawn_spy):
    install_sandbox(monkeypatch, None)
    with pytest.raises(_common.ToolError, match="no sandbox runner is available"):
        sandbox_test.run_sandboxed_test({"argv": PYTEST})
    assert spawn_spy == []


def test_b_sandbox_module_absent_or_broken_is_refused(monkeypatch, spawn_spy):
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
                                   {"runner": "host"}, {"sandbox": False}, {"task_id": "x"}])
def test_f_step_cannot_set_network_or_any_sandbox_parameter(extra, monkeypatch, spawn_spy):
    runner = install_sandbox(monkeypatch, FakeRunner())
    with pytest.raises(_common.ToolError, match="unsupported params"):
        sandbox_test.run_sandboxed_test({"argv": PYTEST, **extra})
    assert runner.calls == [] and spawn_spy == []


def test_f_network_true_is_never_requested(monkeypatch):
    runner = install_sandbox(monkeypatch, FakeRunner())
    for prefix in policy.SANDBOXED_TEST_COMMANDS:
        sandbox_test.run_sandboxed_test({"argv": list(prefix)})
        sandbox_test.run_sandboxed_test({"argv": list(prefix) + ["-v"], "timeout": 5})
    assert len(runner.calls) == 2 * len(policy.SANDBOXED_TEST_COMMANDS)
    assert all(c["network"] is False for c in runner.calls)


def test_result_without_sandbox_attestation_is_discarded_and_final(monkeypatch):
    install_sandbox(monkeypatch, FakeRunner(FakeResult(sandboxed=False)))
    out = sandbox_test.run_sandboxed_test({"argv": PYTEST})
    assert out["ok"] is False and out["final"] is True and out["sandboxed"] is False
    assert "stdout" not in out
    from jarvis_platform.tools.outcome import ToolOutcomeUnknown, check_result
    with pytest.raises(ToolOutcomeUnknown):
        check_result("sandbox_test_run", out)


def test_failing_tests_and_timeouts_are_reported_as_failure(monkeypatch):
    install_sandbox(monkeypatch, FakeRunner(FakeResult(ok=False, returncode=1, stdout="1 failed")))
    out = sandbox_test.run_sandboxed_test({"argv": PYTEST})
    assert out["ok"] is False and out["returncode"] == 1 and out["sandboxed"] is True
    install_sandbox(monkeypatch, FakeRunner(FakeResult(ok=True, returncode=0, timed_out=True)))
    assert sandbox_test.run_sandboxed_test({"argv": PYTEST})["ok"] is False

    class Raising(FakeRunner):
        def run(self, argv, **kw):
            raise OSError("container engine went away")
    install_sandbox(monkeypatch, Raising())
    out = sandbox_test.run_sandboxed_test({"argv": PYTEST})
    assert out["ok"] is False and "OSError" in out["error"]


@pytest.mark.parametrize("t", [0, -1, 3601, True, "30", None])
def test_bad_timeout_refused(t, monkeypatch):
    runner = install_sandbox(monkeypatch, FakeRunner())
    with pytest.raises(_common.ToolError, match="timeout"):
        sandbox_test.run_sandboxed_test({"argv": PYTEST, "timeout": t})
    assert runner.calls == []


def test_workdir_is_the_bound_task_worktree_and_a_step_can_only_narrow(monkeypatch, tmp_path):
    wt = tmp_path / "worktrees" / "task1"
    (wt / "pkg").mkdir(parents=True)
    other = tmp_path / "elsewhere"
    other.mkdir()
    runner = install_sandbox(monkeypatch, FakeRunner())
    sandbox_test.bind_task(str(wt), "task1")
    sandbox_test.run_sandboxed_test({"argv": PYTEST})
    sandbox_test.run_sandboxed_test({"argv": PYTEST, "workspace": "pkg"})
    assert os.path.samefile(runner.calls[0]["workdir"], str(wt))
    assert os.path.samefile(runner.calls[1]["workdir"], str(wt / "pkg"))
    assert [c["task_id"] for c in runner.calls] == ["task1", "task1"]
    for bad in (str(other), "..", "../elsewhere", "missing"):
        with pytest.raises(_common.ToolError):
            sandbox_test.run_sandboxed_test({"argv": PYTEST, "workspace": bad})
    assert len(runner.calls) == 2
    sandbox_test.bind_task(str(tmp_path / "gone"), "t")
    with pytest.raises(_common.ToolError, match="does not exist"):
        sandbox_test.run_sandboxed_test({"argv": PYTEST})


def test_unbound_workdir_cannot_leave_the_workspace_root(monkeypatch, tmp_path):
    runner = install_sandbox(monkeypatch, FakeRunner())
    with pytest.raises(_common.ToolError, match="escapes the workspace root"):
        sandbox_test.run_sandboxed_test({"argv": PYTEST, "workspace": str(tmp_path.parent)})
    assert runner.calls == []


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


def test_dispatcher_rechecks_the_binding_on_every_call(monkeypatch):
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
def test_a_runs_unattended_at_approve_to_act_inside_the_sandbox(kernel, monkeypatch, spawn_spy):
    runner = install_sandbox(monkeypatch, FakeRunner())
    out = kernel.run("sandbox_test_run", PYTEST)
    assert out.status is StepStatus.DISPATCHED, out
    assert out.risk_tier == 1
    assert out.result["ok"] is True and out.result["sandboxed"] is True
    assert len(runner.calls) == 1 and runner.calls[0]["network"] is False
    assert os.path.samefile(runner.calls[0]["workdir"], kernel.ws)
    assert spawn_spy == []
    assert policy.is_sandboxed_test_run(
        {"action": "sandbox_test_run", "args": {"argv": PYTEST}}, runner) is True


def test_a_also_runs_at_act_and_report(kernel, monkeypatch, spawn_spy):
    runner = install_sandbox(monkeypatch, FakeRunner())
    out = kernel.run("sandbox_test_run", PYTEST, level=AutonomyLevel.ACT_AND_REPORT)
    assert out.status is StepStatus.DISPATCHED and len(runner.calls) == 1 and spawn_spy == []


def test_b_same_argv_without_a_sandbox_is_refused_and_no_host_process_starts(
        kernel, monkeypatch, spawn_spy):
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


def test_halted_kill_switch_blocks_the_sandboxed_run(kernel, monkeypatch, spawn_spy):
    runner = install_sandbox(monkeypatch, FakeRunner())
    kernel.rt.kill_switch.trip("wp09 test", by="test")
    from core.safety import SystemHalted
    with pytest.raises(SystemHalted):
        kernel.run("sandbox_test_run", PYTEST)
    assert runner.calls == [] and spawn_spy == []
