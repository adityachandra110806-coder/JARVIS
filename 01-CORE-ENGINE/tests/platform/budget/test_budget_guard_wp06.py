"""WP-06 BudgetGuard + usage capture (AUD-1211-008, -014; vision AC5). Hermetic: no network, fake
clocks, fake API responses."""
import json
import sqlite3
import sys
import threading
import types
from types import SimpleNamespace

import pytest

from core.mission_runner import StepOutcome, StepStatus
from core.safety import SystemHalted
from jarvis_platform.budget import (Budget, BudgetExceeded, BudgetGuard, budget_for_task,
                                    default_budget, max_budget)
from jarvis_platform.budget.hook import MissionBudgetHook, attach_budget
from jarvis_platform.budget.usage import UNATTRIBUTED, MeteredProvider, PriceTable
from jarvis_platform.mission import MissionEngine, MissionState
from jarvis_platform.planner.providers import ClaudeProvider, FakeProvider, OllamaProvider


# ------------------------------------------------------------------ fakes
class Clock:
    def __init__(self, mono=1000.0, wall=1_800_000_000.0):
        self.m, self.w = mono, wall

    def advance(self, s):
        self.m += s
        self.w += s

    def mono(self):
        return self.m

    def wall(self):
        return self.w


class FakeAudit:
    def __init__(self):
        self.rows = []

    def record_authorization(self, correlation_id, decision, reason, risk_tier=None, actor="x"):
        self.rows.append({"decision": decision, "reason": reason, "actor": actor})


class FakeRt:
    def __init__(self, audit=None):
        self.kill_switch = self
        self.audit = audit if audit is not None else FakeAudit()

    def assert_running(self, ctx=""):
        return None


class FakeRunner:
    def __init__(self, script=None, on_call=None):
        self.script, self.calls, self.on_call = script or {}, [], on_call

    def run_step(self, step, index=0):
        self.calls.append((index, step))
        if self.on_call:
            self.on_call(len(self.calls))
        st = self.script.get(len(self.calls), self.script.get("*", StepStatus.DISPATCHED))
        return StepOutcome(index, step.get("step_id", f"s{index}"), "cor", st, f"fake-{st.value}")


class UsageProvider:
    """A provider double that 'calls a model': each plan() reports fixed token usage."""
    name, model = "claude", "claude-sonnet-5-5"

    def __init__(self, plan, tin=10, tout=5):
        self._plan, self.tin, self.tout = plan, tin, tout
        self.last_usage = None
        self.calls, self.contexts = 0, []

    def plan(self, goal, context=None):
        self.calls += 1
        self.contexts.append(context)
        self.last_usage = {"input_tokens": self.tin, "output_tokens": self.tout}
        return json.loads(json.dumps(self._plan))


class Planner:
    def __init__(self, provider):
        self.provider = provider

    def plan(self, goal, context):
        return self.provider.plan(goal, context)


def step(i=0, **kw):
    s = {"step_id": f"step-{i}", "action": "read_file", "risk_tier": 1, "description": "d",
         "side_effect_free": True}
    s.update(kw)
    return s


def plan_of(n):
    return {"goal": "g", "steps": [step(i) for i in range(n)]}


def build(tmp_path, provider, runner, *, clock=None, retries=2, kill=None, rt=None, env=None):
    clock = clock or Clock()
    guard = BudgetGuard(str(tmp_path / "platform_budget.db"), monotonic=clock.mono, wall=clock.wall)
    killed = []
    hook = MissionBudgetHook(guard, rt=rt or FakeRt(), env=env if env is not None else {},
                             kill=kill or (lambda t: killed.append(t) or 0))
    planner = Planner(MeteredProvider(provider, guard, hook.current_task, PriceTable()))
    eng = MissionEngine(rt=hook.rt, planner=planner, runner_factory=lambda m: runner,
                        max_retries=retries)
    eng.budget = hook
    return SimpleNamespace(eng=eng, guard=guard, hook=hook, clock=clock, killed=killed, rt=hook.rt)


def ctx(task_id="T-1", **budget):
    return {"task": {"id": task_id, "budget": budget}}


# ------------------------------------------------------------------ AC5 acceptance
def _case_steps(tmp_path):
    r = FakeRunner()
    b = build(tmp_path, UsageProvider(plan_of(4)), r)
    return b, r, ctx(max_steps=2), 2


def _case_retries(tmp_path):
    r = FakeRunner(script={"*": StepStatus.FAILED})
    b = build(tmp_path, UsageProvider(plan_of(1)), r, retries=5)
    return b, r, ctx(max_retries=1), 2


def _case_tokens(tmp_path):
    r = FakeRunner()
    b = build(tmp_path, UsageProvider(plan_of(2), tin=600, tout=600), r)
    return b, r, ctx(max_tokens=1000), 0


def _case_cost(tmp_path):
    r = FakeRunner()
    # sonnet-5-5 at the configured $2 / $10 per MTok: 2000 in + 1000 out = $0.014 > $0.01
    b = build(tmp_path, UsageProvider(plan_of(2), tin=2000, tout=1000), r)
    return b, r, ctx(max_cost_usd=0.01), 0


def _case_wall_clock(tmp_path):
    clock = Clock()
    r = FakeRunner(on_call=lambda n: clock.advance(100))
    b = build(tmp_path, UsageProvider(plan_of(3)), r, clock=clock)
    return b, r, ctx(wall_clock_s=60), 1


@pytest.mark.parametrize("limit,case", [
    ("steps", _case_steps), ("retries", _case_retries), ("tokens", _case_tokens),
    ("cost", _case_cost), ("wall_clock", _case_wall_clock)])
def test_ac5_each_limit_stops_the_task_and_names_the_limit(tmp_path, limit, case):
    b, runner, context, expected_steps_run = case(tmp_path)
    mid = b.eng.create("night task")
    rec = b.eng.run(mid, context)
    # stopped, and the reason names the limit
    assert rec.state is MissionState.FAILED
    assert rec.reason.startswith(f"BUDGET_EXCEEDED:{limit}")
    assert b.eng.store.get(mid).reason.startswith(f"BUDGET_EXCEEDED:{limit}")
    assert len(runner.calls) == expected_steps_run          # nothing ran past the limit
    u = b.guard.usage("T-1")
    assert u["state"] == "BUDGET_EXCEEDED" and u["exceeded_limit"] == limit
    # usage rows were recorded for the model calls that did happen (JV-GOV-406: for the tokens
    # and cost limits no call happens any more; that pin is isolated below under strict xfail)
    if limit not in ("tokens", "cost"):
        assert u["calls"] >= 1 and u["rows"] and u["tokens"] > 0
    assert all(r["provider"] == "claude" and r["cost_usd"] is not None for r in u["rows"])
    # one audit row, and the task's processes are killed by the ONE task key (Phase 4 wiring:
    # the registry, the sandbox and the budget row share it; the mission id is no second key)
    rows = [a for a in b.rt.audit.rows if a["reason"].startswith("budget.exceeded")]
    assert len(rows) == 1 and rows[0]["decision"] == "deny" and rows[0]["actor"] == "budget_guard"
    assert f"limit={limit}" in rows[0]["reason"] and "task=T-1" in rows[0]["reason"]
    assert b.killed == ["T-1"]
    # it stays stopped: a second run of the same task id is refused with the same limit
    with pytest.raises(BudgetExceeded) as ei:
        b.guard.check("T-1", "step")
    assert ei.value.limit == limit


def test_within_budget_runs_to_done_and_records_usage(tmp_path):
    r = FakeRunner()
    b = build(tmp_path, UsageProvider(plan_of(3)), r)
    rec = b.eng.run(b.eng.create("g"), ctx())
    assert rec.state is MissionState.DONE and len(r.calls) == 3
    u = b.guard.usage("T-1")
    assert u["state"] == "FINISHED" and u["steps"] == 3 and u["retries"] == 0
    assert (u["input_tokens"], u["output_tokens"], u["calls"]) == (10, 5, 1)
    assert b.killed == [] and b.rt.audit.rows == []


@pytest.mark.xfail(strict=True, reason="JV-GOV-406: a call whose bound may overshoot is refused before dispatch, so no call is made at all")
@pytest.mark.parametrize("limit,case", [("tokens", _case_tokens), ("cost", _case_cost)])
def test_ac5_overshooting_model_call_was_made_and_recorded(tmp_path, limit, case):
    b, _runner, context, _n = case(tmp_path)
    b.eng.run(b.eng.create("night task"), context)
    u = b.guard.usage("T-1")
    assert u["calls"] >= 1 and u["rows"] and u["tokens"] > 0


def test_model_call_is_refused_before_it_is_made(tmp_path):
    """Re-plan after the token budget is used up: the provider is never called again."""
    p = UsageProvider(plan_of(1), tin=500, tout=500)
    r = FakeRunner(script={"*": StepStatus.FAILED})
    b = build(tmp_path, p, r)
    rec = b.eng.run(b.eng.create("g"), ctx(max_tokens=1000))   # JV-GOV-406: refused up front
    assert p.calls <= 1                                        # never a second model call
    assert rec.state is MissionState.FAILED and rec.reason.startswith("BUDGET_EXCEEDED:tokens")
    assert "engine reason" in rec.reason                       # the engine's own text is kept


@pytest.mark.xfail(strict=True, reason="JV-GOV-406: the first call's bound exceeds the 1000-token budget: refused before dispatch")
def test_model_call_first_call_was_admitted_up_to_the_limit(tmp_path):
    p = UsageProvider(plan_of(1), tin=500, tout=500)
    r = FakeRunner(script={"*": StepStatus.FAILED})
    b = build(tmp_path, p, r)
    b.eng.run(b.eng.create("g"), ctx(max_tokens=1000))
    assert len(r.calls) == 1 and p.calls == 1


def test_real_audit_log_row_is_written(tmp_path):
    from core.audit_log import AuditLog
    audit = AuditLog(str(tmp_path / "audit.db"))
    b = build(tmp_path, UsageProvider(plan_of(3)), FakeRunner(), rt=FakeRt(audit))
    rec = b.eng.run(b.eng.create("g"), ctx(max_steps=1))
    assert rec.reason == "BUDGET_EXCEEDED:steps"
    rows = sqlite3.connect(str(tmp_path / "audit.db")).execute(
        "SELECT actor, decision, reason FROM audit_log WHERE reason LIKE 'budget.exceeded%'").fetchall()
    assert len(rows) == 1 and rows[0][0] == "budget_guard" and rows[0][1] == "deny"
    assert "limit=steps" in rows[0][2]
    assert audit.verify_chain()["intact"] is True


def test_no_task_in_context_uses_defaults_keyed_by_mission_id(tmp_path):
    b = build(tmp_path, UsageProvider(plan_of(2)), FakeRunner(), env={"JARVIS_BUDGET_STEPS": "1"})
    mid = b.eng.create("g")
    rec = b.eng.run(mid)
    assert rec.reason == "BUDGET_EXCEEDED:steps"
    assert b.guard.usage(mid)["limits"]["max_steps"] == 1 and b.killed == [mid]


def test_budget_store_failure_fails_closed(tmp_path):
    r = FakeRunner()
    b = build(tmp_path, UsageProvider(plan_of(1)), r)
    b.guard._c.close()
    rec = b.eng.run(b.eng.create("g"), ctx())
    assert rec.state is MissionState.FAILED and "budget guard unavailable" in rec.reason
    assert r.calls == []


# ------------------------------------------------------------------ watchdog + kill_task
def test_watchdog_fires_during_a_long_step_and_calls_procs_kill_task(tmp_path, monkeypatch):
    clock = Clock()
    released, killed = threading.Event(), []
    fake_procs = types.ModuleType("jarvis_platform.daemon.procs")

    def kill_task(task_id):
        killed.append(task_id)
        released.set()          # the "process" of the running step dies
        return 1
    fake_procs.kill_task = kill_task
    monkeypatch.setitem(sys.modules, "jarvis_platform.daemon.procs", fake_procs)

    class LongStepRunner(FakeRunner):
        def run_step(self, step, index=0):
            self.calls.append((index, step))
            clock.advance(3600)                       # the step outlives the wall-clock budget
            assert released.wait(10), "watchdog never killed the long step"
            return StepOutcome(index, step["step_id"], "cor", StepStatus.FAILED, "process killed")

    r = LongStepRunner()
    from jarvis_platform.budget.hook import kill_task_via_procs
    b = build(tmp_path, UsageProvider(plan_of(2)), r, clock=clock, kill=kill_task_via_procs)
    b.guard.start_watchdog(0.02)
    try:
        mid = b.eng.create("g")
        rec = b.eng.run(mid, ctx(wall_clock_s=600))
    finally:
        b.guard.stop_watchdog()
    assert killed == ["T-1"]                           # one kill, by the one task key
    assert rec.state is MissionState.FAILED and rec.reason.startswith("BUDGET_EXCEEDED:wall_clock")
    assert len(r.calls) == 1                           # no re-plan, no further step
    assert b.hook.kills["T-1"] == 1
    assert len([a for a in b.rt.audit.rows if "limit=wall_clock" in a["reason"]]) == 1


def test_kill_is_skipped_cleanly_when_procs_is_absent(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "jarvis_platform.daemon.procs", None)   # import -> ImportError
    from jarvis_platform.budget.hook import kill_task_via_procs
    assert kill_task_via_procs("T-1") is None
    b = build(tmp_path, UsageProvider(plan_of(2)), FakeRunner(), kill=kill_task_via_procs)
    rec = b.eng.run(b.eng.create("g"), ctx(max_steps=1))
    assert rec.reason == "BUDGET_EXCEEDED:steps" and b.hook.kills["T-1"] is None


def test_watchdog_tick_ignores_finished_tasks(tmp_path):
    clock = Clock()
    g = BudgetGuard(str(tmp_path / "b.db"), monotonic=clock.mono, wall=clock.wall)
    g.start("a", Budget(10, 1, 5, 100, 1.0))
    g.start("b", Budget(10, 1, 5, 100, 1.0))
    g.finish("b")
    clock.advance(50)
    assert g.watchdog_tick() == ["a"]
    assert g.watchdog_tick() == []                     # fires once
    assert g.usage("b")["state"] == "FINISHED" and g.exceeded("a") == "wall_clock"


# ------------------------------------------------------------------ restart persistence
def test_elapsed_time_survives_a_restart(tmp_path):
    path = str(tmp_path / "b.db")
    c1 = Clock(mono=5000.0)
    g1 = BudgetGuard(path, monotonic=c1.mono, wall=c1.wall)
    g1.start("T", Budget(300, 3, 25, 1000, 1.0))
    c1.advance(100)
    g1.check("T", "step")
    g1.record_usage("T", "claude", "claude-sonnet-5-5", 40, 2, 0.0001)
    g1._c.close()                                       # the daemon dies (no finish())

    # new process: monotonic starts over near zero; 20 s of downtime passed on the wall clock
    c2 = Clock(mono=3.0, wall=c1.w + 20)
    g2 = BudgetGuard(path, monotonic=c2.mono, wall=c2.wall)
    g2.start("T", Budget(99999, 99, 99, 999999, 99.0))  # a restart cannot widen or reset the budget
    u = g2.usage("T")
    assert u["limits"]["wall_clock_s"] == 300 and u["steps"] == 1 and u["tokens"] == 42
    assert u["elapsed_s"] == pytest.approx(120.0)
    c2.advance(170)
    g2.check("T", "step")                                # 290 s: still inside
    c2.advance(20)
    with pytest.raises(BudgetExceeded) as ei:            # 310 s > 300 s
        g2.check("T", "step")
    assert ei.value.limit == "wall_clock"


def test_wall_clock_going_backwards_never_shrinks_elapsed(tmp_path):
    path = str(tmp_path / "b.db")
    c1 = Clock()
    g1 = BudgetGuard(path, monotonic=c1.mono, wall=c1.wall)
    g1.start("T", Budget(300, 3, 25, 1000, 1.0))
    c1.advance(100)
    g1.check("T", "step")
    g1._c.close()
    c2 = Clock(mono=1.0, wall=c1.w - 5000)              # wall clock set back while down
    g2 = BudgetGuard(path, monotonic=c2.mono, wall=c2.wall)
    assert g2.usage("T")["elapsed_s"] == pytest.approx(100.0)


def test_finished_task_clock_is_paused_and_counters_kept_on_requeue(tmp_path):
    c = Clock()
    g = BudgetGuard(str(tmp_path / "b.db"), monotonic=c.mono, wall=c.wall)
    g.start("T", Budget(300, 3, 2, 1000, 1.0))
    c.advance(50)
    g.check("T", "step")
    g.finish("T")
    c.advance(10_000)                                   # idle in the queue: not counted
    g.start("T", Budget(300, 3, 2, 1000, 1.0))
    assert g.usage("T")["elapsed_s"] == pytest.approx(50.0)
    g.check("T", "step")
    with pytest.raises(BudgetExceeded) as ei:            # steps are cumulative across runs
        g.check("T", "step")
    assert ei.value.limit == "steps"


# ------------------------------------------------------------------ the model cannot set limits
def test_plan_cannot_change_limits(tmp_path):
    hostile = plan_of(4)
    hostile["budget"] = {"max_steps": 999, "max_tokens": 10**9, "max_cost_usd": 999, "wall_clock_s": 10**9}
    hostile["task"] = {"id": "OTHER", "budget": {"max_steps": 999}}
    for s in hostile["steps"]:
        s["budget"] = {"max_steps": 999}
        s["args"] = {"budget": {"max_steps": 999}, "max_steps": 999}
    r = FakeRunner()
    b = build(tmp_path, UsageProvider(hostile), r)
    before = None
    mid = b.eng.create("g")

    def snap(n):
        nonlocal before
        before = before or b.guard.usage("T-1")["limits"]
    r.on_call = snap
    rec = b.eng.run(mid, ctx(max_steps=2))
    assert rec.reason == "BUDGET_EXCEEDED:steps" and len(r.calls) == 2
    after = b.guard.usage("T-1")["limits"]
    assert before == after and after["max_steps"] == 2
    assert after["max_tokens"] == default_budget({}).max_tokens
    assert b.guard.usage("OTHER")["state"] == "UNKNOWN"   # no budget row was created from the plan


def test_model_never_sees_the_limits(tmp_path):
    """The provider gets a context without the task budget; the Claude prompt carries no limit."""
    seen = {}

    class Client:
        class messages:
            @staticmethod
            def create(**kw):
                seen.update(kw)
                return SimpleNamespace(
                    content=[SimpleNamespace(text=json.dumps({"goal": "g", "steps": [step(0)]}))],
                    usage=SimpleNamespace(input_tokens=321, output_tokens=45))

    inner = ClaudeProvider(model="claude-sonnet-5-5", client=Client())
    spy = []
    orig = inner.plan
    inner.plan = lambda goal, context=None: (spy.append(context), orig(goal, context))[1]
    b = build(tmp_path, inner, FakeRunner())
    # integration (WP-03 merged): a "repo" key now starts real repo isolation (and a fake path is
    # refused, fail closed), so this budget-only test carries another non-budget key instead
    context = {"task": {"id": "T-1", "actor": "op", "budget": {"max_tokens": 77777, "max_cost_usd": 1.2345}},
               "tools": ["read_file"]}
    rec = b.eng.run(b.eng.create("fix the test"), context)
    assert rec.state is MissionState.DONE
    # Phase 4 wiring: the planner gets NO context["task"] at all (so no budget either); rest kept
    assert "task" not in spy[0] and spy[0]["tools"] == ["read_file"]
    assert context["task"]["budget"]["max_tokens"] == 77777          # caller's dict untouched
    prompt = json.dumps({"system": seen["system"], "messages": seen["messages"]})
    assert "77777" not in prompt and "1.2345" not in prompt and "budget" not in prompt.lower()
    u = b.guard.usage("T-1")
    assert u["limits"]["max_tokens"] == 77777
    assert (u["input_tokens"], u["output_tokens"]) == (321, 45)
    assert u["cost_usd"] == pytest.approx((321 * 2.0 + 45 * 10.0) / 1e6)


# ------------------------------------------------------------------ budgets from configuration
def test_default_budget_and_env_and_clamp():
    d = default_budget({})
    assert d == Budget(wall_clock_s=2700.0, max_retries=2, max_steps=50, max_tokens=100_000,
                       max_cost_usd=2.00)
    e = default_budget({"JARVIS_BUDGET_MINUTES": "10", "JARVIS_BUDGET_RETRIES": "0",
                        "JARVIS_BUDGET_STEPS": "7", "JARVIS_BUDGET_TOKENS": "5000",
                        "JARVIS_BUDGET_COST_USD": "0.5"})
    assert e == Budget(600.0, 0, 7, 5000, 0.5)
    # unusable values keep the conservative built-ins; nothing can exceed the maxima
    bad = default_budget({"JARVIS_BUDGET_MINUTES": "nan", "JARVIS_BUDGET_STEPS": "-3",
                          "JARVIS_BUDGET_TOKENS": "lots", "JARVIS_BUDGET_COST_USD": "inf"})
    assert bad == d
    big = default_budget({"JARVIS_BUDGET_MINUTES": "99999", "JARVIS_BUDGET_COST_USD": "5000",
                          "JARVIS_BUDGET_TOKENS": "999999999", "JARVIS_BUDGET_STEPS": "9999",
                          "JARVIS_BUDGET_RETRIES": "9999"})
    assert big == max_budget({})
    assert max_budget({"JARVIS_BUDGET_MAX_COST_USD": "3"}).max_cost_usd == 3.0


def test_budget_for_task_fields_aliases_and_clamp():
    d = default_budget({})
    assert budget_for_task(None, {}) == d and budget_for_task({"budget": "not json"}, {}) == d
    b = budget_for_task({"budget": json.dumps({"max_minutes": 5, "max_cost": 0.25})}, {})   # WP-02 text
    assert b.wall_clock_s == 300.0 and b.max_cost_usd == 0.25 and b.max_steps == d.max_steps
    b = budget_for_task({"budget": {"max_steps": True, "max_tokens": -1, "max_retries": "x",
                                    "wall_clock_s": 0}}, {})
    assert b == d                                         # unusable fields keep the defaults
    b = budget_for_task({"budget": {"max_cost_usd": 10**6, "max_minutes": 10**6, "max_steps": 10**6}}, {})
    m = max_budget({})
    assert (b.max_cost_usd, b.wall_clock_s, b.max_steps) == (m.max_cost_usd, m.wall_clock_s, m.max_steps)


def test_guard_requires_jarvis_data_when_no_path(monkeypatch, tmp_path):
    monkeypatch.delenv("JARVIS_DATA", raising=False)
    with pytest.raises(RuntimeError):
        BudgetGuard()
    monkeypatch.setenv("JARVIS_DATA", str(tmp_path))
    g = BudgetGuard()
    assert g.path == str(tmp_path / "platform_budget.db")
    g.close()


def test_unregistered_task_and_unknown_kind(tmp_path):
    g = BudgetGuard(str(tmp_path / "b.db"))
    with pytest.raises(BudgetExceeded) as ei:
        g.check("nobody", "step")
    assert ei.value.limit == "unregistered"
    g.start("T", default_budget({}))
    with pytest.raises(ValueError):
        g.check("T", "anything")


# ------------------------------------------------------------------ price table + usage capture
def test_cost_is_computed_from_the_price_table(tmp_path):
    t = PriceTable()
    assert "configured" in t.basis and "not measured" in t.basis
    assert t.cost("claude", "claude-sonnet-5-5", 1_000_000, 1_000_000) == pytest.approx(12.0)
    assert t.cost("claude", "claude-opus-5-5", 500_000, 100_000) == pytest.approx(2.0 + 2.0)
    assert t.cost("ollama", "llama3.1", 10**6, 10**6) == 0.0
    # unknown model of a known provider: the provider's highest configured prices (never under)
    assert t.cost("claude", "claude-next", 1_000_000, 1_000_000) == pytest.approx(10.0 + 50.0)
    assert t.cost("mystery", "m", 5, 5) is None            # no price configured: recorded as unknown

    f = tmp_path / "prices.json"
    f.write_text(json.dumps({"claude": {"claude-sonnet-5-5": {"input_per_mtok": 1, "output_per_mtok": 3}},
                             "acme": {"*": {"input_per_mtok": 7, "output_per_mtok": 7}}}))
    o = PriceTable.from_env({"JARVIS_BUDGET_PRICES_FILE": str(f)})
    assert o.error == "" and o.cost("claude", "claude-sonnet-5-5", 10**6, 10**6) == pytest.approx(4.0)
    assert o.cost("acme", "x", 10**6, 0) == pytest.approx(7.0)
    assert o.cost("claude", "claude-opus-5-5", 10**6, 0) == pytest.approx(4.0)   # defaults kept
    inline = PriceTable.from_env({"JARVIS_BUDGET_PRICES_JSON":
                                  '{"ollama": {"*": {"input_per_mtok": 0.5, "output_per_mtok": 0.5}}}'})
    assert inline.cost("ollama", "m", 10**6, 10**6) == pytest.approx(1.0)
    for bad in ('{"claude": {"m": {"input_per_mtok": -1, "output_per_mtok": 1}}}', "not json", "[1]"):
        b = PriceTable.from_env({"JARVIS_BUDGET_PRICES_JSON": bad})
        assert b.error and b.cost("claude", "claude-sonnet-5-5", 10**6, 0) == pytest.approx(2.0)

    g = BudgetGuard(str(tmp_path / "b.db"))
    g.start("T", default_budget({}))
    g.record_usage("T", "claude", "claude-sonnet-5-5", 1000, 100, t.cost("claude", "claude-sonnet-5-5", 1000, 100))
    g.record_usage("T", "mystery", "m", 5, 5, None)
    u = g.usage("T")
    assert u["cost_usd"] == pytest.approx(0.003) and u["calls"] == 2 and u["calls_without_cost"] == 1
    assert u["tokens"] == 1110 and "estimate" in u["cost_basis"]


def test_claude_provider_usage_capture_with_fake_response(tmp_path):
    class Client:
        class messages:
            @staticmethod
            def create(**kw):
                return SimpleNamespace(
                    content=[SimpleNamespace(text="hello")],
                    usage=SimpleNamespace(input_tokens=100, output_tokens=20,
                                          cache_creation_input_tokens=30, cache_read_input_tokens=50))

    p = ClaudeProvider(model="claude-opus-5-5", client=Client())
    assert p.complete("s", "u") == "hello"
    assert p.last_usage == {"input_tokens": 180, "output_tokens": 20}   # cache tokens count as input

    g = BudgetGuard(str(tmp_path / "b.db"))
    m = MeteredProvider(p, g, lambda: None, PriceTable())
    assert m.name == "claude" and m.model == "claude-opus-5-5"
    assert m.complete("s", "u") == "hello"                 # no current task: recorded, not checked
    u = g.usage(UNATTRIBUTED)
    assert u["state"] == "UNKNOWN" and u["calls"] == 1 and u["tokens"] == 200
    assert u["cost_usd"] == pytest.approx((180 * 4.0 + 20 * 20.0) / 1e6)

    g.start("T", Budget(60, 1, 5, 150, 1.0))
    m2 = MeteredProvider(p, g, lambda: "T", PriceTable())
    with pytest.raises(BudgetExceeded) as ei:               # JV-GOV-406: bound > 150 tokens
        m2.complete("s", "u")
    assert ei.value.limit == "tokens" and g.usage("T")["calls"] == 0


@pytest.mark.xfail(strict=True, reason="JV-GOV-406: the overshooting call (200 tokens > 150) is refused before dispatch")
def test_claude_provider_overshooting_call_was_recorded(tmp_path):
    class Client:
        class messages:
            @staticmethod
            def create(**kw):
                return SimpleNamespace(content=[SimpleNamespace(text="hello")],
                                       usage=SimpleNamespace(input_tokens=180, output_tokens=20))

    g = BudgetGuard(str(tmp_path / "b.db"))
    g.start("T", Budget(60, 1, 5, 150, 1.0))
    MeteredProvider(ClaudeProvider(model="claude-opus-5-5", client=Client()), g, lambda: "T",
                    PriceTable()).complete("s", "u")
    assert g.usage("T")["calls"] == 1


def test_claude_response_without_usage_records_nothing(tmp_path):
    class Client:
        class messages:
            @staticmethod
            def create(**kw):
                return SimpleNamespace(content=[SimpleNamespace(text="x")])

    p = ClaudeProvider(client=Client())
    g = BudgetGuard(str(tmp_path / "b.db"))
    MeteredProvider(p, g, lambda: None).complete("s", "u")
    assert p.last_usage is None and g.usage(UNATTRIBUTED)["calls"] == 0


def test_ollama_token_counts_when_reported(tmp_path, monkeypatch):
    import jarvis_platform.planner.providers as P

    class Resp:
        def __init__(self, body):
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps(self.body).encode()

    body = {"message": {"content": "{}"}, "prompt_eval_count": 70, "eval_count": 9}
    monkeypatch.setattr(P.urllib.request, "urlopen", lambda req, timeout=0: Resp(body))
    p = OllamaProvider(model="llama3.1", url="http://127.0.0.1:1")
    g = BudgetGuard(str(tmp_path / "b.db"))
    m = MeteredProvider(p, g, lambda: None, PriceTable())
    m.complete("s", "u")
    assert p.last_usage == {"input_tokens": 70, "output_tokens": 9}
    row = g.usage(UNATTRIBUTED)["rows"][0]
    assert (row["provider"], row["model"], row["cost_usd"]) == ("ollama", "llama3.1", 0.0)
    body.pop("prompt_eval_count"), body.pop("eval_count")
    m.complete("s", "u")
    assert p.last_usage is None and g.usage(UNATTRIBUTED)["calls"] == 1


# ------------------------------------------------------------------ wiring
def test_attach_budget_wires_engine_provider_and_watchdog(tmp_path):
    from jarvis_platform.__main__ import _PlannerAdapter
    inner = FakeProvider(plan={"goal": "g", "steps": [step(0), step(1), step(2)]})
    r = FakeRunner()
    rt = FakeRt()
    eng = MissionEngine(rt=rt, planner=_PlannerAdapter(inner), runner_factory=lambda m: r)
    hook = attach_budget(eng, rt, str(tmp_path), env={"JARVIS_BUDGET_STEPS": "2"},
                         watchdog_interval_s=0.05)
    try:
        assert eng.budget is hook and isinstance(eng.planner.provider, MeteredProvider)
        assert eng.planner.provider.inner is inner
        assert (tmp_path / "platform_budget.db").exists()
        assert hook.guard._wd_thread.is_alive() and hook.guard._wd_thread.daemon
        attach_budget_again = eng.planner.provider
        mid = eng.create("g")
        rec = eng.run(mid, {"tools": ["read_file"]})
        assert rec.reason == "BUDGET_EXCEEDED:steps" and len(r.calls) == 2
        assert eng.planner.provider is attach_budget_again
        assert hook.guard.usage(mid)["calls"] == 0          # FakeProvider reports no usage: no rows
    finally:
        hook.guard.close()


def test_engine_without_budget_hook_is_unchanged():
    r = FakeRunner()
    eng = MissionEngine(rt=FakeRt(), planner=Planner(UsageProvider(plan_of(2))),
                        runner_factory=lambda m: r)
    assert eng.budget is None
    assert eng.run(eng.create("g")).state is MissionState.DONE and len(r.calls) == 2


def test_halt_still_wins_inside_budget(tmp_path):
    class HaltedRt(FakeRt):
        def assert_running(self, ctx=""):
            raise SystemHalted("halted")

    r = FakeRunner()
    b = build(tmp_path, UsageProvider(plan_of(2)), r, rt=HaltedRt())
    rec = b.eng.run(b.eng.create("g"), ctx())
    assert rec.reason == "halted by kill switch" and r.calls == []
    assert b.guard.usage("T-1")["state"] == "FINISHED"
