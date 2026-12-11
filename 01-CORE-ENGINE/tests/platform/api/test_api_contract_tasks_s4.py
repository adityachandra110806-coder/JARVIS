"""REVIEW-features S4: the /api/tasks routes are in apps/contract/api-contract.json, their real
responses validate against it, and a guard notices any server.py route missing from the contract.
Also REVIEW-features S5: the task view redacts secrets in goal / reason."""
import json
import os
import re
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from core.audit_log import AuditLog
from core.autonomy import AutonomyDial
from core.safety import KillSwitch
from jarvis_platform.api import ApiContext, make_server
from jarvis_platform.daemon import MissionQueue
from jarvis_platform.daemon.queue import QState

from test_api_contract_p7 import CONTRACT, check   # same directory (rootdir-relative import)

TOK = "k" * 43
SERVER_PY = os.path.join(os.path.dirname(__file__), "..", "..", "..", "jarvis_platform", "api", "server.py")
SECRET = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"


@pytest.fixture
def api(tmp_path, monkeypatch, b6_binding):
    data, home = tmp_path / "data", tmp_path / "jhome"
    data.mkdir()
    home.mkdir()
    halt = tmp_path / "halt" / "HALT"
    b6_binding(data / "s.db", halt)
    for k, v in {"JARVIS_HOME": home, "JARVIS_DATA": data, "JARVIS_APP": home / "app",
                 "JARVIS_HALT_FILE": halt, "JARVIS_SAFETY_DB": data / "s.db"}.items():
        monkeypatch.setenv(k, str(v))
    repo = tmp_path / "repos" / "good"
    (repo / ".git").mkdir(parents=True)
    monkeypatch.setenv("JARVIS_APPROVED_REPOS", str(repo))
    rt = SimpleNamespace(kill_switch=KillSwitch(str(data / "s.db"), str(halt)),
                         autonomy=AutonomyDial(str(data / "a.db")), audit=AuditLog(str(data / "au.db")))
    queue = MissionQueue(str(data / "q.db"))
    ctx = ApiContext(rt=rt, token=TOK, queue=queue, executive=SimpleNamespace(handle=lambda m: None))
    srv = make_server(ctx, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield SimpleNamespace(queue=queue, repo=repo, base=f"http://127.0.0.1:{srv.server_address[1]}")
    srv.shutdown()
    srv.server_close()


def call(api, method, path, body=None):
    req = urllib.request.Request(api.base + path, method=method, headers={"X-Jarvis-Token": TOK},
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def test_task_routes_match_the_contract(api):
    code, body = call(api, "POST", "/api/tasks", {"goal": "fix it", "repo": str(api.repo)})
    assert code == 201
    check("POST /api/tasks", code, body)
    tid = body["id"]
    check("POST /api/tasks", *call(api, "POST", "/api/tasks", {"goal": "x", "bogus": 1}))       # 400
    check("POST /api/tasks", *call(api, "POST", "/api/tasks",
                                   {"goal": "x", "repo": str(api.repo.parent)}))             # 403
    check("GET /api/tasks", *call(api, "GET", "/api/tasks"))
    check("GET /api/tasks", *call(api, "GET", "/api/tasks?state=NOPE"))                      # 400
    check("GET /api/tasks/{id}", *call(api, "GET", f"/api/tasks/{tid}"))
    check("GET /api/tasks/{id}", *call(api, "GET", "/api/tasks/999"))                        # 404
    check("POST /api/tasks/{id}/cancel", *call(api, "POST", f"/api/tasks/{tid}/cancel"))     # 200
    check("POST /api/tasks/{id}/cancel", *call(api, "POST", f"/api/tasks/{tid}/cancel"))     # 409
    check("POST /api/tasks/{id}/cancel", *call(api, "POST", "/api/tasks/999/cancel"))        # 404


def test_task_view_redacts_secrets_in_goal_and_reason(api):
    code, body = call(api, "POST", "/api/tasks", {"goal": f"use token {SECRET} please",
                                                  "repo": str(api.repo)})
    assert code == 201 and SECRET not in json.dumps(body)
    tid = body["id"]
    item = api.queue.claim_next()
    api.queue.finish(item.id, QState.FAILED, f"RuntimeError: auth failed with {SECRET}")
    code, body = call(api, "GET", f"/api/tasks/{tid}")
    assert code == 200 and SECRET not in json.dumps(body) and "RuntimeError" in body["reason"]
    check("GET /api/tasks/{id}", code, body)


def _server_routes():
    """(METHOD, contract path) for every route server._route dispatches."""
    src = open(SERVER_PY, encoding="utf-8").read()
    body = src[src.index("def _route("):]
    body = body[:body.index("\n    def ", 10)]
    get_part, post_part = body.split('return self._send(404, {"error": "not found"})', 1)
    out = set()
    for method, part in (("GET", get_part), ("POST", post_part)):
        for p in re.findall(r'path == "(/api/[^"]+)"', part):
            out.add((method, p))
        for p in re.findall(r're\.fullmatch\(r"(/api/[^"]+)"', part):
            out.add((method, re.sub(r"\([^)]*\)", "{id}", p)))
    return out


def test_every_server_route_is_in_the_contract():
    routes = _server_routes()
    assert ("POST", "/api/tasks/{id}/cancel") in routes and ("GET", "/api/tasks") in routes
    documented = set(CONTRACT["endpoints"]) | {CONTRACT["sse"]["endpoint"]}
    missing = sorted(f"{m} {p}" for m, p in routes if f"{m} {p}" not in documented)
    assert missing == [], f"server routes missing from apps/contract/api-contract.json: {missing}"
