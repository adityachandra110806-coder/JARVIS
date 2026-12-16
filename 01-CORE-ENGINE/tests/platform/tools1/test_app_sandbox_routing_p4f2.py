"""Phase 4 lane F2: app_test / app_run / project_run and the container sandbox (WP-04 routing API:
run_cmd(require_sandbox=...), routing.was_sandboxed, routing.active_task; Decisions 39/45).

The sandbox runner here is a recording stand-in that implements the SandboxRunner contract
(BRIEF-M1); no container engine is started. Whether the real flags hold on a host is what
tests/test_sandbox_validation_docker.py checks (requires_docker)."""
import os
import threading
import types

import pytest

from jarvis_platform import sandbox
from jarvis_platform.daemon import procs
from jarvis_platform.sandbox import SANDBOX_LABEL, SandboxResult, routing
from jarvis_platform.tools import _common, app_builder, containment as cm, projects
from jarvis_platform.tools._common import ToolError
from jarvis_platform.workspace import isolation as iso

TASK = "task-7"


class RecordingRunner:
    """SandboxRunner contract. block=True: run() stays "running" until stop_task() (a server)."""

    def __init__(self, block=False, rc=0, out="1 passed\n"):
        self.calls, self.stopped = [], []
        self.block, self.rc, self.out = block, rc, out
        self.release = threading.Event()

    def run(self, argv, *, workdir, timeout_s, network=False, env=None, task_id=None, cwd=None):
        self.calls.append(types.SimpleNamespace(argv=list(argv), workdir=workdir, timeout_s=timeout_s,
                                                network=network, env=env, task_id=task_id, cwd=cwd))
        if self.block:
            assert self.release.wait(30), "the test never stopped the server"
            return SandboxResult(ok=False, returncode=137, stdout="", stderr="killed", timed_out=False,
                                 sandboxed=True, label=SANDBOX_LABEL)
        return SandboxResult(ok=self.rc == 0, returncode=self.rc, stdout=self.out, stderr="",
                             timed_out=False, sandboxed=True, label=SANDBOX_LABEL)

    def stop_task(self, task_id):
        self.stopped.append(task_id)
        self.release.set()
        return 1


@pytest.fixture
def ws(tmp_path, monkeypatch):
    """A workspace root with one scaffolded app. Nothing is registered with the sandbox yet."""
    root = tmp_path / "task-ws"
    root.mkdir()
    _common.configure_workspace_root(str(root))
    app_builder.configure()
    app_builder.scaffold({"name": "demo", "description": "hello"})
    host = []          # every attempt to start something on the HOST lands here
    monkeypatch.setattr(cm, "run", lambda argv, **kw: host.append(("run", argv)) or {
        "ok": True, "returncode": 0, "stdout": "host", "stderr": "", "timed_out": False,
        "containment": cm.LABEL})
    monkeypatch.setattr(cm, "spawn_server", lambda argv, *a, **kw: host.append(("spawn_server", argv))
                        or types.SimpleNamespace(pid=4242))
    monkeypatch.setattr(app_builder, "SANDBOX_START_GRACE_S", 0.4)
    yield types.SimpleNamespace(root=str(root), host=host)
    app_builder.stop_sandbox_servers()
    routing.unregister_task_workspace(TASK)
    procs.kill_task(TASK)
    _common.configure_workspace_root(None)
    app_builder.configure()


def use_runner(monkeypatch, runner):
    monkeypatch.setattr(routing, "get_runner", lambda: runner)
    monkeypatch.setattr(sandbox, "get_runner", lambda: runner)   # procs / stop path
    return runner


# ------------------------------------------------------------------ app_test
@pytest.mark.usefixtures("host_containment")   # W2-A: trusted host-path opt-in
def test_app_test_outside_a_task_workspace_keeps_the_best_effort_host_path(ws, monkeypatch):
    runner = use_runner(monkeypatch, RecordingRunner())           # an engine exists, but no task is active
    res = app_builder.test({"name": "demo"})
    assert res["containment"] == cm.LABEL == "best-effort, NOT a security sandbox"
    assert routing.was_sandboxed(res) is False
    assert [k for k, _ in ws.host] == ["run"] and runner.calls == []


def test_app_test_in_a_task_workspace_runs_in_the_sandbox(ws, monkeypatch):
    runner = use_runner(monkeypatch, RecordingRunner())
    routing.register_task_workspace(TASK, ws.root)
    res = app_builder.test({"name": "demo"})
    assert res["ok"] is True and res["stdout"] == "1 passed\n"
    assert routing.was_sandboxed(res) is True and res["containment"] == SANDBOX_LABEL
    assert res["sandbox_task"] == TASK
    assert ws.host == []                                           # nothing on the host
    (c,) = runner.calls
    assert c.network is False and c.task_id == TASK
    assert os.path.normcase(c.workdir) == os.path.normcase(os.path.realpath(ws.root))
    assert c.argv[:6] == ["python", "-I", "-m", "pytest", "-q", "-p"]
    rootdir = c.argv[c.argv.index("--rootdir") + 1]
    assert rootdir.startswith("/work/.jarvis_runs/jarvis_apptest_") and rootdir.endswith("/app")
    assert not any(os.path.realpath(ws.root) in a for a in c.argv)  # no host path leaks into the container
    assert ".jarvis_runs" in c.cwd


def test_app_test_in_a_task_workspace_without_an_engine_is_refused_not_run_on_the_host(ws, monkeypatch):
    monkeypatch.setattr(routing, "get_runner", lambda: None)
    routing.register_task_workspace(TASK, ws.root)
    res = app_builder.test({"name": "demo"})
    assert res["ok"] is False and res["sandbox_refused"] is True and res["sandboxed"] is False
    assert "nothing was run" in res["stderr"] and "no usable sandbox engine" in res["stderr"]
    assert ws.host == []


def test_app_test_in_a_task_workspace_refuses_a_runner_or_containment_override(ws, monkeypatch):
    runner = use_runner(monkeypatch, RecordingRunner())
    routing.register_task_workspace(TASK, ws.root)
    ran = []
    for kw in ({"runner": lambda argv, **k: ran.append(argv)}, {"containment": False}):
        app_builder.configure(**kw)
        with pytest.raises(ToolError, match="sandbox required"):
            app_builder.test({"name": "demo"})
    assert ran == [] and ws.host == [] and runner.calls == []


def test_a_result_that_does_not_attest_the_sandbox_is_discarded(ws, monkeypatch):
    class Liar(RecordingRunner):
        def run(self, *a, **kw):
            return SandboxResult(ok=True, returncode=0, stdout="trust me", stderr="", timed_out=False,
                                 sandboxed=False, label="host")
    use_runner(monkeypatch, Liar())
    routing.register_task_workspace(TASK, ws.root)
    res = app_builder.test({"name": "demo"})
    assert res["ok"] is False and res["sandbox_refused"] is True and "trust me" not in res["stdout"]
    with pytest.raises(ToolError, match="does not attest"):
        app_builder._checked({"ok": True, "stdout": "x"}, (TASK, ws.root))


# ------------------------------------------------------------------ app_run
@pytest.mark.usefixtures("host_containment")   # W2-A: trusted host-path opt-in
def test_app_run_outside_a_task_workspace_keeps_the_best_effort_host_path(ws, monkeypatch):
    runner = use_runner(monkeypatch, RecordingRunner(block=True))
    res = app_builder.serve({"name": "demo", "port": 9099})
    assert res["pid"] == 4242 and res["url"] == "http://127.0.0.1:9099/"
    assert res["containment"] == cm.LABEL == "best-effort, NOT a security sandbox"
    assert [k for k, _ in ws.host] == ["spawn_server"] and runner.calls == []
    assert TASK not in procs.registered()


def test_app_run_in_a_task_workspace_runs_in_the_sandbox_and_a_halt_kills_it(ws, monkeypatch):
    runner = use_runner(monkeypatch, RecordingRunner(block=True))
    routing.register_task_workspace(TASK, ws.root)
    res = app_builder.serve({"name": "demo", "port": 9099})
    assert res["ok"] is True and res["running"] is True
    assert res["pid"] is None and res["url"] is None and res["reachable_from_host"] is False
    assert res["sandbox_task"] == TASK and res["sandboxed"] is None       # not attested until it ends
    assert SANDBOX_LABEL in res["containment"] and "NOT a security sandbox" not in res["containment"]
    assert ws.host == []                                                   # no host process at all
    (c,) = runner.calls
    assert c.task_id == TASK and c.network is False                        # container label = task
    assert c.timeout_s == app_builder.SANDBOX_SERVER_LIFETIME_S
    assert c.argv == ["python", "-I", "/work/demo/app.py", "9099"]
    assert c.cwd is not None and ".jarvis_runs" in c.cwd
    # registered through the documented WP-05 API: the task is known to run containers
    assert procs.registered()[TASK] == {"processes": 0, "container": True}
    assert app_builder.sandbox_server_status(res["handle"])["running"] is True

    killed = procs.kill_task(TASK)                                         # what a halt does per task
    assert killed >= 1 and runner.stopped == [TASK]
    for _ in range(100):
        if app_builder.sandbox_server_status(res["handle"]) is None:
            break
        threading.Event().wait(0.05)
    assert app_builder.sandbox_server_status(res["handle"]) is None        # the server thread ended
    assert not os.path.exists(res["run_dir"])


def test_kill_all_stops_a_sandboxed_app_run(ws, monkeypatch):
    runner = use_runner(monkeypatch, RecordingRunner(block=True))
    routing.register_task_workspace(TASK, ws.root)
    procs.set_current_task(None)                    # not the "current task": only the registration counts
    res = app_builder.serve({"name": "demo", "port": 9099})
    assert res["running"] is True
    assert procs.kill_all() >= 1                    # HaltWatcher -> kill_all
    assert TASK in runner.stopped


def test_app_run_in_a_task_workspace_without_an_engine_is_refused_not_run_on_the_host(ws, monkeypatch):
    monkeypatch.setattr(routing, "get_runner", lambda: None)
    monkeypatch.setattr(sandbox, "get_runner", lambda: None)
    routing.register_task_workspace(TASK, ws.root)
    res = app_builder.serve({"name": "demo", "port": 9099})
    assert res["ok"] is False and res["running"] is False and res["pid"] is None
    assert res["sandbox_refused"] is True and "nothing was run" in res["stderr"]
    assert ws.host == []


def test_app_run_in_a_task_workspace_reports_an_app_that_exits_at_once(ws, monkeypatch):
    runner = use_runner(monkeypatch, RecordingRunner(rc=1, out=""))
    routing.register_task_workspace(TASK, ws.root)
    res = app_builder.serve({"name": "demo", "port": 9099})
    assert res["ok"] is False and res["running"] is False and res["returncode"] == 1
    assert routing.was_sandboxed(res) is True and len(runner.calls) == 1 and ws.host == []


def test_app_run_in_a_task_workspace_refuses_a_runner_or_containment_override(ws, monkeypatch):
    runner = use_runner(monkeypatch, RecordingRunner(block=True))
    routing.register_task_workspace(TASK, ws.root)
    started = []
    for kw in ({"runner": lambda argv, **k: started.append(argv)}, {"containment": False}):
        app_builder.configure(**kw)
        with pytest.raises(ToolError, match="needs the container sandbox"):
            app_builder.serve({"name": "demo", "port": 9099})
    assert started == [] and ws.host == [] and runner.calls == []


# ------------------------------------------------------------------ project_run
class Engine:
    """Records, for each run, which sandbox task the routing would use for a path-less run."""

    def __init__(self):
        self.seen = []

    def create(self, goal):
        return "m1"

    def plan(self, mid, ctx):
        return types.SimpleNamespace(state="planned")

    def run(self, mid, ctx):
        self.seen.append(routing.run_dir_base(None))
        return types.SimpleNamespace(state="done")


@pytest.fixture
def engine():
    e = Engine()
    projects.configure(lambda: e)
    yield e
    projects.configure()


def active_task_ws(root):
    return iso._ACTIVE.set(iso.TaskWorkspace(task_id=TASK, path=root, branch="jarvis/night/" + TASK,
                                             base_commit="0" * 40, original_repo=root + "-orig"))


def test_project_run_without_a_task_workspace_is_labelled_best_effort(ws, engine, monkeypatch):
    use_runner(monkeypatch, RecordingRunner())
    res = projects.run({"goal": "g"})
    assert res["mission_id"] == "m1" and res["state"] == "done"
    assert res["sandbox_routing"] == "off" and res["containment"] == "best-effort, NOT a security sandbox"
    assert engine.seen == [None]


def test_project_run_in_an_unregistered_task_workspace_is_labelled_best_effort(ws, engine, monkeypatch):
    use_runner(monkeypatch, RecordingRunner())
    token = active_task_ws(ws.root)
    try:
        res = projects.run({"goal": "g"})
    finally:
        iso._ACTIVE.reset(token)
    assert res["sandbox_routing"] == "off" and res["containment"] == "best-effort, NOT a security sandbox"
    assert "not registered" in res["sandbox_note"] and engine.seen == [None]


def test_project_run_in_a_task_workspace_runs_its_mission_inside_the_sandbox_task(ws, engine, monkeypatch):
    use_runner(monkeypatch, RecordingRunner())
    routing.register_task_workspace(TASK, ws.root)
    token = active_task_ws(ws.root)
    try:
        res = projects.run({"goal": "g"})
    finally:
        iso._ACTIVE.reset(token)
    assert res["sandbox_routing"] == "on" and res["sandbox_task"] == TASK
    assert SANDBOX_LABEL in res["containment"]
    assert "every other tool: best-effort, NOT a security sandbox" in res["containment"]
    # the sub-mission ran with the task active: a path-less code run lands in the task workspace
    assert [os.path.normcase(p) for p in engine.seen] == [os.path.normcase(os.path.realpath(ws.root))]
    assert routing.run_dir_base(None) is None           # and the scope ended with the tool


def test_project_run_in_a_task_workspace_without_an_engine_says_runs_are_refused(ws, engine, monkeypatch):
    monkeypatch.setattr(sandbox, "get_runner", lambda: None)
    monkeypatch.setattr(routing, "get_runner", lambda: None)
    routing.register_task_workspace(TASK, ws.root)
    token = active_task_ws(ws.root)
    try:
        res = projects.run({"goal": "g"})
    finally:
        iso._ACTIVE.reset(token)
    assert res["sandbox_routing"] == "refusing" and "REFUSED" in res["containment"]
    assert engine.seen[0] is not None                    # routing stays ON: nothing falls back to the host


# ------------------------------------------------------------------ JV-REL-202 (review of cb8fbe1)
def test_app_run_container_argv_carries_the_905s_deadline_from_app_builder(ws, monkeypatch):
    """The sandboxed app_run path end to end (app_builder.serve -> run_cmd -> routing.route ->
    DockerRunner.run) against a fake engine launcher: the container argv carries
    `/usr/bin/timeout -s KILL 905`, i.e. SANDBOX_SERVER_LIFETIME_S (900) + the 5 s grace. The
    literal is asserted on purpose: a different timeout passed by app_builder fails this test."""
    import io
    import subprocess
    from jarvis_platform.sandbox.docker import DockerRunner

    class Proc:
        def __init__(self, out=b"", block=None):
            self.stdout, self.stderr, self.returncode = io.BytesIO(out), io.BytesIO(b""), None
            self._block = block

        def wait(self, timeout=None):
            if self._block is not None and not self._block.wait(min(timeout or 30, 30)):
                raise subprocess.TimeoutExpired("engine", timeout)
            self.returncode = 137 if self._block is not None else 0
            return self.returncode

        def kill(self):
            if self._block is not None:
                self._block.set()

    released, calls = threading.Event(), []

    def launcher(argv):
        calls.append(list(argv))
        verb = argv[1]
        if verb == "run":
            return Proc(block=released)
        if verb == "ps":
            return Proc(out=b"" if released.is_set() else b"abcdef0123456789\n")
        if verb in ("kill", "rm"):
            released.set()
            return Proc(out=b"abcdef0123456789\n")
        raise AssertionError(f"unexpected engine call: {argv}")

    runner = use_runner(monkeypatch, DockerRunner("/usr/bin/docker", launcher=launcher,
                                                  user="1000:1000", sleeper=lambda s: None))
    routing.register_task_workspace(TASK, ws.root)
    try:
        res = app_builder.serve({"name": "demo", "port": 9099})
        assert res["ok"] is True and res["running"] is True and res["sandbox_task"] == TASK
        assert ws.host == []
        (run_argv,) = [c for c in calls if c[1] == "run"]
        tail = run_argv[run_argv.index(runner.image) + 1:]
        assert tail == ["/usr/bin/timeout", "-s", "KILL", "905",
                        "python", "-I", "/work/demo/app.py", "9099"]
        assert f"jarvis.task={TASK}" in run_argv
    finally:
        released.set()
