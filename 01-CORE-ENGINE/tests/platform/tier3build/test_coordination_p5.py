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

    rep = Coordinator(bus, reg, source="x", clock=clock).run([Delegation({}, agent="slow")], [], 3)
    assert rep.results[0].error == "no such agent"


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
