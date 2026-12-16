"""Roadmap WP-02 task intake (AUD-1211-003; Owner Decision 39): the /api/tasks routes.
Token-protected, input-validated, every write audited with the actor; they only touch queue rows."""
import json
import os
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from core.audit_log import AuditLog
from core.autonomy import AutonomyDial
from core.safety import KillSwitch
from jarvis_platform.api import ApiContext, make_server
from jarvis_platform.daemon import MissionQueue, QState
from tests.platform._provenance import seed

TOK = "t" * 43


@pytest.fixture
def api(tmp_path, b6_binding, monkeypatch):
    b6_binding(tmp_path / "s.db", tmp_path / "halt" / "HALT")  # TEST-ONLY emulated B6 binding; no-op without B6
    rt = SimpleNamespace(
        kill_switch=KillSwitch(str(tmp_path / "s.db"), str(tmp_path / "halt" / "HALT")),
        autonomy=AutonomyDial(str(tmp_path / "a.db")),
        audit=AuditLog(str(tmp_path / "au.db")))
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    # Phase 4: the fixture repo is approved the way an operator does it (approved-repo registry)
    monkeypatch.setenv("JARVIS_APPROVED_REPOS", str(repo))
    queue = MissionQueue(str(tmp_path / "q.db"))
    ran = []
    ctx = ApiContext(rt=rt, token=TOK, queue=queue,
                     executive=SimpleNamespace(handle=lambda m: ran.append(m)))
    srv = make_server(ctx, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield SimpleNamespace(ctx=ctx, rt=rt, queue=queue, repo=str(repo), ran=ran, tmp=tmp_path,
                          real_repo=os.path.realpath(str(repo)),
                          base=f"http://127.0.0.1:{srv.server_address[1]}")
    srv.shutdown()
    srv.server_close()


def call(api, method, path, body=None, token=TOK, raw=None):
    h = {"X-Jarvis-Token": token} if token else {}
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None
                                        else (b"" if method == "POST" else None))
    req = urllib.request.Request(api.base + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def audit_rows(api):
    return api.rt.audit.conn.execute(
        "SELECT phase, actor, tool, decision, reason FROM audit_log ORDER BY seq").fetchall()


def test_401_without_or_with_a_wrong_token_and_nothing_is_written(api):
    tid = seed(api.queue, "existing", repo=api.real_repo, actor="cli:x")
    for token in (None, "x" * 43):
        assert call(api, "POST", "/api/tasks", {"goal": "g", "repo": api.repo}, token=token)[0] == 401
        assert call(api, "GET", "/api/tasks", token=token)[0] == 401
        assert call(api, "GET", f"/api/tasks/{tid}", token=token)[0] == 401
        assert call(api, "POST", f"/api/tasks/{tid}/cancel", token=token)[0] == 401
    assert api.queue.counts()["QUEUED"] == 1 and api.queue.get(tid).state is QState.QUEUED
    assert audit_rows(api) == []


def test_submit_list_get_cancel_roundtrip_is_audited_with_the_actor(api):
    code, b = call(api, "POST", "/api/tasks", {"goal": "  investigate the failing test ", "repo": api.repo,
                                                "max_minutes": 30, "max_cost": 2.5, "max_steps": 10})
    assert code == 201
    tid = b["id"]
    budget = {"wall_clock_s": 1800.0, "max_cost_usd": 2.5, "max_steps": 10}
    assert b["task"]["state"] == "QUEUED" and b["task"]["goal"] == "investigate the failing test"
    assert b["task"]["repo"] == api.real_repo and b["task"]["budget"] == budget and b["task"]["actor"] == "api"
    code, lst = call(api, "GET", "/api/tasks")
    assert code == 200 and [t["id"] for t in lst["tasks"]] == [tid]
    assert call(api, "GET", "/api/tasks?state=queued")[1]["tasks"][0]["id"] == tid
    assert call(api, "GET", "/api/tasks?state=DONE")[1]["tasks"] == []
    code, one = call(api, "GET", f"/api/tasks/{tid}")
    assert code == 200 and one == b["task"]
    # durable: a second connection to the same file (a restarted daemon) sees the row
    assert MissionQueue(str(api.tmp / "q.db")).get(tid).budget == budget

    code, c = call(api, "POST", f"/api/tasks/{tid}/cancel")
    assert code == 200 and c == {"id": tid, "cancelled": True, "state": "CANCELLED"}
    assert api.queue.get(tid).state is QState.CANCELLED
    code, c = call(api, "POST", f"/api/tasks/{tid}/cancel")              # not QUEUED any more
    assert code == 409 and c["cancelled"] is False and "only a QUEUED task" in c["error"]

    rows = audit_rows(api)
    assert {(r[0], r[1], r[2]) for r in rows} == {("authorization", "api", None)}
    assert [(r[3], r[4].split(":")[0]) for r in rows] == [
        ("allow", "task.submit"), ("info", "task.queued"), ("allow", "task.cancel")]
    assert f"id={tid}" in rows[1][4] and rows[2][4] == f"task.cancel: id={tid}"
    assert api.rt.audit.verify_chain()["intact"] is True
    assert api.ran == []                                                 # intake ran nothing


@pytest.mark.parametrize("body", [
    {},
    {"repo": "{repo}"},                                      # no goal
    {"goal": "", "repo": "{repo}"},
    {"goal": "   ", "repo": "{repo}"},
    {"goal": 5, "repo": "{repo}"},
    {"goal": "g" * 8001, "repo": "{repo}"},                  # over the 8000 limit
    {"goal": "g"},                                           # no repo
    {"goal": "g", "repo": ""},
    {"goal": "g", "repo": 7},
    {"goal": "g", "repo": "{repo}/does-not-exist"},
    {"goal": "g", "repo": "relative/path"},
    {"goal": "g", "repo": "{file}"},                         # a file, not a directory
    {"goal": "g", "repo": "{repo}", "max_minutes": 0},
    {"goal": "g", "repo": "{repo}", "max_minutes": "30"},
    {"goal": "g", "repo": "{repo}", "max_cost": -1},
    {"goal": "g", "repo": "{repo}", "max_cost": True},
    {"goal": "g", "repo": "{repo}", "max_steps": 2.5},
    {"goal": "g", "repo": "{repo}", "max_steps": 0},
    {"goal": "g", "repo": "{repo}", "priority": 99},         # unknown field
    {"goal": "g", "repo": "{repo}", "actor": "root"},        # the actor is never taken from the body
    {"goal": "g", "repo": "{repo}", "operator": True},
])
def test_400_on_bad_input_and_nothing_is_queued_or_audited(api, body):
    f = api.tmp / "a-file"
    f.write_text("x")
    body = {k: (v.replace("{repo}", api.repo).replace("{file}", str(f)) if isinstance(v, str) else v)
            for k, v in body.items()}
    code, b = call(api, "POST", "/api/tasks", body)
    assert code == 400 and b["error"]
    assert sum(api.queue.counts().values()) == 0 and audit_rows(api) == []


def test_400_on_a_body_that_is_not_a_json_object(api):
    assert call(api, "POST", "/api/tasks", raw=b"not json")[0] == 400
    assert call(api, "POST", "/api/tasks", raw=b'["goal"]')[0] == 400
    assert call(api, "GET", "/api/tasks?state=bogus")[0] == 400
    assert sum(api.queue.counts().values()) == 0


def test_goal_at_the_limit_is_accepted(api):
    code, b = call(api, "POST", "/api/tasks", {"goal": "g" * 8000, "repo": api.repo})
    assert code == 201 and b["task"]["budget"] == {}


@pytest.mark.parametrize("tid", ["999", "0", "abc", "1x", "9999999999999"])
def test_404_for_an_unknown_id(api, tid):
    seed(api.queue, "existing", repo=api.real_repo, actor="")
    assert call(api, "GET", f"/api/tasks/{tid}") == (404, {"error": "unknown task"})
    code, b = call(api, "POST", f"/api/tasks/{tid}/cancel")
    assert code == 404 and b["error"] == "unknown task"
    assert api.queue.counts()["QUEUED"] == 1 and audit_rows(api) == []


def test_cancel_of_a_running_task_is_409_and_points_to_halt(api):
    tid = call(api, "POST", "/api/tasks", {"goal": "long job", "repo": api.repo})[1]["id"]
    assert api.queue.claim_next().id == tid
    n = len(audit_rows(api))
    code, b = call(api, "POST", f"/api/tasks/{tid}/cancel")
    assert code == 409 and "RUNNING" in b["error"] and "halt" in b["error"]
    assert api.queue.get(tid).state is QState.RUNNING and len(audit_rows(api)) == n


def test_submit_is_refused_while_halted_but_cancel_still_works(api):
    tid = call(api, "POST", "/api/tasks", {"goal": "queued before the halt", "repo": api.repo})[1]["id"]
    assert call(api, "POST", "/api/halt")[0] == 200
    code, b = call(api, "POST", "/api/tasks", {"goal": "g", "repo": api.repo})
    assert code == 503 and "halted" in b["error"]
    assert api.queue.counts()["QUEUED"] == 1
    assert call(api, "GET", "/api/tasks")[0] == 200
    assert call(api, "POST", f"/api/tasks/{tid}/cancel")[0] == 200      # removing work stays possible


def test_no_audit_row_no_write(api):
    tid = seed(api.queue, "existing", repo=api.real_repo, actor="")

    class Broken:
        def record_authorization(self, *a, **k):
            raise OSError("read-only file system")
    api.rt.audit = Broken()
    code, b = call(api, "POST", "/api/tasks", {"goal": "g", "repo": api.repo})
    assert code == 503 and "audit log not writable" in b["error"]
    code, b = call(api, "POST", f"/api/tasks/{tid}/cancel")
    assert code == 503 and "audit log not writable" in b["error"]
    assert api.queue.counts()["QUEUED"] == 1 and api.queue.get(tid).state is QState.QUEUED


def test_a_runtime_with_no_audit_log_gets_503_and_nothing_changes(api):
    """Review F1: Runtime.audit is None on a store blocker. Cancel has no halt check, so the
    missing audit log itself must refuse both writes."""
    tid = seed(api.queue, "existing", repo=api.real_repo, actor="")
    api.rt.audit = None
    assert api.rt.kill_switch.status().halted is False                   # not saved by the halt check
    code, b = call(api, "POST", "/api/tasks", {"goal": "g", "repo": api.repo})
    assert code == 503 and "audit log unavailable: task not queued" in b["error"]
    code, b = call(api, "POST", f"/api/tasks/{tid}/cancel")
    assert code == 503 and b["cancelled"] is False
    assert "audit log unavailable: task not cancelled" in b["error"]
    assert api.queue.counts()["QUEUED"] == 1 and api.queue.get(tid).state is QState.QUEUED
    del api.rt.audit                                                     # no attribute at all: same answer
    assert call(api, "POST", "/api/tasks", {"goal": "g", "repo": api.repo})[0] == 503
    assert call(api, "POST", f"/api/tasks/{tid}/cancel")[0] == 503
    assert api.queue.counts()["QUEUED"] == 1 and api.queue.get(tid).state is QState.QUEUED
    assert call(api, "GET", "/api/tasks")[0] == 200                      # reading still works


def test_while_halted_the_repo_is_not_looked_at(api):
    """Review F5: the halt answer comes before validation, so a halted API is no directory probe."""
    assert call(api, "POST", "/api/halt")[0] == 200
    for repo in (api.repo, str(api.tmp / "does-not-exist")):
        code, b = call(api, "POST", "/api/tasks", {"goal": "g", "repo": repo})
        assert code == 503 and "halted" in b["error"]


def test_503_when_no_queue_is_wired(api):
    api.ctx.queue = None
    assert call(api, "GET", "/api/tasks")[0] == 503
    assert call(api, "GET", "/api/tasks/1")[0] == 503
    assert call(api, "POST", "/api/tasks", {"goal": "g", "repo": api.repo})[0] == 503
    assert call(api, "POST", "/api/tasks/1/cancel")[0] == 503
