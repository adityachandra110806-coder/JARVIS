"""fix1215 W6b round 2 (COUNCIL-fix1215-w10-RULING item 9), JV-REL-1053 R-1 and R-2.

R-1 (FIX, option a): the queue-owning daemon takes an exclusive OS lock on its data directory
(fcntl.flock on POSIX, msvcrt.locking on Windows) BEFORE controller takeover, reaping, or queue
and mission recovery, keeps it through shutdown, and releases it on a failed start and after a
completed shutdown. A second daemon is refused and changes nothing.

R-2 (ACCEPT-RISK, pinned here): a mission with no owner that no queue row names (started
in-process through the API of a `daemon --api` process) is outside queue recovery and is left
untouched; a recovery error is audited and startup continues.
"""
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from jarvis_platform.daemon import DaemonRefused, JarvisDaemon, MissionQueue, QState
from jarvis_platform.daemon import daemon as daemon_mod
from jarvis_platform.mission import MissionState, MissionStore

WORKER = pathlib.Path(__file__).with_name("_fix1215_w6b_lock_worker.py")
# looked up, not imported: on the unfixed code the tests must fail on their assertions, not at import
DaemonAlreadyRunning = getattr(daemon_mod, "DaemonAlreadyRunning", DaemonRefused)
LOCK_FILE = getattr(daemon_mod, "LOCK_FILE", "daemon.lock")


class Rt:
    def __init__(self, blockers=()):
        self.rows = []
        self.blockers = list(blockers)
        self.kill_switch = self
        self.audit = self

    def status(self):
        return SimpleNamespace(halted=False, detail="")

    def preflight(self):
        return {"blockers": list(self.blockers)}

    def record_authorization(self, corr, decision, reason, actor=None):
        self.rows.append((decision, reason, actor))


def _daemon(rt, store, queue, **kw):
    return JarvisDaemon(rt=rt, engine=SimpleNamespace(store=store), queue=queue,
                        sleep=lambda s: None,
                        engine_report=lambda: {"status": "OK", "advisory": False}, **kw)


def _mission(store, mid, state, owner=None):
    store.create(mid, f"goal {mid}", f"cor-{mid}")
    store.update(mid, state=state, reason="before")
    if owner:
        store.set_owner(mid, owner)
    return mid


# ------------------------------------------------------------------ R-1: two real processes
def _run(action, root, timeout=60):
    return subprocess.run([sys.executable, str(WORKER), action, str(root)],
                          capture_output=True, text=True, timeout=timeout)


def _snapshot(root):
    """Every mission and queue row, read through fresh read-only connections."""
    out = {}
    for name, sql in (("missions.db", "SELECT mission_id, state, reason, owner, updated_at "
                                      "FROM missions ORDER BY mission_id"),
                      ("queue.db", "SELECT id, state, mission_id, reason, started_at, finished_at "
                                   "FROM queue ORDER BY id")):
        c = sqlite3.connect(f"file:{(root / name).as_posix()}?mode=ro", uri=True)
        try:
            out[name] = c.execute(sql).fetchall()
        finally:
            c.close()
    return out


def _two_process_scenario(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    first = subprocess.Popen([sys.executable, str(WORKER), "hold", str(root)],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 60
        while not (root / "ready").exists():
            assert first.poll() is None, f"the first daemon died: {first.communicate()}"
            assert time.monotonic() < deadline, "the first daemon never became ready"
            time.sleep(0.05)
        before = _snapshot(root)
        states = {r[0]: r[1] for r in before["missions.db"]}
        assert states == {"m_live_running": "running", "m_live_revising": "revising"}
        assert [r[1] for r in before["queue.db"]] == ["RUNNING", "QUEUED"]

        # the second daemon, while the first is alive: refused, and nothing changed
        second = _run("start", root)
        assert second.returncode == 2, (second.stdout, second.stderr)
        verdict = json.loads(second.stdout.strip().splitlines()[-1])
        assert verdict["started"] is False and verdict["kind"] == "DaemonAlreadyRunning"
        assert LOCK_FILE in verdict["refused"]
        assert _snapshot(root) == before
        assert first.poll() is None                      # the first daemon is still running

        # after the first daemon's completed shutdown a successor starts (and recovers)
        (root / "stop").write_text("1", encoding="utf-8")
        assert first.wait(timeout=60) == 0, first.communicate()
        assert (root / "stopped").exists()
    finally:
        if first.poll() is None:
            first.kill()
            first.wait(timeout=30)
        for pipe in (first.stdout, first.stderr):
            pipe.close()
    third = _run("start", root)
    assert third.returncode == 0, (third.stdout, third.stderr)
    assert json.loads(third.stdout.strip().splitlines()[-1])["started"] is True
    after = _snapshot(root)
    # the successor did the restart recovery the second daemon was not allowed to do
    assert {r[0]: (r[1], r[2]) for r in after["missions.db"]} == {
        "m_live_running": ("failed", "interrupted by restart"),
        "m_live_revising": ("failed", "interrupted by restart")}
    assert [r[1] for r in after["queue.db"]] == ["INTERRUPTED", "QUEUED"]


@pytest.mark.skipif(os.name != "nt", reason="Windows leg (msvcrt.locking)")
def test_rel1053_r1_second_daemon_process_is_refused_and_changes_nothing_windows(tmp_path):
    _two_process_scenario(tmp_path)


@pytest.mark.skipif(os.name == "nt", reason="POSIX leg (fcntl.flock); "
                                            "FIXED-UNVERIFIED-ON-LINUX until run on Ubuntu")
def test_rel1053_r1_second_daemon_process_is_refused_and_changes_nothing_posix(tmp_path):
    _two_process_scenario(tmp_path)


# ------------------------------------------------------------------ R-1: order and release
def test_rel1053_r1_lock_is_taken_before_takeover_reaping_and_recovery(tmp_path, monkeypatch):
    store = MissionStore(str(tmp_path / "missions.db"))
    first = _daemon(Rt(), store, MissionQueue(str(tmp_path / "queue.db")))
    first.start()                                        # alive: holds the lock

    _mission(store, "m_running", MissionState.RUNNING, "daemon")
    _mission(store, "m_revising", MissionState.REVISING, "daemon")
    queue2 = MissionQueue(str(tmp_path / "queue.db"))
    item = queue2.enqueue("live task")
    assert queue2.claim_next().id == item
    stamp = store.get("m_running").updated_at

    calls = []
    for name in ("_take_controller_role", "_reap_leftovers", "_recover_missions", "_check_start"):
        monkeypatch.setattr(JarvisDaemon, name,
                            lambda self, *a, _n=name, **k: calls.append(_n))
    monkeypatch.setattr(MissionQueue, "interrupt_running",
                        lambda self, reason: calls.append("interrupt_running") or 0)
    rt2 = Rt()
    second = _daemon(rt2, store, queue2, snapshot_path=str(tmp_path / "status.json"))
    with pytest.raises(DaemonAlreadyRunning) as exc:
        second.start()
    assert type(exc.value).__name__ == "DaemonAlreadyRunning"
    assert isinstance(exc.value, DaemonRefused)          # the CLI maps it to "refused" (exit 2)
    assert calls == []                                   # refused before any of them ran
    assert store.get("m_running").state is MissionState.RUNNING
    assert store.get("m_running").updated_at == stamp
    assert store.get("m_revising").state is MissionState.REVISING
    assert queue2.get(item).state is QState.RUNNING
    assert second.mission_refusal() is not None          # the refused daemon runs no missions
    assert second.state.phase == "refused"
    assert [r[0] for r in rt2.rows] == ["deny"] and rt2.rows[0][1].startswith("daemon.refused")
    assert not (tmp_path / "status.json").exists()       # the live daemon's snapshot is not ours
    first.stop()


def test_rel1053_r1_lock_is_released_after_stop_and_after_a_failed_start(tmp_path):
    store = MissionStore(str(tmp_path / "missions.db"))
    path = str(tmp_path / "queue.db")
    first = _daemon(Rt(), store, MissionQueue(path))
    first.start()
    second = _daemon(Rt(), store, MissionQueue(path))
    with pytest.raises(DaemonAlreadyRunning):
        second.start()
    first.stop()                                         # completed shutdown: lock released
    assert first._instance_lock is None

    refused = _daemon(Rt(blockers=["not provisioned"]), store, MissionQueue(path))
    with pytest.raises(DaemonRefused) as exc:
        refused.start()                                  # a failed start (preflight blocker)
    assert type(exc.value).__name__ == "DaemonRefused"
    assert refused._instance_lock is None                # ... releases the lock it took

    second.start()                                       # so a successor can start
    assert second._instance_lock is not None and os.path.isfile(tmp_path / LOCK_FILE)
    second.stop()


def test_rel1053_r1_stop_releases_the_lock_even_when_shutdown_raises(tmp_path, monkeypatch):
    store = MissionStore(str(tmp_path / "missions.db"))
    path = str(tmp_path / "queue.db")
    first = _daemon(Rt(), store, MissionQueue(path))
    first.start()
    monkeypatch.setattr(first, "_snapshot_out", lambda: (_ for _ in ()).throw(RuntimeError("x")))
    with pytest.raises(RuntimeError):
        first.stop()
    successor = _daemon(Rt(), store, MissionQueue(path))
    successor.start()
    successor.stop()


def test_rel1053_r1_unusable_lock_file_refuses_fail_closed(tmp_path):
    store = MissionStore(str(tmp_path / "missions.db"))
    (tmp_path / LOCK_FILE).mkdir()                       # the lock file cannot be opened
    rt = Rt()
    d = _daemon(rt, store, MissionQueue(str(tmp_path / "queue.db")))
    with pytest.raises(DaemonAlreadyRunning):
        d.start()
    assert d._started is False and rt.rows[0][0] == "deny"


def test_rel1053_r1_in_memory_queue_locks_the_runtime_data_directory(tmp_path):
    store = MissionStore(str(tmp_path / "missions.db"))
    rt1, rt2 = Rt(), Rt()
    rt1.data = rt2.data = str(tmp_path)
    first = _daemon(rt1, store, MissionQueue())
    first.start()
    with pytest.raises(DaemonAlreadyRunning):
        _daemon(rt2, store, MissionQueue()).start()
    first.stop()


def test_rel1053_r1_the_os_primitive_is_flock_or_msvcrt_locking(tmp_path, monkeypatch):
    seen = []
    if os.name == "nt":
        import msvcrt
        real = msvcrt.locking
        monkeypatch.setattr(msvcrt, "locking", lambda fd, mode, n: seen.append(mode) or real(fd, mode, n))
        want = [msvcrt.LK_NBLCK, msvcrt.LK_UNLCK]
    else:
        import fcntl
        real = fcntl.flock
        monkeypatch.setattr(fcntl, "flock", lambda fd, op: seen.append(op) or real(fd, op))
        want = [fcntl.LOCK_EX | fcntl.LOCK_NB, fcntl.LOCK_UN]
    lock = daemon_mod._InstanceLock(str(tmp_path / LOCK_FILE))
    lock.release()
    lock.release()                                       # idempotent
    assert seen == want


def test_rel1053_r1_the_standalone_api_path_takes_no_lock(tmp_path):
    store = MissionStore(str(tmp_path / "missions.db"))
    path = str(tmp_path / "queue.db")
    first = _daemon(Rt(), store, MissionQueue(path))
    first.start()
    api = _daemon(Rt(), store, MissionQueue(path))
    api.authorize_missions()                             # not the queue owner: not refused
    assert api._instance_lock is None and api.mission_refusal() is None
    first.stop()


# ------------------------------------------------------------------ R-2 (ACCEPT-RISK, pinned)
def test_rel1053_r2_ownerless_api_mission_outside_the_queue_is_left_untouched(tmp_path):
    """COUNCIL-fix1215-w10 item 9, R-2: accepted. Not a fail-first test: it pins what recovery
    does NOT do, so that the accepted limit stays the documented one."""
    store = MissionStore(str(tmp_path / "missions.db"))
    queue = MissionQueue(str(tmp_path / "queue.db"))
    _mission(store, "m_api_running", MissionState.RUNNING)       # no owner, no queue row
    _mission(store, "m_api_revising", MissionState.REVISING)
    _mission(store, "m_daemon", MissionState.RUNNING, "daemon")  # control: this one is recovered
    stamps = {m: store.get(m).updated_at for m in ("m_api_running", "m_api_revising")}

    rt = Rt()
    d = _daemon(rt, store, queue)
    d.start()
    d.stop()
    assert store.get("m_daemon").state is MissionState.FAILED
    for mid, state in (("m_api_running", MissionState.RUNNING),
                       ("m_api_revising", MissionState.REVISING)):
        rec = store.get(mid)
        assert (rec.state, rec.reason, rec.updated_at) == (state, "before", stamps[mid]), mid
        assert store.owner(mid) in (None, "")
    row = [r[1] for r in rt.rows if "missions_recovered" in r[1]]
    assert len(row) == 1 and "m_api_running" not in row[0] and "m_api_revising" not in row[0]


def test_rel1053_r2_the_accepted_limits_are_documented():
    doc = " ".join(JarvisDaemon._recover_missions.__doc__.split())
    assert "R-2 ACCEPT-RISK" in doc and "can remain stale" in doc
    assert "daemon.mission_recovery_failed" in doc and "startup CONTINUES" in doc


def test_rel1053_r2_a_recovery_error_is_audited_and_startup_continues(tmp_path):
    store = MissionStore(str(tmp_path / "missions.db"))
    _mission(store, "m_daemon", MissionState.RUNNING, "daemon")

    class Broken:
        def fail_interrupted(self, *a, **k):
            raise sqlite3.OperationalError("database is locked")

    rt = Rt()
    d = JarvisDaemon(rt=rt, engine=SimpleNamespace(store=Broken()),
                     queue=MissionQueue(str(tmp_path / "queue.db")), sleep=lambda s: None,
                     engine_report=lambda: {"status": "OK", "advisory": False})
    d.start()                                                    # does not raise
    assert d._started is True and d.mission_refusal() is None
    rows = [r for r in rt.rows if r[1].startswith("daemon.mission_recovery_failed")]
    assert len(rows) == 1 and rows[0][0] == "deny" and "OperationalError" in rows[0][1]
    assert store.get("m_daemon").state is MissionState.RUNNING   # stays stale until a later start
    d.stop()
