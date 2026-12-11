import fnmatch
import os
import pathlib
import subprocess
import sys

import pytest
from jarvis_platform.bus import Envelope, EnvelopeError, InMemoryBus, new_correlation_id
from jarvis_platform.bus.redis_bus import RedisStreamsBus


def env(t="mission.step.requested", cor=None, **kw):
    return Envelope(type=t, source="test", correlation_id=cor or new_correlation_id(), **kw)


def test_envelope_validates_and_roundtrips():
    e = env(payload={"a": 1}).validate()
    assert Envelope.from_json(e.to_json()) == e
    child = e.child("mission.step.done", "test")
    assert child.causation_id == e.id and child.correlation_id == e.correlation_id


@pytest.mark.parametrize("kw", [dict(cor="x"), dict(t="BadType"), dict(version=99)])
def test_envelope_rejects(kw):
    with pytest.raises(EnvelopeError):
        env(**kw).validate()
    with pytest.raises(EnvelopeError):
        Envelope(type="a.b", source="s", correlation_id="").validate()


def test_pubsub_groups_and_ack():
    b = InMemoryBus()
    b.subscribe("g1", "mission.*"); b.subscribe("g2", "mission.*"); b.subscribe("g3", "other.*")
    b.publish(env())
    got = b.poll("g1"); assert len(got) == 1
    b.ack(got[0]); assert b.pending_count("g1") == 0 and b.poll("g1") == []
    assert len(b.poll("g2")) == 1 and b.poll("g3") == []
    b.publish(env()); d = b.poll("g1")[0]; assert b.pending_count("g1") == 1
    b.ack(d); assert b.pending_count("g1") == 0


def test_retry_then_dead_letter():
    b = InMemoryBus(max_attempts=3)
    b.subscribe("g", "mission.*"); b.publish(env())
    calls = []
    def bad(e): calls.append(e.attempt); raise RuntimeError("boom")
    for _ in range(5):
        b.process("g", bad)
    assert calls == [1, 2, 3]
    dl = b.dead_letters()
    assert len(dl) == 1 and dl[0].attempts == 3 and "boom" in dl[0].reason


def test_invalid_goes_to_dead_letter():
    b = InMemoryBus(); b.subscribe("g", "*")
    b.publish(Envelope(type="a.b", source="s", correlation_id=""))
    assert b.poll("g") == [] and "validation" in b.dead_letters()[0].reason


class FakeRedis:
    """Hand-written stand-in for the few Redis Streams commands the bus uses.

    It is NOT Redis. It models: per-stream entries, a per-group read cursor, a pending
    entries list (PEL) with owner / last-delivery time / delivery count, XACK removing
    from the PEL, XAUTOCLAIM by idle time against an injectable clock (`now_ms`), and
    MULTI/EXEC pipelines that apply all queued commands or none. `arm(n)` makes the
    n-th following write unit (a direct XADD/XACK, or one EXEC) fail before it applies,
    which is how a client crash at that point looks to the server.
    """

    def __init__(self):
        self.streams = {}; self.cursor = {}; self.pel = {}; self.seq = {}
        self.now_ms = 0; self._crash_at = None; self._writes = 0

    def arm(self, n): self._crash_at = n; self._writes = 0
    def disarm(self): self._crash_at = None

    def _unit(self):
        self._writes += 1
        if self._crash_at is not None and self._writes == self._crash_at:
            raise ConnectionError("simulated crash")

    def _xadd(self, s, f):
        self.seq[s] = self.seq.get(s, 0) + 1; mid = f"{self.seq[s]}-0"
        self.streams.setdefault(s, []).append((mid, {k: str(v) for k, v in f.items()})); return mid

    def _xack(self, s, g, mid): return 1 if self.pel.get((s, g), {}).pop(mid, None) else 0

    def xgroup_create(self, s, g, id="0", mkstream=False):
        if (s, g) in self.cursor: raise Exception("BUSYGROUP Consumer Group name already exists")
        self.streams.setdefault(s, []); self.cursor[(s, g)] = 0; self.pel[(s, g)] = {}

    def xadd(self, s, f): self._unit(); return self._xadd(s, f)
    def xack(self, s, g, mid): self._unit(); return self._xack(s, g, mid)
    def scan_iter(self, match=None):
        return [k for k in self.streams if match is None or fnmatch.fnmatchcase(k, match)]

    def xreadgroup(self, g, c, streams, count=10, block=None):
        out = []
        for s, start in streams.items():
            assert start == ">", "the fake only models reading new entries"
            pos = self.cursor[(s, g)]; ents = self.streams[s][pos:pos + count]
            self.cursor[(s, g)] = pos + len(ents)
            for mid, _ in ents:
                self.pel[(s, g)][mid] = [c, self.now_ms, 1]
            if ents: out.append((s, [(m, dict(f)) for m, f in ents]))
        return out

    def xautoclaim(self, s, g, consumer, min_idle_time, start_id="0-0", count=None):
        claimed = []; fields = dict(self.streams.get(s, []))
        for mid, rec in sorted(self.pel.get((s, g), {}).items(), key=lambda kv: int(kv[0].split("-")[0])):
            if count is not None and len(claimed) >= count: break
            if self.now_ms - rec[1] >= min_idle_time:
                rec[0] = consumer; rec[1] = self.now_ms; rec[2] += 1
                claimed.append((mid, dict(fields[mid])))
        return ["0-0", claimed, []]

    def pipeline(self, transaction=True):
        assert transaction, "the bus must use MULTI/EXEC"
        fake, queued = self, []
        class Pipe:
            def xadd(self, s, f): queued.append(("add", s, f))
            def xack(self, s, g, mid): queued.append(("ack", s, g, mid))
            def execute(self):
                fake._unit()  # a crash before EXEC applies nothing
                return [fake._xadd(*c[1:]) if c[0] == "add" else fake._xack(*c[1:]) for c in queued]
        return Pipe()

    def xrange(self, s): return list(self.streams.get(s, []))
    def pending(self, g): return sum(len(p) for (s, gg), p in self.pel.items() if gg == g)


def redis_bus(fake=None, **kw):
    fake = fake or FakeRedis()
    kw.setdefault("claim_idle_ms", 1000)
    b = RedisStreamsBus(client=fake, **kw); b.subscribe("g", "mission.*")
    return b, fake


def test_redis_bus_with_fake_client_retry_and_dlq():
    r, fake = redis_bus(max_attempts=2)
    r.publish(env())
    def bad(e): raise RuntimeError("x")
    assert r.process("g", bad) == 0 and r.process("g", bad) == 0
    dl = r.dead_letters()
    assert len(dl) == 1 and dl[0].attempts == 2 and dl[0].group == "g" and "x" in dl[0].reason
    assert fake.pending("g") == 0
    r.publish(env()); got = []
    assert r.process("g", got.append) == 1 and len(got) == 1 and fake.pending("g") == 0


@pytest.mark.parametrize("crash_at", [1, 2, 3])
def test_redis_nack_crash_never_loses_the_message(crash_at):
    """A client crash at any write unit of nack leaves the message deliverable (fake Redis)."""
    r, fake = redis_bus(max_attempts=5)
    e = env(); r.publish(e)
    d = r.poll("g")[0]
    fake.arm(crash_at)
    try:
        r.nack(d, "boom")
    except ConnectionError:
        pass
    fake.disarm()
    fake.now_ms += 5000  # past claim_idle_ms: a still-pending entry is reclaimed
    got = r.poll("g")
    assert [x.envelope.id for x in got] == [e.id] and got[0].envelope.attempt == 2
    assert r.dead_letters() == []


def test_redis_nack_crash_at_dead_letter_step_is_not_lost():
    r, fake = redis_bus(max_attempts=1)
    e = env(); r.publish(e)
    d = r.poll("g")[0]
    fake.arm(1)
    with pytest.raises(ConnectionError):
        r.nack(d, "boom")
    fake.disarm()
    assert r.dead_letters() == [] and fake.pending("g") == 1  # still pending, not dropped
    fake.now_ms += 5000
    assert r.poll("g") == []
    dl = r.dead_letters()
    assert [x.envelope.id for x in dl] == [e.id] and fake.pending("g") == 0


def test_redis_unacked_delivery_is_redelivered_after_idle():
    r, fake = redis_bus()
    e = env(); r.publish(e)
    assert len(r.poll("g")) == 1            # delivered, then the consumer "crashes": no ack
    assert r.poll("g") == []                # not idle long enough yet
    fake.now_ms += 999
    assert r.poll("g") == []
    fake.now_ms += 1
    other, _ = redis_bus(fake, consumer="c2")  # any consumer of the group may reclaim it
    got = other.poll("g")
    assert [x.envelope.id for x in got] == [e.id] and got[0].envelope.attempt == 2
    other.ack(got[0]); fake.now_ms += 5000
    assert other.poll("g") == [] and r.poll("g") == [] and fake.pending("g") == 0


def test_redis_acked_message_is_never_reclaimed():
    r, fake = redis_bus()
    r.publish(env()); r.ack(r.poll("g")[0])
    fake.now_ms += 10_000
    assert r.poll("g") == [] and r.dead_letters() == []


def test_redis_abandoned_poison_message_ends_in_dead_letter():
    r, fake = redis_bus(max_attempts=3)
    e = env(); r.publish(e)
    attempts = []
    for _ in range(6):
        attempts += [d.envelope.attempt for d in r.poll("g")]  # never acked
        fake.now_ms += 1000
    assert attempts == [1, 2, 3]
    dl = r.dead_letters()
    assert len(dl) == 1 and dl[0].envelope.id == e.id and dl[0].attempts == 3
    assert "stale pending" in dl[0].reason and fake.pending("g") == 0


def test_redis_reclaim_can_be_disabled_and_is_validated():
    r, fake = redis_bus(claim_idle_ms=None)
    r.publish(env()); assert len(r.poll("g")) == 1
    fake.now_ms += 10**9
    assert r.poll("g") == [] and fake.pending("g") == 1
    for bad in (-1, True, "5"):
        with pytest.raises(ValueError):
            RedisStreamsBus(client=FakeRedis(), claim_idle_ms=bad)


def test_redis_poll_validates_entries_written_by_other_clients():
    r, fake = redis_bus()
    good = env(); r.publish(good)
    stream = "jarvis:bus:mission.step.requested"
    fake.xadd(stream, {"envelope": Envelope(type="mission.step.requested", source="s", correlation_id="").to_json()})
    fake.xadd(stream, {"envelope": "{not json"})
    fake.xadd(stream, {"other": "field"})
    assert [d.envelope.id for d in r.poll("g")] == [good.id]
    assert len(fake.streams["jarvis:bus:dead"]) == 3 and fake.pending("g") == 1
    assert any("correlation_id" in d.reason for d in r.dead_letters())


def test_redis_bus_lazy_import(monkeypatch):
    """Importing the module and using an injected client must not need the redis package."""
    engine = pathlib.Path(__file__).resolve().parents[3]
    code = ("import sys; sys.modules['redis'] = None\n"
            "import jarvis_platform.bus.redis_bus as m\n"
            "m.RedisStreamsBus(client=object())\n"
            "try:\n    m.RedisStreamsBus()\nexcept ImportError:\n    print('LAZY-OK')\n")
    res = subprocess.run([sys.executable, "-c", code], cwd=str(engine), capture_output=True, text=True,
                         timeout=120, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    assert res.returncode == 0 and "LAZY-OK" in res.stdout, res.stderr

@pytest.mark.parametrize("attempt", [0, -1, True, "2", 1.5, None])
def test_envelope_rejects_bad_attempt(attempt):
    with pytest.raises(EnvelopeError):
        env(attempt=attempt).validate()
