"""Audit 2026-12-10 fixes (P2 brain + cross-cut item 14), on the objects build_daemon() really builds:
real Runtime, real MissionRunner (kernel gates), real ToolDispatcher, _PlannerAdapter. Only the LLM
client is a stand-in."""
import json

import pytest

from core.autonomy import AutonomyLevel
from core.objection import ObjectionLog
from jarvis_platform import __main__ as M
from jarvis_platform.executive import ExecutiveAgent
from jarvis_platform.memory import SQLiteMemory
from jarvis_platform.mission import MissionState
from jarvis_platform.mission.engine import AWAITING_APPROVAL
from jarvis_platform.planner.factory import PlanRefused, plan_with_catalog
from jarvis_platform.planner.providers import ClaudeProvider, FakeProvider
from jarvis_platform.tools.dispatcher import ToolDispatcher
from jarvis_platform.tools._common import ToolError
from jarvis_platform.tools.outcome import (CheckedDispatcher, ToolFailed, ToolSafetyRefused,
                                           check_result, is_non_retriable, tool_catalog)


class Client:
    """Stand-in Anthropic client: returns the given plan text(s), records every request."""

    def __init__(self, *plans):
        self.texts = [json.dumps(p) for p in plans]
        self.seen = []
        self.messages = self

    def create(self, **kw):
        self.seen.append(kw)
        text = self.texts[min(len(self.seen) - 1, len(self.texts) - 1)]
        return type("R", (), {"content": [type("B", (), {"text": text})()]})()


class Tools:
    """A small real ToolDispatcher whose tool bodies count their calls."""

    def __init__(self):
        self.calls = []

        def tool(name, tier, result=None, raises=None):
            def run(args):
                self.calls.append(name)
                if raises is not None:
                    raise raises
                return {"ok": True} if result is None else dict(result)
            return {"action": name, "tier": tier, "scopes": [], "run": run, "description": f"{name} tool"}

        self.disp = ToolDispatcher([
            tool("t_read", 0), tool("t_write", 1), tool("t_admin", 3), tool("t_admin2", 3),
            tool("t_fail", 1, {"ok": False, "returncode": 2, "stderr": "boom"}),
            tool("t_refuse", 1, {"ok": False, "error": "PermissionError: service 'x' is not named in config: refused"}),
            tool("t_toolerror", 1, raises=ToolError("argument resolves outside the workspace root: refused")),
            tool("t_crash", 1, raises=ValueError("transient")),
        ])


def daemon(monkeypatch, provider=None, dispatcher=None, level=AutonomyLevel.ACT_AND_REPORT):
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    d = M.build_daemon(dispatcher=dispatcher)
    if provider is not None:
        d.engine.planner.provider = provider
    d.rt.autonomy.set_level(level, by="test-operator", operator=True)
    return d


def run_goal(d, goal="do the thing", context=None):
    return d.engine.run(d.engine.create(goal), context)


def audit_rows(d):
    return d.rt.audit._conn().execute(
        "SELECT phase, decision, reason, risk_tier, payload_json FROM audit_log ORDER BY seq").fetchall()


def plan_of(*steps):
    return {"goal": "g", "steps": [dict(step_id=f"s{i}", **s) for i, s in enumerate(steps)]}


# ---- items 1, 3, 4: the planner is given the production tool list (with tiers)
def test_production_planner_sees_real_tools_with_tiers(env, monkeypatch):
    client = Client(plan_of({"action": "memory_recall", "args": {"namespace": "n", "query": "q"}}))
    d = daemon(monkeypatch, ClaudeProvider(client=client))
    rec = run_goal(d)
    system = client.seen[0]["system"]
    assert "(none)" not in system
    assert "- memory_recall (tier 0)" in system and "- app_run (tier 3)" in system
    assert "- app_write_files (tier 2)" in system                     # item 11
    assert rec.plan["steps"][0]["risk_tier"] == 0 and rec.state is MissionState.DONE


def test_fake_provider_plans_real_tool_names_in_production(env, monkeypatch):
    d = daemon(monkeypatch)                     # JARVIS_PLANNER_PROVIDER=fake, no context supplied
    rec = d.engine.plan(d.engine.create("research python and write a report"))
    assert rec.state is MissionState.PLANNED
    cat = tool_catalog(d.engine.planner.dispatcher)
    assert [s["action"] for s in rec.plan["steps"]] == sorted(cat)[:3]
    assert all(s["risk_tier"] == cat[s["action"]]["tier"] for s in rec.plan["steps"])


def test_made_up_action_refused_at_planning(env, monkeypatch):
    client = Client(plan_of({"action": "rm_rf_everything", "args": {}, "risk_tier": 1}))
    t = Tools()
    d = daemon(monkeypatch, ClaudeProvider(client=client), t.disp)
    rec = run_goal(d)
    assert rec.state is MissionState.FAILED and rec.reason.startswith("planning failed: PlanRefused")
    assert "rm_rf_everything" in rec.reason
    assert len(client.seen) == 1 and t.calls == [] and d.engine.store.steps(rec.mission_id) == []


def test_caller_tools_can_only_narrow_the_catalog():
    cat = {"a": {"tier": 0}, "b": {"tier": 1}}
    p = plan_with_catalog(FakeProvider(), "g", {"tools": ["a", "zzz"]}, cat)
    assert [s["action"] for s in p["steps"]] == ["a"]
    with pytest.raises(PlanRefused):
        plan_with_catalog(FakeProvider(plan=plan_of({"action": "b"})), "g", {"tools": ["a"]}, cat)


def test_high_risk_cap_applies_to_tier3_tools(env, monkeypatch):
    t = Tools()
    four = plan_of(*[{"action": "t_admin", "args": {}}] * 4)
    d = daemon(monkeypatch, FakeProvider(plan=four), t.disp)
    rec = run_goal(d)
    assert rec.state is MissionState.FAILED and "high-risk" in rec.reason and t.calls == []
    three_low = plan_of(*[{"action": "t_write", "args": {}}] * 4)       # tier 1: not capped
    d.engine.planner.provider = FakeProvider(plan=three_low)
    assert run_goal(d).state is MissionState.DONE


# ---- item 2: the registered tier is a floor, before the kernel gates
def test_understated_tier_is_floored_and_gated(env, monkeypatch):
    t = Tools()
    forged = plan_of({"action": "t_admin", "args": {}, "risk_tier": 0, "side_effect_free": True})
    d = daemon(monkeypatch, FakeProvider(plan=forged), t.disp)
    rec = run_goal(d)
    assert rec.plan["steps"][0]["risk_tier"] == 3                # what the gates and the audit saw
    assert t.calls == []                                         # never reached the tool
    (idx, sid, status, reason), = d.engine.store.steps(rec.mission_id)
    assert status == "denied" and reason.startswith("tier 3 approval refused")
    rows = audit_rows(d)
    tiers = [r[3] for r in rows if r[3] is not None]
    assert tiers and set(tiers) == {3}                           # no audit row carries the forged 0
    assert not any(r[0] == "outcome" for r in rows)


def test_audit_trail_carries_effective_tier(env, monkeypatch):
    seen = []
    t = Tools()
    forged = plan_of({"action": "t_admin", "args": {}, "risk_tier": 0})
    d = daemon(monkeypatch, FakeProvider(plan=forged), t.disp)
    from core.mission_runner import MissionRunner, ledger_path
    from core.idempotency import IdempotencyLedger

    def approver(step, reasons):
        seen.append((step.get("risk_tier"), list(reasons)))
        return False, "test operator declined", "test-operator"
    d.engine.runner_factory = lambda mid: MissionRunner(
        d.rt, mid, d.engine.planner.dispatcher, ledger=IdempotencyLedger(ledger_path(d.rt)),
        approver=approver)
    rec = run_goal(d)
    assert seen and seen[0][0] == 3 and t.calls == []
    assert "tier 3 approval refused" in rec.reason


def test_declared_tier_above_floor_is_kept_and_bad_tier_refused():
    cat = {"a": {"tier": 1}}
    p = plan_with_catalog(FakeProvider(plan=plan_of({"action": "a", "risk_tier": 2})), "g", {}, cat)
    assert p["steps"][0]["risk_tier"] == 2
    for bad in ("0", True, 1.5, None):
        with pytest.raises(PlanRefused):
            plan_with_catalog(FakeProvider(plan=plan_of({"action": "a", "risk_tier": bad})), "g", {}, cat)


# ---- item 5: no approver in production -> fail closed, but a clear status
def test_no_approver_reports_awaiting_approval_not_generic_failure(env, monkeypatch):
    t = Tools()
    d = daemon(monkeypatch, FakeProvider(plan=plan_of({"action": "t_admin", "args": {}})), t.disp)
    # JV-ARCH-503: the mission path needs the trusted test override (production chat is answer-only)
    ex = ExecutiveAgent(engine=d.engine, memory=SQLiteMemory(), chat_missions=True)
    r = ex.handle("deploy the thing")
    rec = d.engine.store.get(r.mission_id)
    assert rec.state is MissionState.FAILED                       # still fail closed
    assert rec.reason.startswith(AWAITING_APPROVAL) and "F-102" in rec.reason
    assert t.calls == [] and rec.retries == 0                     # nothing ran, nothing auto-approved
    assert "awaiting approval: no approver configured (F-102 pending)" in r.text
    assert "mission failed" not in r.text


# ---- item 14: a tool that reports ok=False is FAILED, never success
def test_ok_false_tool_result_is_failed_in_audit_and_mission_not_done(env, monkeypatch):
    t = Tools()
    d = daemon(monkeypatch, FakeProvider(plan=plan_of({"action": "t_fail", "args": {}})), t.disp)
    d.engine.max_retries = 0
    rec = run_goal(d)
    assert rec.state is MissionState.FAILED and "ToolFailed" in rec.reason
    (idx, sid, status, reason), = d.engine.store.steps(rec.mission_id)
    assert status == "failed"
    outcomes = [r for r in audit_rows(d) if r[0] == "outcome"]
    assert len(outcomes) == 1 and outcomes[0][1] == "error" and outcomes[0][2].startswith("ToolFailed")
    from core.audit_log import ActionStatus
    corr = d.rt.audit._conn().execute("SELECT correlation_id FROM audit_log WHERE phase='outcome'").fetchone()[0]
    assert d.rt.audit.reconstruct(corr).status is ActionStatus.FAILED


def test_check_result_classifies_failure_and_refusal():
    assert check_result("a", {"ok": True}) == {"ok": True}
    assert check_result("a", "text") == "text" and check_result("a", {"x": 1}) == {"x": 1}
    with pytest.raises(ToolFailed):
        check_result("a", {"ok": False, "returncode": 1})
    with pytest.raises(ToolSafetyRefused) as ei:
        check_result("infra.heal", {"ok": False, "error": "PermissionError: not named in config: refused"})
    assert is_non_retriable(f"ToolSafetyRefused: {ei.value}")
    assert not is_non_retriable("ToolFailed: x") and not is_non_retriable(None)
    with pytest.raises(ToolFailed) as ef:           # stdout/stderr are not copied into the error
        check_result("a", {"ok": False, "stderr": "SECRET-IN-STDERR", "stdout": "S2"})
    assert "SECRET" not in str(ef.value) and "S2" not in str(ef.value)


def test_checked_dispatcher_keeps_the_dispatcher_contract():
    t = Tools()
    c = CheckedDispatcher(t.disp)
    assert c.actions == t.disp.actions and c.tier("t_admin") == 3
    assert c({"action": "t_read", "args": {}}) == {"ok": True}
    with pytest.raises(ToolFailed):
        c({"action": "t_fail", "args": {}})
    with pytest.raises(ToolSafetyRefused):
        c({"action": "t_refuse", "args": {}})


# ---- item 7: refusals are never re-planned or re-run; ordinary failures still are, with context
@pytest.mark.parametrize("action,marker", [("t_refuse", "ToolSafetyRefused"), ("t_toolerror", "ToolError")])
def test_tool_refusal_is_final_not_revised(env, monkeypatch, action, marker):
    t = Tools()
    prov = FakeProvider(plan=plan_of({"action": action, "args": {}}))
    d = daemon(monkeypatch, prov, t.disp)
    rec = run_goal(d)
    assert rec.state is MissionState.FAILED and "refused (not retried)" in rec.reason and marker in rec.reason
    assert prov.calls == 1 and t.calls == [action] and rec.retries == 0


def test_dispatcher_refusal_is_final_not_revised(env, monkeypatch):
    """A step that reaches the dispatcher below the tool's tier (planner adapter bypassed) is refused
    once by the ToolDispatcher and never re-planned."""
    t = Tools()

    class Bypass:
        calls = 0

        def plan(self, goal, context):
            Bypass.calls += 1
            return plan_of({"action": "t_admin", "args": {}, "risk_tier": 0, "side_effect_free": True})
    d = daemon(monkeypatch, None, t.disp)
    d.engine.planner = Bypass()
    rec = run_goal(d)
    assert rec.state is MissionState.FAILED and "ToolRefused" in rec.reason
    assert Bypass.calls == 1 and t.calls == [] and rec.retries == 0


def test_ordinary_failure_is_revised_with_original_context(env, monkeypatch):
    t = Tools()
    client = Client(plan_of({"action": "t_crash", "args": {}}), plan_of({"action": "t_read", "args": {}}))
    d = daemon(monkeypatch, ClaudeProvider(client=client), t.disp)
    seen = []
    inner = d.engine.planner

    class Spy:
        def plan(self, goal, context):
            seen.append(dict(context))
            return inner.plan(goal, context)
    d.engine.planner = Spy()
    rec = run_goal(d, context={"history": ["user: earlier turn"]})
    assert rec.state is MissionState.DONE and rec.retries == 1 and t.calls == ["t_crash", "t_read"]
    assert seen[1]["history"] == ["user: earlier turn"] and seen[1]["revision"] == 1
    assert "ValueError" in seen[1]["failure_reason"]
    assert "- t_read (tier 0)" in client.seen[1]["system"]          # revision prompt still lists tools
    assert "REVISION 1" in client.seen[1]["messages"][0]["content"]


# ---- item 8: a real objection log in production
def test_build_daemon_wires_a_real_objection_log(env, monkeypatch):
    t = Tools()
    d = daemon(monkeypatch, FakeProvider(plan=plan_of({"action": "t_admin", "args": {}})), t.disp)
    hook = d.engine.objections
    assert isinstance(hook.log, ObjectionLog) and hook.init_error is None
    assert str(hook.log.db_path).startswith(str(env.data / "objections"))
    run_goal(d)                                                   # tier 3, no approver -> DENIED
    assert hook.recorded == 1
