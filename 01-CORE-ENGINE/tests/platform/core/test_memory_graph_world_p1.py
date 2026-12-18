import time
import pytest
from jarvis_platform.memory import SQLiteMemory, MemoryItem, MemoryType, HashEmbedder
from jarvis_platform.memory.base import cosine
from jarvis_platform.graph import SQLiteGraph, Node, Edge
from jarvis_platform.bus import Envelope, InMemoryBus, new_correlation_id
from jarvis_platform.world import WorldModel


@pytest.mark.parametrize("mt", list(MemoryType))
def test_all_six_types_put_get_forget(mt, tmp_path):
    m = SQLiteMemory(str(tmp_path / "m.db"))
    it = m.put(MemoryItem(mt, "ns", "k", "hello world", {"a": 1}))
    assert it.id.startswith("mem_")
    got = m.get(mt, "ns", "k")
    assert got.value == "hello world" and got.metadata == {"a": 1}
    assert m.get(mt, "other", "k") is None  # namespace boundary
    assert m.forget(mt, "ns", "k") and m.get(mt, "ns", "k") is None and not m.forget(mt, "ns", "k")


def test_upsert_keeps_id_and_types_isolated():
    m = SQLiteMemory()
    a = m.put(MemoryItem(MemoryType.SEMANTIC, "n", "k", "v1"))
    b = m.put(MemoryItem(MemoryType.SEMANTIC, "n", "k", "v2"))
    assert a.id == b.id and m.get(MemoryType.SEMANTIC, "n", "k").value == "v2"
    assert m.get(MemoryType.EPISODIC, "n", "k") is None


def test_semantic_search_ranks_relevant_first():
    m = SQLiteMemory()
    for k, v in [("a", "the cat sat on the mat"), ("b", "quarterly revenue report finance"),
                 ("c", "deploy docker compose postgres")]:
        m.put(MemoryItem(MemoryType.SEMANTIC, "n", k, v))
    r = m.search(MemoryType.SEMANTIC, "n", "docker postgres deploy", 2)
    assert r[0].key == "c" and len(r) == 2 and r[0].score >= r[1].score
    assert m.search(MemoryType.EPISODIC, "n", "docker") == []


def test_working_memory_expiry():
    m = SQLiteMemory()
    m.put(MemoryItem(MemoryType.WORKING, "n", "k", "tmp", expires_at=time.time() - 1))
    assert m.get(MemoryType.WORKING, "n", "k") is None
    assert m.search(MemoryType.WORKING, "n", "tmp") == []


def test_validation_and_embedder():
    m = SQLiteMemory()
    with pytest.raises(ValueError):
        m.put(MemoryItem(MemoryType.PROJECT, "", "k", "v"))
    e = HashEmbedder(32)
    assert e.embed("a b") == e.embed("a b") and abs(cosine(e.embed("x y"), e.embed("x y")) - 1) < 1e-9


def make_graph(g):
    for i in "ABCDE":
        g.add_node(Node(i, "thing", {"n": i}))
    for s, d, t in [("A", "B", "knows"), ("B", "C", "knows"), ("C", "D", "owns"), ("A", "E", "owns")]:
        g.add_edge(Edge(s, d, t, {"w": 1}))
    return g


def test_graph_neighbors_and_paths(tmp_path):
    g = make_graph(SQLiteGraph(str(tmp_path / "g.db")))
    assert [n.id for n in g.neighbors("A")] == ["B", "E"]
    assert [n.id for n in g.neighbors("A", "owns")] == ["E"]
    assert [n.id for n in g.neighbors("C", direction="in")] == ["B"]
    assert {n.id for n in g.neighbors("C", direction="both")} == {"B", "D"}
    assert g.path("A", "D") == ["A", "B", "C", "D"]
    assert g.path("D", "A") is None and g.path("D", "A", direction="both") == ["D", "C", "B", "A"]
    assert g.path("A", "D", max_depth=2) is None and g.path("A", "A") == ["A"]
    assert g.get_node("A").props == {"n": "A"}
    with pytest.raises(KeyError):
        g.add_edge(Edge("A", "Z", "x"))
    assert g.remove_node("B") and g.path("A", "D") is None


def ev(t, **p): return Envelope(type=t, source="t", correlation_id=new_correlation_id(), payload=p)


def test_world_model_from_bus_events():
    bus, w = InMemoryBus(), WorldModel(); w.attach(bus)
    bus.publish(ev("world.device.updated", entity_id="lamp", attrs={"on": True, "room": "lab"}))
    bus.publish(ev("world.device.updated", entity_id="lamp", attrs={"on": False}))
    bus.publish(ev("world.environment.updated", entity_id="lab", attrs={"temp_c": 21}))
    bus.publish(ev("world.state.updated", entity_id="mode", attrs={"value": "focus"}))
    assert w.pump() == 4
    assert w.get("device", "lamp").attrs == {"on": False, "room": "lab"}
    assert [e.id for e in w.query("device", room="lab")] == ["lamp"] and w.query("device", room="x") == []
    snap = w.snapshot()["entities"]
    assert snap["environment"]["lab"] == {"temp_c": 21} and snap["state"]["mode"] == {"value": "focus"}
    bus.publish(ev("world.entity.removed", kind="device", entity_id="lamp")); w.pump()
    assert w.get("device", "lamp") is None


def test_world_duplicate_and_bad_event():
    w = WorldModel(); e = ev("world.device.updated", entity_id="d", attrs={"a": 1})
    assert w.apply(e) and not w.apply(e)
    with pytest.raises(ValueError):
        w.apply(ev("world.device.updated", attrs={}))
    assert not w.apply(ev("other.thing"))

def test_world_pump_before_attach_and_bad_removal():
    w = WorldModel()
    with pytest.raises(RuntimeError, match="attach"):
        w.pump()
    w.apply(ev("world.device.updated", entity_id="d", attrs={"a": 1}))
    for payload in ({}, {"kind": "device"}, {"entity_id": "d"}, {"kind": "nope", "entity_id": "d"}):
        with pytest.raises(ValueError):
            w.apply(ev("world.entity.removed", **payload))
    assert w.get("device", "d") is not None
    assert w.apply(ev("world.entity.removed", kind="device", entity_id="d")) and w.get("device", "d") is None
