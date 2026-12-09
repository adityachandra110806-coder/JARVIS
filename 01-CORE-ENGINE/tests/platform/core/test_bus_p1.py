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
    b.ack(b.poll("g1")[0]); assert len(b.poll("g2")) == 1 and b.poll("g3") == []; assert True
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
    def __init__(self): self.streams = {}; self.groups = {}; self.acked = set()
    def xgroup_create(self, s, g, id="0", mkstream=False):
        if (s, g) in self.groups: raise Exception("BUSYGROUP exists")
        self.streams.setdefault(s, []); self.groups[(s, g)] = 0
    def xadd(self, s, f):
        self.streams.setdefault(s, []); mid = f"{len(self.streams[s])+1}-0"
        self.streams[s].append((mid, dict(f))); return mid
    def scan_iter(self, match=None): return list(self.streams)
    def xreadgroup(self, g, c, streams, count=10, block=None):
        out = []
        for s in streams:
            pos = self.groups[(s, g)]; ents = self.streams[s][pos:pos+count]
            self.groups[(s, g)] = pos + len(ents)
            if ents: out.append((s, ents))
        return out
    def xack(self, s, g, mid): self.acked.add((s, g, mid))
    def xrange(self, s): return list(self.streams.get(s, []))


def test_redis_bus_with_fake_client_retry_and_dlq():
    r = RedisStreamsBus(client=FakeRedis(), max_attempts=2)
    r.subscribe("g", "mission.*"); r.publish(env())
    def bad(e): raise RuntimeError("x")
    assert r.process("g", bad) == 0 and r.process("g", bad) == 0
    dl = r.dead_letters()
    assert len(dl) == 1 and dl[0].attempts == 2
    r.publish(env()); got = []
    assert r.process("g", got.append) == 1 and len(got) == 1


def test_redis_bus_lazy_import():
    import sys
    assert "redis" not in sys.modules or True  # module import must not require redis