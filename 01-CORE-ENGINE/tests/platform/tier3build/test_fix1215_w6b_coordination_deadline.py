"""fix1215 W6b item 40 (COUNCIL-fix1215-w6b-RULING), JV-PERF-1061: ONE monotonic deadline goes
through the coordinator's pumping and the workers' joins. Every wait is bounded by the per-delegate
timeout AND by the time left, the cancellation grace included."""
import time
from types import SimpleNamespace

from jarvis_platform.agents.base import AgentResult
from jarvis_platform.agents.sdk import SDKAgent
from jarvis_platform.bus import InMemoryBus
from jarvis_platform.registry import Registry
from jarvis_platform.tier3.coordination import Coordinator, Delegation, Worker


class Runner:
    def __init__(self, hold=0.0):
        self.started, self.hold = [], hold

    def run_step(self, step, index=0):
        self.started.append((time.monotonic(), step["action"]))
        if self.hold:
            time.sleep(self.hold)
        return SimpleNamespace(status=SimpleNamespace(value="dispatched"), reason="", result={})


class SlowThenActs(SDKAgent):
    """Overruns every timeout, then tries to act."""
    name, tier, capabilities = "slowact", 1, ("slowact.go",)
    tool_tiers = {"late_action": 1}
    began, outcomes = [], []

    def handle(self, task):
        type(self).began.append(task["n"])
        time.sleep(0.6)
        try:
            self._act("late_action", {}, "after the deadline")
            type(self).outcomes.append("acted")
        except Exception as exc:
            type(self).outcomes.append(type(exc).__name__)
        return AgentResult(True, "late")


class ActsLong(SDKAgent):
    """Starts one action at once; the action itself outlives the deadline."""
    name, tier, capabilities = "actslong", 1, ("actslong.go",)
    tool_tiers = {"long_action": 1}

    def handle(self, task):
        self._act("long_action", {}, "started before the deadline")
        return AgentResult(True, "done")


def test_serial_slow_delegates_return_by_the_overall_deadline():
    bus, reg, runner = InMemoryBus(), Registry(), Runner()
    SlowThenActs.began, SlowThenActs.outcomes = [], []
    w = Worker(SlowThenActs(runner=runner, bus=bus, registry=reg)).start()
    t0 = time.monotonic()
    rep = Coordinator(bus, reg).run(
        [Delegation({"n": i}, agent="slowact", timeout=0.3) for i in range(3)], [w], timeout=0.4)
    elapsed = time.monotonic() - t0
    reported = time.monotonic()
    # three serial joins of 0.3 s each used to take about 0.9 s against a 0.4 s overall timeout
    assert elapsed < 0.4 + 0.3, elapsed
    assert len(rep.results) == 3 and all(r.timed_out and not r.ok for r in rep.results)
    assert SlowThenActs.began == [0, 1]                 # the third arrived with no time left
    assert "not run" in rep.results[2].error
    # cancellation came before the timeout report: nothing acts afterwards
    time.sleep(0.9)
    assert SlowThenActs.outcomes == ["TaskCancelled", "TaskCancelled"]
    assert runner.started == []
    assert SlowThenActs.began == [0, 1]                 # and no late start of the third task
    assert w.pump() == 0 and SlowThenActs.began == [0, 1]
    assert all(ts <= reported for ts, _ in runner.started)


def test_cancellation_grace_is_bounded_by_the_time_left():
    bus, reg, runner = InMemoryBus(), Registry(), Runner(hold=1.0)
    w = Worker(ActsLong(runner=runner, bus=bus, registry=reg), cancel_grace=5.0).start()
    t0 = time.monotonic()
    rep = Coordinator(bus, reg).run([Delegation({}, agent="actslong", timeout=0.2)], [w], timeout=0.25)
    elapsed = time.monotonic() - t0
    # the action in flight used to be waited for through the whole grace (here until it ended, ~1 s)
    assert elapsed < 0.25 + 0.4, elapsed
    (res,) = rep.results
    assert res.timed_out and "still running" in res.error and "no further action can start" in res.error
    assert len(runner.started) == 1


def test_per_delegate_timeout_still_bounds_a_wait_inside_a_long_overall_deadline():
    bus, reg, runner = InMemoryBus(), Registry(), Runner()
    SlowThenActs.began, SlowThenActs.outcomes = [], []
    w = Worker(SlowThenActs(runner=runner, bus=bus, registry=reg)).start()
    t0 = time.monotonic()
    rep = Coordinator(bus, reg).run([Delegation({"n": 0}, agent="slowact", timeout=0.1)], [w], timeout=30)
    assert time.monotonic() - t0 < 0.5
    assert rep.results[0].timed_out and rep.results[0].error == "timeout"
    time.sleep(0.7)
    assert SlowThenActs.outcomes == ["TaskCancelled"]
