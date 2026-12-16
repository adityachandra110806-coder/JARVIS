"""Roadmap WP-05 (AUD-1211-006; vision L5 / AC6): process-tree kill + halt watcher.

Real subprocesses, a real KillSwitch (TEST-ONLY emulated B6 binding via the b6_binding fixture)
and a real AuditLog. The audit found that a child started by a tool kept running after
kill_switch.trip() until the daemon itself exited; these tests pin that a trip now stops the
whole tree within 5 s WHILE THE DAEMON KEEPS RUNNING. POSIX-only checks skip on Windows."""
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import types
from types import SimpleNamespace

import pytest

from core.audit_log import AuditLog
from tests.platform._provenance import seed
from core.mission_runner import StepStatus
from core.safety import KillSwitch
from jarvis_platform import __main__ as M
from jarvis_platform.bus import InMemoryBus
from jarvis_platform.daemon import DaemonRefused, JarvisDaemon, MissionQueue, QState, procs
from jarvis_platform.daemon.daemon import DaemonHaltedAtStart
from jarvis_platform.daemon.procs import HaltWatcher
from jarvis_platform.mission import MissionEngine, MissionStore
from jarvis_platform.tools import _common, app_builder, containment as cm

posix_only = pytest.mark.skipif(os.name != "posix", reason="POSIX process groups: runs on Linux")
windows_only = pytest.mark.skipif(os.name != "nt", reason="Windows Job Objects: runs on Windows")

SLEEP = "import time\nwhile True: time.sleep(0.2)"
# A long-running child that starts a long-running GRANDCHILD, then reports both pids.
PARENT = r'''
import os, subprocess, sys, time
g = subprocess.Popen([sys.executable, "-c", "import time\nwhile True: time.sleep(0.2)"])
with open(sys.argv[1] + ".tmp", "w") as f:
    f.write("%d %d" % (os.getpid(), g.pid))
os.replace(sys.argv[1] + ".tmp", sys.argv[1])
while True:
    time.sleep(0.2)
'''


def alive(pid: int) -> bool:
    if os.name == "nt":
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        h = k32.OpenProcess(0x00100000 | 0x1000, False, pid)     # SYNCHRONIZE | QUERY_LIMITED
        if not h:
            return False
        try:
            return k32.WaitForSingleObject(h, 0) == 258          # WAIT_TIMEOUT = still running
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    try:                                                         # a zombie is not running
        with open(f"/proc/{pid}/stat", "rb") as f:
            return f.read().rsplit(b")", 1)[1].split()[0] != b"Z"
    except OSError:
        return True


def wait_dead(pids, within: float) -> float:
    """Seconds until every pid is gone; fails the test if that takes longer than `within`."""
    t0 = time.monotonic()
    while any(alive(p) for p in pids):
        if time.monotonic() - t0 > within:
            pytest.fail(f"still running after {within} s: {[p for p in pids if alive(p)]}")
        time.sleep(0.05)
    return time.monotonic() - t0


def wait_pids(path, within: float = 30.0):
    t0 = time.monotonic()
    while not os.path.exists(path):
        if time.monotonic() - t0 > within:
            pytest.fail("the child never reported its pids")
        time.sleep(0.05)
    with open(path) as f:
        return [int(x) for x in f.read().split()]


@pytest.fixture(autouse=True)
def _clean_registry(tmp_path):
    _common.configure_workspace_root(str(tmp_path))
    yield
    procs.kill_all()
    procs.set_current_task(None)
    procs._halted.clear()
    procs.configure_ledger(None)
    procs.drain_errors()
    _common.configure_workspace_root(None)
    app_builder.configure()


@pytest.fixture
def rt(tmp_path, b6_binding):
    b6_binding(tmp_path / "s.db", tmp_path / "halt" / "HALT")   # TEST-ONLY; no-op without B6
    r = SimpleNamespace(kill_switch=KillSwitch(str(tmp_path / "s.db"), str(tmp_path / "halt" / "HALT")),
                        audit=AuditLog(str(tmp_path / "au.db")), data=str(tmp_path))
    r.preflight = lambda: {"blockers": []}                       # injected: this host is ADVISORY
    return r


def reasons(rt):
    return [r[0] for r in rt.audit.conn.execute(
        "SELECT reason FROM audit_log WHERE actor='halt_watcher' ORDER BY seq")]


def script(tmp_path):
    p = tmp_path / "parent.py"
    p.write_text(PARENT)
    return str(p)


def sleeper(task):
    procs.set_current_task(task)
    p, job = cm.spawn([sys.executable, "-c", SLEEP], None)
    return p, job


# ---------------------------------------------------------------- AC6 acceptance
def test_ac6_trip_kills_child_and_grandchild_within_5s_while_the_daemon_keeps_running(tmp_path, rt):
    pidfile = str(tmp_path / "pids.txt")
    result = {}

    class Engine:                       # one long-running step, started through the real run_cmd
        def create(self, goal):
            return "mis_AC6"

        def run(self, mid):
            procs.set_current_task(mid)             # what MissionEngine.run does at a step boundary
            result["r"] = _common.run_cmd([sys.executable, script(tmp_path), pidfile], timeout=120)
            return SimpleNamespace(state=SimpleNamespace(value="FAILED"), reason="step failed")

    queue = MissionQueue()
    d = JarvisDaemon(rt=rt, engine=Engine(), queue=queue, bus=InMemoryBus(), poll_interval=0.05,
                     preflight=rt.preflight, halt_watcher=HaltWatcher(rt, 0.2, queue=queue))
    item = seed(queue, "long running step", audit=rt.audit)
    loop = threading.Thread(target=lambda: d.run(install_signals=False, hold_on_halt=True), daemon=True)
    loop.start()
    try:
        child, grandchild = wait_pids(pidfile)
        assert alive(child) and alive(grandchild)
        assert procs.registered()["mis_AC6"]["processes"] != 0
        assert queue.get(item).state is QState.RUNNING

        rt.kill_switch.trip("WP-05 AC6 test", by="test-operator")
        took = wait_dead([child, grandchild], within=5.0)
        assert took < 5.0

        loop.join(timeout=0.5)
        assert loop.is_alive() and d.halt_watcher.running       # the daemon is still running
        deadline = time.monotonic() + 10
        while queue.get(item).state is QState.RUNNING and time.monotonic() < deadline:
            time.sleep(0.05)
        assert queue.get(item).state is QState.INTERRUPTED
        assert result["r"]["ok"] is False                       # the step saw its child die
        rows = reasons(rt)
        assert len(rows) == 1 and rows[0].startswith("halt_watcher.kill: kill switch halted; killed=")
        killed = int(rows[0].split("killed=")[1].split(";")[0])
        assert killed >= (2 if os.name == "nt" else 1)          # Windows counts processes, POSIX trees
        assert rt.kill_switch.status().halted is True           # still halted: nothing was un-halted
        assert rt.audit.verify_chain()["intact"] is True
    finally:
        d.request_stop()
        loop.join(timeout=15)
    assert not loop.is_alive() and not d.halt_watcher.running
    assert d.state.phase == "halted"


@pytest.mark.usefixtures("host_containment")   # W2-A: trusted host-path opt-in
def test_app_run_server_stops_on_halt_while_the_daemon_process_lives(tmp_path, rt):
    """AUD-1211-006 as found: the app_run server kept listening after trip + tick."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    procs.set_current_task("mis_APP")
    app_builder.scaffold({"name": "demo", "description": "d"})
    pid = app_builder.serve({"name": "demo", "port": port})["pid"]
    assert alive(pid)
    w = HaltWatcher(rt, 0.2)
    assert w.poll_once() is False and alive(pid)                # not halted: nothing is touched
    rt.kill_switch.trip("test", by="test-operator")
    assert w.poll_once() is True
    wait_dead([pid], within=5.0)
    assert "killed=" in reasons(rt)[0]


# ---------------------------------------------------------------- timeout kills the tree
def test_timeout_kills_grandchildren_of_an_uncontained_command(tmp_path):
    pidfile = str(tmp_path / "pids.txt")
    procs.set_current_task("mis_T")
    r = _common.run_cmd([sys.executable, script(tmp_path), pidfile], timeout=6)
    assert r["timed_out"] is True and r["ok"] is False and r["stderr"] == "timeout"
    child, grandchild = wait_pids(pidfile, within=1.0)
    wait_dead([child, grandchild], within=5.0)                  # subprocess.run left the grandchild


def test_uncontained_command_still_returns_output_and_exit_code():
    r = _common.run_cmd([sys.executable, "-c", "import sys; print('hi'); sys.stderr.write('e'); sys.exit(3)"])
    assert (r["ok"], r["returncode"], r["stdout"].strip(), r["stderr"], r["timed_out"]) == \
        (False, 3, "hi", "e", False)
    with pytest.raises(FileNotFoundError):
        _common.run_cmd(["jarvis-no-such-program-wp05"])


# ---------------------------------------------------------------- registry
def test_kill_task_on_an_unknown_task_returns_0():
    assert procs.kill_task("no-such-task") == 0
    assert procs.kill_task("") == 0 and procs.kill_all() == 0


def test_kill_task_kills_only_that_task_and_the_daemon_keeps_running():
    limits = cm.Limits()
    procs.set_current_task("A")
    a1, j1 = cm.spawn([sys.executable, "-c", SLEEP], limits)    # two limited runs in ONE task
    a2, j2 = cm.spawn([sys.executable, "-c", SLEEP], limits)
    b, j3 = sleeper("B")
    try:
        assert set(procs.registered()) == {"A", "B"}
        assert procs.kill_task("A") >= 2            # a venv python.exe is itself launcher + child
        wait_dead([a1.pid, a2.pid], within=5.0)
        assert alive(b.pid) and alive(os.getpid())
        assert set(procs.registered()) == {"B"}
        assert procs.kill_all() >= 1
        wait_dead([b.pid], within=5.0)
        assert procs.registered() == {}
    finally:
        for p, j in ((a1, j1), (a2, j2), (b, j3)):
            if j is not None:
                j.kill()
                j.close()
            p.wait(timeout=10)


def test_register_validates_and_refuses_the_daemon_itself():
    for bad in ("", "  ", None, 5):
        with pytest.raises(ValueError):
            procs.register(bad, pid=1234)
    for bad in (0, -1, True, "12"):
        with pytest.raises(ValueError):
            procs.register("T", pid=bad)
    with pytest.raises(ValueError):
        procs.register("T", pid=os.getpid())
    procs.track(os.getpid())                                    # the hook never raises ...
    assert alive(os.getpid()) and procs.kill_all() == 0         # ... and never registers us


def test_registry_is_thread_safe():
    errors = []

    def work(i):
        try:
            for _ in range(50):
                procs.register(f"T{i % 4}", container_task=True)
                procs.registered()
                procs.kill_task(f"T{i % 4}")
        except Exception as exc:                                # pragma: no cover
            errors.append(exc)
    threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert errors == [] and procs.kill_all() == 0


def test_container_tasks_are_stopped_through_the_sandbox_runner(monkeypatch):
    calls = []

    class Runner:
        def stop_task(self, task_id):
            calls.append(task_id)
            if task_id == "boom":
                raise RuntimeError("docker gone")
            return 2
    fake = types.ModuleType("jarvis_platform.sandbox")
    fake.get_runner = lambda: Runner()
    monkeypatch.setitem(sys.modules, "jarvis_platform.sandbox", fake)
    procs.register("T1", container_task=True)
    assert procs.registered()["T1"]["container"] is True
    assert procs.kill_task("T1") == 2 and calls == ["T1"]
    procs.register("T2", container_task=True)
    procs.register("boom", container_task=True)
    assert procs.kill_all() == 2 and calls == ["T1", "T2", "boom"]     # one failure does not stop the rest
    assert any("stop_task(boom)" in e for e in procs.last_errors())
    fake.get_runner = lambda: None                              # no usable runner: nothing to stop
    assert procs.kill_task("T1") == 0


# ---------------------------------------------------------------- watcher
class BrokenSwitch:
    def status(self):
        raise OSError("safety db unreadable")


def test_watcher_fails_closed_when_status_raises(tmp_path):
    rt = SimpleNamespace(kill_switch=BrokenSwitch(), audit=AuditLog(str(tmp_path / "au.db")))
    queue = MissionQueue()
    item = seed(queue, "g")
    queue.claim_next()
    p, job = sleeper("mis_F")
    try:
        w = HaltWatcher(rt, 0.2, queue=queue)
        assert w.poll_once() is True                            # unreadable = halted
        wait_dead([p.pid], within=5.0)
        assert queue.get(item).state is QState.INTERRUPTED
        row = reasons(rt)[0]
        assert "kill switch unreadable (OSError): treated as halted" in row
        assert int(row.split("killed=")[1].split(";")[0]) >= 1 and "queue_interrupted=1" in row
    finally:
        if job is not None:
            job.close()
        p.wait(timeout=10)


def test_watcher_acts_once_per_halt_sweeps_later_registrations_and_only_reads_the_switch(tmp_path):
    class ReadOnlySwitch:
        halted = True
        calls = 0

        def status(self):
            ReadOnlySwitch.calls += 1
            return SimpleNamespace(halted=self.halted, detail="")

        def __getattr__(self, name):                            # trip / reset / anything else
            raise AssertionError(f"the watcher touched kill_switch.{name}")
    ks = ReadOnlySwitch()
    rt = SimpleNamespace(kill_switch=ks, audit=AuditLog(str(tmp_path / "au.db")))
    queue = MissionQueue()
    seed(queue, "g")
    queue.claim_next()
    w = HaltWatcher(rt, 0.2, queue=queue)
    assert w.poll_once() and w.poll_once() and w.poll_once()
    assert len(reasons(rt)) == 1 and w.halts == 1               # one row per halt, not per poll
    # a process registered while halted is killed at once, and the next sweep finds nothing new
    p, job = None, None
    try:
        try:
            p, job = sleeper("late")
        except cm.ContainmentUnavailable:                       # Windows: killed while still suspended
            pass
        if p is not None:
            wait_dead([p.pid], within=5.0)
        assert procs.registered() == {}
    finally:
        if job is not None:
            job.close()
        if p is not None:
            p.wait(timeout=10)
    # the halt ends (operator action elsewhere): the watcher re-arms, and acts again on the next halt
    ReadOnlySwitch.halted = False
    assert w.poll_once() is False and w.acted is False
    ReadOnlySwitch.halted = True
    assert w.poll_once() is True and w.halts == 2 and len(reasons(rt)) == 2
    assert ReadOnlySwitch.calls == 5


def test_watcher_interval_is_never_slower_than_1s_and_start_stop_are_idempotent(tmp_path):
    rt = SimpleNamespace(kill_switch=BrokenSwitch(), audit=None)
    for bad in (30, 0, -1, None, "x", 1.5):
        assert HaltWatcher(rt, bad).interval_s == 1.0
    assert HaltWatcher(rt).interval_s == 1.0 and HaltWatcher(rt, 0.25).interval_s == 0.25
    w = HaltWatcher(rt, 0.05)
    w.start()
    w.start()
    deadline = time.monotonic() + 10
    while not w.halts and time.monotonic() < deadline:
        time.sleep(0.02)
    assert w.running and w.halts == 1 and w.last["audited"] is False   # no audit log: still acts
    w.stop()
    w.stop()
    assert not w.running


def test_watcher_without_queue_ownership_does_not_touch_queue_rows(tmp_path):
    rt = SimpleNamespace(kill_switch=BrokenSwitch(), audit=None)
    queue = MissionQueue()
    item = seed(queue, "another process owns this")
    queue.claim_next()
    w = HaltWatcher(rt, 0.2, queue=queue)
    w.interrupt_queue = False
    assert w.poll_once() is True
    assert queue.get(item).state is QState.RUNNING


# ---------------------------------------------------------------- wiring
def test_daemon_loop_starts_and_stops_the_watcher(tmp_path, rt):
    queue = MissionQueue()
    w = HaltWatcher(rt, 0.2, queue=queue)
    d = JarvisDaemon(rt=rt, engine=None, queue=queue, preflight=rt.preflight, halt_watcher=w,
                     poll_interval=0.02)
    assert not w.running
    loop = threading.Thread(target=lambda: d.run(install_signals=False), daemon=True)
    loop.start()
    try:
        deadline = time.monotonic() + 10
        while not w.running and time.monotonic() < deadline:
            time.sleep(0.02)
        assert w.running and w.interrupt_queue is True
    finally:
        d.request_stop()
        loop.join(timeout=15)
    assert not loop.is_alive() and not w.running                # run() always ends in stop()
    # start()/tick() driven by hand (`once`, tests): no thread is left behind
    d2 = JarvisDaemon(rt=rt, engine=None, queue=queue, preflight=rt.preflight, halt_watcher=w)
    d2.start()
    assert not w.running
    d2.stop()


def test_halted_tick_kills_registered_trees_even_without_the_watcher_thread(tmp_path, rt):
    """`once` and other start()/tick() callers: the daemon's own halt latch is the backstop."""
    d = JarvisDaemon(rt=rt, engine=None, queue=MissionQueue(), preflight=rt.preflight)
    d.start()
    p, job = sleeper("mis_ONCE")
    try:
        assert d.tick()["halted"] is False and alive(p.pid)
        rt.kill_switch.trip("test", by="test-operator")
        assert d.tick()["halted"] is True
        wait_dead([p.pid], within=5.0)
        assert procs.registered() == {}
    finally:
        if job is not None:
            job.close()
        p.wait(timeout=10)
        d.stop()

def test_build_daemon_wires_a_watcher_on_the_daemons_queue(tmp_path, monkeypatch, b6_binding):
    app, data = tmp_path / "app", tmp_path / "data"
    (app / "workspace").mkdir(parents=True)
    data.mkdir()
    (tmp_path / "halt").mkdir()
    for k, v in {"JARVIS_HOME": tmp_path, "JARVIS_APP": app, "JARVIS_WORKSPACE": app / "workspace",
                 "JARVIS_DATA": data, "JARVIS_HALT_FILE": tmp_path / "halt" / "HALT",
                 "JARVIS_SAFETY_DB": data / "jarvis_safety.db",
                 "JARVIS_AUTONOMY_DB": data / "jarvis_autonomy.db",
                 "JARVIS_AUDIT_DB": data / "jarvis_audit.db"}.items():
        monkeypatch.setenv(k, str(v))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    b6_binding(data / "jarvis_safety.db", tmp_path / "halt" / "HALT")  # TEST-ONLY; no-op without B6
    d = M.build_daemon(dispatcher=lambda step: None)
    w = d.halt_watcher
    assert isinstance(w, HaltWatcher) and w.interval_s <= 1.0
    assert w.queue is d.queue and w.rt is d.rt and not w.running
    # leftover ledger handed to the daemon; configured only by JarvisDaemon.start() (Council S1)
    assert d.proc_ledger == str(data / "tracked_procs.jsonl") and d.reap_containers is True


def test_engine_marks_each_step_with_the_mission_as_current_task():
    seen = []

    class Runner:
        def run_step(self, step, index=0):
            seen.append(procs.current_task())
            return SimpleNamespace(step_id=f"s{index}", status=StepStatus.DISPATCHED, reason="r")

    class Planner:
        def plan(self, goal, ctx):
            return {"steps": [{"step_id": "a", "action": "x"}, {"step_id": "b", "action": "y"}]}
    rt = SimpleNamespace(kill_switch=SimpleNamespace(assert_running=lambda *_: None))
    eng = MissionEngine(rt=rt, planner=Planner(), runner_factory=lambda m: Runner(),
                        store=MissionStore(), bus=InMemoryBus())
    assert procs.current_task() == procs.UNTRACKED
    mid = eng.create("g")
    eng.run(mid)
    assert seen == [mid, mid]
    assert procs.current_task() == procs.UNTRACKED     # F-8: cleared when the mission finished


# ---------------------------------------------------------------- platform specifics
@windows_only
def test_windows_task_job_holds_the_whole_tree_and_nests_the_limit_job(tmp_path):
    pidfile = str(tmp_path / "pids.txt")
    procs.set_current_task("W")
    p, job = cm.spawn([sys.executable, script(tmp_path), pidfile], cm.Limits())
    try:
        child, grandchild = wait_pids(pidfile)
        assert procs.registered()["W"]["processes"] >= 2
        assert job.active_processes() >= 2                      # the limit job still applies
        assert procs.kill_task("W") >= 2
        wait_dead([child, grandchild], within=5.0)
    finally:
        job.kill()
        job.close()
        p.wait(timeout=10)


@posix_only
def test_posix_sigterm_then_sigkill_after_the_grace_period(tmp_path, monkeypatch):
    monkeypatch.setattr(procs, "TERM_GRACE_S", 0.5)
    ready = tmp_path / "ready"
    src = ("import signal, sys, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
           "open(sys.argv[1], 'w').close()\nwhile True: time.sleep(0.2)")
    procs.set_current_task("P")
    p, _ = cm.spawn([sys.executable, "-c", src, str(ready)], None)
    wait_pids_deadline = time.monotonic() + 30
    while not ready.exists() and time.monotonic() < wait_pids_deadline:
        time.sleep(0.05)
    t0 = time.monotonic()
    assert procs.kill_task("P") == 1
    assert time.monotonic() - t0 >= 0.4                         # it waited before SIGKILL
    assert p.wait(timeout=5) == -signal.SIGKILL


@posix_only
def test_posix_kill_uses_the_process_group_and_never_our_own(tmp_path):
    pidfile = str(tmp_path / "pids.txt")
    procs.set_current_task("G")
    p, _ = cm.spawn([sys.executable, script(tmp_path), pidfile], None)
    child, grandchild = wait_pids(pidfile)
    assert os.getpgid(child) == child != os.getpgid(0)
    # a pid that is NOT a group leader (it shares our group) is killed alone, never via killpg
    import subprocess
    same_group = subprocess.Popen([sys.executable, "-c", SLEEP])
    procs.register("G", pid=same_group.pid)
    assert procs.kill_task("G") == 2
    p.wait(timeout=5)
    same_group.wait(timeout=5)
    wait_dead([child, grandchild], within=5.0)
    assert alive(os.getpid())


# ================================================================ Phase 2 review fixes (Decision 45)
def daemon_rows(rt):
    return [r[0] for r in rt.audit.conn.execute(
        "SELECT reason FROM audit_log WHERE actor='daemon' ORDER BY seq")]


# ---------------------------------------------------------------- F-1 controller death
WORKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_wp05_daemon_worker.py")


def _controller_death(tmp_path, rt, tripped):
    spawned = []
    try:
        _controller_death_steps(tmp_path, rt, tripped, spawned)
    finally:                                # a failing run must not leave its sleepers behind
        for pid in spawned:
            if alive(pid):
                try:
                    os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
                except OSError:
                    pass


def _controller_death_steps(tmp_path, rt, tripped, spawned):
    """A real daemon PROCESS is killed hard in the middle of a mission step. Then the next start
    (a fresh process) must find: no leftover child or grandchild, the halt still latched when it
    was tripped (start refused, again and again, until an operator acts), and the interrupted
    mission NOT re-run without an operator."""
    script(tmp_path)
    log = open(tmp_path / "worker.log", "wb")
    daemon = subprocess.Popen([sys.executable, WORKER, "run", str(tmp_path)],
                              stdin=subprocess.DEVNULL, stdout=log, stderr=log)
    try:
        child, grandchild = wait_pids(str(tmp_path / "pids.txt"), within=90.0)
        spawned.extend([child, grandchild])
        dpid = int((tmp_path / "daemon.pid").read_text())
        assert alive(dpid) and alive(child) and alive(grandchild)
        queue = MissionQueue(str(tmp_path / "queue.db"))
        item = queue.list()[0]
        assert item.state is QState.RUNNING
        if tripped:
            rt.kill_switch.trip("WP-05 controller-death test", by="test-operator")
        # kill -9: no finally, no atexit, no stop() runs in the daemon
        os.kill(dpid, getattr(signal, "SIGKILL", signal.SIGTERM))
    finally:
        try:
            daemon.kill()                   # Windows venv: the launcher process around the daemon
        except OSError:
            pass
        daemon.wait(timeout=30)
        log.close()
    wait_dead([dpid], within=5.0)
    if os.name == "nt":
        # the dead daemon's task job closed (KILL_ON_JOB_CLOSE): the whole tree died with it
        wait_dead([child, grandchild], within=5.0)
    # POSIX: the tree is its own session and outlives the daemon; the next start reaps it

    def next_start():
        r = subprocess.run([sys.executable, WORKER, "start", str(tmp_path)], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=120)
        assert r.stdout.strip(), r.stderr
        return r.returncode, json.loads(r.stdout.strip().splitlines()[-1])

    code, info = next_start()
    wait_dead([child, grandchild], within=5.0)                  # nothing is left after the start
    rows = daemon_rows(rt)
    if tripped:
        assert code == 3 and info["halted"] is True and "halted" in info["refused"]
        assert next_start()[0] == 3                             # a restart does not clear a halt
        assert rt.kill_switch.status().halted is True
        assert any(r.startswith("daemon.refused: kill switch is halted") for r in rows)
        d = JarvisDaemon(rt=rt, engine=None, queue=queue, preflight=rt.preflight)
        with pytest.raises(DaemonHaltedAtStart):
            d.start()
        with pytest.raises(PermissionError):
            d.resume()                                          # not the daemon's call
        with pytest.raises(DaemonRefused):
            d.resume(operator=True)                             # not while the switch is tripped
    else:
        assert (code, info["refused"], info["ran"], info["halted"]) == (0, None, [], False)
        assert any(r.startswith("daemon.recovered: 1 item(s) left RUNNING") for r in rows)
    assert queue.get(item.id).state is QState.INTERRUPTED       # not re-run by the restart
    assert len((tmp_path / "ran.txt").read_text().splitlines()) == 1
    with pytest.raises(PermissionError):
        queue.requeue(item.id)                                  # only an operator may re-queue it
    if os.name != "nt":
        assert any(r.startswith("daemon.reaped: ") for r in rows)
    assert rt.audit.verify_chain()["intact"] is True


@windows_only
@pytest.mark.parametrize("tripped", [False, True], ids=["no-trip", "tripped"])
def test_controller_death_windows_daemon_killed_mid_task(tmp_path, rt, tripped):
    _controller_death(tmp_path, rt, tripped)


@posix_only
@pytest.mark.parametrize("tripped", [False, True], ids=["no-trip", "tripped"])
def test_controller_death_posix_daemon_sigkill_mid_task(tmp_path, rt, tripped):
    """POSIX variant (Linux: needs /proc for the ledger's pid-reuse guard). NOT RUN on Windows."""
    _controller_death(tmp_path, rt, tripped)


def test_next_start_reaps_ledgered_leftovers_and_never_a_reused_pid(tmp_path, rt, monkeypatch):
    """The POSIX leftover logic, run with a fake killpg so it is checked on every platform."""
    ledger = tmp_path / "tracked_procs.jsonl"
    procs.configure_ledger(str(ledger))
    now = {4001: "111", 4002: "999", 4006: "666"}   # 4002: other start time (pid reused); 4003: gone
    monkeypatch.setattr(procs, "_start_token", lambda pid: now.get(pid))
    for pid, tok in ((4001, "111"), (4002, "222"), (4003, "333"), (4006, "666")):
        procs._ledger_add("mis_OLD", pid, pid, tok)
    procs._ledger_add("mis_OLD", 4004, None, "5")   # not a group leader: never written
    procs._ledger_add("mis_OLD", 4005, 4005, None)  # no start time (not Linux): never written
    with open(ledger, "a") as f:
        f.write('{"pid": 1, "pgid": 1, "token": "1"}\n{"pid": 4001, "pgid": 7, "token": "111"}\n{torn')
    assert len(ledger.read_text().splitlines()) == 7
    running, sent = {4001, 4006}, []

    def killpg(pgid, sig):
        if pgid not in running:
            raise ProcessLookupError
        if sig:
            sent.append((pgid, sig))
            running.discard(pgid)
    monkeypatch.setattr(os, "killpg", killpg, raising=False)
    monkeypatch.setattr(os, "getpgid", lambda pid: 4006, raising=False)   # 4006 is OUR OWN group
    d = JarvisDaemon(rt=rt, engine=None, queue=MissionQueue(), preflight=rt.preflight)
    d.start()                                       # start() reaps before anything else runs
    d.stop()
    assert sent == [(4001, signal.SIGTERM)]         # only the verified leftover; never pid 1 / ours
    assert ledger.read_text() == "" and procs.reap_leftovers() == 0
    assert any(r.startswith("daemon.reaped: 1 leftover process tree(s)") for r in daemon_rows(rt))


# ---------------------------------------------------------------- F-2 once
def test_run_once_has_the_watcher_running_during_its_tick_and_stops_it(tmp_path, rt):
    queue = MissionQueue()
    w = HaltWatcher(rt, 0.2, queue=queue)
    seen = []

    class Engine:
        def create(self, goal):
            return "mis_ONCE"

        def run(self, mid):
            seen.append(w.running)
            raise RuntimeError("step blew up")

    d = JarvisDaemon(rt=rt, engine=Engine(), queue=queue, preflight=rt.preflight, halt_watcher=w)
    seed(queue, "g", audit=rt.audit)
    res = d.run_once()
    assert seen == [True] and res["ran"][0]["outcome"] == "FAILED"
    assert not w.running and d.state.phase == "stopped"
    # a tick that raises still ends in stop(): no watcher thread is left behind
    d2 = JarvisDaemon(rt=rt, engine=None, queue=queue, preflight=rt.preflight, halt_watcher=w)
    d2.tick = lambda: (_ for _ in ()).throw(KeyError("tick failed"))
    with pytest.raises(KeyError):
        d2.run_once()
    assert not w.running


def test_once_verb_goes_through_run_once(monkeypatch, capsys):
    calls = []

    class D:
        def run_once(self):
            calls.append("run_once")
            return {"ran": []}

        def __getattr__(self, name):                # start / tick / stop called directly = old path
            raise AssertionError(f"`once` called daemon.{name}")
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    monkeypatch.setattr(M, "build_daemon", lambda: D())
    assert M.main(["once"]) == 0 and calls == ["run_once"]
    assert json.loads(capsys.readouterr().out) == {"ran": []}


# ---------------------------------------------------------------- F-3 standalone api
class _Srv:
    def __init__(self, seen, d):
        self.seen, self.d = seen, d

    def serve_forever(self):
        w = self.d.halt_watcher
        self.seen.update(running=w.running, owns_queue=w.interrupt_queue,
                         refusal=self.d.mission_refusal())

    def shutdown(self):
        self.seen["shutdown"] = True


def _standalone(monkeypatch, d, refusal=None):
    from jarvis_platform.api import server as S
    seen = {}
    monkeypatch.setattr(S, "_bind", lambda: ("127.0.0.1", 0))
    monkeypatch.setattr(S, "standalone_context", lambda: (d, object(), refusal))
    monkeypatch.setattr(S, "make_server", lambda ctx, host, port: _Srv(seen, d))
    assert S.run_from_env([]) == 0
    return seen


def test_standalone_api_runs_the_watcher_without_queue_ownership(tmp_path, rt, monkeypatch, capsys):
    queue = MissionQueue()
    w = HaltWatcher(rt, 0.2, queue=queue)
    d = JarvisDaemon(rt=rt, engine=None, queue=queue, preflight=rt.preflight, halt_watcher=w)
    d.authorize_missions()
    procs.configure_ledger(str(tmp_path / "ledger"))
    seen = _standalone(monkeypatch, d)
    assert seen == {"running": True, "owns_queue": False, "refusal": None, "shutdown": True}
    assert not w.running                            # stopped when the server ends
    assert procs._ledger_path is None               # this process keeps no leftover ledger
    # preflight refused: no missions can run, so no watcher is started
    d2 = JarvisDaemon(rt=rt, engine=None, queue=queue, preflight=rt.preflight, halt_watcher=w)
    seen = _standalone(monkeypatch, d2, refusal="preflight blockers: x")
    assert seen["running"] is False and seen["refusal"] is not None


def test_standalone_api_refuses_missions_when_the_watcher_cannot_start(tmp_path, rt, monkeypatch, capsys):
    d = JarvisDaemon(rt=rt, engine=None, queue=MissionQueue(), preflight=rt.preflight,
                     halt_watcher=_BrokenWatcher())
    d.authorize_missions()
    assert d.mission_refusal() is None
    seen = _standalone(monkeypatch, d)
    assert "halt watcher unavailable" in seen["refusal"] and seen["shutdown"] is True
    assert "refused: halt watcher unavailable" in capsys.readouterr().out
    assert any(r.startswith("daemon.halt_watcher_unavailable: ") for r in daemon_rows(rt))


# ---------------------------------------------------------------- F-4 no preexec_fn
def test_uncontained_posix_spawn_uses_start_new_session_not_preexec_fn(monkeypatch):
    seen = {}
    monkeypatch.setattr(cm.subprocess, "Popen", lambda argv, **kw: seen.update(kw) or "proc")
    assert cm._posix_popen(["x"], None, cwd="c") == "proc"
    assert seen == {"start_new_session": True, "cwd": "c"}      # setsid in C; no Python in the child
    with pytest.raises(ValueError):
        cm.posix_preexec(None)


@posix_only
def test_posix_uncontained_child_leads_its_own_session():
    p, _ = sleeper("S")
    assert os.getsid(p.pid) == p.pid == os.getpgid(p.pid) != os.getpgid(0)
    assert procs.kill_task("S") == 1
    p.wait(timeout=10)


# ---------------------------------------------------------------- F-5 / F-6 tracking failure refuses
def test_untrackable_child_is_killed_and_run_cmd_raises_toolerror(monkeypatch):
    pids = []
    monkeypatch.setattr(procs, "track", lambda pid: pids.append(pid) or False)
    with pytest.raises(cm.ContainmentUnavailable, match="process-tree tracking"):
        cm.spawn([sys.executable, "-c", SLEEP], None)
    with pytest.raises(cm.ContainmentUnavailable, match="process-tree tracking"):
        cm.spawn([sys.executable, "-c", SLEEP], cm.Limits())
    with pytest.raises(_common.ToolError, match="refused, nothing was run"):     # F-5: not RuntimeError-only
        _common.run_cmd([sys.executable, "-c", SLEEP], timeout=60)
    assert len(pids) == 3
    wait_dead(pids, within=5.0)                     # none of them was left running
    assert procs.registered() == {}


@windows_only
def test_windows_failed_task_job_assignment_refuses_with_no_direct_pid_fallback(monkeypatch):
    real, pids = cm.Job.assign, []

    def assign(self, pid, resume=False):
        if not resume:                              # the TASK job's assignment (procs._attach)
            pids.append(pid)
            raise cm.ContainmentUnavailable("AssignProcessToJobObject failed (test)")
        return real(self, pid, resume)
    monkeypatch.setattr(cm.Job, "assign", assign)
    procs.set_current_task("mis_F6")
    with pytest.raises(cm.ContainmentUnavailable):
        cm.spawn([sys.executable, "-c", SLEEP], None)
    with pytest.raises(_common.ToolError, match="could not join"):
        _common.run_cmd([sys.executable, "-c", SLEEP], timeout=60)
    wait_dead(pids, within=5.0)
    assert not hasattr(procs._Task("x"), "loose")   # the "direct pid only" bucket is gone
    assert procs.registered().get("mis_F6", {"processes": 0})["processes"] == 0
    other = subprocess.Popen([sys.executable, "-c", SLEEP])
    try:
        procs.drain_errors()
        with pytest.raises(procs.ProcessTrackingUnavailable):
            procs.register("mis_F6", pid=other.pid)                 # explicit callers are told too
        assert alive(other.pid)                                     # theirs to refuse; not ours to kill
        assert procs.track(other.pid) is False
        assert any("could not join the task job" in e for e in procs.last_errors())
    finally:
        other.kill()
        other.wait(timeout=10)


# ---------------------------------------------------------------- F-7 watcher start / liveness
class _BrokenWatcher:
    running = False
    interrupt_queue = True

    def start(self):
        raise RuntimeError("can't start new thread")

    def stop(self):
        pass


def test_watcher_start_failure_is_audited_and_refuses_instead_of_running_blind(tmp_path, rt):
    ran = []

    class Engine:
        def create(self, goal):
            ran.append(goal)
            return "mis_X"

    queue = MissionQueue()
    item = seed(queue, "must not run without the watcher", audit=rt.audit)
    d = JarvisDaemon(rt=rt, engine=Engine(), queue=queue, preflight=rt.preflight,
                     halt_watcher=_BrokenWatcher(), poll_interval=0.01)
    with pytest.raises(DaemonRefused, match="halt watcher unavailable: RuntimeError"):
        d.run(install_signals=False)
    assert ran == [] and queue.get(item).state is QState.QUEUED
    rows = daemon_rows(rt)
    assert sum(r.startswith("daemon.halt_watcher_unavailable: ") for r in rows) == 1
    assert d.state.preflight_blockers and "halt watcher unavailable" in d.state.preflight_blockers[0]
    d2 = JarvisDaemon(rt=rt, engine=Engine(), queue=queue, preflight=rt.preflight,
                      halt_watcher=_BrokenWatcher())
    with pytest.raises(DaemonRefused):
        d2.run_once()                               # `once` too
    assert ran == []
    d3 = JarvisDaemon(rt=rt, engine=Engine(), queue=queue, preflight=rt.preflight,
                      halt_watcher=_BrokenWatcher())
    d3.start()
    assert d3.mission_refusal() is None
    with pytest.raises(DaemonRefused):
        d3._halt_watch(True)
    assert "halt watcher unavailable" in d3.mission_refusal()   # the API mission gate reads this
    d3.stop()
    assert rt.audit.verify_chain()["intact"] is True


def test_tick_restarts_a_dead_watcher_and_audits_it_once(tmp_path, rt):
    class Watcher:
        running, starts, interrupt_queue, fail = False, 0, True, False

        def start(self):
            if self.fail:
                raise RuntimeError("no threads")
            self.starts += 1
            self.running = True

        def stop(self):
            self.running = False

    w = Watcher()
    d = JarvisDaemon(rt=rt, engine=None, queue=MissionQueue(), preflight=rt.preflight, halt_watcher=w)
    d.start()
    d.tick()                                        # hand-driven, watcher never asked for: no restart
    assert w.starts == 0
    d._halt_watch(True)
    d.tick()
    assert w.starts == 1 and not any("halt_watcher_died" in r for r in daemon_rows(rt))
    w.running = False                               # the thread died
    d.tick()
    d.tick()
    assert w.starts == 2 and w.running
    assert sum(r.startswith("daemon.halt_watcher_died") for r in daemon_rows(rt)) == 1
    w.running, w.fail = False, True                 # dead and cannot be restarted: refuse
    with pytest.raises(DaemonRefused):
        d.tick()
    assert "halt watcher unavailable" in d.mission_refusal()
    d.stop()
    assert w.starts == 2


# ---------------------------------------------------------------- F-8 / F-9 / F-10 / NITs
def test_daemon_clears_the_current_task_after_a_mission(tmp_path, rt):
    class Engine:
        def create(self, goal):
            return "mis_DONE"

        def run(self, mid):
            procs.set_current_task(mid)
            raise RuntimeError("engine died without finishing")

    queue = MissionQueue()
    seed(queue, "g", audit=rt.audit)
    d = JarvisDaemon(rt=rt, engine=Engine(), queue=queue, preflight=rt.preflight)
    d.start()
    d.tick()
    d.stop()
    assert procs.current_task() == procs.UNTRACKED


def test_halt_latch_audit_row_carries_the_kill_count(tmp_path, rt, monkeypatch):
    d = JarvisDaemon(rt=rt, engine=None, queue=MissionQueue(), preflight=rt.preflight)
    d.start()
    p, job = sleeper("mis_F9")
    try:
        procs._note("earlier kill problem")
        rt.kill_switch.trip("test", by="test-operator")
        assert d.tick()["halted"] is True
        wait_dead([p.pid], within=5.0)
        row = [r for r in daemon_rows(rt) if r.startswith("daemon.halted: ")][0]
        assert int(row.split("killed=")[1].split(";")[0]) >= 1
        assert "kill_errors=1: earlier kill problem" in row
    finally:
        if job is not None:
            job.close()
        p.wait(timeout=10)
        d.stop()
    # a kill_all that itself fails is in the row, not swallowed
    d2 = JarvisDaemon(rt=rt, engine=None, queue=MissionQueue(), preflight=rt.preflight)
    monkeypatch.setattr(procs, "kill_all", lambda: (_ for _ in ()).throw(OSError("boom")))
    d2._latch()
    assert "kill_all FAILED: OSError" in [r for r in daemon_rows(rt) if r.startswith("daemon.halted: ")][-1]


def test_watcher_audit_row_lists_kill_errors(tmp_path):
    rt = SimpleNamespace(kill_switch=BrokenSwitch(), audit=AuditLog(str(tmp_path / "au.db")))
    procs._note("task T: job kill failed: OSError")
    assert HaltWatcher(rt, 0.2).poll_once() is True
    row = reasons(rt)[0]
    assert row.endswith("queue_interrupted=0; errors=1: task T: job kill failed: OSError")
    assert procs.last_errors() == []                # drained into the row


def test_a_tree_that_could_not_be_signalled_stays_registered_for_the_next_sweep(monkeypatch):
    def killpg(pgid, sig):
        if pgid == 5002:
            raise ProcessLookupError
        raise PermissionError(1, "Operation not permitted")
    monkeypatch.setattr(os, "killpg", killpg, raising=False)
    monkeypatch.setattr(procs, "_start_token", lambda pid: None)
    t = procs._Task("mis_EPERM")
    t.groups[5001], t.groups[5002] = (5001, None), (5002, None)
    try:
        assert procs._kill_posix([t], 0.0) == 0
        assert set(procs._tasks["mis_EPERM"].groups) == {5001}      # kept; the gone one is dropped
        assert any("to 5001 failed" in e for e in procs.last_errors())
    finally:
        procs._tasks.clear()


def test_a_failed_terminatejobobject_is_noted_and_the_job_is_still_closed():
    class FakeJob:
        closed = False

        def active_processes(self):
            return 2

        def kill(self):
            return False

        def close(self):
            self.closed = True
    t = procs._Task("mis_N1")
    t.job = job = FakeJob()
    assert procs._kill_windows([t]) == 2 and job.closed and t.job is None
    assert any("TerminateJobObject failed" in e for e in procs.last_errors())


@windows_only
def test_windows_job_kill_reports_the_terminatejobobject_result():
    job = cm.Job(None)
    assert job.kill() is True
    job.close()
    assert job.kill() is False                      # closed handle: nothing was terminated


@pytest.mark.usefixtures("host_containment")   # W2-A: trusted host-path opt-in
def test_uncontained_app_run_is_registered_before_it_runs(tmp_path, monkeypatch):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    real, calls = cm.spawn, []
    monkeypatch.setattr(cm, "spawn", lambda argv, limits, **kw: (calls.append(limits),
                                                                real(argv, limits, **kw))[1])
    app_builder.configure(containment=False)        # trusted wiring only
    procs.set_current_task("mis_N2")
    app_builder.scaffold({"name": "demo", "description": "d"})
    pid = app_builder.serve({"name": "demo", "port": port})["pid"]
    assert calls == [None] and alive(pid)           # through spawn: tracked while still suspended
    assert procs.registered()["mis_N2"]["processes"] != 0
    assert procs.kill_task("mis_N2") >= 1
    wait_dead([pid], within=5.0)


def test_kill_all_stops_the_current_tasks_containers_even_with_an_empty_registry(monkeypatch):
    calls = []
    fake = types.ModuleType("jarvis_platform.sandbox")
    fake.get_runner = lambda: SimpleNamespace(stop_task=lambda tid: calls.append(tid) or 2)
    monkeypatch.setitem(sys.modules, "jarvis_platform.sandbox", fake)
    procs.set_current_task("mis_CONTAINER_ONLY")    # WP-04 forgot register(container_task=True)
    assert procs.registered() == {}
    assert procs.kill_all() == 2 and calls == ["mis_CONTAINER_ONLY"]
    procs.set_current_task(None)
    assert procs.kill_all() == 0 and calls == ["mis_CONTAINER_ONLY"]
