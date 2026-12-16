"""JV-SEC-107 (COUNCIL-fix1215-w6b-RULING item 3): the daemon creates a mission for a queue row
only when a trusted submit authorization in the kernel audit log binds that row and its immutable
submission fields. A matching correlation id alone is not enough. Missing, mismatched or
unreadable provenance is refused before mission creation, with a recorded reason.

Where a daemon starts here the kernel preflight is a FakeRt (in-process test double) and the
engine only records; nothing runs a tool."""
import os
import sqlite3
from types import SimpleNamespace

import pytest

from core.audit_log import AuditLog
from jarvis_platform import __main__ as M
from jarvis_platform.daemon import JarvisDaemon, MissionQueue, QState, intake
from tests.platform._provenance import ProvenanceAudit, seed


class FakeRt:
    def __init__(self, audit):
        self.audit = audit
        self.kill_switch = self

    def status(self):
        return SimpleNamespace(halted=False, detail="")

    def preflight(self):
        return {"blockers": []}


class RecordingEngine:
    def __init__(self):
        self.goals = []

    def create(self, goal):
        self.goals.append(goal)
        return f"mis_{len(self.goals)}"

    def run(self, mid, *ctx):
        return SimpleNamespace(state=SimpleNamespace(value="DONE"), reason="")


def daemon_for(queue, audit):
    eng = RecordingEngine()
    d = JarvisDaemon(rt=FakeRt(audit), engine=eng, queue=queue, sleep=lambda s: None)
    d.start()
    return d, eng


def refused(res, audit_rows, tid, words):
    ran = res["ran"]
    assert len(ran) == 1 and ran[0]["queue_id"] == tid and ran[0]["mission_id"] == ""
    assert ran[0]["outcome"] == "FAILED" and words in ran[0]["reason"]
    assert any(r[3] == "deny" and r[4].startswith("daemon.task_refused: ") and f"id={tid}" in r[4]
               and words in r[4] for r in audit_rows)


# ------------------------------------------------------------------ refusals
def test_a_row_without_provenance_is_refused_before_mission_creation(tmp_path):
    """Legacy row: written without a submit correlation id (as before JV-SEC-107)."""
    p = str(tmp_path / "q.db")
    q = MissionQueue(p)
    c = sqlite3.connect(p)
    c.execute("INSERT INTO queue (goal,priority,state,created_at) VALUES ('legacy goal',5,'QUEUED',1.0)")
    c.commit()
    c.close()
    audit = ProvenanceAudit()
    d, eng = daemon_for(q, audit)
    res = d.tick()
    refused(res, audit.rows(), 1, "provenance missing")
    assert eng.goals == []
    item = q.get(1)
    assert item.state is QState.FAILED and "provenance missing" in item.reason
    assert item.goal == "legacy goal"                                   # the record is kept


def test_enqueue_without_a_submit_correlation_id_is_refused():
    q = MissionQueue()
    with pytest.raises(ValueError, match="submit_corr required"):
        q.enqueue("raw work")
    assert sum(q.counts().values()) == 0


def test_a_changed_immutable_field_is_a_mismatch(tmp_path):
    audit = ProvenanceAudit()
    q = MissionQueue(str(tmp_path / "q.db"))
    for field, value in (("goal", "rm -rf something else"), ("repo", "/elsewhere"),
                         ("budget_json", '{"max_steps": 99999}'), ("actor", "cli:root"),
                         ("priority", 9), ("strategy", "other")):
        tid = seed(q, "fix the test", repo="/r", budget={"max_steps": 3}, audit=audit, actor="cli:x")
        q._c.execute(f"UPDATE queue SET {field}=? WHERE id=?", (value, tid))
        q._c.commit()
        d, eng = daemon_for(q, audit)
        res = d.tick()
        refused(res, audit.rows(), tid, "provenance mismatch")
        assert eng.goals == [] and q.get(tid).state is QState.FAILED, field


def test_a_matching_correlation_id_alone_is_not_enough(tmp_path):
    """A row that carries a real submit correlation id, but whose own fields were never
    authorized: the authorized row is removed and a different one takes its id."""
    audit = ProvenanceAudit()
    q = MissionQueue(str(tmp_path / "q.db"))
    tid = seed(q, "authorized goal", audit=audit)
    corr = q.get(tid).submit_corr
    q._c.execute("DELETE FROM queue WHERE id=?", (tid,))
    q._c.execute("INSERT INTO queue (goal,priority,state,created_at,submit_corr) "
                 "VALUES ('injected goal',5,'QUEUED',1.0,?)", (corr,))
    q._c.commit()
    d, eng = daemon_for(q, audit)
    res = d.tick()
    assert eng.goals == [] and res["ran"][0]["outcome"] == "FAILED"
    assert "provenance mismatch" in res["ran"][0]["reason"]


def test_an_authorization_bound_to_another_queue_entry_is_a_mismatch(tmp_path):
    """Same fields and correlation id, different queue entry: the task.queued row names the
    original id."""
    audit = ProvenanceAudit()
    q = MissionQueue(str(tmp_path / "q.db"))
    tid = seed(q, "authorized goal", audit=audit)
    row = q._c.execute("SELECT goal,priority,state,created_at,submit_corr FROM queue WHERE id=?",
                       (tid,)).fetchone()
    q._c.execute("DELETE FROM queue WHERE id=?", (tid,))
    q._c.execute("INSERT INTO queue (goal,priority,state,created_at,submit_corr) VALUES (?,?,?,?,?)", row)
    q._c.commit()
    new = q.list()[0].id
    assert new != tid
    d, eng = daemon_for(q, audit)
    res = d.tick()
    refused(res, audit.rows(), new, f"belongs to queue id {tid}")
    assert eng.goals == []


def test_one_submit_authorization_cannot_back_two_rows(tmp_path):
    audit = ProvenanceAudit()
    q = MissionQueue(str(tmp_path / "q.db"))
    tid = seed(q, "g", audit=audit)
    with pytest.raises(sqlite3.IntegrityError):
        q.enqueue("g", submit_corr=q.get(tid).submit_corr)


def test_a_deny_or_foreign_actor_row_is_not_an_authorization(tmp_path):
    from jarvis_platform.daemon.queue import item_binding
    audit = ProvenanceAudit()
    q = MissionQueue(str(tmp_path / "q.db"))
    tid = seed(q, "g", audit=ProvenanceAudit(), actor="cli:x")        # authorization elsewhere
    item = q.get(tid)
    good = intake.SUBMIT_PREFIX + item_binding(item)
    audit.record_authorization(item.submit_corr, "deny", good + "; forged", actor="cli:x")
    audit.record_authorization(item.submit_corr, "allow", good + "; forged", actor="cli:other")
    assert "provenance mismatch" in intake.submit_provenance_refusal(audit, item)
    audit.record_authorization(item.submit_corr, "allow", good + "; ok", actor="cli:x")
    assert intake.submit_provenance_refusal(audit, item) is None


def test_an_audit_read_failure_is_refused_as_unreadable(tmp_path):
    audit = ProvenanceAudit()
    q = MissionQueue(str(tmp_path / "q.db"))
    tid = seed(q, "g", audit=audit)

    class ReadFails(ProvenanceAudit):
        @property
        def conn(self):
            raise sqlite3.OperationalError("disk I/O error")
    broken = ReadFails()
    d, eng = daemon_for(q, broken)
    res = d.tick()
    assert eng.goals == [] and q.get(tid).state is QState.FAILED
    assert "provenance unreadable" in res["ran"][0]["reason"]
    assert "OperationalError" in q.get(tid).reason


def test_no_audit_log_is_refused_as_unreadable(tmp_path):
    q = MissionQueue(str(tmp_path / "q.db"))
    tid = seed(q, "g")
    d, eng = daemon_for(q, None)
    res = d.tick()
    assert eng.goals == [] and "audit log unavailable" in res["ran"][0]["reason"]
    assert q.get(tid).state is QState.FAILED


def test_r1_audit_read_failure_is_refused_as_unreadable(tmp_path):
    from core.state_client import RemoteAuditLog

    class Client:
        def call(self, verb, args):
            if verb == "AUDIT_RECORD":
                return {"row_hash": "0" * 64}
            raise OSError("state writer gone")
    q = MissionQueue(str(tmp_path / "q.db"))
    tid = seed(q, "g", audit=RemoteAuditLog(Client()))
    why = intake.submit_provenance_refusal(RemoteAuditLog(Client()), q.get(tid))
    assert why.startswith("provenance unreadable") and "OSError" in why


def test_r1_audit_valid_submission_passes_with_the_writer_actor_prefix(tmp_path):
    from core.state_client import RemoteAuditLog
    from core.state_protocol import ACTOR_PREFIX
    rows = {}

    class Client:
        def call(self, verb, args):
            if verb == "AUDIT_RECORD":
                rows.setdefault(args["correlation_id"], []).append(
                    {"seq": 1, "phase": "authorization", "actor": ACTOR_PREFIX + args["actor"],
                     "tool": None, "decision": args["decision"], "reason": args["reason"],
                     "risk_tier": None, "payload_json": "{}"})
                return {"row_hash": "0" * 64}
            cid = args["ids"][0]
            return {"rows": {cid: rows.get(cid, [])}, "rows_truncated": False}
    audit = RemoteAuditLog(Client())
    q = MissionQueue(str(tmp_path / "q.db"))
    tid = seed(q, "g", audit=audit, actor="api")
    assert intake.submit_provenance_refusal(audit, q.get(tid)) is None
    # the same rows without the writer's prefix are not the writer's rows
    for r in rows[q.get(tid).submit_corr]:
        r["actor"] = "api"
    assert "provenance mismatch" in intake.submit_provenance_refusal(audit, q.get(tid))


# ------------------------------------------------------------------ valid submissions
@pytest.fixture
def env(tmp_path, monkeypatch, b6_binding):
    app = tmp_path / "app"
    (app / "workspace").mkdir(parents=True)
    data = tmp_path / "data"
    data.mkdir()
    (tmp_path / "halt").mkdir()
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    home = tmp_path / "jhome"
    home.mkdir()
    monkeypatch.setenv("JARVIS_APPROVED_REPOS", str(repo))
    for k, v in {"JARVIS_HOME": home, "JARVIS_APP": app, "JARVIS_WORKSPACE": app / "workspace",
                 "JARVIS_DATA": data, "JARVIS_HALT_FILE": tmp_path / "halt" / "HALT",
                 "JARVIS_SAFETY_DB": data / "jarvis_safety.db",
                 "JARVIS_AUTONOMY_DB": data / "jarvis_autonomy.db",
                 "JARVIS_AUDIT_DB": data / "jarvis_audit.db"}.items():
        monkeypatch.setenv(k, str(v))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    for k in ("JARVIS_APPROVAL_SOCKET", "JARVIS_APPROVAL_OPERATOR_SOCKET", "JARVIS_API_BIND_LAN"):
        monkeypatch.delenv(k, raising=False)
    b6_binding(data / "jarvis_safety.db", tmp_path / "halt" / "HALT")
    return SimpleNamespace(tmp=tmp_path, data=data, repo=str(repo), audit_db=str(data / "jarvis_audit.db"))


def cli_queue_path(env):
    from jarvis_platform.daemon.queue import queue_db_path
    return queue_db_path(str(env.data))


def test_a_valid_cli_submission_runs(env, capsys):
    capsys.readouterr()
    assert M.main(["submit", "write the summary", "--repo", env.repo, "--max-steps", "4"]) == 0
    tid = int(capsys.readouterr().out.strip())
    q = MissionQueue(cli_queue_path(env))
    item = q.get(tid)
    assert item.submit_corr and item.actor.startswith("cli:")
    audit = AuditLog(env.audit_db)
    d, eng = daemon_for(q, audit)
    res = d.tick()
    assert res["ran"] == [{"queue_id": tid, "mission_id": "mis_1", "outcome": "DONE", "reason": ""}]
    assert eng.goals == ["write the summary"]
    assert audit.verify_chain()["intact"] is True


def test_a_valid_api_submission_runs(tmp_path, b6_binding, monkeypatch):
    import json
    import threading
    import urllib.request
    from core.autonomy import AutonomyDial
    from core.safety import KillSwitch
    from jarvis_platform.api import ApiContext, make_server
    b6_binding(tmp_path / "s.db", tmp_path / "halt" / "HALT")
    rt = SimpleNamespace(kill_switch=KillSwitch(str(tmp_path / "s.db"), str(tmp_path / "halt" / "HALT")),
                         autonomy=AutonomyDial(str(tmp_path / "a.db")),
                         audit=AuditLog(str(tmp_path / "au.db")))
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    monkeypatch.setenv("JARVIS_APPROVED_REPOS", str(repo))
    q = MissionQueue(str(tmp_path / "q.db"))
    tok = "t" * 43
    srv = make_server(ApiContext(rt=rt, token=tok, queue=q, executive=SimpleNamespace(handle=lambda m: None)),
                      "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/tasks",
                                     data=json.dumps({"goal": "api goal", "repo": str(repo)}).encode(),
                                     method="POST", headers={"X-Jarvis-Token": tok})
        with urllib.request.urlopen(req, timeout=5) as r:
            assert r.status == 201
            tid = json.loads(r.read())["id"]
    finally:
        srv.shutdown()
        srv.server_close()
    assert q.get(tid).actor == "api" and q.get(tid).submit_corr
    d, eng = daemon_for(q, rt.audit)
    res = d.tick()
    assert res["ran"][0]["outcome"] == "DONE" and eng.goals == ["api goal"]


# ------------------------------------------------------------------ migration + queue directory
OLD_SCHEMA = """
    CREATE TABLE queue (
      id INTEGER PRIMARY KEY AUTOINCREMENT, goal TEXT NOT NULL, priority INTEGER NOT NULL,
      state TEXT NOT NULL, mission_id TEXT NOT NULL DEFAULT '', reason TEXT NOT NULL DEFAULT '',
      strategy TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL,
      started_at REAL, finished_at REAL, repo TEXT NOT NULL DEFAULT '',
      budget_json TEXT NOT NULL DEFAULT '', actor TEXT NOT NULL DEFAULT '');
    INSERT INTO queue (goal,priority,state,created_at,repo,actor) VALUES ('pending one',5,'QUEUED',1.0,'/r','cli:a');
    INSERT INTO queue (goal,priority,state,created_at,mission_id) VALUES ('finished',5,'DONE',2.0,'mis_9');
    INSERT INTO queue (goal,priority,state,created_at,reason) VALUES ('crashed',5,'INTERRUPTED',3.0,'halted');
    INSERT INTO queue (goal,priority,state,created_at) VALUES ('pending two',9,'QUEUED',4.0);
"""


def old_queue_db(path):
    c = sqlite3.connect(path)
    c.executescript(OLD_SCHEMA)
    c.commit()
    c.close()


def test_migration_keeps_every_record_and_fails_pending_rows_without_provenance(tmp_path):
    from jarvis_platform.daemon.queue import (PROVENANCE_MIGRATION_REASON, legacy_queue_db_path,
                                              prepare_queue_db, queue_db_path)
    data = str(tmp_path)
    old_queue_db(legacy_queue_db_path(data))
    path = prepare_queue_db(data)
    assert path == queue_db_path(data) and os.path.isfile(path)
    assert not os.path.exists(legacy_queue_db_path(data))            # moved, not copied
    q = MissionQueue(path)
    got = {i.goal: i for i in q.list()}
    assert set(got) == {"pending one", "finished", "crashed", "pending two"}
    for g in ("pending one", "pending two"):
        assert got[g].state is QState.FAILED and got[g].reason == PROVENANCE_MIGRATION_REASON
        assert got[g].submit_corr == ""
    assert got["pending one"].repo == "/r" and got["pending one"].actor == "cli:a"
    assert (got["finished"].state, got["finished"].mission_id) == (QState.DONE, "mis_9")
    assert (got["crashed"].state, got["crashed"].reason) == (QState.INTERRUPTED, "halted")
    q.close()
    q2 = MissionQueue(prepare_queue_db(data))                         # second open: no change
    assert [(i.goal, i.state) for i in q2.list()] == [(i.goal, i.state) for i in MissionQueue(path).list()]
    # nothing runs; an operator requeue of a provenance-less row is refused at claim
    audit = ProvenanceAudit()
    d, eng = daemon_for(q2, audit)
    assert d.tick()["ran"] == [] and eng.goals == []
    crashed = got["crashed"].id
    assert q2.requeue(crashed, operator=True)
    res = d.tick()
    assert eng.goals == [] and "provenance missing" in res["ran"][0]["reason"]
    # a fresh audited submission runs
    tid = seed(q2, "pending one", audit=audit, repo="/r", actor="cli:a")
    assert d.tick()["ran"][0]["queue_id"] == tid and eng.goals == ["pending one"]


def test_two_different_queue_files_are_not_merged(tmp_path):
    from jarvis_platform.daemon.queue import (QueueLocationError, legacy_queue_db_path,
                                              prepare_queue_db, queue_db_path)
    data = str(tmp_path)
    old_queue_db(legacy_queue_db_path(data))
    os.makedirs(os.path.dirname(queue_db_path(data)))
    MissionQueue(queue_db_path(data)).close()
    with pytest.raises(QueueLocationError, match="not merged"):
        prepare_queue_db(data)
    assert os.path.isfile(legacy_queue_db_path(data)) and os.path.isfile(queue_db_path(data))


def test_cli_and_build_daemon_share_the_dedicated_queue(env, capsys):
    from jarvis_platform.daemon.queue import legacy_queue_db_path
    capsys.readouterr()
    assert M.main(["submit", "shared", "--repo", env.repo]) == 0
    tid = int(capsys.readouterr().out.strip())
    assert not os.path.exists(legacy_queue_db_path(str(env.data)))
    d = M.build_daemon()
    try:
        assert os.path.realpath(d.queue._c.execute("PRAGMA database_list").fetchone()[2]) == \
            os.path.realpath(cli_queue_path(env))
        assert d.queue.get(tid).goal == "shared"
    finally:
        d.queue.close()


@pytest.mark.skipif(os.name != "posix", reason="POSIX-only: owner-only 0700 queue directory")
def test_posix_queue_directory_is_owner_only(tmp_path):
    import stat
    from jarvis_platform.daemon.queue import QUEUE_DIR, prepare_queue_db
    data = str(tmp_path)
    old = os.umask(0o022)
    try:
        prepare_queue_db(data)
        d = os.path.join(data, QUEUE_DIR)
        assert stat.S_IMODE(os.stat(d).st_mode) == 0o700
        os.chmod(d, 0o755)                                            # loosened later: tightened again
        prepare_queue_db(data)
        assert stat.S_IMODE(os.stat(d).st_mode) == 0o700
    finally:
        os.umask(old)


def test_queue_directory_that_is_a_file_is_refused(tmp_path):
    from jarvis_platform.daemon.queue import QUEUE_DIR, QueueLocationError, prepare_queue_db
    (tmp_path / QUEUE_DIR).write_text("not a directory")
    with pytest.raises(QueueLocationError):
        prepare_queue_db(str(tmp_path))

def test_opening_an_old_queue_db_fails_its_pending_rows_and_keeps_them(tmp_path):
    p = str(tmp_path / "old.db")
    old_queue_db(p)
    q = MissionQueue(p)
    states = {i.goal: (i.state, i.reason) for i in q.list()}
    assert states["pending one"][0] is QState.FAILED and "JV-SEC-107" in states["pending one"][1]
    assert states["pending two"][0] is QState.FAILED
    assert states["finished"] == (QState.DONE, "") and states["crashed"] == (QState.INTERRUPTED, "halted")


def test_cli_submit_writes_the_dedicated_queue_directory(env, capsys):
    capsys.readouterr()
    assert M.main(["submit", "where does it go", "--repo", env.repo]) == 0
    assert os.path.isfile(os.path.join(str(env.data), "queue", "platform_queue.db"))
    assert not os.path.exists(os.path.join(str(env.data), "platform_queue.db"))