import time

from jarvis_platform.agents.base import AgentResult
from jarvis_platform.agents.sdk import SDKAgent
from jarvis_platform.bus import InMemoryBus
from jarvis_platform.registry import Registry
from jarvis_platform.tier3.coordination import Coordinator, Delegation, Worker


class Echo(SDKAgent):
    name, tier, capabilities = "echo", 0, ("echo.say",)

    def handle(self, task):
        return AgentResult(True, "echo:" + task["msg"])


class Boom(SDKAgent):
    name, tier, capabilities = "boom", 0, ("boom.go",)

    def handle(self, task):
        raise RuntimeError("kaput")


class Slow(SDKAgent):
    name, tier, capabilities = "slow", 0, ("slow.go",)

    def handle(self, task):
        time.sleep(1.0)
        return AgentResult(True, "late")


def setup():
    bus, reg = InMemoryBus(), Registry()
    ws = [Worker(c(bus=bus, registry=reg)).start() for c in (Echo, Boom, Slow)]
    return bus, reg, ws, Coordinator(bus, reg)


def test_delegate_aggregate_and_isolate():
    bus, reg, ws, co = setup()
    rep = co.run([Delegation({"msg": "hi"}, agent="echo"), Delegation({}, agent="boom"),
                  Delegation({}, capability="slow.go", timeout=0.1),
                  Delegation({}, agent="ghost"), Delegation({"msg": "2"}, capability="echo.say")], ws)
    by = {r.task_id: r for r in rep.results}
    assert by["task-0"].ok and by["task-0"].summary == "echo:hi"
    assert not by["task-1"].ok and "kaput" in by["task-1"].error
    assert by["task-2"].timed_out and not by["task-2"].ok
    assert by["task-3"].error == "no such agent"
    assert by["task-4"].ok and not rep.ok and len(rep.failed) == 3


def test_overall_deadline():
    bus, reg, ws, _ = setup()
    t = [0.0]

    def clock():
        t[0] += 1.0
        return t[0]

    ran = []

    class Rec(SDKAgent):
        name, tier, capabilities = "rec", 0, ("rec.go",)

        def handle(self, task):
            ran.append(task)
            return AgentResult(True, "ran")

    w = Worker(Rec(bus=bus, registry=reg)).start()
    # the fake clock passes the deadline before the first pump: the task is still queued
    rep = Coordinator(bus, reg, source="x", clock=clock).run([Delegation({"n": 1}, agent="rec")], [w], 0.5)
    assert len(rep.results) == 1 and rep.results[0].timed_out and rep.results[0].error == "timeout"
    assert not rep.ok and ran == []
    # a task reported as timed out must not run when the worker gets to it later
    assert w.pump() == 1 and ran == []
    # the worker still serves later work
    rep2 = Coordinator(bus, reg, source="y").run([Delegation({"n": 2}, agent="rec")], [w], 5)
    assert rep2.ok and ran == [{"n": 2}]


def test_no_such_agent_without_workers():
    bus, reg, ws, _ = setup()
    rep = Coordinator(bus, reg, source="x").run([Delegation({}, agent="slow")], [], 3)
    assert rep.results[0].error == "no such agent"


class RecRunner:
    """Stand-in for MissionRunner.run_step: records every action that really reached it."""
    def __init__(self, hold=0.0):
        self.steps, self.hold, self.done = [], hold, []

    def run_step(self, step, index=0):
        self.steps.append((time.monotonic(), step["action"]))
        if self.hold:
            time.sleep(self.hold)
        self.done.append(step["action"])
        from types import SimpleNamespace
        return SimpleNamespace(status=SimpleNamespace(value="dispatched"), reason="", result={})


class ActsLate(SDKAgent):
    """Acts once, overruns its timeout, then tries to act again (audit probe P5)."""
    name, tier, capabilities = "late", 1, ("late.go",)
    tool_tiers = {"first": 1, "second": 1}
    outcome = None

    def handle(self, task):
        self._act("first", {}, "before the deadline")
        time.sleep(task["sleep"])
        try:
            self._act("second", {}, "after the deadline")
            type(self).outcome = "acted"
        except Exception as exc:
            type(self).outcome = type(exc).__name__
        return AgentResult(True, "late")


def test_timed_out_agent_cannot_act_after_timeout_is_reported():
    bus, reg, runner = InMemoryBus(), Registry(), RecRunner()
    ActsLate.outcome = None
    w = Worker(ActsLate(runner=runner, bus=bus, registry=reg)).start()
    rep = Coordinator(bus, reg).run([Delegation({"sleep": 0.4}, agent="late", timeout=0.1)], [w])
    reported = time.monotonic()
    assert rep.results[0].timed_out and rep.results[0].error == "timeout"
    assert [a for _, a in runner.steps] == ["first"]
    time.sleep(0.6)                          # let the abandoned thread reach its second action
    assert ActsLate.outcome == "TaskCancelled"
    assert [a for _, a in runner.steps] == ["first"]          # nothing acted after the report
    assert all(ts <= reported for ts, _ in runner.steps)
    # the runner still works for a fresh task on the same agent
    ActsLate.outcome = None
    rep2 = Coordinator(bus, reg, source="again").run([Delegation({"sleep": 0}, agent="late")], [w])
    assert rep2.ok and ActsLate.outcome == "acted" and [a for _, a in runner.steps][-2:] == ["first", "second"]


def test_action_in_flight_at_deadline_finishes_before_timeout_is_reported():
    class One(SDKAgent):
        name, tier, capabilities = "one", 1, ("one.go",)
        tool_tiers = {"slow_action": 1, "next": 1}

        def handle(self, task):
            self._act("slow_action", {}, "straddles the deadline")
            self._act("next", {}, "must never start")
            return AgentResult(True, "x")

    bus, reg, runner = InMemoryBus(), Registry(), RecRunner(hold=0.4)
    w = Worker(One(runner=runner, bus=bus, registry=reg)).start()
    rep = Coordinator(bus, reg).run([Delegation({}, agent="one", timeout=0.1)], [w])
    assert rep.results[0].timed_out and rep.results[0].error == "timeout"
    assert runner.done == ["slow_action"]    # it had finished by the time timeout was reported
    time.sleep(0.6)
    assert runner.done == ["slow_action"] and [a for _, a in runner.steps] == ["slow_action"]


def test_action_still_running_after_grace_is_reported_honestly():
    class Stuck(SDKAgent):
        name, tier, capabilities = "stuck", 1, ("stuck.go",)
        tool_tiers = {"hang": 1}

        def handle(self, task):
            self._act("hang", {}, "outlives deadline and grace")
            return AgentResult(True, "x")

    bus, reg, runner = InMemoryBus(), Registry(), RecRunner(hold=0.6)
    w = Worker(Stuck(runner=runner, bus=bus, registry=reg), cancel_grace=0.05).start()
    rep = Coordinator(bus, reg).run([Delegation({}, agent="stuck", timeout=0.05)], [w])
    assert rep.results[0].timed_out and "still running" in rep.results[0].error
    time.sleep(0.8)


def test_sdk_lifecycle_and_error_isolation():
    bus, reg = InMemoryBus(), Registry()

    class Bad(SDKAgent):
        name, tier, subscriptions = "bad", 0, ("x.ev",)

        def on_event(self, env):
            raise ValueError("nope")

    a = Bad(bus=bus, registry=reg).start()
    a.start()  # idempotent
    bus.subscribe("watch", "agent.error")
    a.publish("x.ev", {}, correlation_id=None)
    assert a.pump() == 1 and a.errors == ["ValueError: nope"]
    assert [d.envelope.type for d in bus.poll("watch")] == ["agent.error"]
    assert reg.snapshot().get("agent", "bad") is not None
    a.stop()
    assert a.pump() == 0
