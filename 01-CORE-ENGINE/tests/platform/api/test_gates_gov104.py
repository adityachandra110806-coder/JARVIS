"""JV-GOV-104 (COUNCIL-fix1215-w3 item 4): the per-gate record says scope `not_evaluated`, not
`pass`, for a step that declared no write_paths, at both call sites (the engine's recording site
and the API's fallback for rows written before per-gate recording). Scope denial and
`not_reached` are preserved."""
import json
import threading
import urllib.request
from types import SimpleNamespace

import pytest

from core.audit_log import AuditLog
from core.autonomy import AutonomyDial, AutonomyLevel
from core.mission_runner import StepOutcome, StepStatus
from core.safety import KillSwitch
from jarvis_platform.api import ApiContext, make_server
from jarvis_platform.bus import InMemoryBus
from jarvis_platform.mission import MissionEngine, MissionStore
from jarvis_platform.mission import gates as G

TOK = "d" * 43
NO_WP = {"step_id": "a", "action": "x", "risk_tier": 1, "description": "d"}
EMPTY_WP = dict(NO_WP, step_id="b", write_paths=[])
WITH_WP = dict(NO_WP, step_id="c", write_paths=["workspace/out.txt"])


# ------------------------------------------------------------ gates_for (unit)
@pytest.mark.parametrize("step", [NO_WP, EMPTY_WP, None], ids=["absent", "empty", "unknown"])
def test_scope_not_evaluated_without_write_paths(step):
    g = G.gates_for("dispatched", "ok", step)
    assert g["scope"] == {"result": "not_evaluated", "reason": "step declared no write_paths"}
    assert all(g[k]["result"] == "pass" for k in G.GATES if k != "scope")


def test_scope_pass_with_declared_write_paths():
    g = G.gates_for("dispatched", "ok", WITH_WP)
    assert all(v["result"] == "pass" for v in g.values())


def test_scope_not_evaluated_when_a_later_gate_refused():
    g = G.gates_for("blocked", "blocked_by_recovery_budget: x", NO_WP)
    assert g["scope"]["result"] == "not_evaluated" and g["recovery"]["result"] == "deny"
    assert G.gates_for("blocked", "blocked_by_recovery_budget: x", WITH_WP)["scope"]["result"] == "pass"


@pytest.mark.parametrize("step", [NO_WP, WITH_WP])
def test_earlier_refusal_keeps_scope_not_reached(step):
    g = G.gates_for("blocked", "blocked_by_autonomy: level too low", step)
    assert g["autonomy"]["result"] == "deny" and g["scope"]["result"] == "not_reached"


@pytest.mark.parametrize("step", [NO_WP, WITH_WP])
def test_scope_denial_is_preserved(step):
    g = G.gates_for("denied", "scope_violation on /etc/x: governance file", step)
    assert g["scope"]["result"] == "deny" and "scope_violation" in g["scope"]["reason"]
    assert g["recovery"]["result"] == "not_reached"


# ------------------------------------------------------------ both call sites
class _Runner:
    def run_step(self, step, index=0):
        return StepOutcome(index, step.get("step_id", f"s{index}"), "cor", StepStatus.DISPATCHED, "ok")


class _Planner:
    def plan(self, goal, ctx):
        return {"steps": [dict(NO_WP), dict(EMPTY_WP), dict(WITH_WP)]}


@pytest.fixture
def env(tmp_path, b6_binding):
    b6_binding(tmp_path / "s.db", tmp_path / "halt" / "HALT")  # TEST-ONLY emulated B6 binding
    rt = SimpleNamespace(
        kill_switch=KillSwitch(str(tmp_path / "s.db"), str(tmp_path / "halt" / "HALT")),
        autonomy=AutonomyDial(str(tmp_path / "a.db")), audit=AuditLog(str(tmp_path / "au.db")))
    rt.autonomy.set_level(AutonomyLevel.APPROVE_TO_ACT, "t", operator=True)
    eng = MissionEngine(rt=rt, planner=_Planner(), runner_factory=lambda m: _Runner(),
                        bus=InMemoryBus(), store=MissionStore(), max_retries=0)
    ctx = ApiContext(rt=rt, token=TOK, engine=eng, bus=InMemoryBus())
    srv = make_server(ctx, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield SimpleNamespace(eng=eng, base=f"http://127.0.0.1:{srv.server_address[1]}")
    srv.shutdown()
    srv.server_close()


def _get(env, path):
    req = urllib.request.Request(env.base + path, headers={"X-Jarvis-Token": TOK})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


def test_engine_records_scope_from_the_actual_step(env):
    mid = env.eng.create("g")
    env.eng.run(mid)
    recorded = env.eng.store.step_gates(mid)
    assert [g["scope"]["result"] for g in recorded] == ["not_evaluated", "not_evaluated", "pass"]


def test_api_fallback_for_unrecorded_rows_uses_the_actual_step(env):
    mid = env.eng.create("g")
    env.eng.store.update(mid, plan={"steps": [dict(NO_WP), dict(EMPTY_WP), dict(WITH_WP)]})
    for i, sid in enumerate(("a", "b", "c")):
        env.eng.store.log_step(mid, i, sid, "dispatched", "ok", None)   # legacy row: no gates_json
    steps = _get(env, f"/api/missions/{mid}")["steps"]
    assert [s["gates"]["scope"]["result"] for s in steps] == ["not_evaluated", "not_evaluated", "pass"]


def test_api_fallback_without_a_matching_step_is_not_evaluated(env):
    mid = env.eng.create("g")
    env.eng.store.update(mid, plan={"steps": [dict(WITH_WP)]})
    env.eng.store.log_step(mid, 0, "other", "dispatched", "ok", None)   # step id does not match
    steps = _get(env, f"/api/missions/{mid}")["steps"]
    assert steps[0]["gates"]["scope"]["result"] == "not_evaluated"
