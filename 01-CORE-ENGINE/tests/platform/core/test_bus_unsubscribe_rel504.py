"""JV-REL-504 (Council fix1215 W3 item 25): idempotent bus unsubscribe on both backends, bounded
completed-id dedupe, and the SSE handler releasing its per-connection group."""
import importlib.util
import pathlib
import threading
import time
import urllib.request
from types import SimpleNamespace

import pytest

from core.audit_log import AuditLog
from core.autonomy import AutonomyDial
from core.safety import KillSwitch
from jarvis_platform.api import ApiContext, make_server
from jarvis_platform.bus import Envelope, InMemoryBus, new_correlation_id
from jarvis_platform.bus.redis_bus import RedisStreamsBus

_spec = importlib.util.spec_from_file_location(
    "_bus_p1_fakes", pathlib.Path(__file__).with_name("test_bus_p1.py"))
_p1 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_p1)

TOK = "t" * 43


def env(t="mission.step.requested"):
    return Envelope(type=t, source="test", correlation_id=new_correlation_id())


class FakeRedis(_p1.FakeRedis):
    """The P1 fake plus XGROUP DESTROY, and an optional hook run inside XGROUP CREATE."""
    create_hook = None

    def xgroup_create(self, s, g, id="0", mkstream=False):
        if self.create_hook is not None:
            self.create_hook(s, g)
        return super().xgroup_create(s, g, id=id, mkstream=mkstream)

    def xgroup_destroy(self, s, g):
        existed = (s, g) in self.cursor
        self.cursor.pop((s, g), None)
        self.pel.pop((s, g), None)
        return 1 if existed else 0

    def groups(self):
        return {g for (_s, g) in self.cursor}


# ------------------------------------------------------------------ in-memory backend

def _mem_state(b, group):
    return (group in b._patterns, group in b._queues, group in b._seen, group in b._inflight,
            any(g == group for g, _ in b._pending.values()))


def test_memory_repeated_disconnects_leave_nothing_and_survivors_still_get_events():
    b = InMemoryBus()
    b.subscribe("keeper", "mission.*")
    for i in range(50):
        g = f"api-sse-{i}"
        b.subscribe(g, "mission.*")
        b.subscribe(g, "gate.*")
        b.publish(env())
        assert len(b.poll(g)) == 1                 # left pending (never acked) on purpose
        b.publish(env())                           # and one still queued
        b.unsubscribe(g)
        b.unsubscribe(g)                           # idempotent
        assert _mem_state(b, g) == (False, False, False, False, False)
    b.unsubscribe("never-subscribed")
    assert set(b._patterns) == {"keeper"} and len(b._pending) == 0
    got = b.poll("keeper", 1000)
    assert len(got) == 100


def test_memory_unsubscribed_group_is_not_recreated_and_late_ack_nack_are_ignored():
    b = InMemoryBus()
    b.subscribe("gone", "mission.*")
    b.publish(env())
    d1 = b.poll("gone")[0]
    b.publish(env())
    d2 = b.poll("gone")[0]
    b.unsubscribe("gone")
    b.ack(d1)
    b.nack(d2, "late")                             # must not re-queue or dead-letter
    b.publish(env())
    assert b.poll("gone") == [] and b.dead_letters() == []
    assert _mem_state(b, "gone") == (False, False, False, False, False)


def test_seen_ids_bounded_and_dedupe_still_works_within_the_bound():
    b = InMemoryBus(seen_max=3)
    b.subscribe("g", "mission.*")
    sent = [env() for _ in range(10)]
    for e in sent:
        b.publish(e)
        (d,) = b.poll("g")
        b.ack(d)
    assert len(b._seen["g"]) == 3 and len(b._inflight["g"]) == 0
    b.publish(sent[-1])                            # a recent completed id: still deduped
    assert b.poll("g") == []
    assert InMemoryBus().seen_max == 4096
    with pytest.raises(ValueError):
        InMemoryBus(seen_max=0)


def test_in_flight_ids_are_never_evicted_by_the_bound():
    b = InMemoryBus(seen_max=1)
    b.subscribe("g", "mission.*")
    held = [env() for _ in range(3)]
    for e in held:
        b.publish(e)
    deliveries = b.poll("g")
    assert len(deliveries) == 3                    # all in flight, none acked
    for e in [env() for _ in range(5)]:            # churn the bounded completed memory
        b.publish(e)
        (d,) = b.poll("g")
        b.ack(d)
    for e in held:                                 # duplicates of in-flight events
        b.publish(e)
    assert b.poll("g") == []
    assert b.pending_count("g") == 3
    b.nack(deliveries[0], "retry me")              # retry path unchanged
    (again,) = b.poll("g")
    assert again.envelope.id == held[0].id and again.envelope.attempt == 2


# ------------------------------------------------------------------ redis backend (fake client)

def test_redis_repeated_disconnects_destroy_the_group_and_survivors_still_get_events():
    fake = FakeRedis()
    r = RedisStreamsBus(client=fake, claim_idle_ms=1000)
    r.subscribe("keeper", "mission.*")
    for i in range(20):
        g = f"api-sse-{i}"
        r.subscribe(g, "mission.*")
        r.publish(env())
        r.publish(env("mission.other"))
        got = r.poll(g, 1000)
        assert len(got) == i * 2 + 2              # a new group reads the stream from the start
        r.unsubscribe(g)
        r.unsubscribe(g)                           # idempotent
        assert fake.groups() == {"keeper"}, fake.groups()
        assert fake.pending(g) == 0
        r.ack(got[0])
        r.nack(got[1], "late")                     # ignored: nothing re-queued for anyone
        assert r.poll(g) == [] and fake.groups() == {"keeper"}
    r.unsubscribe("never-subscribed")
    assert len(r.poll("keeper", 1000)) == 40
    assert r.dead_letters() == []


def test_redis_publish_racing_with_disconnect_cannot_recreate_the_group():
    """Barrier ordering: a publish is stopped INSIDE creating the departing group; the
    disconnect must wait for it (same lock) and then destroy the group. Unsynchronized, the
    disconnect would finish first and the publish would recreate the group for good."""
    fake = FakeRedis()
    r = RedisStreamsBus(client=fake, claim_idle_ms=None)
    r.subscribe("keeper", "mission.*")
    r.subscribe("api-sse-x", "mission.*")
    entered, release = threading.Event(), threading.Event()

    def hook(stream, group):
        if group == "api-sse-x":
            entered.set()
            assert release.wait(10)
    fake.create_hook = hook
    pub = threading.Thread(target=r.publish, args=(env(),))
    pub.start()
    assert entered.wait(10)
    unsub = threading.Thread(target=r.unsubscribe, args=("api-sse-x",))
    unsub.start()
    unsub.join(0.5)
    assert unsub.is_alive(), "disconnect did not wait for the in-progress publish"
    release.set()
    pub.join(10)
    unsub.join(10)
    assert not pub.is_alive() and not unsub.is_alive()
    fake.create_hook = None
    assert fake.groups() == {"keeper"}
    r.publish(env())                               # later publishes and polls do not recreate it
    assert r.poll("api-sse-x") == [] and fake.groups() == {"keeper"}
    assert len(r.poll("keeper")) == 2


# ------------------------------------------------------------------ SSE handler

@pytest.fixture
def api(tmp_path, b6_binding):
    b6_binding(tmp_path / "s.db", tmp_path / "halt" / "HALT")   # TEST-ONLY emulated B6 binding
    rt = SimpleNamespace(
        kill_switch=KillSwitch(str(tmp_path / "s.db"), str(tmp_path / "halt" / "HALT")),
        autonomy=AutonomyDial(str(tmp_path / "a.db")),
        audit=AuditLog(str(tmp_path / "au.db")))
    ctx = ApiContext(rt=rt, token=TOK, bus=InMemoryBus())
    srv = make_server(ctx, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield SimpleNamespace(ctx=ctx, base=f"http://127.0.0.1:{srv.server_address[1]}")
    ctx.stop.set()
    srv.shutdown()
    srv.server_close()


def _sse_groups(bus):
    with bus._lock:
        names = set(bus._patterns) | set(bus._queues) | set(bus._seen)
    return {g for g in names if g.startswith("api-sse-")}


def test_sse_disconnect_unsubscribes_group(api):
    bus = api.ctx.bus
    bus.subscribe("keeper", "mission.*")
    for _ in range(3):
        req = urllib.request.Request(api.base + "/api/events", headers={"X-Jarvis-Token": TOK})
        resp = urllib.request.urlopen(req, timeout=5)
        assert resp.readline().startswith(b": connected")
        assert len(_sse_groups(bus)) == 1
        resp.close()                               # client goes away
        deadline = time.time() + 20
        while _sse_groups(bus) and time.time() < deadline:
            bus.publish(env())                     # the next writes hit the closed socket
            time.sleep(0.1)
        assert _sse_groups(bus) == set(), "SSE consumer group leaked after disconnect"
    assert len(bus.poll("keeper", 10)) >= 1        # the surviving group still gets events
