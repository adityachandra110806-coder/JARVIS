"""COUNCIL-fix1215-w3 item 28, JV-SEC-204 (option (a) with serialized admission).

A host terminal operation that uses paths of a task worktree is REFUSED while a writable sandbox
container owns that worktree (the container could swap a path between the host check and the
host command), and a container start is refused while such a host operation is in flight: both
sides are admitted through the same worktree exclusion (sandbox/routing.py). Unknown occupancy is
a refusal. Fake runners and a temporary worktree only; no container engine is started."""
import threading
import types

import pytest

from jarvis_platform import sandbox
from jarvis_platform.sandbox import SANDBOX_LABEL, SandboxResult, routing
from jarvis_platform.tools import _common, terminal
from jarvis_platform.tools._common import ToolError

TASK = "w3-28-task"
READ = next(t["run"] for t in terminal.TOOLS if t["action"] == "terminal_read")
EXEC = next(t["run"] for t in terminal.TOOLS if t["action"] == "terminal_exec")
WAIT = 20


class ContainerRunner:
    """SandboxRunner stand-in. run() reports `started`, then stays "running" until `release`."""

    def __init__(self, block=True):
        self.calls = []
        self.block = block
        self.started, self.release = threading.Event(), threading.Event()

    def run(self, argv, *, workdir, timeout_s, network=False, env=None, task_id=None, cwd=None):
        self.calls.append(list(argv))
        self.started.set()
        if self.block:
            assert self.release.wait(WAIT), "the test never released the container"
        return SandboxResult(ok=True, returncode=0, stdout="in-container\n", stderr="",
                             timed_out=False, sandboxed=True, label=SANDBOX_LABEL)

    def stop_task(self, task_id):
        self.release.set()
        return 1


class HostRunner:
    """terminal's injected host command runner; optionally blocks inside the command."""

    def __init__(self):
        self.calls = []
        self.block = False
        self.started, self.release = threading.Event(), threading.Event()

    def __call__(self, argv, **kw):
        self.calls.append(list(argv))
        if self.block:
            self.started.set()
            assert self.release.wait(WAIT), "the test never released the host command"
        return types.SimpleNamespace(returncode=0, stdout="host-ok", stderr="")


@pytest.fixture
def world(tmp_path, monkeypatch):
    root = tmp_path / "root"
    ws = root / "task"
    other = root / "other"
    for d in (ws, other):
        d.mkdir(parents=True)
    (ws / "f.txt").write_text("x")
    (other / "g.txt").write_text("y")
    _common.configure_workspace_root(str(root))
    host = HostRunner()
    terminal.configure(runner=host)
    routing.register_task_workspace(TASK, str(ws))
    w = types.SimpleNamespace(root=root, ws=ws, other=other, host=host, threads=[], box=None)

    def use(runner):
        monkeypatch.setattr(routing, "get_runner", lambda: runner)
        monkeypatch.setattr(sandbox, "get_runner", lambda: runner)
        w.box = runner
        return runner
    w.use = use

    def start_container():
        out = {}

        def work():
            out["result"] = routing.route(["python", "-I", str(ws / "f.txt")], cwd=str(ws),
                                          timeout=30)
        t = threading.Thread(target=work, daemon=True)
        t.start()
        w.threads.append(t)
        return t, out
    w.start_container = start_container
    yield w
    host.release.set()
    if w.box is not None and hasattr(w.box, "release"):
        w.box.release.set()
    for t in w.threads:
        t.join(WAIT)
    routing.unregister_task_workspace(TASK)
    terminal.configure()


def _in(ws, *argv):
    return {"argv": list(argv), "workspace": str(ws)}


# ------------------------------------------------------------------ active occupancy
def test_terminal_refused_while_task_container_running(world):
    """Ordering 1 (container first), then normal operation once the container has exited."""
    box = world.use(ContainerRunner())
    t, out = world.start_container()
    assert box.started.wait(WAIT)
    for run, params in ((READ, _in(world.ws, "cat", "f.txt")),          # cwd inside the worktree
                        (EXEC, _in(world.ws, "touch", "new.txt")),
                        (READ, _in(world.root, "cat", "task/f.txt")),    # an argument inside it
                        (READ, _in(world.root, "ls"))):                  # cwd above it
        with pytest.raises(ToolError, match="container.*nothing was run"):
            run(params)
    assert world.host.calls == []
    # a host operation that uses no path of the worktree is not affected
    assert READ(_in(world.other, "cat", "g.txt"))["ok"]
    assert world.host.calls == [["cat", "g.txt"]]
    box.release.set()
    t.join(WAIT)
    assert out["result"]["sandboxed"] is True
    assert READ(_in(world.ws, "cat", "f.txt"))["ok"]                     # the container exited
    assert EXEC(_in(world.ws, "touch", "new.txt"))["ok"]
    assert world.host.calls[-2:] == [["cat", "f.txt"], ["touch", "new.txt"]]


def test_container_start_refused_while_a_host_terminal_operation_is_in_flight(world):
    """Ordering 2 (host operation first): from validation to command completion the host
    operation holds the worktree; a container start in that window is refused, not run."""
    box = world.use(ContainerRunner(block=False))
    world.host.block = True
    done = {}
    t = threading.Thread(target=lambda: done.update(r=READ(_in(world.ws, "cat", "f.txt"))),
                         daemon=True)
    t.start()
    world.threads.append(t)
    assert world.host.started.wait(WAIT)                 # the host command is running
    res = routing.route(["python", "-I", str(world.ws / "f.txt")], cwd=str(world.ws), timeout=30)
    assert res["sandbox_refused"] is True and res["sandboxed"] is False, res
    assert "host terminal operation" in res["stderr"] and "nothing was run" in res["stderr"]
    assert box.calls == []                               # no container was started
    world.host.release.set()
    t.join(WAIT)
    assert done["r"]["ok"]
    res = routing.route(["python", "-I", str(world.ws / "f.txt")], cwd=str(world.ws), timeout=30)
    assert res["sandboxed"] is True and len(box.calls) == 1      # the host operation completed


def test_both_orderings_are_decided_atomically_under_contention(world):
    """Many rounds of a host operation and a container start released by one barrier: in every
    round at most one side is admitted while the other is in flight, never both together."""
    overlaps = []

    class Box(ContainerRunner):
        def run(self, argv, **kw):
            if world.host_active.is_set():
                overlaps.append("container started during a host operation")
            world.box_active.set()
            try:
                return SandboxResult(ok=True, returncode=0, stdout="", stderr="", timed_out=False,
                                     sandboxed=True, label=SANDBOX_LABEL)
            finally:
                world.box_active.clear()

    world.host_active, world.box_active = threading.Event(), threading.Event()

    def host_cmd(argv, **kw):
        if world.box_active.is_set():
            overlaps.append("host command ran during a container")
        world.host_active.set()
        try:
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        finally:
            world.host_active.clear()
    terminal.configure(runner=host_cmd)
    world.use(Box(block=False))
    for _ in range(40):
        barrier = threading.Barrier(2)

        def host_side():
            barrier.wait(WAIT)
            try:
                READ(_in(world.ws, "cat", "f.txt"))
            except ToolError:
                pass

        def box_side():
            barrier.wait(WAIT)
            routing.route(["python", "-I", str(world.ws / "f.txt")], cwd=str(world.ws), timeout=30)
        ts = [threading.Thread(target=f, daemon=True) for f in (host_side, box_side)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(WAIT)
    assert overlaps == []


# ------------------------------------------------------------------ unknown occupancy
@pytest.mark.parametrize("answer", ["raise", None, True, -1, "2"])
def test_terminal_refused_when_container_occupancy_is_unknown(world, answer):
    """A runner that offers an occupancy query and cannot answer it: unknown, so refused."""
    box = world.use(ContainerRunner(block=False))

    def running_containers(task_id):
        assert task_id == TASK
        if answer == "raise":
            raise RuntimeError("engine not responding")
        return answer
    box.running_containers = running_containers
    with pytest.raises(ToolError, match="unknown.*nothing was run"):
        READ(_in(world.ws, "cat", "f.txt"))
    assert world.host.calls == []


def test_runner_reported_container_refuses_and_zero_allows(world):
    box = world.use(ContainerRunner(block=False))
    box.running_containers = lambda task_id: 1           # e.g. a container this process did not start
    with pytest.raises(ToolError, match="container.*nothing was run"):
        READ(_in(world.ws, "cat", "f.txt"))
    assert world.host.calls == []
    box.running_containers = lambda task_id: 0
    assert READ(_in(world.ws, "cat", "f.txt"))["ok"]


def test_unavailable_runner_lookup_is_unknown_occupancy(world, monkeypatch):
    def boom():
        raise RuntimeError("runner lookup failed")
    monkeypatch.setattr(routing, "get_runner", boom)
    with pytest.raises(ToolError, match="unknown.*nothing was run"):
        READ(_in(world.ws, "cat", "f.txt"))
    assert world.host.calls == []


# ------------------------------------------------------------------ negatives
def test_no_container_and_no_engine_terminal_works_normally(world):
    world.use(None)                                       # no engine: nothing can own the worktree
    assert READ(_in(world.ws, "cat", "f.txt"))["ok"]
    assert EXEC(_in(world.ws, "mkdir", "d"))["ok"]
    assert world.host.calls == [["cat", "f.txt"], ["mkdir", "d"]]


def test_unregistered_workspace_is_not_subject_to_the_exclusion(world):
    box = world.use(ContainerRunner())
    t, _ = world.start_container()
    assert box.started.wait(WAIT)
    routing.unregister_task_workspace(TASK)               # no longer a task worktree
    assert READ(_in(world.ws, "cat", "f.txt"))["ok"]
    box.release.set()
    t.join(WAIT)
