import types

import pytest

from jarvis_platform.bus import InMemoryBus
from jarvis_platform.reflection import ReflectionEngine
from jarvis_platform.tools.batch2 import all_tools
from jarvis_platform.tools.batch2 import scheduling, smarthome, sync, vision, voice, whatsapp
from jarvis_platform.tools.batch2.self_improve import SelfImprover
from core.plan_safety import ALLOWED_STRATEGIES


def test_contract():
    tools = all_tools()
    names = [t["action"] for t in tools]
    assert len(names) == len(set(names))
    for t in tools:
        assert set(t) == {"action", "tier", "scopes", "run", "description"}
        assert 0 <= t["tier"] <= 3 and callable(t["run"]) and "." in t["action"]


def test_tiers():
    by = {t["action"]: t["tier"] for t in all_tools()}
    assert by["whatsapp.send"] == 3 and by["self_improve.apply"] == 3
    assert by["smarthome.control"] == 2 and by["smarthome.secure"] == 3


# ---- voice
class FakeSTT(voice.STT):
    def transcribe(self, audio, sample_rate=16000):
        return audio.decode()


class FakeTTS(voice.TTS):
    def __init__(self):
        self.said = []

    def speak(self, text, should_stop=lambda: False):
        self.said.append(text)
        return not should_stop()


def test_voice_loop():
    tts = FakeTTS()
    loop = voice.VoiceLoop(lambda m: types.SimpleNamespace(text="re:" + m), FakeSTT(), tts)
    assert loop.push_to_talk(lambda: b"hello")["reply"] == "re:hello"
    assert tts.said == ["re:hello"]
    assert loop.turn_text("  ")["reply"] is None


def test_voice_wake_word_and_interrupt():
    tts = FakeTTS()
    loop = voice.VoiceLoop(lambda m: "ok " + m, FakeSTT(), tts, wake_word="jarvis")
    assert loop.turn_text("what time")["ignored"]
    assert loop.turn_text("Jarvis, lights")["reply"] == "ok lights"
    assert voice.split_sentences("A b. C d!") == ["A b.", "C d!"]


def test_vad():
    import array
    loud = array.array("h", [3000] * 100).tobytes()
    quiet = array.array("h", [0] * 100).tobytes()
    out = voice.energy_vad([quiet, loud, loud, loud, quiet, quiet, quiet, loud])
    assert out and len(out) == 100 * 2 * 6
    assert voice.energy_vad([quiet] * 5) == b""


# ---- vision
class FakeClient:
    def __init__(self):
        self.calls = []
        self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        return types.SimpleNamespace(content=[types.SimpleNamespace(text="a cat")])


def test_vision(tmp_path):
    p = tmp_path / "x.png"
    p.write_bytes(b"\x89PNG")
    c = FakeClient()
    v = vision.Vision(client=c, camera_factory=lambda i: b"jpg")
    assert v.describe_image(str(p)) == "a cat"
    assert c.calls[0]["messages"][0]["content"][0]["source"]["media_type"] == "image/png"
    assert v.look() == "a cat"
    assert v.describe_video("x", frames=[b"1", b"2"]) == "a cat"
    with pytest.raises(ValueError):
        vision.media_type("a.exe")
    assert vision.sample_indices(100, 4) == [0, 33, 66, 99]
    assert vision.sample_indices(0, 4) == []
    vision.configure(v)
    from jarvis_platform.tools import _common   # P7: the tool's path must lie inside the workspace root
    _common.configure_workspace_root(str(tmp_path))
    try:
        assert vision.TOOLS[0]["run"]({"path": str(p)}) == {"ok": True, "text": "a cat"}
    finally:
        _common.configure_workspace_root(None)
        vision.configure(None)


def test_vision_missing_key_is_clean_error(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    vision.configure(vision.Vision())
    r = vision.TOOLS[2]["run"]({})
    vision.configure(None)
    assert r["ok"] is False


# ---- scheduling
def test_scheduler_fires_once_and_publishes():
    bus = InMemoryBus()
    bus.subscribe("g", "schedule.*")
    now = [1000.0]
    s = scheduling.Scheduler(bus=bus, clock=lambda: now[0])
    rid = s.add("reminder", "call mum", due=1010)
    s.add("todo", "buy milk")
    assert s.check_due() == []
    now[0] = 1011
    fired = s.check_due()
    assert [f["id"] for f in fired] == [rid]
    assert s.check_due() == []            # never double-fires
    d = bus.poll("g")
    assert len(d) == 1 and d[0].envelope.payload["text"] == "call mum"
    assert s.list("fired")[0]["id"] == rid


def test_scheduler_repeat_and_complete():
    s = scheduling.Scheduler()
    i = s.add("reminder", "water", due=100, repeat_s=60)
    assert len(s.check_due(now=500)) == 1
    assert s.list()[0]["due"] == 520 and s.list()[0]["state"] == "pending"
    assert s.complete(i) and not s.complete(i)
    assert s.check_due(now=9999) == []


def test_scheduler_ics_and_tool():
    ics = "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:a1\r\nSUMMARY:Dentist\r\nDTSTART:20300101T090000Z\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    s = scheduling.Scheduler()
    assert s.import_ics(ics) == 1 and s.import_ics(ics) == 1
    assert len(s.list()) == 1
    scheduling.configure(s)
    r = scheduling.TOOLS[0]["run"]({"text": "x", "in_seconds": 5})
    assert r["ok"]
    assert scheduling.TOOLS[0]["run"]({})["ok"] is False
    scheduling.configure(None)


# ---- whatsapp
def test_whatsapp():
    sent = []
    whatsapp.configure(lambda ph, tx: sent.append((ph, tx)) or whatsapp.SENT)   # sender reports evidence
    run = whatsapp.TOOLS[0]["run"]
    assert run({"to": "+1 (555) 123-4567", "text": "hi"})["ok"]
    assert sent == [("15551234567", "hi")]
    assert not run({"to": "abc", "text": "hi"})["ok"]
    assert not run({"to": "15551234567", "text": " "})["ok"]
    whatsapp.configure(None)
    assert whatsapp.TOOLS[0]["tier"] == 3


# ---- smarthome
class Resp:
    def __init__(self, j):
        self._j = j

    def raise_for_status(self):
        pass

    def json(self):
        return self._j


class FakeHttp:
    def __init__(self):
        self.posts = []

    def get(self, url, headers=None, timeout=0, **kw):
        assert headers["Authorization"] == "Bearer tok"
        return Resp([{"entity_id": "light.k", "state": "on"}, {"entity_id": "lock.f", "state": "locked"}])

    def post(self, url, headers=None, json=None, timeout=0, **kw):
        self.posts.append((url, json))
        return Resp([])


def test_smarthome():
    h = FakeHttp()
    smarthome.configure(smarthome.HomeAssistant("https://ha", "tok", h))
    by = {t["action"]: t["run"] for t in smarthome.TOOLS}
    assert len(by["smarthome.list"]({"domain": "light"})["entities"]) == 1
    assert by["smarthome.control"]({"domain": "light", "service": "turn_on", "entity_id": "light.k"})["ok"]
    assert h.posts[0][0] == "https://ha/api/services/light/turn_on"
    assert not by["smarthome.control"]({"domain": "lock", "service": "unlock", "entity_id": "lock.f"})["ok"]
    assert by["smarthome.secure"]({"domain": "lock", "service": "unlock", "entity_id": "lock.f"})["ok"]
    assert not by["smarthome.secure"]({"domain": "light", "service": "turn_on", "entity_id": "light.k"})["ok"]
    assert not by["smarthome.control"]({"domain": "light", "service": "x/../y", "entity_id": "light.k"})["ok"]
    smarthome.configure(None)


def test_smarthome_no_token(monkeypatch):
    monkeypatch.setattr(smarthome, "get_secret", lambda n: None)
    with pytest.raises(RuntimeError):
        smarthome.HomeAssistant("https://ha", None, FakeHttp()).entities()


# ---- sync
def test_sync_lww_conflict_and_signature():
    k = b"secret"
    a = sync.SyncStore("A", k, clock=lambda: 10)
    b = sync.SyncStore("B", k, clock=lambda: 20)
    ca = a.put("note", "from A")
    cb = b.put("note", "from B")
    assert a.apply(cb) == "applied" and a.get("note") == "from B"
    assert b.apply(ca) == "stale" and b.get("note") == "from B"
    assert a.conflicts() and b.conflicts()
    bad = dict(cb, value="tampered")
    assert a.apply(bad) == "rejected"
    assert sync.SyncStore("C", b"other").apply(cb) == "rejected"


def test_sync_gate_and_transport():
    k = b"k"
    seen = []
    s = sync.SyncStore("A", k, gate=lambda act, p: seen.append(act) or False)
    with pytest.raises(PermissionError):
        s.put("x", 1)
    assert seen == ["sync.write"]
    s2 = sync.SyncStore("A", k, peer_url="https://p")      # push/pull only to the configured peer
    s2.put("x", 1)
    s2.put("y", 2, deleted=True)
    assert s2.get("y") is None

    class H:
        def __init__(self):
            self.body = None

        def post(self, url, json=None, timeout=0):
            self.body = json
            return Resp({})

        def get(self, url, timeout=0):
            return Resp(self.body)

    h = H()
    assert s2.push("https://p", h) == 2
    r = sync.SyncStore("B", k, peer_url="https://p")
    assert r.pull("https://p", h) == {"applied": 2}
    assert r.get("x") == 1


# ---- self improve
def test_self_improve_apply_revert():
    eng = ReflectionEngine()
    strat = sorted(ALLOWED_STRATEGIES)[0]
    for i in range(4):
        assert eng.record_outcome(f"m{i}", strat, True)
    si = SelfImprover(eng)
    prop = si.propose()
    assert prop["after"] == [strat] and prop["before"] == []
    log = si.apply(prop["id"])
    assert eng.active_strategies() == [strat]
    assert si.propose() is None
    with pytest.raises(ValueError):
        si.apply(prop["id"])
    assert si.revert(prop["id"]) == []
    assert eng.active_strategies() == []
    assert log >= 1


def test_self_improve_tools_unconfigured():
    from jarvis_platform.tools.batch2 import self_improve
    assert self_improve.TOOLS[1]["run"]({"proposal_id": 1})["ok"] is False
