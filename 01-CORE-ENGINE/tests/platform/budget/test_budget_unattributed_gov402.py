"""JV-GOV-402 follow-ups (Council fix1215 W10 item 3(iv), option (a); W3 item 19; owner Decision
71): the metered boundary (budget/usage.py).

  * a paid model call made WITHOUT a current task goes through the same durable UTC-day admission
    and accounting as a call inside a task;
  * at the ceiling such a call makes ZERO provider calls;
  * an attempt that completed with no usable usage (it failed, or the provider reported none)
    gives back ITS OWN reservation only, never the reservation of a concurrent call.

The provider below is a stand-in (no network): it reports the usage it is told to report."""
import threading

import pytest

from jarvis_platform.budget import usage as usage_mod
from jarvis_platform.budget.guard import Budget, BudgetExceeded, BudgetGuard
from jarvis_platform.budget.usage import UNATTRIBUTED, CallMeter, MeteredProvider, PriceTable

NOON = 20_000 * 86400.0 + 12 * 3600.0          # 12:00 UTC of some day
BIG = Budget(wall_clock_s=10_000_000.0, max_retries=5, max_steps=100, max_tokens=10**9,
             max_cost_usd=20.0)
USAGE = {"input_tokens": 75_000, "output_tokens": 0}     # claude-opus-5-5 at $4/Mtok in = $0.30
COST = 0.30


class Clock:
    def __init__(self, t=NOON):
        self.t = t

    def __call__(self):
        return self.t


def mk(tmp_path, cap="1", clock=None):
    return BudgetGuard(str(tmp_path / "budget.db"), monotonic=lambda: 0.0, wall=clock or Clock(),
                       env={"JARVIS_BUDGET_MAX_DAILY_COST_USD": cap})


class Prov:
    """Stand-in paid provider. `usage` None = the API reported no usage; `fail` = the call raises."""
    name, model = "claude", "claude-opus-5-5"

    def __init__(self, usage=USAGE, fail=None, during=None, entered=None, gate=None):
        self.usage, self.fail, self.during = usage, fail, during
        self.entered, self.gate = entered, gate
        self.calls = 0
        self.last_usage = None

    def _call(self):
        self.calls += 1
        if self.during is not None:
            self.during()
        if self.entered is not None:
            self.entered.set()
        if self.gate is not None:
            assert self.gate.wait(20)
        if self.fail is not None:
            raise self.fail
        self.last_usage = self.usage
        return "ok"

    def complete(self, system, user):
        return self._call()

    def plan(self, goal, context=None):
        self._call()
        return {"steps": []}


def metered(guard, prov, task=None):
    return MeteredProvider(prov, guard, lambda: task, PriceTable())


def reserved(guard):
    return guard.daily_usage()["reserved_usd"]


def spent(guard):
    return guard.daily_usage()["spent_usd"]


def reservations(guard):
    with guard._lock:
        return guard._c.execute(
            "SELECT task_id, holder FROM budget_daily_reservations ORDER BY seq").fetchall()


def refused_daily(fn):
    with pytest.raises(BudgetExceeded) as e:
        fn()
    assert e.value.limit == "daily_cost"
    return e.value


# ------------------------------------------------------------------ below the cap: it counts
def test_unattributed_call_below_the_cap_counts_toward_the_cap(tmp_path):
    guard = mk(tmp_path, cap="1")
    in_flight = []
    p = Prov(during=lambda: in_flight.append(reserved(guard)))
    m = metered(guard, p)
    assert m.complete("s", "u") == "ok"
    assert in_flight == [0.5]                       # admitted: its reservation was held in flight
    assert spent(guard) == pytest.approx(COST) and reserved(guard) == 0.0   # reconciled
    assert m.plan("g") == {"steps": []}
    assert spent(guard) == pytest.approx(2 * COST)
    assert guard.usage(UNATTRIBUTED)["calls"] == 2
    # $0.60 spent + $0.50 for the next call > $1.00: the unattributed spend used the SAME ceiling
    refused_daily(lambda: m.complete("s", "u"))
    assert p.calls == 2
    guard.start("T", BIG)
    refused_daily(lambda: guard.check("T", "model_call"))      # a task call is refused by it too
    guard.close()


# ------------------------------------------------------------------ at the cap: zero provider calls
def test_unattributed_call_at_the_cap_makes_zero_provider_calls(tmp_path):
    clock = Clock()
    guard = mk(tmp_path, cap="1", clock=clock)
    guard.start("T", BIG)
    guard.check("T", "model_call")
    guard.record_usage("T", "claude", "m", 10, 10, 1.0)        # a task spent the whole day's $1
    p = Prov()
    m = metered(guard, p)
    exc = refused_daily(lambda: m.complete("s", "u"))
    assert exc.task_id == UNATTRIBUTED
    refused_daily(lambda: m.plan("g"))
    refused_daily(CallMeter(guard, lambda: None, PriceTable()).before)   # the vision tool's entry
    usage_mod.set_active_meter(CallMeter(guard, lambda: None, PriceTable()))
    try:
        refused_daily(lambda: usage_mod.metered_complete(p, "s", "u"))   # the tier-3 roles' entry
    finally:
        usage_mod.set_active_meter(None)
    assert p.calls == 0 and p.last_usage is None
    assert guard.usage(UNATTRIBUTED)["calls"] == 0 and reserved(guard) == 0.0
    guard.close()
    again = mk(tmp_path, cap="1", clock=clock)                 # durable: a restart changes nothing
    refused_daily(lambda: metered(again, p).complete("s", "u"))
    assert p.calls == 0
    clock.t += 86400.0                                         # the next UTC day has room again
    assert metered(again, p).complete("s", "u") == "ok" and p.calls == 1
    again.close()


def test_concurrent_unattributed_admission_at_the_cap_admits_exactly_one(tmp_path):
    guard = mk(tmp_path, cap="0.5")                            # room for one reservation
    meter = CallMeter(guard, lambda: None, PriceTable())
    n = 8
    barrier, results = threading.Barrier(n), []

    def go():
        barrier.wait(20)
        try:
            meter.before()
            results.append("admitted")
        except BudgetExceeded as exc:
            results.append(exc.limit)
    threads = [threading.Thread(target=go) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    assert sorted(results) == ["admitted"] + ["daily_cost"] * (n - 1)
    guard.close()


# ------------------------------------------------------------------ release: own reservation only
@pytest.mark.parametrize("task", [None, "T"])
def test_failed_or_usage_less_attempt_releases_only_its_own_reservation(tmp_path, task):
    guard = mk(tmp_path, cap="20")
    if task:
        guard.start(task, BIG)
    entered, gate = threading.Event(), threading.Event()
    slow = Prov(entered=entered, gate=gate)
    t = threading.Thread(target=lambda: metered(guard, slow, task).complete("s", "u"))
    t.start()
    try:
        assert entered.wait(20)
        held = reservations(guard)                  # the concurrent call, still in flight
        assert len(held) == 1 and held[0][0] == (task or UNATTRIBUTED)
        assert reserved(guard) == 0.5

        failing = Prov(fail=RuntimeError("boom"), during=lambda: seen.append(reserved(guard)))
        seen = []
        for _ in range(3):                          # e.g. retried attempts: nothing accumulates
            with pytest.raises(RuntimeError):
                metered(guard, failing, task).complete("s", "u")
        assert failing.calls == 3 and seen == [1.0, 1.0, 1.0]     # each attempt WAS admitted
        assert reservations(guard) == held and reserved(guard) == 0.5

        silent = Prov(usage=None)                   # the API reported no usage
        assert metered(guard, silent, task).complete("s", "u") == "ok"
        assert reservations(guard) == held and reserved(guard) == 0.5
        # COUNCIL-fix1215-w15 item 5 (JV-GOV-406): inside a task, a SENT attempt whose usage is
        # unknown is charged its reserved bound (4 attempts here); outside a task nothing is
        # reserved per attempt, so nothing is charged. Either way the day slot is reconciled.
        charged = spent(guard)
        assert (charged > 0.0) if task else (charged == 0.0)
    finally:
        gate.set()
        t.join(20)
    assert reservations(guard) == [] and spent(guard) == pytest.approx(COST + charged)
    guard.close()


def test_release_own_daily_never_releases_another_threads_reservation(tmp_path):
    guard = mk(tmp_path, cap="20")
    guard.start("T", BIG)
    t = threading.Thread(target=lambda: guard.check("T", "model_call"))     # another thread's call
    t.start()
    t.join(20)
    assert reserved(guard) == 0.5
    assert guard.release_own_daily("T") is False               # this thread holds nothing
    assert guard.release_own_daily(UNATTRIBUTED) is False
    assert reserved(guard) == 0.5
    guard.check("T", "model_call")                             # now this thread holds one too
    assert reserved(guard) == 1.0
    assert guard.release_own_daily("T") is True
    assert guard.release_own_daily("T") is False               # idempotent
    assert reserved(guard) == 0.5
    guard.close()


def test_admit_daily_is_not_a_way_around_a_tasks_own_limits(tmp_path):
    guard = mk(tmp_path, cap="20")
    guard.start("T", Budget(1000.0, 2, 50, 10**6, 1.0))
    with pytest.raises(ValueError):
        guard.admit_daily("T")                                 # a budgeted task must use check()
    for bad in ("", None, 7):
        with pytest.raises(ValueError):
            guard.admit_daily(bad)
    assert reserved(guard) == 0.0
    guard.admit_daily(UNATTRIBUTED)
    assert reservations(guard)[0][0] == UNATTRIBUTED and reserved(guard) == 0.5
    guard.close()
