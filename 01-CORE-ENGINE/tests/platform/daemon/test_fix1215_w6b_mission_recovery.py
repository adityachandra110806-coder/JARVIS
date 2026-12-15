"""fix1215 W6b items 30 and 35 (COUNCIL-fix1215-w6b-RULING).

JV-PERF-609  idempotent index on mission_steps(mission_id).
JV-REL-1053 a restart marks this daemon's stale RUNNING / REVISING missions FAILED, audited.
"""
import ast
import os
import pathlib
import sys
import types
from types import SimpleNamespace

import pytest

from jarvis_platform.daemon import JarvisDaemon, MissionQueue, QState, intake
from jarvis_platform.mission import MissionState, MissionStore

ENGINE_ROOT = pathlib.Path(__file__).resolve().parents[3]
PLATFORM = ENGINE_ROOT / "jarvis_platform"


# ------------------------------------------------------------------ JV-REL-1053
class Rt:
    def __init__(self):
        self.rows = []
        self.kill_switch = self
        self.audit = self

    def status(self):
        return SimpleNamespace(halted=False, detail="")

    def preflight(self):
        return {"blockers": []}

    def record_authorization(self, corr, decision, reason, actor=None):
        self.rows.append((decision, reason, actor))


def _daemon(rt, store, queue):
    return JarvisDaemon(rt=rt, engine=SimpleNamespace(store=store), queue=queue,
                        sleep=lambda s: None,
                        engine_report=lambda: {"status": "OK", "advisory": False})


def _mission(store, mid, state, owner=None):
    store.create(mid, f"goal {mid}", f"cor-{mid}")
    if state is not MissionState.CREATED:
        store.update(mid, state=state, reason="before")
    if owner:
        store.set_owner(mid, owner)
    return mid


def test_rel1053_restart_fails_this_daemons_stale_missions_only(tmp_path):
    store = MissionStore(str(tmp_path / "missions.db"))
    queue = MissionQueue(str(tmp_path / "queue.db"))
    _mission(store, "m_running", MissionState.RUNNING, "daemon")
    _mission(store, "m_revising", MissionState.REVISING, "daemon")
    _mission(store, "m_done", MissionState.DONE, "daemon")
    _mission(store, "m_failed", MissionState.FAILED, "daemon")
    _mission(store, "m_api_live", MissionState.RUNNING, "api")          # another controller's
    _mission(store, "m_legacy_queue", MissionState.RUNNING)             # no owner; our queue row
    _mission(store, "m_legacy_other", MissionState.RUNNING)             # no owner, not ours
    _mission(store, "m_planned", MissionState.PLANNED, "daemon")
    queue.set_mission(queue.enqueue("old task"), "m_legacy_queue")

    rt = Rt()
    _daemon(rt, store, queue).start()

    for mid in ("m_running", "m_revising", "m_legacy_queue"):
        rec = store.get(mid)
        assert rec.state is MissionState.FAILED and rec.reason == "interrupted by restart", mid
    assert store.get("m_api_live").state is MissionState.RUNNING        # live, other owner: kept
    assert store.get("m_legacy_other").state is MissionState.RUNNING
    assert store.get("m_planned").state is MissionState.PLANNED
    done, failed = store.get("m_done"), store.get("m_failed")
    assert (done.state, done.reason) == (MissionState.DONE, "before")   # terminal records kept
    assert (failed.state, failed.reason) == (MissionState.FAILED, "before")
    rows = [r for r in rt.rows if r[1].startswith("daemon.missions_recovered")]
    assert len(rows) == 1 and rows[0][0] == "info"
    assert "interrupted by restart" in rows[0][1] and "3 mission(s)" in rows[0][1]
    for mid in ("m_running", "m_revising", "m_legacy_queue"):
        assert mid in rows[0][1]

    # a repeated startup changes nothing and records nothing new
    stamp = store.get("m_running").updated_at
    rt2 = Rt()
    _daemon(rt2, store, queue).start()
    assert store.get("m_running").updated_at == stamp
    assert store.get("m_api_live").state is MissionState.RUNNING
    assert [r for r in rt2.rows if "missions_recovered" in r[1]] == []


def test_rel1053_the_daemon_marks_the_missions_it_runs_as_its_own(tmp_path):
    store = MissionStore(str(tmp_path / "missions.db"))
    queue = MissionQueue(str(tmp_path / "queue.db"))

    class Engine:
        def __init__(self):
            self.store = store

        def create(self, goal):
            store.create("m1", goal, "cor-1")
            return "m1"

        def run(self, mid):
            store.update(mid, state=MissionState.PLANNED)
            store.update(mid, state=MissionState.RUNNING)       # and the daemon "dies" here
            raise RuntimeError("killed")

    d = JarvisDaemon(rt=Rt(), engine=Engine(), queue=queue, sleep=lambda s: None,
                     engine_report=lambda: {"status": "OK", "advisory": False})
    d.start()
    queue.enqueue("work")
    d.tick()
    assert store.owner("m1") == "daemon" and store.get("m1").state is MissionState.RUNNING
    # A dead process loses its OS lock (JV-REL-1053 R-1, COUNCIL-fix1215-w10 item 9). This
    # "dead" daemon is an object in the test process, so the death is completed by hand.
    d._release_instance_lock()
    rt = Rt()
    _daemon(rt, store, queue).start()                           # the restart
    assert store.get("m1").state is MissionState.FAILED
    assert store.get("m1").reason == "interrupted by restart"


# ------------------------------------------------------------------ JV-PERF-609
OLD_SCHEMA = """
CREATE TABLE missions (
  mission_id TEXT PRIMARY KEY, goal TEXT NOT NULL, state TEXT NOT NULL,
  correlation_id TEXT NOT NULL, plan_json TEXT, retries INTEGER NOT NULL DEFAULT 0,
  reason TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL, updated_at REAL NOT NULL);
CREATE TABLE mission_steps (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, mission_id TEXT NOT NULL, idx INTEGER NOT NULL,
  step_id TEXT, status TEXT NOT NULL, reason TEXT, at REAL NOT NULL, gates_json TEXT);
"""


def _step_indexes(store):
    return store.read(lambda c: {r[1]: [x[2] for x in c.execute(f"PRAGMA index_info({r[1]})")]
                                 for r in c.execute("PRAGMA index_list(mission_steps)")})


def test_perf609_fresh_store_has_the_mission_steps_index(tmp_path):
    store = MissionStore(str(tmp_path / "fresh.db"))
    assert _step_indexes(store).get("ix_mission_steps_mid") == ["mission_id"]


def test_perf609_reopening_an_existing_db_adds_the_index_and_keeps_its_rows(tmp_path):
    import sqlite3
    path = str(tmp_path / "old.db")
    c = sqlite3.connect(path)
    c.executescript(OLD_SCHEMA)
    c.execute("INSERT INTO missions VALUES ('m1','g','done','cor',NULL,0,'',1.0,2.0)")
    c.executemany("INSERT INTO mission_steps (mission_id,idx,step_id,status,reason,at) VALUES (?,?,?,?,?,?)",
                  [("m1", 0, "s0", "dispatched", "", 1.0), ("m1", 1, "s1", "failed", "boom", 2.0)])
    c.commit()
    c.close()
    for _ in range(2):                                           # idempotent: open twice
        store = MissionStore(path)
        assert _step_indexes(store).get("ix_mission_steps_mid") == ["mission_id"]
        assert store.steps("m1") == [(0, "s0", "dispatched", ""), (1, "s1", "failed", "boom")]
        assert store.get("m1").state is MissionState.DONE
        store.read(lambda conn: conn.close())
