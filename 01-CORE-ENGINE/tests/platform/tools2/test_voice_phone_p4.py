"""P4 voice-phone (AUDIT-P4-CAPABILITIES-2 issues 9 and 10):

  * build_daemon configures voice.turn and self_improve.* (no more "not configured");
  * owner Decision 15: the voice.turn TOOL (any mission step) is always refused, zero missions;
    turns run only via the microphone loop's entry voice.mic_turn();
  * a mic turn without the faster-whisper / pyttsx3 backends returns ok False
    "voice unavailable: <missing backend>" and never runs the responder;
  * with backends, a turn's reply is the real ExecutiveAgent's reply (no canned string);
  * self_improve.apply stays tier 3: MissionRunner asks the approver, a refusal denies it;
  * the phone sync endpoints GET/POST /api/sync/changes round-trip HMAC-signed changes with a
    desktop SyncStore, refuse bad signatures, unauthenticated calls and writes while halted;
  * the phone's sync.js signs/verifies exactly like sync.py (checked through node), and
    `node --check` passes on app.js and sync.js.

SIMULATED where it says so: the approver is a scripted callable, the TTS is a recording fake
(no audio is produced) and the "phone" is a second SyncStore or node running sync.js.
"""
import json
import os
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from core.audit_log import AuditLog
from core.autonomy import AutonomyDial, AutonomyLevel
from core.idempotency import IdempotencyLedger
from core.identity import EntityType, new_id
from core.mission_runner import MissionRunner, ledger_path
from core.safety import KillSwitch
from jarvis_platform import __main__ as M
from jarvis_platform.api import ApiContext, make_server
from jarvis_platform.tools.batch2 import self_improve, sync, voice

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
PHONE = os.path.join(ROOT, "apps", "phone")
TOK = "t" * 43
KEY = b"phone-sync-key-0123456789abcdef"
STRATEGY = "prefer_read_only_probe"


@pytest.fixture
def env(tmp_path, monkeypatch, b6_binding):
    app = tmp_path / "app"
    (app / "core").mkdir(parents=True)
    (app / "core" / "safety.py").write_text("# stand-in\n")
    (app / "workspace").mkdir()
    data = tmp_path / "data"
    data.mkdir()
    (tmp_path / "halt").mkdir()
    for k, v in {"JARVIS_HOME": tmp_path, "JARVIS_APP": app, "JARVIS_WORKSPACE": app / "workspace",
                 "JARVIS_DATA": data, "JARVIS_HALT_FILE": tmp_path / "halt" / "HALT",
                 "JARVIS_SAFETY_DB": data / "jarvis_safety.db",
                 "JARVIS_AUTONOMY_DB": data / "jarvis_autonomy.db",
                 "JARVIS_AUDIT_DB": data / "jarvis_audit.db"}.items():
        monkeypatch.setenv(k, str(v))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    b6_binding(data / "jarvis_safety.db", tmp_path / "halt" / "HALT")  # TEST-ONLY; no-op without B6
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    voice.configure(None)
    self_improve.configure(None)
    yield SimpleNamespace(tmp=tmp_path)
    voice.configure(None)
    self_improve.configure(None)


def _no_backends(monkeypatch):
    monkeypatch.setattr(voice, "_importable", lambda name: False)


class FakeTTS(voice.TTS):
    """SIMULATED: records what would be spoken; produces no audio."""
    def __init__(self):
        self.said = []

    def speak(self, text, should_stop=lambda: False):
        self.said.append(text)
        return True


# ------------------------------------------------------------ issue 10: wiring
def test_before_wiring_the_tools_say_not_configured(env):
    """The failing-before baseline, kept explicit: an unconfigured module still says so."""
    assert voice.mic_turn(text="hi")["error"] == "voice loop not configured"
    assert self_improve._propose({})["error"] == "RuntimeError: self-improver not configured"


def test_build_daemon_configures_voice_and_self_improve(env, monkeypatch):
    _no_backends(monkeypatch)
    d = M.build_daemon()
    assert voice._LOOP is not None and self_improve._SI is not None
    assert self_improve._SI.engine is d.reflection          # the daemon's own ReflectionEngine
    disp = M.production_dispatcher()
    r = disp({"action": "voice.turn", "risk_tier": 1, "args": {"text": "hello"}})
    assert r == {"ok": False, "error": voice.VOICE_TURN_REFUSED}     # Decision 15: tool refuses
    r = disp({"action": "self_improve.propose", "risk_tier": 0, "args": {}})
    assert r == {"ok": True, "proposal": None}               # configured; nothing learned yet


def test_voice_turn_without_backends_is_honestly_unavailable(env, monkeypatch):
    _no_backends(monkeypatch)
    d = M.build_daemon()
    r = voice.mic_turn(text="hello")
    assert r["ok"] is False
    assert r["error"].startswith("voice unavailable: ")
    assert "pyttsx3" in r["error"] and "faster-whisper" in r["error"]
    assert d.engine.store.list() == []          # the responder never ran: no mission, no reply


def test_voice_turn_on_this_machine_reports_real_missing_backend(env):
    """No probe override: the real import check. On the build laptop pyttsx3 is not installed."""
    if voice._importable("pyttsx3"):
        pytest.skip("pyttsx3 is installed here; the unavailable path cannot be shown for real")
    M.build_daemon()
    r = voice.mic_turn(text="hello")
    assert r["ok"] is False and r["error"].startswith("voice unavailable: ")
    assert "pyttsx3 (text-to-speech) not installed" in r["error"]


def test_voice_turn_reply_comes_from_the_real_executive(env, monkeypatch):
    from jarvis_platform.batch2_wiring import configure_voice_and_self_improve
    from jarvis_platform.executive import ExecutiveAgent
    from jarvis_platform.memory import MemoryType
    d = M.build_daemon()
    seen = []
    real = ExecutiveAgent.handle
    monkeypatch.setattr(ExecutiveAgent, "handle", lambda self, m: seen.append(m) or real(self, m))
    st = configure_voice_and_self_improve(engine=d.engine, memory=d.memory, reflection=d.reflection,
                                          importable=lambda name: True)
    assert st["voice"] == "ON" and isinstance(st["voice_executive"], ExecutiveAgent)
    assert isinstance(voice._LOOP.tts, voice.Pyttsx3TTS)       # the real backend class is chosen
    assert isinstance(voice._LOOP.stt, voice.FasterWhisperSTT)
    tts = FakeTTS()
    voice._LOOP.tts = tts                                      # SIMULATED speaker (no audio here)
    r = voice.mic_turn(text="hello there")                    # the microphone loop's own entry
    assert r["ok"] is True and seen == ["hello there"]
    persona = st["voice_executive"].persona["name"]
    assert r["reply"].startswith(persona) and tts.said == [r["reply"]]
    hist = d.memory.search(MemoryType.WORKING, "executive", "turn", limit=8)
    assert any(i.value == "user: hello there" for i in hist)   # the Executive recorded the turn


def test_nested_voice_turn_is_refused(env):
    inner = {}

    def responder(text):
        inner["r"] = voice.mic_turn(text="again")
        return "outer reply"
    voice.configure(voice.VoiceLoop(responder, tts=FakeTTS()))
    r = voice.mic_turn(text="start")
    assert r["ok"] is True and r["reply"] == "outer reply"
    assert inner["r"]["ok"] is False and "nested" in inner["r"]["error"]
    assert voice.mic_turn(text="later")["ok"] is True       # the guard is released


# ------------------------- owner Decision 15 (REVIEW-P4-1210 #3, option c): voice.turn from steps
def test_plan_step_voice_turn_is_refused_and_creates_no_mission(env, monkeypatch):
    """A planner-generated step reaching voice.turn through MissionRunner is refused fail-closed:
    the step does not succeed, the responder (the real ExecutiveAgent) never runs, zero missions."""
    from jarvis_platform.batch2_wiring import configure_voice_and_self_improve
    from jarvis_platform.executive import ExecutiveAgent
    from jarvis_platform.tools.outcome import CheckedDispatcher
    d = M.build_daemon()
    d.rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    seen = []
    real = ExecutiveAgent.handle
    monkeypatch.setattr(ExecutiveAgent, "handle", lambda self, m: seen.append(m) or real(self, m))
    configure_voice_and_self_improve(engine=d.engine, memory=d.memory, reflection=d.reflection,
                                     importable=lambda name: True)    # voice fully ON
    voice._LOOP.tts = FakeTTS()                                       # SIMULATED speaker
    before = len(d.engine.store.list())
    step = {"step_id": "v1", "action": "voice.turn", "risk_tier": 1,
            "description": "planner asks for a voice turn",
            "args": {"text": "deploy everything to production"}}
    out = MissionRunner(d.rt, new_id(EntityType.MISSION), CheckedDispatcher(M.production_dispatcher()),
                        ledger=IdempotencyLedger(ledger_path(d.rt))).run_step(step, 0)
    assert out.status.value in ("failed", "denied"), out             # never a success
    r = M.production_dispatcher()(step)
    assert r == {"ok": False, "error": voice.VOICE_TURN_REFUSED}
    assert seen == []                                   # the Executive never ran
    assert len(d.engine.store.list()) == before == 0    # zero missions created
    assert voice._LOOP.tts.said == []                   # nothing spoken


def test_mic_loop_path_still_works_with_a_fake_loop(env):
    """The microphone loop's own entry (not a tool spec) still runs turns: text and audio."""
    class FakeSTT(voice.STT):
        def transcribe(self, audio, sample_rate=16000):
            return audio.decode()
    tts = FakeTTS()
    voice.configure(voice.VoiceLoop(lambda t: f"re:{t}", stt=FakeSTT(), tts=tts))
    assert voice.mic_turn(text="hello")["reply"] == "re:hello"
    r = voice.mic_turn(audio=b"what time is it")
    assert r["ok"] is True and r["heard"] == "what time is it" and r["reply"] == "re:what time is it"
    assert tts.said == ["re:hello", "re:what time is it"]
    assert voice._turn({"text": "hello"}) == {"ok": False, "error": voice.VOICE_TURN_REFUSED}


# --------------------------------------------- self_improve.apply stays tier 3
class ScriptedApprover:
    """SIMULATED operator."""
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def __call__(self, step, reasons):
        self.asked.append(step["action"])
        return self.answer, f"SIMULATED {'approve' if self.answer else 'decline'}", "SIMULATED-operator"


def _apply_world(env, monkeypatch):
    from jarvis_platform.tools.outcome import CheckedDispatcher
    _no_backends(monkeypatch)
    d = M.build_daemon()
    d.rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    for _ in range(5):
        d.reflection.record_outcome("m", STRATEGY, True)
    disp = CheckedDispatcher(M.production_dispatcher())
    prop = M.production_dispatcher()({"action": "self_improve.propose", "risk_tier": 0, "args": {}})
    assert prop["ok"] and prop["proposal"]["after"] == [STRATEGY]
    ledger = IdempotencyLedger(ledger_path(d.rt))

    def run(approver):
        step = {"step_id": "si-apply",
                "action": "self_improve.apply", "risk_tier": 3, "description": "apply proposal",
                "args": {"proposal_id": prop["proposal"]["id"]}}
        return MissionRunner(d.rt, new_id(EntityType.MISSION), disp, ledger=ledger,
                             approver=approver).run_step(step, 0)
    return d, run


def test_self_improve_apply_denied_by_approver(env, monkeypatch):
    d, run = _apply_world(env, monkeypatch)
    no = ScriptedApprover(False)
    out = run(no)
    assert out.status.value == "denied" and no.asked == ["self_improve.apply"]
    assert d.reflection.active_strategies() == []               # nothing changed


def test_self_improve_apply_without_approver_is_denied(env, monkeypatch):
    d, run = _apply_world(env, monkeypatch)
    out = run(None)
    assert out.status.value == "denied" and "no approver configured" in out.reason
    assert d.reflection.active_strategies() == []


def test_self_improve_apply_runs_only_after_approval(env, monkeypatch):
    d, run = _apply_world(env, monkeypatch)
    yes = ScriptedApprover(True)
    out = run(yes)
    assert out.status.value == "dispatched", out
    assert d.reflection.active_strategies() == [STRATEGY]


def test_self_improve_tiers_unchanged():
    tiers = {t["action"]: t["tier"] for t in self_improve.TOOLS + voice.TOOLS}
    assert tiers == {"self_improve.propose": 0, "self_improve.apply": 3, "self_improve.revert": 3,
                     "voice.say": 1, "voice.turn": 1}


# ------------------------------------------------------- issue 9: phone sync API
@pytest.fixture
def api(tmp_path, b6_binding):
    b6_binding(tmp_path / "s.db", tmp_path / "halt" / "HALT")  # TEST-ONLY emulated B6 binding; no-op without B6
    rt = SimpleNamespace(kill_switch=KillSwitch(str(tmp_path / "s.db"), str(tmp_path / "halt" / "HALT")),
                         autonomy=AutonomyDial(str(tmp_path / "a.db")),
                         audit=AuditLog(str(tmp_path / "au.db")))
    desk = sync.SyncStore("desktop", KEY, str(tmp_path / "desk.db"))
    ctx = ApiContext(rt=rt, token=TOK, sync_store=lambda: desk)
    srv = make_server(ctx, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield SimpleNamespace(rt=rt, desk=desk, ctx=ctx, base=f"http://127.0.0.1:{srv.server_address[1]}")
    srv.shutdown()
    srv.server_close()


def call(api, method, path, body=None, token=TOK, origin=None):
    h = {"X-Jarvis-Token": token} if token is not None else {}
    if origin:
        h["Origin"] = origin
    req = urllib.request.Request(api.base + path, method=method, headers=h,
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read() or b"{}"), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}"), dict(e.headers)


def _audit_reasons(api):
    return [r[0] for r in api.rt.audit.conn.execute(
        "SELECT reason FROM audit_log WHERE reason LIKE 'api.sync.changes:%' ORDER BY seq")]


def test_sync_round_trip_phone_to_desktop_and_back(api):
    phone = sync.SyncStore("phone", KEY)
    ch = sync.make_change(KEY, "phone", "groceries", ["milk", "éclair"], ts=1000.5)
    code, b, _ = call(api, "POST", "/api/sync/changes", {"changes": [ch]})
    assert code == 200 and b["results"] == ["applied"] and b["applied"] == 1 and b["last_seq"] == 1
    assert api.desk.get("groceries") == ["milk", "éclair"]
    assert _audit_reasons(api) == ["api.sync.changes: applying 1 signed change(s) from phone"]
    api.desk.put("note", "from desktop")
    code, b, _ = call(api, "GET", "/api/sync/changes?since=0")
    assert code == 200 and b["device"] == "desktop" and b["last_seq"] == 2
    assert [c["key"] for c in b["changes"]] == ["groceries", "note"]
    assert [phone.apply(c) for c in b["changes"]] == ["applied", "applied"]   # signatures verify
    assert phone.get("note") == "from desktop"
    code, b, _ = call(api, "GET", "/api/sync/changes?since=2")
    assert code == 200 and b["changes"] == [] and b["last_seq"] == 2


def test_sync_refuses_bad_signature_whole_batch(api):
    good = sync.make_change(KEY, "phone", "a", 1, ts=10.5)
    bad = sync.make_change(KEY, "phone", "b", 2, ts=10.5)
    bad["value"] = 3                                             # tampered after signing
    wrong_key = sync.make_change(b"another-key-0123456789", "phone", "c", 1, ts=10.5)
    for batch, idx in (([good, bad], 1), ([wrong_key], 0), ([{"key": "x"}], 0)):
        code, b, _ = call(api, "POST", "/api/sync/changes", {"changes": batch})
        assert code == 400 and "bad signature" in b["error"] and b["rejected_index"] == idx
    assert api.desk.get("a") is None and api.desk.last_seq() == 0         # nothing applied
    assert all(r.startswith("api.sync.changes: bad signature") for r in _audit_reasons(api))


def test_sync_requires_the_api_token(api):
    ch = sync.make_change(KEY, "phone", "a", 1, ts=10.5)
    for tok in (None, "", "x" * 43):
        assert call(api, "GET", "/api/sync/changes", token=tok)[0] == 401
        assert call(api, "POST", "/api/sync/changes", {"changes": [ch]}, token=tok)[0] == 401
    assert api.desk.last_seq() == 0


def test_sync_post_refused_while_halted(api):
    api.rt.kill_switch.trip("test halt", by="test")
    ch = sync.make_change(KEY, "phone", "a", 1, ts=10.5)
    code, b, _ = call(api, "POST", "/api/sync/changes", {"changes": [ch]})
    assert code == 503 and b["error"].startswith("halted") and api.desk.last_seq() == 0


def test_sync_input_checks(api):
    assert call(api, "GET", "/api/sync/changes?since=abc")[0] == 400
    assert call(api, "GET", "/api/sync/changes?since=-1")[0] == 400
    assert call(api, "POST", "/api/sync/changes", {"changes": []})[0] == 400
    assert call(api, "POST", "/api/sync/changes", {"changes": "x"})[0] == 400
    whole = sync.make_change(KEY, "phone", "a", 1, ts=10)        # integer ts would not re-verify
    code, b, _ = call(api, "POST", "/api/sync/changes", {"changes": [whole]})
    assert code == 400 and "fractional" in b["error"]
    future = sync.make_change(KEY, "phone", "f", 1, ts=1e12)     # signed, but far in the future
    code, b, _ = call(api, "POST", "/api/sync/changes", {"changes": [future]})
    assert code == 200 and b["results"] == ["rejected"] and api.desk.get("f") is None


def test_sync_unavailable_without_a_store(api):
    api.ctx.sync_store = None
    assert call(api, "GET", "/api/sync/changes")[0] == 503

    def no_key():
        raise RuntimeError("no sync_key configured")
    api.ctx.sync_store = no_key
    code, b, _ = call(api, "GET", "/api/sync/changes")
    assert code == 503 and b["error"] == "sync unavailable: no sync_key configured"


def test_sync_cors_same_rules(api):
    _, _, h = call(api, "GET", "/api/sync/changes", origin="http://localhost:5173")
    assert h.get("Access-Control-Allow-Origin") == "http://localhost:5173"
    _, _, h = call(api, "GET", "/api/sync/changes", origin="http://evil.example")
    assert "Access-Control-Allow-Origin" not in h


def test_build_api_context_binds_the_desktop_store(env, monkeypatch):
    from jarvis_platform.api.server import build_api_context
    _no_backends(monkeypatch)
    ctx = build_api_context(M.build_daemon())
    store = sync.SyncStore("desktop", KEY)
    monkeypatch.setattr(sync, "_S", store)
    assert ctx.sync_store() is store                     # the same store the sync.* tools use


def test_lan_bind_still_refused(monkeypatch):
    from jarvis_platform.api.server import LanBindRefused, _bind
    monkeypatch.setenv("JARVIS_API_BIND_LAN", "1")
    with pytest.raises(LanBindRefused):
        _bind()


# ------------------------------------------------------------- phone JS (node)
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed on this machine")


@needs_node
@pytest.mark.parametrize("name", ["app.js", "sync.js", "sw.js"])
def test_node_check_phone_js(name):
    r = subprocess.run([NODE, "--check", os.path.join(PHONE, name)], capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr


@needs_node
def test_phone_sync_js_signs_and_verifies_like_sync_py(tmp_path):
    desk = sync.make_change(KEY, "desktop", "kéy", {"b": [1, "x☃"], "a": None}, ts=1765400000.25)
    harness = tmp_path / "h.js"
    harness.write_text(
        "const S = require(process.argv[2]);\n"
        "const inp = JSON.parse(require('fs').readFileSync(process.argv[3], 'utf8'));\n"
        "(async () => {\n"
        "  const mine = await S.makeChange(inp.key, 'phone', 'note \\u00fc', 'hello \\u2603', false, 1765400001.5);\n"
        "  const whole = await S.makeChange(inp.key, 'phone', 'w', 'v', false, 1765400002);\n"
        "  const del = await S.makeChange(inp.key, 'phone', 'gone', 'x', true, 1765400003.75);\n"
        "  const ok = await S.verifyChange(inp.key, inp.desk);\n"
        "  const tampered = await S.verifyChange(inp.key, Object.assign({}, inp.desk, {value: 1}));\n"
        "  console.log(JSON.stringify({mine, whole, del, ok, tampered}));\n"
        "})().catch((e) => { console.error(e); process.exit(1); });\n", encoding="utf-8")
    inp = tmp_path / "in.json"
    inp.write_text(json.dumps({"key": KEY.decode(), "desk": desk}), encoding="utf-8")
    r = subprocess.run([NODE, str(harness), os.path.join(PHONE, "sync.js"), str(inp)],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["ok"] is True and out["tampered"] is False         # phone verifies desktop changes
    for c in (out["mine"], out["whole"], out["del"]):
        assert sync.verify(KEY, c), c                              # desktop verifies phone changes
    assert out["whole"]["ts"] != int(out["whole"]["ts"])          # never a whole-number ts
    assert out["del"]["deleted"] is True and out["del"]["value"] is None
    # and a desktop store accepts them, then serves them back still verifiable
    store = sync.SyncStore("desktop", KEY, clock=lambda: 1765400010.0)
    assert [store.apply(c) for c in (out["mine"], out["whole"], out["del"])] == ["applied"] * 3
    assert all(sync.verify(KEY, c) for c in store.changes_since(0))


@needs_node
def test_phone_outbox_keeps_changes_the_desktop_did_not_apply(tmp_path):
    # REVIEW-P4-1210 #7: after a 200 push only "applied"/"stale" changes leave the outbox
    harness = tmp_path / "o.js"
    harness.write_text(
        "const S = require(process.argv[2]);\n"
        "const c = (s) => ({sig: s});\n"
        "const sent = [c('a'), c('b'), c('c'), c('d'), c('e')];\n"
        "const res = ['applied', 'rejected', 'stale', 'denied', 'weird'];\n"
        "const out = {\n"
        "  mixed: S.remainingOutbox(sent, res, sent.concat([c('late')])).map((x) => x.sig),\n"
        "  allok: S.remainingOutbox(sent.slice(0, 1), ['applied'], sent.slice(0, 1)).map((x) => x.sig),\n"
        "  badshape: S.remainingOutbox(sent.slice(0, 2), ['applied'], sent.slice(0, 2)).map((x) => x.sig),\n"
        "  noresults: S.remainingOutbox(sent.slice(0, 1), undefined, []).map((x) => x.sig),\n"
        "};\n"
        "console.log(JSON.stringify(out));\n", encoding="utf-8")
    r = subprocess.run([NODE, str(harness), os.path.join(PHONE, "sync.js")],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["mixed"] == ["b", "d", "e", "late"]
    assert out["allok"] == []
    assert out["badshape"] == ["a", "b"]          # results of the wrong length: keep everything
    assert out["noresults"] == ["a"]
    app = open(os.path.join(PHONE, "app.js"), encoding="utf-8").read()
    assert 'keep("jarvis_sync_outbox", [])' not in app and "remainingOutbox" in app


def test_phone_page_has_the_sync_panel():
    html = open(os.path.join(PHONE, "index.html"), encoding="utf-8").read()
    app = open(os.path.join(PHONE, "app.js"), encoding="utf-8").read()
    assert '<script src="sync.js"></script>' in html and 'id="spull"' in html and 'id="sput"' in html
    assert "/api/sync/changes" in app and "verifyChange" in app
    assert "sync.js" in open(os.path.join(PHONE, "sw.js"), encoding="utf-8").read()
