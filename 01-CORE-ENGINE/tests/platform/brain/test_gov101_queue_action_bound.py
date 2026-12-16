"""JV-GOV-101 (Council fix1215-w1 item 2, option (a)): a queued mission may use only the fixed
queued-mission action set. Built on what build_daemon() really builds: real Runtime, real
MissionRunner (kernel gates, real audit log), real ToolDispatcher, _PlannerAdapter, the real
JarvisDaemon queue boundary (`_run_item`). Only the tool bodies and the plan are stand-ins."""
import pytest

from core.autonomy import AutonomyLevel
from jarvis_platform import __main__ as M
from jarvis_platform import task_wiring
from jarvis_platform.mission import MissionState
from jarvis_platform.tools.dispatcher import ToolDispatcher, ToolRefused
from jarvis_platform.tools.outcome import is_non_retriable
from jarvis_platform.workspace import isolation
from tests.platform._provenance import seed

from conftest import FakePlanner

SIX = {"app_write_files", "terminal_read", "terminal_exec", "sandbox_test_run", "code_write",
       "memory_recall"}
OUTSIDE = "smarthome.control"


class Spies:
    """A real ToolDispatcher over the production action names (at their production tiers), with
    tool bodies that only count their calls. sandbox_test_run is left out: the dispatcher binds
    that name to its one real implementation (Decision 41)."""

    NAMES = ("smarthome.control", "sync.push", "code_write", "memory_recall", "terminal_exec",
             "terminal_read")

    def __init__(self):
        self.calls = []
        prod = M.production_dispatcher()

        def tool(name):
            def run(args):
                self.calls.append(name)
                return {"ok": True}
            return {"action": name, "tier": prod.tier(name), "scopes": [], "run": run,
                    "description": f"{name} spy"}

        self.tiers = {n: prod.tier(n) for n in self.NAMES}
        self.disp = ToolDispatcher([tool(n) for n in self.NAMES])


def daemon(monkeypatch, spies, plans=None):
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    d = M.build_daemon(dispatcher=spies.disp)
    d.rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    if plans is not None:
        d.engine.planner = FakePlanner(plans)   # a plan that was NOT filtered by the catalog
    return d


def plan(spies, *steps):
    out = []
    for i, s in enumerate(steps):
        s = dict(s)
        s.setdefault("step_id", f"s{i}")
        s.setdefault("risk_tier", spies.tiers[s["action"]])
        s.setdefault("description", "d")
        s.setdefault("args", {})
        out.append(s)
    return {"goal": "g", "steps": out}


def run_queued(d, goal="queued goal"):
    seed(d.queue, goal, audit=d.rt.audit)
    item = d.queue.claim_next()
    res = d._run_item(item)
    return res, d.engine.store.get(d.queue.get(item.id).mission_id)


def audit_rows(d):
    return d.rt.audit._conn().execute(
        "SELECT phase, decision, reason FROM audit_log ORDER BY seq").fetchall()


def test_night_shift_actions_is_the_ruled_fixed_set():
    assert task_wiring.NIGHT_SHIFT_ACTIONS == SIX
    assert isinstance(task_wiring.NIGHT_SHIFT_ACTIONS, frozenset)
    assert task_wiring.bound_actions() is None            # no queued mission in this thread


def test_task_mission_refuses_action_outside_night_shift_allowlist(env, monkeypatch):
    spies = Spies()
    assert spies.tiers[OUTSIDE] < 3                       # below tier 3: autonomy was the only gate
    d = daemon(monkeypatch, spies, [plan(spies, {"action": OUTSIDE})])
    res, rec = run_queued(d)
    assert spies.calls == []                              # zero tool calls
    assert rec.state is MissionState.FAILED
    assert "refused (not retried)" in rec.reason          # final: no revision planned around it
    assert rec.retries == 0 and len(d.engine.planner.contexts) == 1
    outcomes = [r for r in audit_rows(d) if r[0] == "outcome"]
    assert len(outcomes) == 1
    assert outcomes[0][1] == "error" and outcomes[0][2].startswith("ToolRefused")
    assert "outside the queued-mission action set" in outcomes[0][2]
    step_rows = d.engine.store.step_records(rec.mission_id)
    assert len(step_rows) == 1
    assert task_wiring.bound_actions() is None            # the scope is closed again


def test_refusal_is_a_non_retriable_tool_refused():
    spies = Spies()
    with task_wiring.queue_mission_scope():
        with pytest.raises(ToolRefused, match="outside the queued-mission action set") as ei:
            spies.disp({"action": OUTSIDE, "args": {}})
        # an unknown action is refused by the bound as well, before the tool table is read
        with pytest.raises(ToolRefused, match="outside the queued-mission action set"):
            spies.disp({"action": "no_such_tool"})
    assert type(ei.value) is ToolRefused and is_non_retriable(f"ToolRefused: {ei.value}")
    assert spies.calls == []


def test_task_mission_code_write_still_dispatches(env, monkeypatch):
    spies = Spies()
    d = daemon(monkeypatch, spies, [plan(spies, {"action": "code_write"}, {"action": "memory_recall"})])
    res, rec = run_queued(d)
    assert rec.state is MissionState.DONE, rec.reason
    assert spies.calls == ["code_write", "memory_recall"]


def test_allowlist_not_settable_from_step_or_context(env, monkeypatch):
    spies = Spies()
    wide = sorted(SIX | {OUTSIDE})
    step = {"action": OUTSIDE, "allowed_actions": wide, "night_shift_actions": wide,
            "queue_mission": False, "args": {"allowed_actions": wide}}
    d = daemon(monkeypatch, spies, [plan(spies, step)])
    seed(d.queue, "queued goal", audit=d.rt.audit)
    item = d.queue.claim_next()
    seen = []
    real_run = d.engine.run

    def run_with_caller_keys(mid, context=None):          # a caller that tries to widen the bound
        ctx = dict(context or {})
        ctx.update({"allowed_actions": wide, "tools": {OUTSIDE: {"tier": 1}},
                    "task": {"allowed_actions": wide}})
        seen.append(task_wiring.bound_actions())
        return real_run(mid, ctx)
    d.engine.run = run_with_caller_keys
    d._run_item(item)
    rec = d.engine.store.get(d.queue.get(item.id).mission_id)
    assert seen == [frozenset(SIX)]
    assert spies.calls == [] and rec.state is MissionState.FAILED
    assert "outside the queued-mission action set" in rec.reason


def test_queued_mission_plans_against_the_bound_catalog_only(env, monkeypatch):
    spies = Spies()
    d = daemon(monkeypatch, spies)                        # the production _PlannerAdapter
    adapter = d.engine.planner
    assert OUTSIDE in adapter.catalog() and "code_write" in adapter.catalog()   # no queue scope
    with task_wiring.queue_mission_scope():
        cat = adapter.catalog()
        # no task worktree is active here, so terminal_exec is not offered either
        assert set(cat) == {"code_write", "memory_recall", "terminal_read"}
        token = isolation._ACTIVE.set(object())
        try:
            assert set(adapter.catalog()) == {"code_write", "memory_recall", "terminal_read",
                                              "terminal_exec"}
        finally:
            isolation._ACTIVE.reset(token)
    assert OUTSIDE in adapter.catalog()


def test_queued_plan_naming_an_outside_action_is_refused_at_planning(env, monkeypatch):
    spies = Spies()
    d = daemon(monkeypatch, spies)

    class Provider:
        calls = 0

        def plan(self, goal, context=None):
            Provider.calls += 1
            return plan(spies, {"action": OUTSIDE})
    d.engine.planner.provider = Provider()
    res, rec = run_queued(d)
    assert rec.state is MissionState.FAILED and rec.reason.startswith("planning failed: PlanRefused")
    assert spies.calls == [] and d.engine.store.steps(rec.mission_id) == []


def test_terminal_exec_needs_an_active_task_worktree_in_a_queued_mission(env, monkeypatch):
    spies = Spies()
    # a queued mission WITHOUT a task repository: no worktree is active
    d = daemon(monkeypatch, spies, [plan(spies, {"action": "terminal_exec"})])
    res, rec = run_queued(d)
    assert spies.calls == [] and rec.state is MissionState.FAILED
    assert "terminal_exec needs an active task worktree" in rec.reason
    # with an active task worktree the same action is dispatched (the tool then applies
    # isolation.check_task_git / TASK_GIT_VERBS itself)
    with task_wiring.queue_mission_scope():
        token = isolation._ACTIVE.set(object())
        try:
            assert spies.disp({"action": "terminal_exec", "args": {}}) == {"ok": True}
        finally:
            isolation._ACTIVE.reset(token)
    assert spies.calls == ["terminal_exec"]
    assert isolation.TASK_GIT_VERBS == frozenset({"status", "log", "diff", "add", "commit"})


def test_scope_is_cleaned_up_before_a_chat_mission(env, monkeypatch):
    spies = Spies()
    chat_plan = plan(spies, {"action": OUTSIDE})
    d = daemon(monkeypatch, spies, [chat_plan])
    res, rec = run_queued(d)                               # queued: refused
    assert spies.calls == [] and rec.state is MissionState.FAILED
    assert task_wiring.bound_actions() is None
    # the same thread now runs a chat-style mission (engine.run, no queue): not bound
    chat = d.engine.run(d.engine.create("chat goal"), {"history": []})
    assert chat.state is MissionState.DONE, chat.reason
    assert spies.calls == [OUTSIDE]


def test_scope_is_cleaned_up_when_the_queued_mission_raises(env, monkeypatch):
    spies = Spies()
    d = daemon(monkeypatch, spies, [plan(spies, {"action": "code_write"})])
    seen = []

    def boom(mid, context=None):
        seen.append(task_wiring.bound_actions())
        raise RuntimeError("engine blew up")
    d.engine.run = boom
    seed(d.queue, "queued goal", audit=d.rt.audit)
    d._run_item(d.queue.claim_next())
    assert seen == [frozenset(SIX)] and task_wiring.bound_actions() is None
