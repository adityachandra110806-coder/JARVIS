"""COUNCIL-fix1215-w2 item 1, option (b) (owner Decision 71): untrusted code runs ONLY in the
sandbox. Every production entry point that starts model-written code (code_run, code_fix_loop,
app_test, app_test_bound, app_run, the terminal_admin pytest, and the same tools reached through
project_run) is REFUSED when the sandbox routing does not run it in a container, and nothing is
started on the host. The best-effort host path exists only behind the default-off trusted opt-in
_common.configure_host_containment(True).

The sandbox runner here is a recording stand-in: these tests verify ROUTING DECISIONS only.
Isolation by a real container engine is not verified here (requires_docker tests)."""
import os
import types

import pytest

from jarvis_platform import sandbox
from jarvis_platform.daemon import procs
from jarvis_platform.sandbox import SANDBOX_LABEL, SandboxResult, routing
from jarvis_platform.tier3.build import tools as build_tools
from jarvis_platform.tools import _common, app_builder, code, containment as cm, projects, terminal
from jarvis_platform.tools._common import ToolError

TASK = "w2a-task"
ADMIN = next(t["run"] for t in terminal.TOOLS if t["action"] == "terminal_admin")
ONLY_SANDBOX = "only in the sandbox; refused, nothing was run"


class RecordingRunner:
    def __init__(self):
        self.calls = []

    def run(self, argv, *, workdir, timeout_s, network=False, env=None, task_id=None, cwd=None):
        self.calls.append(types.SimpleNamespace(argv=list(argv), workdir=workdir, task_id=task_id,
                                                network=network, cwd=cwd))
        return SandboxResult(ok=True, returncode=0, stdout="in-container\n", stderr="",
                             timed_out=False, sandboxed=True, label=SANDBOX_LABEL)

    def stop_task(self, task_id):
        return 0


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Production wiring (no test runner, containment on, host opt-in at its default) and a spy
    on every way a child can be started on the HOST: containment.spawn (contained runs, servers
    and the containment=False server branch) and procs.run (run_cmd's uncontained branch)."""
    root = tmp_path / "root"
    task_ws = root / "task"
    task_ws.mkdir(parents=True)
    _common.configure_workspace_root(str(root))
    for mod in (code, app_builder, terminal):
        mod.configure()
    _common.configure_host_containment(False)
    host = []

    def spy(name):
        def refuse(argv, *a, **kw):
            host.append((name, list(argv)))
            raise AssertionError("a child was started on the host: " + name)
        return refuse
    monkeypatch.setattr(cm, "spawn", spy("containment.spawn"))
    monkeypatch.setattr(procs, "run", spy("procs.run"))
    monkeypatch.setattr(app_builder, "SANDBOX_START_GRACE_S", 5.0)
    app_builder.scaffold({"name": "demo", "description": "d"})
    (root / "test_x.py").write_text("def test_x():\n    assert True\n")
    yield types.SimpleNamespace(root=root, task_ws=task_ws, host=host)
    app_builder.stop_sandbox_servers()
    routing.unregister_task_workspace(TASK)
    procs.kill_task(TASK)
    _common.configure_host_containment(False)
    for mod in (code, app_builder, terminal):
        mod.configure()
    projects.configure()


def use_runner(monkeypatch, runner):
    monkeypatch.setattr(routing, "get_runner", lambda: runner)
    monkeypatch.setattr(sandbox, "get_runner", lambda: runner)
    return runner


def _bound_params(root):
    from jarvis_platform.tier3.build.tools import tree_digest
    return {"name": "demo", "content_sha256": tree_digest(os.path.join(str(root), "demo"))}


def _project_run(step):
    """project_run with a stand-in Mission Engine whose one step calls the given tool."""
    out = {}

    class Engine:
        def create(self, goal):
            return "m1"

        def plan(self, mid, ctx):
            return types.SimpleNamespace(state="planned")

        def run(self, mid, ctx):
            out["result"] = step()
            return types.SimpleNamespace(state="done")
    projects.configure(engine_factory=Engine)
    projects.run({"goal": "g"})
    return out.get("result")


ENTRY_POINTS = {
    "code_run": lambda w: code.run({"source": "print(1)"}),
    "code_fix_loop": lambda w: code.loop({"source": "print(1)"}),
    "app_test": lambda w: app_builder.test({"name": "demo"}),
    "app_test_bound": lambda w: build_tools.test_bound(_bound_params(w.root)),
    "app_run": lambda w: app_builder.serve({"name": "demo", "port": 18080}),
    "terminal_admin pytest": lambda w: ADMIN({"argv": ["python", "-m", "pytest", "-q"]}),
    "project_run -> code_run": lambda w: _project_run(lambda: code.run({"source": "print(1)"})),
    "project_run -> app_test": lambda w: _project_run(lambda: app_builder.test({"name": "demo"})),
    "project_run -> terminal pytest": lambda w: _project_run(
        lambda: ADMIN({"argv": ["python", "-m", "pytest", "-q"]})),
}


# ------------------------------------------------------------------ no route: refused, zero launches
@pytest.mark.parametrize("entry", sorted(ENTRY_POINTS))
def test_entry_point_with_no_route_is_refused_and_nothing_starts_on_the_host(world, entry,
                                                                             monkeypatch):
    runner = use_runner(monkeypatch, RecordingRunner())     # an engine exists; no task workspace
    with pytest.raises(ToolError, match=ONLY_SANDBOX):
        ENTRY_POINTS[entry](world)
    assert world.host == [] and runner.calls == []
    assert not [n for n in os.listdir(world.root / "demo") if n not in ("app.py", "test_app.py")]


@pytest.mark.parametrize("entry", ["code_run", "app_test", "app_run", "terminal_admin pytest"])
def test_containment_false_override_cannot_get_around_the_gate(world, entry):
    """The real containment=False launch branches (run_cmd's uncontained path, serve's
    cm.spawn branch) are behind the same gate."""
    for mod in (code, app_builder, terminal):
        mod.configure(containment=False)
    with pytest.raises(ToolError, match=ONLY_SANDBOX):
        ENTRY_POINTS[entry](world)
    assert world.host == []


def test_host_opt_in_is_default_off_and_only_the_literal_true_enables_it(world):
    assert _common.host_containment_allowed() is False
    for value in (1, "yes", "True", object(), None):
        _common.configure_host_containment(value)
        assert _common.host_containment_allowed() is False
    _common.configure_host_containment(True)
    assert _common.host_containment_allowed() is True
    _common.configure_host_containment()
    assert _common.host_containment_allowed() is False


# ------------------------------------------------------------------ engine unavailable: refused
@pytest.mark.parametrize("opt_in", [False, True])
@pytest.mark.parametrize("entry", ["code_run", "code_fix_loop", "app_test", "app_run",
                                   "terminal_admin pytest"])
def test_registered_workspace_without_an_engine_is_refused_never_the_host(world, entry, opt_in,
                                                                         monkeypatch):
    use_runner(monkeypatch, None)                           # no usable container engine
    _common.configure_workspace_root(str(world.task_ws))
    app_builder.scaffold({"name": "demo", "description": "d"})
    (world.task_ws / "test_x.py").write_text("def test_x():\n    assert True\n")
    routing.register_task_workspace(TASK, str(world.task_ws))
    _common.configure_host_containment(opt_in)
    with routing.active_task(TASK):
        res = ENTRY_POINTS[entry](world)
    assert world.host == []
    last = res["result"] if entry == "code_fix_loop" else res
    assert res["ok"] is False and routing.was_sandboxed(last) is False
    assert last.get("sandbox_refused") is True and "nothing was run" in last["stderr"], res


# ------------------------------------------------------------------ C4, with the opt-in enabled
@pytest.mark.parametrize("engine", [False, True])
def test_terminal_pytest_active_task_cwd_outside_worktree_refused_even_with_opt_in(world, engine,
                                                                                  monkeypatch):
    """The C4 gap: an active task, the pytest working directory OUTSIDE its worktree. route()
    does not take the call; it must not reach the host, opt-in or not."""
    runner = use_runner(monkeypatch, RecordingRunner() if engine else None)
    routing.register_task_workspace(TASK, str(world.task_ws))
    _common.configure_host_containment(True)
    with routing.active_task(TASK):
        with pytest.raises(ToolError, match="a sandbox task is in force.*" + ONLY_SANDBOX):
            ADMIN({"argv": ["python", "-m", "pytest", "-q"]})       # cwd = root, not the task ws
        with pytest.raises(ToolError, match="a sandbox task is in force"):
            app_builder.serve({"name": "demo", "port": 18080})      # same gap for app_run
    assert world.host == []
    assert runner is None or runner.calls == []
    assert not os.path.isdir(world.task_ws / ".jarvis_runs") or \
        os.listdir(world.task_ws / ".jarvis_runs") == []


# ------------------------------------------------------------------ registered workspace: routed
def test_registered_task_workspace_routes_to_the_sandbox_under_default_wiring(world, monkeypatch):
    runner = use_runner(monkeypatch, RecordingRunner())
    _common.configure_workspace_root(str(world.task_ws))
    (world.task_ws / "test_x.py").write_text("def test_x():\n    assert True\n")
    routing.register_task_workspace(TASK, str(world.task_ws))
    assert _common.host_containment_allowed() is False
    with routing.active_task(TASK):
        r1 = code.run({"source": "print(1)"})
        r2 = ADMIN({"argv": ["python", "-m", "pytest", "-q"]})
    for r in (r1, r2):
        assert routing.was_sandboxed(r) is True and r["containment"] == SANDBOX_LABEL, r
        assert r["sandbox_task"] == TASK and r["stdout"] == "in-container\n"
    assert len(runner.calls) == 2 and all(c.network is False for c in runner.calls)
    assert world.host == []


# ------------------------------------------------------------------ explicit trusted opt-in
def test_labelled_contained_host_run_under_the_explicit_trusted_opt_in(tmp_path):
    """REAL child (no spy): with the opt-in, and only then, code_run runs on the host under the
    best-effort containment and says so."""
    _common.configure_workspace_root(str(tmp_path))
    code.configure()
    with pytest.raises(ToolError, match=ONLY_SANDBOX):
        code.run({"source": "print(6 * 7)"})
    _common.configure_host_containment(True)
    try:
        r = code.run({"source": "print(6 * 7)"})
    finally:
        _common.configure_host_containment(False)
    assert r["ok"] and r["stdout"].strip() == "42", r
    assert r["containment"] == cm.LABEL == "best-effort, NOT a security sandbox"
    assert routing.was_sandboxed(r) is False and "sandboxed" not in r


# ------------------------------------------------------------------ documentation
def test_routing_and_tool_docs_state_the_sandbox_only_rule():
    doc = " ".join(routing.__doc__.split())
    assert "are not routed yet" not in doc                  # the stale claim (app_test / app_run)
    assert "untrusted code runs only in the sandbox" in doc
    assert "configure_host_containment" in doc
    for mod in (_common.run_cmd, app_builder, code, terminal, cm):
        text = " ".join(mod.__doc__.split())
        assert "configure_host_containment" in text, mod
    for tool in code.TOOLS[1:] + app_builder.TOOLS[1:] + terminal.TOOLS[2:]:
        assert "sandbox" in tool["description"] and "refused" in tool["description"], tool["action"]
