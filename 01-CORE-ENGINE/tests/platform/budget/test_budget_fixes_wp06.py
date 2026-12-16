"""WP-06 review fixes (REVIEW-wp06 findings 1, 2, 3, 6 and NITs 8, 9, 10; Decision 45). Hermetic:
no network, fake clocks, fake API responses."""
import json
import os
import sqlite3
from types import SimpleNamespace

import pytest

from core.mission_runner import StepOutcome, StepStatus
from jarvis_platform.budget import (Budget, BudgetExceeded, BudgetGuard, default_budget,
                                    limit_from_reason, read_budget_record)
from jarvis_platform.budget import usage as usage_mod
from jarvis_platform.budget.hook import attach_budget
from jarvis_platform.budget.usage import UNATTRIBUTED, CallMeter, PriceTable, set_active_meter
from jarvis_platform.mission import MissionEngine, MissionState
from jarvis_platform.planner.providers import FakeProvider
from jarvis_platform.tier3.build import ProviderRoleLLM
from jarvis_platform.tools.batch2 import vision

# shared fakes of the WP-06 test module (same directory; pytest puts it on sys.path)
from test_budget_guard_wp06 import Clock, FakeRt, FakeRunner, UsageProvider, build, ctx, plan_of


@pytest.fixture(autouse=True)
def _no_leftover_meter():
    set_active_meter(None)
    yield
    set_active_meter(None)


class FakeLedger:
    def __init__(self, on_propose=None):
        self.records, self.on_propose = [], on_propose

    def propose(self, decision_id, payload):
        if self.on_propose:
            self.on_propose(decision_id)
        self.records.append((decision_id, payload))
        return SimpleNamespace(decision_key=decision_id)

    def commit(self, key):
        return None

    def ids(self):
        return [d for d, _ in self.records]

    def get(self, decision_id):
        return [p for d, p in self.records if d == decision_id]


class VisionClient:
    """A fake Anthropic client for Vision.ask: counts calls, reports usage."""

    def __init__(self, tin=400, tout=100, with_usage=True):
        self.calls = 0
        outer = self

        class messages:
            @staticmethod
            def create(**kw):
                outer.calls += 1
                msg = SimpleNamespace(content=[SimpleNamespace(text="a cat")])
                if with_usage:
                    msg.usage = SimpleNamespace(input_tokens=tin, output_tokens=tout)
                return msg
        self.messages = messages


# ------------------------------------------------------------------ finding 1: budget record wins
def test_watchdog_hit_during_final_step_that_succeeds_is_not_done(tmp_path):
    """The watchdog latches wall_clock while the LAST step runs; the step still returns DISPATCHED
    (nothing killed it). The mission must end FAILED BUDGET_EXCEEDED:wall_clock, not DONE."""
    clock = Clock()
    box = {}

    def during_step(n):
        if n == 2:                                  # the last of two steps
            clock.advance(3600)
            assert box["b"].guard.watchdog_tick() == ["T-1"]

    r = FakeRunner(on_call=during_step)
    b = box["b"] = build(tmp_path, UsageProvider(plan_of(2)), r, clock=clock)
    b.eng.ledger = FakeLedger()
    mid = b.eng.create("g")
    rec = b.eng.run(mid, ctx(wall_clock_s=600))
    assert len(r.calls) == 2                         # both steps ran and "succeeded"
    assert rec.state is MissionState.FAILED
    assert rec.reason.startswith("BUDGET_EXCEEDED:wall_clock")
    assert b.eng.store.get(mid).state is MissionState.FAILED
    # one final ledger record, and it tells the same story as the mission row and the budget row
    finals = b.eng.ledger.get(f"{mid}:final")
    assert len(finals) == 1 and finals[0]["state"] == "failed"
    assert finals[0]["reason"] == rec.reason
    u = b.guard.usage("T-1")
    assert u["state"] == "BUDGET_EXCEEDED" and u["reason"] == "BUDGET_EXCEEDED:wall_clock"
    assert b.killed == ["T-1"]                       # Phase 4 wiring: one kill, by the one task key
    assert len([a for a in b.rt.audit.rows if "limit=wall_clock" in a["reason"]]) == 1


def test_limit_latched_after_the_engines_last_check_still_overrides_done(tmp_path):
    """The watchdog latches while the engine is writing its DONE record (after the 'final' check).
    The hook stops the clock, reads the record and turns DONE into FAILED; a ledger correction is
    written next to the engine's stale final record."""
    clock = Clock()
    box = {}

    def on_propose(decision_id):
        if decision_id.endswith(":final"):
            clock.advance(3600)
            box["b"].guard.watchdog_tick()

    r = FakeRunner()
    b = box["b"] = build(tmp_path, UsageProvider(plan_of(1)), r, clock=clock)
    led = b.eng.ledger = FakeLedger(on_propose)
    mid = b.eng.create("g")
    rec = b.eng.run(mid, ctx(wall_clock_s=600))
    assert rec.state is MissionState.FAILED
    assert rec.reason.startswith("BUDGET_EXCEEDED:wall_clock (hit during the final step")
    assert "all steps completed" in rec.reason       # the engine's own text is kept
    assert led.get(f"{mid}:final")[0]["state"] == "done"          # what the engine wrote first
    fix = led.get(f"{mid}:budget")
    assert len(fix) == 1 and fix[0]["state"] == "failed" and fix[0]["limit"] == "wall_clock"
    assert fix[0]["reason"] == rec.reason and fix[0]["supersedes"] == f"{mid}:final"
    assert fix[0]["task_id"] == "T-1"


def test_within_budget_last_step_is_still_done(tmp_path):
    r = FakeRunner()
    b = build(tmp_path, UsageProvider(plan_of(2)), r)
    b.eng.ledger = FakeLedger()
    rec = b.eng.run(b.eng.create("g"), ctx(max_steps=2))          # exactly at the step limit
    assert rec.state is MissionState.DONE and len(r.calls) == 2
    u = b.guard.usage("T-1")
    assert u["state"] == "FINISHED" and u["steps"] == 2 and u["reason"] == ""
    assert not [d for d in b.eng.ledger.ids() if d.endswith(":budget")]


def test_guard_final_kind_counts_nothing_and_checks_the_clock(tmp_path):
    c = Clock()
    g = BudgetGuard(str(tmp_path / "b.db"), monotonic=c.mono, wall=c.wall)
    g.start("T", Budget(60, 1, 1, 100, 1.0))
    g.check("T", "final"), g.check("T", "final")
    u = g.usage("T")
    assert (u["steps"], u["retries"]) == (0, 0)
    c.advance(61)
    with pytest.raises(BudgetExceeded) as ei:
        g.check("T", "final")
    assert ei.value.limit == "wall_clock"


# ------------------------------------------------------------------ finding 2: guard error in the loop
def test_guard_error_inside_the_loop_fails_the_mission_not_stuck_running(tmp_path):
    box = {}

    def break_store(n):
        box["b"].guard._c.close()                    # the budget store dies after begin()

    r = FakeRunner(on_call=break_store)
    b = box["b"] = build(tmp_path, UsageProvider(plan_of(3)), r)
    b.eng.ledger = FakeLedger()
    mid = b.eng.create("g")
    rec = b.eng.run(mid, ctx())                      # must not raise
    assert rec.state is MissionState.FAILED
    assert rec.reason.startswith("budget guard error: ProgrammingError")
    assert "fail closed" in rec.reason
    assert b.eng.store.get(mid).state is MissionState.FAILED      # not left RUNNING
    assert len(r.calls) == 1                                       # no step ran after the failure
    assert b.eng.ledger.get(f"{mid}:final")[0]["state"] == "failed"


def test_guard_error_at_the_retry_boundary_fails_the_mission(tmp_path):
    box = {}
    r = FakeRunner(script={"*": StepStatus.FAILED}, on_call=lambda n: box["b"].guard._c.close())
    p = UsageProvider(plan_of(1))
    b = box["b"] = build(tmp_path, p, r)
    mid = b.eng.create("g")
    rec = b.eng.run(mid, ctx())
    assert rec.state is MissionState.FAILED and rec.reason.startswith("budget guard error:")
    assert p.calls == 1 and len(r.calls) == 1        # no re-plan, no further step


def test_other_engine_errors_are_not_relabelled_as_guard_errors(tmp_path):
    """Only a failure of the guard is reported as a guard error (honest label)."""
    class Boom(RuntimeError):
        pass

    r = FakeRunner()
    b = build(tmp_path, UsageProvider(plan_of(1)), r)

    def bad_factory(mid):
        raise Boom("runner factory broke")
    b.eng.runner_factory = bad_factory
    with pytest.raises(Boom):
        b.eng.run(b.eng.create("g"), ctx())
    assert b.guard.usage("T-1")["state"] == "FINISHED"            # the clock is still stopped


# ------------------------------------------------------------------ finding 3: unmetered model callers
def test_vision_call_inside_a_mission_is_checked_and_recorded(tmp_path):
    client = VisionClient(tin=400, tout=100)
    v = vision.Vision(client=client, model="claude-sonnet-5-5")

    class VisionRunner(FakeRunner):
        def run_step(self, step, index=0):
            self.calls.append((index, step))
            try:
                v.ask([], "what is this?")
                st = StepStatus.DISPATCHED
            except BudgetExceeded:
                st = StepStatus.FAILED
            return StepOutcome(index, step["step_id"], "cor", st, f"fake-{st.value}")

    r = VisionRunner()
    b = build(tmp_path, FakeProvider(plan=plan_of(3)), r)         # the planner reports no usage
    set_active_meter(CallMeter(b.guard, b.hook.current_task, PriceTable()))
    mid = b.eng.create("look at the files")
    rec = b.eng.run(mid, ctx(max_tokens=1000))
    # calls 1 and 2 are made (0 and 500 tokens used); at 1000 used the third is refused BEFORE it is made
    assert client.calls == 2
    assert rec.state is MissionState.FAILED and rec.reason.startswith("BUDGET_EXCEEDED:tokens")
    u = b.guard.usage("T-1")
    assert u["calls"] == 2 and u["tokens"] == 1000
    assert all(row["provider"] == "claude" and row["model"] == "claude-sonnet-5-5" for row in u["rows"])
    assert u["cost_usd"] == pytest.approx(2 * (400 * 2.0 + 100 * 10.0) / 1e6)
    assert b.guard.usage(UNATTRIBUTED)["calls"] == 0


def test_vision_call_outside_a_mission_is_recorded_unattributed(tmp_path):
    g = BudgetGuard(str(tmp_path / "b.db"))
    client = VisionClient(tin=7, tout=3)
    v = vision.Vision(client=client)
    assert v.ask([], "q") == "a cat"                 # no meter in the process: a plain call
    assert g.usage(UNATTRIBUTED)["calls"] == 0
    meter = CallMeter(g, lambda: None, PriceTable())
    set_active_meter(meter)
    assert v.ask([], "q") == "a cat"
    u = g.usage(UNATTRIBUTED)
    assert u["calls"] == 1 and u["tokens"] == 10 and u["rows"][0]["provider"] == "claude"
    # a response without usage records nothing
    vision.Vision(client=VisionClient(with_usage=False)).ask([], "q")
    assert g.usage(UNATTRIBUTED)["calls"] == 1
    # a usage row that cannot be written outside any task does not break the caller (the call was
    # already made and paid for); the gap is kept visible and the day's reservation stays held
    def broken(*a, **kw):
        raise RuntimeError("store write failed")
    g.record_usage = broken
    assert v.ask([], "q") == "a cat" and meter.last_record_error == "RuntimeError"
    assert g.daily_usage()["reserved_usd"] == 0.5
    # JV-GOV-402 (Council fix1215 W10 item 3(iv)): the UTC-day ceiling applies outside a task too,
    # so a budget store that cannot be read refuses the call BEFORE it is made (fail closed)
    made = client.calls
    g._c.close()
    with pytest.raises(sqlite3.ProgrammingError):
        v.ask([], "q")
    assert client.calls == made


@pytest.mark.xfail(strict=True, reason="JV-GOV-402: pins the OLD behaviour (a paid call outside "
                   "any task was made although the budget store could not be read); it is now "
                   "admitted against the daily ceiling first, so an unreadable store refuses it")
def test_unattributed_call_with_an_unreadable_store_is_still_made_pin_gov402(tmp_path):
    g = BudgetGuard(str(tmp_path / "b.db"))
    set_active_meter(CallMeter(g, lambda: None, PriceTable()))
    g._c.close()
    assert vision.Vision(client=VisionClient(tin=7, tout=3)).ask([], "q") == "a cat"


def test_vision_tool_is_refused_when_the_task_is_over_budget(tmp_path):
    g = BudgetGuard(str(tmp_path / "b.db"))
    g.start("T", Budget(60, 1, 5, 100, 1.0))
    g.record_usage("T", "claude", "m", 100, 0, 0.0)
    set_active_meter(CallMeter(g, lambda: "T", PriceTable()))
    client = VisionClient()
    with pytest.raises(BudgetExceeded):
        vision.Vision(client=client).ask([], "q")
    assert client.calls == 0                         # the paid call was never made
    # a store failure inside a task fails closed too: no call
    g2 = BudgetGuard(str(tmp_path / "b2.db"))
    g2.start("T", default_budget({}))
    set_active_meter(CallMeter(g2, lambda: "T", PriceTable()))
    g2._c.close()
    with pytest.raises(sqlite3.ProgrammingError):
        vision.Vision(client=client).ask([], "q")
    assert client.calls == 0


class RoleProvider:
    name, model = "claude", "claude-opus-5-5"

    def __init__(self):
        self.calls, self.last_usage = 0, None

    def complete(self, system, user):
        self.calls += 1
        self.last_usage = {"input_tokens": 300, "output_tokens": 200}
        return json.dumps({"name": "app", "title": "t", "description": "d", "features": []})


def test_tier3_provider_role_llm_is_checked_and_recorded(tmp_path):
    p = RoleProvider()
    llm = ProviderRoleLLM(p)
    assert llm.plan("g", {"role": "requirements"})["name"] == "app"   # no meter: a plain call
    g = BudgetGuard(str(tmp_path / "b.db"))
    task = {"id": None}
    set_active_meter(CallMeter(g, lambda: task["id"], PriceTable()))
    llm.plan("g", {"role": "requirements"})                           # outside a mission
    assert g.usage(UNATTRIBUTED)["calls"] == 1
    g.start("T", Budget(60, 1, 5, 900, 1.0))
    task["id"] = "T"
    calls_before = p.calls
    with pytest.raises(BudgetExceeded) as ei:   # JV-GOV-406: the call's bound exceeds 900 tokens
        llm.plan("g", {"role": "requirements"})
    assert ei.value.limit == "tokens" and p.calls == calls_before     # refused before the call
    assert g.usage("T")["calls"] == 0


@pytest.mark.xfail(strict=True, reason="JV-GOV-406: in-task calls whose bound exceeds the budget are refused before dispatch")
def test_tier3_provider_role_llm_overshooting_calls_were_recorded(tmp_path):
    p = RoleProvider()
    llm = ProviderRoleLLM(p)
    g = BudgetGuard(str(tmp_path / "b.db"))
    g.start("T", Budget(60, 1, 5, 900, 1.0))
    set_active_meter(CallMeter(g, lambda: "T", PriceTable()))
    try:
        llm.plan("g", {"role": "requirements"})
        llm.plan("g", {"role": "requirements"})
    finally:
        set_active_meter(None)
    u = g.usage("T")
    assert u["calls"] == 2 and u["tokens"] == 1000


def test_attach_budget_installs_the_process_meter(tmp_path):
    from jarvis_platform.__main__ import _PlannerAdapter
    rt = FakeRt()
    eng = MissionEngine(rt=rt, planner=_PlannerAdapter(FakeProvider(plan=plan_of(1))),
                        runner_factory=lambda m: FakeRunner())
    assert usage_mod.active_meter() is None
    hook = attach_budget(eng, rt, str(tmp_path), env={}, watchdog_interval_s=0.05)
    try:
        m = usage_mod.active_meter()
        assert m is hook.meter and m.guard is hook.guard
        assert m.current_task == hook.current_task
    finally:
        hook.guard.close()


# ------------------------------------------------------------------ NIT 8: unpriced provider
def test_unpriced_provider_inside_a_task_cannot_escape_the_cost_limit(tmp_path):
    t = PriceTable()
    assert t.cost("mystery", "m", 1000, 1000) is None
    assert t.ceiling_cost(1_000_000, 1_000_000) == pytest.approx(10.0 + 50.0)
    g = BudgetGuard(str(tmp_path / "b.db"))
    g.start("T", Budget(60, 1, 5, 10**9, 0.05))
    m = CallMeter(g, lambda: "T", t)
    task = m.before()
    m.record(task, "mystery", "m", {"input_tokens": 1000, "output_tokens": 1000})
    u = g.usage("T")
    assert u["calls_without_cost"] == 0 and u["cost_usd"] == pytest.approx(0.06)
    with pytest.raises(BudgetExceeded) as ei:
        m.before()
    assert ei.value.limit == "cost"
    # outside a task the row keeps cost NULL (reported as calls_without_cost), nothing is invented
    CallMeter(g, lambda: None, t).record(None, "mystery", "m", {"input_tokens": 1, "output_tokens": 1})
    assert g.usage(UNATTRIBUTED)["calls_without_cost"] == 1


# ------------------------------------------------------------------ finding 6: read API for reports
def test_read_budget_record_agrees_with_the_mission_reason(tmp_path):
    b = build(tmp_path, UsageProvider(plan_of(4)), FakeRunner())
    mid = b.eng.create("g")
    rec = b.eng.run(mid, ctx(max_steps=2))
    path = str(tmp_path / "platform_budget.db")
    by_task = read_budget_record("T-1", path)
    by_mission = read_budget_record(mid, path)
    assert by_task["found"] and by_mission["found"]
    assert by_mission["task_id"] == "T-1" and by_task["mission_id"] == mid
    for view in (by_task, by_mission):
        assert view["state"] == "BUDGET_EXCEEDED" and view["exceeded_limit"] == "steps"
        assert rec.reason.startswith(view["reason"]) and view["reason"] == "BUDGET_EXCEEDED:steps"
        assert limit_from_reason(rec.reason) == view["exceeded_limit"]
        assert view["limits"]["max_steps"] == 2 and view["steps"] == 2
        assert view["calls"] == 1 and view["rows"][0]["provider"] == "claude"
    # the env form (JARVIS_DATA) finds the same store
    assert read_budget_record("T-1", env={"JARVIS_DATA": str(tmp_path)})["exceeded_limit"] == "steps"


def test_read_budget_record_is_read_only_and_honest_about_missing_rows(tmp_path):
    missing = str(tmp_path / "nowhere" / "platform_budget.db")
    out = read_budget_record("T-9", missing)
    assert out["found"] is False and out["state"] == "UNKNOWN" and out["reason"] == ""
    assert not os.path.exists(missing) and not os.path.exists(os.path.dirname(missing))
    g = BudgetGuard(str(tmp_path / "b.db"))
    g.start("T", default_budget({}))
    g.close()
    assert read_budget_record("nobody", str(tmp_path / "b.db"))["found"] is False
    ok = read_budget_record("T", str(tmp_path / "b.db"))
    assert ok["found"] and ok["state"] == "RUNNING" and ok["reason"] == "" and ok["mission_id"] == ""


@pytest.mark.xfail(strict=True, reason="JV-GOV-406: the first plan call is now refused up front, so the engine fails at planning, not revision")
def test_reason_rewrite_engine_failure_was_at_revision(tmp_path):
    p = UsageProvider(plan_of(1), tin=500, tout=500)
    b = build(tmp_path, p, FakeRunner(script={"*": StepStatus.FAILED}))
    led = b.eng.ledger = FakeLedger()
    mid = b.eng.create("g")
    rec = b.eng.run(mid, ctx(max_tokens=1000))
    assert "revision failed" in rec.reason
    assert led.get(f"{mid}:final")[0]["reason"].startswith("revision failed")


def test_reason_rewrite_after_an_engine_failure_writes_a_ledger_correction(tmp_path):
    """'planning failed: BudgetExceeded' was already written as the ledger final record; the
    corrected cause is added so reports do not show two different causes."""
    p = UsageProvider(plan_of(1), tin=500, tout=500)
    r = FakeRunner(script={"*": StepStatus.FAILED})
    b = build(tmp_path, p, r)
    led = b.eng.ledger = FakeLedger()
    mid = b.eng.create("g")
    rec = b.eng.run(mid, ctx(max_tokens=1000))
    assert rec.reason.startswith("BUDGET_EXCEEDED:tokens (engine reason: ")
    fix = led.get(f"{mid}:budget")
    assert len(fix) == 1 and fix[0]["reason"] == rec.reason and fix[0]["limit"] == "tokens"
    assert read_budget_record(mid, str(tmp_path / "platform_budget.db"))["exceeded_limit"] == "tokens"


def test_limit_from_reason():
    assert limit_from_reason("BUDGET_EXCEEDED:wall_clock (hit during the final step; x)") == "wall_clock"
    assert limit_from_reason("BUDGET_EXCEEDED:cost") == "cost"
    assert limit_from_reason("BUDGET_EXCEEDED:made_up") == ""
    assert limit_from_reason("step 0 failed: BUDGET_EXCEEDED:cost") == ""
    assert limit_from_reason(None) == ""


def test_mission_id_column_is_added_to_an_older_store(tmp_path):
    path = str(tmp_path / "old.db")
    c = sqlite3.connect(path)
    c.executescript("""CREATE TABLE budget_tasks (
          task_id TEXT PRIMARY KEY, wall_clock_s REAL NOT NULL, max_retries INTEGER NOT NULL,
          max_steps INTEGER NOT NULL, max_tokens INTEGER NOT NULL, max_cost_usd REAL NOT NULL,
          started_wall REAL NOT NULL, last_wall REAL NOT NULL, elapsed_s REAL NOT NULL DEFAULT 0,
          steps INTEGER NOT NULL DEFAULT 0, retries INTEGER NOT NULL DEFAULT 0,
          state TEXT NOT NULL, exceeded_limit TEXT NOT NULL DEFAULT '', exceeded_at REAL);
        CREATE TABLE budget_usage (
          seq INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL, at REAL NOT NULL,
          provider TEXT NOT NULL, model TEXT NOT NULL, input_tokens INTEGER NOT NULL,
          output_tokens INTEGER NOT NULL, cost_usd REAL);
        INSERT INTO budget_tasks VALUES ('OLD',60,1,5,100,1.0,1,1,12.5,3,0,'BUDGET_EXCEEDED','steps',2);""")
    c.commit(), c.close()
    assert read_budget_record("OLD", path)["exceeded_limit"] == "steps"      # readable before migration
    assert read_budget_record("some-mission", path)["found"] is False
    g = BudgetGuard(path)
    assert g.usage("OLD")["steps"] == 3 and g.exceeded("OLD") == "steps"     # counters kept
    g.bind_mission("OLD", "M-1")
    g.close()
    assert read_budget_record("M-1", path)["task_id"] == "OLD"


# ------------------------------------------------------------------ NIT 10: hook maps
def test_hook_maps_do_not_grow(tmp_path):
    b = build(tmp_path, UsageProvider(plan_of(1)), FakeRunner())
    for i in range(3):
        b.eng.run(b.eng.create("g"), ctx(task_id=f"T-{i}"))
    b.eng.run(b.eng.create("g"), ctx(task_id="T-over", max_steps=1, max_tokens=1))
    assert b.hook._task_of == {} and b.hook._mission_of == {}
