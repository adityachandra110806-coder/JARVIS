"""JV-GOV-402 (Council fix1215 W3 item 19, W0 item 5(c); owner Decision 71): one USD 20 per UTC
day ceiling across all tasks, enforced in BudgetGuard.check() for every model call, with durable
and atomic admission. BudgetGuard side only (the metered provider boundary is not changed here)."""
import threading

import pytest

from jarvis_platform.budget import guard as g
from jarvis_platform.budget.guard import Budget, BudgetExceeded, BudgetGuard

NOON = 20_000 * 86400.0 + 12 * 3600.0          # 12:00 UTC of some day
BIG = Budget(wall_clock_s=10_000_000.0, max_retries=5, max_steps=100, max_tokens=10**9,
             max_cost_usd=20.0)


class Clock:
    def __init__(self, t=NOON):
        self.t = t

    def __call__(self):
        return self.t


def mk(tmp_path, clock=None, env=None):
    clock = clock or Clock()
    return BudgetGuard(str(tmp_path / "budget.db"), monotonic=lambda: 0.0, wall=clock,
                       env={} if env is None else env), clock


def spend(guard, task, usd):
    guard.record_usage(task, "claude", "m", 10, 10, usd)


def refused(guard, task, kind="model_call"):
    with pytest.raises(BudgetExceeded) as e:
        guard.check(task, kind)
    return e.value.limit


@pytest.mark.parametrize("env", [{}, {"JARVIS_BUDGET_MAX_DAILY_COST_USD": ""},
                                 {"JARVIS_BUDGET_MAX_DAILY_COST_USD": "abc"},
                                 {"JARVIS_BUDGET_MAX_DAILY_COST_USD": "inf"},
                                 {"JARVIS_BUDGET_MAX_DAILY_COST_USD": "nan"},
                                 {"JARVIS_BUDGET_MAX_DAILY_COST_USD": "0"},
                                 {"JARVIS_BUDGET_MAX_DAILY_COST_USD": "-5"}])
def test_default_daily_cap_is_a_fixed_finite_20_usd(tmp_path, env):
    assert g.daily_cost_cap(env) == 20.0
    guard, _ = mk(tmp_path, env=env)
    assert guard.daily_cap_usd == 20.0
    guard.close()


def test_daily_cap_spans_tasks(tmp_path):
    guard, _ = mk(tmp_path)
    for t in ("task-a", "task-b", "task-c"):
        guard.start(t, BIG)
    guard.check("task-a", "model_call")
    spend(guard, "task-a", 12.0)
    guard.check("task-b", "model_call")
    spend(guard, "task-b", 7.6)                 # each task is under its own $20; together $19.60
    assert guard.usage("task-a")["state"] == "RUNNING" and guard.usage("task-b")["state"] == "RUNNING"
    assert refused(guard, "task-b") == "daily_cost"
    assert refused(guard, "task-c") == "daily_cost"      # a FRESH task gets no fresh daily budget
    assert refused(guard, "task-a") == "daily_cost"
    assert guard.exceeded("task-c") == "daily_cost"
    assert g.limit_from_reason(g.reason_for("daily_cost")) == "daily_cost"
    d = guard.daily_usage()
    assert d["cap_usd"] == 20.0 and d["spent_usd"] == pytest.approx(19.6) and d["reserved_usd"] == 0.0
    guard.close()


def test_daily_cap_survives_restart_and_resets_on_the_next_utc_day(tmp_path):
    guard, clock = mk(tmp_path)
    guard.start("task-a", BIG)
    guard.check("task-a", "model_call")
    spend(guard, "task-a", 19.8)
    guard.close()
    guard2, _ = mk(tmp_path, clock)             # a new process over the same store
    guard2.start("task-b", BIG)
    assert refused(guard2, "task-b") == "daily_cost"
    clock.t = NOON + 86400.0                    # the next UTC day
    guard2.start("task-d", BIG)
    guard2.check("task-d", "model_call")        # admitted again
    assert guard2.daily_usage()["spent_usd"] == 0.0
    clock.t = NOON + 86400.0 - 12 * 3600.0 - 1  # 23:59:59 of the first day: still that day's total
    guard2.start("task-e", BIG)
    assert refused(guard2, "task-e") == "daily_cost"
    guard2.close()


def test_concurrent_admission_at_the_cap_admits_exactly_one(tmp_path):
    """Two processes' worth of guards (separate connections) race for the last reservation."""
    setup, clock = mk(tmp_path)
    setup.start("seed", BIG)
    setup.check("seed", "model_call")
    spend(setup, "seed", 19.4)                  # headroom $0.60: exactly one $0.50 reservation
    guards = []
    for name in ("task-a", "task-b"):
        gd, _ = mk(tmp_path, clock)
        gd.start(name, BIG)
        guards.append((gd, name))
    barrier, results = threading.Barrier(2), {}

    def worker(gd, name):
        barrier.wait(10)
        try:
            gd.check(name, "model_call")
            results[name] = "admitted"
        except BudgetExceeded as exc:
            results[name] = exc.limit

    threads = [threading.Thread(target=worker, args=a) for a in guards]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(results.values()) == ["admitted", "daily_cost"], results
    assert setup.daily_usage()["reserved_usd"] == pytest.approx(0.5)
    for gd, _ in guards:
        gd.close()
    setup.close()


def test_call_within_both_limits_proceeds_and_usage_reconciles_the_reservation(tmp_path):
    guard, _ = mk(tmp_path)
    guard.start("task-a", BIG)
    guard.check("task-a", "step")
    guard.check("task-a", "final")
    assert guard.daily_usage()["reserved_usd"] == 0.0       # only model calls reserve
    guard.check("task-a", "model_call")
    assert guard.daily_usage()["reserved_usd"] == pytest.approx(0.5)
    spend(guard, "task-a", 0.03)
    d = guard.daily_usage()
    assert d["reserved_usd"] == 0.0 and d["spent_usd"] == pytest.approx(0.03)
    guard.check("task-a", "model_call")
    assert guard.usage("task-a")["state"] == "RUNNING"
    guard.close()


def test_per_task_ceiling_is_retained_and_reported_first(tmp_path):
    guard, _ = mk(tmp_path)
    guard.start("small", Budget(1000.0, 2, 50, 10**6, 1.0))
    guard.check("small", "model_call")
    spend(guard, "small", 1.0)
    assert refused(guard, "small") == "cost"
    guard.start("other", BIG)
    guard.check("other", "model_call")                      # the day has room: another task runs
    guard.close()


def test_calls_that_record_no_usage_do_not_leak_the_daily_headroom(tmp_path):
    guard, clock = mk(tmp_path)
    guard.start("task-a", BIG)
    for _ in range(200):                                    # same thread: the old one is replaced
        guard.check("task-a", "model_call")
    assert guard.daily_usage()["reserved_usd"] == pytest.approx(0.5)
    guard.release_daily("task-a")
    guard.release_daily("task-a")                           # idempotent
    assert guard.daily_usage()["reserved_usd"] == 0.0
    for i in range(60):                                     # many tasks, each ends its run
        guard.start(f"t{i}", BIG)
        guard.check(f"t{i}", "model_call")
        guard.finish(f"t{i}")
    assert guard.daily_usage()["reserved_usd"] == 0.0
    guard.start("held", BIG)
    guard.check("held", "model_call")
    clock.t += g.DAILY_RESERVE_TTL_S + 1                    # never reconciled: stops counting
    assert guard.daily_usage()["reserved_usd"] == 0.0
    guard.close()


def test_operator_override_is_honoured_and_is_the_only_knob(tmp_path):
    guard, _ = mk(tmp_path, env={"JARVIS_BUDGET_MAX_DAILY_COST_USD": "1.00"})
    guard.start("task-a", BIG)
    guard.check("task-a", "model_call")
    spend(guard, "task-a", 0.6)
    assert refused(guard, "task-a") == "daily_cost"         # 0.6 + 0.5 > 1.00
    guard.close()
