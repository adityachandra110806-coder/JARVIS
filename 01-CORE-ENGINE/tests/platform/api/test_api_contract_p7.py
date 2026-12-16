"""P7: the server's real responses (and SSE frames) validate against apps/contract/api-contract.json,
the same file apps/desktop/src/api.ts is written to. Also pins MissionRunner reason prefixes ->
per-gate attribution and the app-side field names."""
import json
import os
import re
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from core.audit_log import AuditLog
from core.autonomy import AutonomyDial, AutonomyLevel
from core.mission_runner import StepOutcome, StepStatus
from core.safety import KillSwitch
from jarvis_platform.api import ApiContext, make_server
from jarvis_platform.bus import InMemoryBus
from jarvis_platform.daemon import DaemonState
from jarvis_platform.memory import MemoryItem, MemoryType, SQLiteMemory
from jarvis_platform.mission import MissionEngine, MissionStore
from jarvis_platform.mission import gates as G

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
CONTRACT_PATH = os.path.join(ROOT, "apps", "contract", "api-contract.json")
API_TS = os.path.join(ROOT, "apps", "desktop", "src", "api.ts")
TOK = "c" * 43

with open(CONTRACT_PATH, encoding="utf-8") as _f:
    CONTRACT = json.load(_f)


# ---------------------------------------------------------------- tiny schema validator
_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


def _is(t, v):
    if t == "integer":
        return isinstance(v, int) and not isinstance(v, bool)
    if t == "number":
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    return isinstance(v, _TYPES[t])


def validate(v, schema, path="$"):
    errs = []
    if "$ref" in schema:
        return validate(v, CONTRACT["definitions"][schema["$ref"]], path)
    if "enum" in schema and v not in schema["enum"]:
        errs.append(f"{path}: {v!r} not in {schema['enum']}")
    t = schema.get("type")
    if t is not None:
        ts = t if isinstance(t, list) else [t]
        if not any(_is(x, v) for x in ts):
            return errs + [f"{path}: {type(v).__name__} is not {ts}"]
    if isinstance(v, dict):
        for k in schema.get("required", []):
            if k not in v:
                errs.append(f"{path}: missing {k!r}")
        for k, sub in schema.get("properties", {}).items():
            if k in v:
                errs += validate(v[k], sub, f"{path}.{k}")
    if isinstance(v, list) and "items" in schema:
        for i, x in enumerate(v):
            errs += validate(x, schema["items"], f"{path}[{i}]")
    return errs


def check(endpoint, code, body):
    spec = CONTRACT["endpoints"][endpoint][str(code)]
    errs = validate(body, spec)
    assert not errs, f"{endpoint} {code}: {errs}\nbody={body}"


# ---------------------------------------------------------------- fixtures
class ScriptRunner:
    def __init__(self, script):
        self.script, self.n = script, 0

    def run_step(self, step, index=0):
        st, reason = self.script[min(self.n, len(self.script) - 1)]
        self.n += 1
        return StepOutcome(index, step.get("step_id", f"s{index}"), "cor", st, reason)


class Planner:
    def plan(self, goal, ctx):
        return {"steps": [{"step_id": "a", "action": "x", "risk_tier": 1, "description": "d"},
                          {"step_id": "b", "action": "y", "risk_tier": 1, "description": "d"}]}


@pytest.fixture
def env(tmp_path, b6_binding):
    b6_binding(tmp_path / "s.db", tmp_path / "halt" / "HALT")  # TEST-ONLY emulated B6 binding; no-op without B6
    rt = SimpleNamespace(
        kill_switch=KillSwitch(str(tmp_path / "s.db"), str(tmp_path / "halt" / "HALT")),
        autonomy=AutonomyDial(str(tmp_path / "a.db")), audit=AuditLog(str(tmp_path / "au.db")))
    rt.autonomy.set_level(AutonomyLevel.APPROVE_TO_ACT, "t", operator=True)
    bus = InMemoryBus()
    runner = ScriptRunner([(StepStatus.DISPATCHED, "ok"),
                           (StepStatus.DENIED, "scope_violation on /etc/x: governance file")])
    eng = MissionEngine(rt=rt, planner=Planner(), runner_factory=lambda m: runner, bus=bus,
                        store=MissionStore(), max_retries=0)
    mem = SQLiteMemory(str(tmp_path / "mem.db"))
    mem.put(MemoryItem(MemoryType.SEMANTIC, "executive", "nginx", "nginx is pre-authorized"))
    state = DaemonState()
    state.set_current({"queue_id": 1, "goal": "g", "mission_id": "M"})
    state.add_notice({"kind": "stalled", "key": "k", "message": "m", "severity": "info", "at": 1.0})
    state.set_queue({"QUEUED": 1}, [{"id": 1, "goal": "g", "priority": 0}])

    class Ex:
        def handle(self, m):
            return SimpleNamespace(text="ok", mission_id="M1")
    ctx = ApiContext(rt=rt, token=TOK, engine=eng, executive=Ex(), bus=bus, memory=mem, state=state)
    srv = make_server(ctx, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    yield SimpleNamespace(rt=rt, eng=eng, ctx=ctx, base=base)
    srv.shutdown()
    srv.server_close()


def call(env, method, path, body=None):
    req = urllib.request.Request(env.base + path, method=method, headers={"X-Jarvis-Token": TOK},
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


# ---------------------------------------------------------------- tests
def test_rest_responses_match_contract(env):
    mid = env.eng.create("do it")
    env.eng.run(mid)
    env.rt.audit.record_intent("c1", actor="t", tool="x", payload={})
    check("GET /api/state", *call(env, "GET", "/api/state"))
    check("GET /api/missions", *call(env, "GET", "/api/missions"))
    c, b = call(env, "GET", f"/api/missions/{mid}")
    check("GET /api/missions/{id}", c, b)
    c, b = call(env, "GET", "/api/missions/nope")
    check("GET /api/missions/{id}", c, b)
    check("GET /api/audit", *call(env, "GET", "/api/audit?limit=5"))
    check("GET /api/autonomy", *call(env, "GET", "/api/autonomy"))
    check("POST /api/autonomy", *call(env, "POST", "/api/autonomy", {"level": "PROPOSE"}))
    check("POST /api/autonomy", *call(env, "POST", "/api/autonomy", {"level": "ACT_AND_REPORT"}))
    check("POST /api/autonomy", *call(env, "POST", "/api/autonomy", {"level": "bogus"}))
    check("GET /api/approvals", *call(env, "GET", "/api/approvals"))
    check("POST /api/approvals/{id}", *call(env, "POST", "/api/approvals/abc", {"decision": "approve"}))
    check("GET /api/memory", *call(env, "GET", "/api/memory?q=nginx"))
    check("POST /api/chat", *call(env, "POST", "/api/chat", {"message": "hi"}))
    check("POST /api/chat", *call(env, "POST", "/api/chat", {"message": ""}))
    check("POST /api/halt", *call(env, "POST", "/api/halt"))


def test_sync_routes_match_contract(env):
    """P4 voice-phone: GET/POST /api/sync/changes (phone sync) validate against the contract."""
    from jarvis_platform.tools.batch2.sync import SyncStore, make_change
    key = b"contract-sync-key-0123456789"
    desk = SyncStore("desktop", key)
    env.ctx.sync_store = lambda: desk
    ch = make_change(key, "phone", "k", {"v": 1}, ts=100.5)
    c, b = call(env, "POST", "/api/sync/changes", {"changes": [ch]})
    assert c == 200 and b["applied"] == 1
    check("POST /api/sync/changes", c, b)
    bad = dict(ch, value="tampered")
    check("POST /api/sync/changes", *call(env, "POST", "/api/sync/changes", {"changes": [bad]}))
    c, b = call(env, "GET", "/api/sync/changes?since=0")
    assert c == 200 and len(b["changes"]) == 1
    check("GET /api/sync/changes", c, b)
    check("GET /api/sync/changes", *call(env, "GET", "/api/sync/changes?since=x"))
    env.ctx.sync_store = None
    check("GET /api/sync/changes", *call(env, "GET", "/api/sync/changes"))
    for ep in ("GET /api/sync/changes", "POST /api/sync/changes"):
        assert ep in CONTRACT["endpoints"]


def test_memory_contract_not_vacuous(env):
    _, b = call(env, "GET", "/api/memory?q=nginx")
    assert b["items"] and b["items"][0]["key"] == "nginx"


def test_mission_gates_are_recorded_not_guessed(env):
    mid = env.eng.create("g")
    env.eng.run(mid)
    steps = call(env, "GET", f"/api/missions/{mid}")[1]["steps"]
    assert len(steps) == 2
    # step 0 (no write_paths): every gate but scope passed; scope is checked separately below
    assert all(v["result"] == "pass" for k, v in steps[0]["gates"].items() if k != "scope")
    g = steps[1]["gates"]
    assert g["scope"]["result"] == "deny" and "scope_violation" in g["scope"]["reason"]
    assert g["killswitch"]["result"] == "pass" and g["autonomy"]["result"] == "pass"
    assert g["recovery"]["result"] == "not_reached" and g["audit"]["result"] == "not_reached"
    # the store holds it (not recomputed by the API)
    assert env.eng.store.step_gates(mid)[1]["scope"]["result"] == "deny"


_GOV1200_ALL_PASS = (
    "JV-GOV-1200 / JV-GOV-104 (COUNCIL-fix1215-w3 item 4): pins the old defect that a step "
    "with no write_paths records scope 'pass' although ScopeGuard checked no path; it is now "
    "'not_evaluated'")


@pytest.mark.xfail(strict=True, reason=_GOV1200_ALL_PASS)
def test_mission_gates_step_without_write_paths_all_pass(env):
    mid = env.eng.create("g")
    env.eng.run(mid)
    steps = call(env, "GET", f"/api/missions/{mid}")[1]["steps"]
    assert all(v["result"] == "pass" for v in steps[0]["gates"].values())


def test_sse_gate_event_matches_contract(env):
    req = urllib.request.Request(env.base + "/api/events", headers={"X-Jarvis-Token": TOK})
    seen = []
    with urllib.request.urlopen(req, timeout=10) as r:
        assert r.readline().startswith(b": connected")
        r.readline()
        mid = env.eng.create("g")
        t = threading.Thread(target=env.eng.run, args=(mid,))
        t.start()
        while len(seen) < 10:
            line = r.readline().decode()
            if line.startswith("event: gate.result"):
                data = json.loads(r.readline().decode()[len("data: "):])
                seen.append(data)
                errs = validate(data, CONTRACT["sse"]["event_data"])
                errs += validate(data["data"], CONTRACT["sse"]["types"]["gate.result"])
                assert not errs, errs
                assert data["type"] == "gate.result"
            if len(seen) == 10:     # 2 steps x 5 gates
                break
        t.join(5)
    assert {d["data"]["gate"] for d in seen} == {"killswitch", "autonomy", "scope", "recovery", "audit"}
    assert any(d["data"]["result"] == "deny" and d["data"]["gate"] == "scope" for d in seen)


@pytest.mark.parametrize("status,reason,gate", [
    ("denied", "forbidden service, not approvable by anyone: x", "recovery"),
    ("blocked", "blocked_by_autonomy: level too low", "autonomy"),
    ("denied", "scope_violation on /p: x", "scope"),
    ("denied", "tier 3 approval refused: no", "autonomy"),
    ("denied", "recovery approval refused: no", "recovery"),
    ("denied", "no recovery dispatcher injected: x", "recovery"),
    ("blocked", "blocked_by_recovery_budget: x", "recovery"),
    ("blocked", "blocked_by_approval_binding: x", "autonomy"),
    ("escalated", "resume state unknown for a side-effecting step", "audit"),
    ("blocked", "fail-closed: unexpected error before dispatch: X", "audit"),
])
def test_runner_reason_prefixes_pinned(status, reason, gate):
    g = G.gates_for(status, reason)
    assert [k for k, v in g.items() if v["result"] == "deny"] == [gate]
    assert G.classify(status, reason)["attributed"] is True


def test_runner_reasons_in_kernel_source_still_match_table():
    """Fail-visible: the prefixes G relies on must still be the wording mission_runner.py emits."""
    src = open(os.path.join(ROOT, "01-CORE-ENGINE", "core", "mission_runner.py"), encoding="utf-8").read()
    for needle in ("forbidden service, not approvable", "blocked_by_autonomy:", "scope_violation on",
                   "approval refused", "no recovery dispatcher injected", "blocked_by_recovery_",
                   "blocked_by_approval_binding:", "fail-closed: unexpected error"):
        assert needle in src, needle


def test_unrecognised_refusal_is_flagged_not_silent():
    g = G.gates_for("denied", "something new")
    assert g["audit"]["result"] == "deny" and "inferred" in g["audit"]["reason"]


@pytest.mark.xfail(strict=True, reason=_GOV1200_ALL_PASS)
def test_dispatched_gates_all_pass_without_a_step():
    assert all(v["result"] == "pass" for v in G.gates_for("dispatched", "ok").values())


def test_client_api_ts_uses_contract_names():
    ts = open(API_TS, encoding="utf-8").read()
    d = CONTRACT["definitions"]
    for lvl in d["Level"]["enum"] + d["Gate"]["enum"] + d["GateResult"]["properties"]["result"]["enum"]:
        assert f'"{lvl}"' in ts, lvl
    for ref in ("Step", "MissionSummary", "Mission"):
        for field in d[ref]["properties"]:
            assert re.search(rf"\b{field}\b", ts), (ref, field)
    audit_fields = CONTRACT["endpoints"]["GET /api/audit"]["200"]["properties"]["rows"]["items"]["properties"]
    for field in audit_fields:
        assert re.search(rf"\b{field}\b", ts), field
    for path in ("/api/state", "/api/chat", "/api/missions", "/api/audit", "/api/autonomy", "/api/halt",
                 "/api/approvals", "/api/memory", "/api/events"):
        assert path in ts, path
    for field in ("rows", "missions", "approvals", "items", "broker"):
        assert re.search(rf"\b{field}\b", ts), field
    assert "api-contract.json" in ts   # the client names its source of truth


def test_objection_log_status_is_in_the_contract_and_shown_by_both_apps(env):
    """Owner decision 6 / review 2026-12-10 problem 2: /api/state carries `objection_log` and BOTH
    apps render it (the desktop header pill and the phone status block)."""
    st = CONTRACT["endpoints"]["GET /api/state"]["200"]
    assert "objection_log" in st["required"] and st["properties"]["objection_log"]["type"] == "string"
    code, body = call(env, "GET", "/api/state")
    assert code == 200 and isinstance(body["objection_log"], str)
    ts = open(API_TS, encoding="utf-8").read()
    assert re.search(r"\bobjection_log\s*:\s*string\b", ts)
    app = open(os.path.join(ROOT, "apps", "desktop", "src", "App.tsx"), encoding="utf-8").read()
    assert "state?.objection_log" in app and "objection log:" in app
    phone = open(os.path.join(ROOT, "apps", "phone", "app.js"), encoding="utf-8").read()
    assert "s.objection_log" in phone and "objection log:" in phone