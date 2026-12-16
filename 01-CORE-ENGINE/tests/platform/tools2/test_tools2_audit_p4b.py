"""Regression tests for the 2026-12-10 P4-capabilities-2 audit fixes (FIX-P4B).

Fakes only: no real WhatsApp, Home Assistant, Anthropic API, camera or network is touched.
"""
import sys
import threading
import types

import pytest

from jarvis_platform.bus import InMemoryBus
from jarvis_platform.tools.batch2 import all_tools
from jarvis_platform.tools.batch2 import scheduling, smarthome, sync, vision, whatsapp


def _run_bounded(fn, seconds=5.0):
    """Run fn in a daemon thread; return (finished, result_or_exc)."""
    box = {}

    def go():
        try:
            box["r"] = fn()
        except Exception as exc:  # noqa: BLE001 - reported to the test
            box["r"] = exc

    t = threading.Thread(target=go, daemon=True)
    t.start()
    t.join(seconds)
    return (not t.is_alive()), box.get("r")


# ------------------------------------------------------------------ 1. scheduler: no infinite loop
@pytest.mark.parametrize("bad", [1e-9, 0, -5, 59, "abc", float("nan"), float("inf"), True, 1e12, [60]])
def test_scheduler_add_rejects_bad_repeat(bad):
    s = scheduling.Scheduler()
    with pytest.raises(ValueError):
        s.add("reminder", "x", due=10, repeat_s=bad)
    assert s.list() == []


def test_scheduler_add_rejects_bad_due_and_text():
    s = scheduling.Scheduler()
    for due in ("abc", float("nan"), float("inf"), True):
        with pytest.raises(ValueError):
            s.add("reminder", "x", due=due)
    with pytest.raises(ValueError):
        s.add("todo", "x", repeat_s=60)          # a repeat needs a due time
    with pytest.raises(ValueError):
        s.add("reminder", "   ", due=10)
    assert s.list() == []


def test_scheduling_tool_refuses_bad_repeat_cleanly():
    s = scheduling.Scheduler()
    scheduling.configure(s)
    try:
        add = scheduling.TOOLS[0]["run"]
        for bad in (1e-9, "abc", 0.001, None):
            r = add({"text": "x", "due": 0, "repeat_s": bad}) if bad is not None else None
            if r is not None:
                assert r["ok"] is False and "repeat_s" in r["error"]
        assert s.list() == []
        assert add({"text": "ok", "due": 0, "repeat_s": "120"})["ok"]      # numeric string accepted
        assert s.list()[0]["repeat_s"] == 120.0
    finally:
        scheduling.configure(None)


def test_check_due_is_bounded_for_tiny_legacy_repeat():
    """A row already in the DB with repeat_s=1e-9 (pre-fix data) must not hang check_due."""
    s = scheduling.Scheduler()
    s._c.execute("INSERT INTO items (kind,text,due,repeat_s,created) VALUES ('reminder','tiny',0,1e-9,0)")
    s._c.execute("INSERT INTO items (kind,text,due,repeat_s,created) VALUES ('reminder','small',0,0.001,0)")
    s._c.commit()
    finished, res = _run_bounded(lambda: s.check_due(now=1.7e9))
    assert finished, "check_due did not return (unbounded re-arm loop)"
    assert not isinstance(res, Exception)


def test_check_due_next_due_is_arithmetic():
    s = scheduling.Scheduler()
    s.add("reminder", "r", due=0, repeat_s=60)
    finished, res = _run_bounded(lambda: s.check_due(now=1.7e9 + 7))
    assert finished and len(res) == 1
    nxt = s.list()[0]["due"]
    assert 1.7e9 + 7 < nxt <= 1.7e9 + 7 + 60 and nxt % 60 == 0
    assert s.list()[0]["state"] == "pending"
    assert s.check_due(now=1.7e9 + 8) == []       # not due again until nxt
    assert len(s.check_due(now=nxt)) == 1


# ------------------------------------------------------------------ 2. one bad row must not block the rest
def test_bad_row_is_failed_and_others_still_fire():
    bus = InMemoryBus()
    bus.subscribe("g", "schedule.*")
    s = scheduling.Scheduler(bus=bus)
    s._c.execute("INSERT INTO items (kind,text,due,repeat_s,created) VALUES ('reminder','bad',10,'abc',0)")
    s._c.execute("INSERT INTO items (kind,text,due,repeat_s,created) VALUES ('reminder','tiny',11,1e-9,0)")
    s._c.commit()
    good = s.add("reminder", "good", due=20)
    fired = s.check_due(now=100)
    assert [f["id"] for f in fired] == [good]
    by = {r["text"]: r["state"] for r in s.list()}
    assert by == {"bad": "failed", "tiny": "failed", "good": "fired"}
    assert len(s.last_errors) == 2 and all("repeat_s" in e["error"] for e in s.last_errors)
    kinds = [d.envelope.type for d in bus.poll("g", 50)]
    assert kinds.count("schedule.error") == 2 and kinds.count("schedule.fired") == 1
    assert s.check_due(now=101) == [] and s.last_errors == []     # failed rows are not retried


def test_check_due_tool_reports_row_errors():
    s = scheduling.Scheduler()
    s._c.execute("INSERT INTO items (kind,text,due,repeat_s,created) VALUES ('reminder','bad',10,'abc',0)")
    s._c.commit()
    s.add("reminder", "good", due=5)
    scheduling.configure(s)
    try:
        s.clock = lambda: 100.0
        r = scheduling.TOOLS[4]["run"]({})
    finally:
        scheduling.configure(None)
    assert r["ok"] and [f["text"] for f in r["fired"]] == ["good"] and len(r["errors"]) == 1


def test_daemon_tick_surfaces_scheduler_error_and_stays_alive():
    from tests.platform.daemon.test_daemon_p3 import mk, types as bus_types

    class Broken:
        def check_due(self):
            raise RuntimeError("database is locked")

    d, rt, q, bus, clk, mem, eng = mk(scheduler=Broken())
    d.start()
    res = d.tick()
    assert res["due"] == []
    assert "RuntimeError" in res["scheduler_error"] and "database is locked" in res["scheduler_error"]
    assert bus_types(bus).count("schedule.error") == 1
    assert "scheduler_error" in d.tick()          # the tick keeps running, error still visible
    assert "schedule.error" not in bus_types(bus)   # same error: not re-published every tick


def test_daemon_tick_surfaces_row_errors():
    from tests.platform.daemon.test_daemon_p3 import mk, types as bus_types

    sched = scheduling.Scheduler(clock=lambda: 1000.0)
    sched._c.execute("INSERT INTO items (kind,text,due,repeat_s,created) VALUES ('reminder','bad',10,'abc',0)")
    sched._c.commit()
    sched.add("reminder", "stand up", due=900.0)
    d, rt, q, bus, clk, mem, eng = mk(scheduler=sched)
    sched.bus = bus                               # as in build_daemon: scheduler shares the bus
    d.start()
    res = d.tick()
    assert [x["text"] for x in res["due"]] == ["stand up"]
    assert "repeat_s" in res["scheduler_error"]
    assert "schedule.error" in bus_types(bus)
    assert "scheduler_error" not in d.tick()      # row marked failed: the error does not repeat


# ------------------------------------------------------------------ 3. smart-home tier bypass
class _Resp:
    def raise_for_status(self):
        pass

    def json(self):
        return []


class _Http:
    def __init__(self):
        self.posts = []

    def post(self, url, headers=None, json=None, timeout=0, **kw):
        self.posts.append((url, json))
        return _Resp()


BYPASSES = [
    {"domain": "homeassistant", "service": "toggle", "entity_id": "cover.garage_door"},
    {"domain": "homeassistant", "service": "turn_off", "entity_id": "lock.front_door"},
    {"domain": "homeassistant", "service": "turn_on", "entity_id": "light.k"},      # generic domain
    {"domain": "light", "service": "turn_on", "entity_id": "light.k", "data": {"area_id": "garage"}},
    {"domain": "light", "service": "turn_on", "entity_id": "light.k", "data": {"device_id": "abc123"}},
    {"domain": "light", "service": "turn_on", "entity_id": "light.k",
     "data": {"target": {"area_id": "garage"}}},
    {"domain": "light", "service": "turn_on", "entity_id": "light.k",
     "data": {"target": {"entity_id": "lock.front_door"}}},
    {"domain": "light", "service": "turn_on", "entity_id": "light.k",
     "data": {"entity_id": ["light.k", "cover.garage_door"]}},
    {"domain": "light", "service": "toggle", "entity_id": "lock.front_door"},       # entity domain decides
    {"domain": "switch", "service": "turn_on", "entity_id": ["switch.a", "siren.b"]},
    {"domain": "script", "service": "turn_on", "entity_id": "script.open_everything"},
    {"domain": "button", "service": "press", "entity_id": "button.garage"},
    {"domain": "scene", "service": "turn_on", "entity_id": "scene.leaving"},
    {"domain": "automation", "service": "trigger", "entity_id": "automation.unlock"},
    {"domain": "group", "service": "turn_on", "entity_id": "group.all_locks"},       # unclassifiable
    {"domain": "made_up", "service": "do", "entity_id": "made_up.x"},                # unknown: fail closed
]


@pytest.mark.parametrize("call", BYPASSES)
def test_smarthome_control_cannot_reach_tier3_targets(call):
    h = _Http()
    smarthome.configure(smarthome.HomeAssistant("https://ha", "tok", h))
    try:
        by = {t["action"]: t["run"] for t in smarthome.TOOLS}
        r = by["smarthome.control"](dict(call))
        assert r["ok"] is False and "tier 3" in r["error"], r
        assert h.posts == [], "tier-2 action reached Home Assistant"
        assert smarthome.required_tier(call["domain"], call["service"], call["entity_id"],
                                       call.get("data")) == 3
        assert by["smarthome.secure"](dict(call))["ok"]          # the approved tier-3 path still works
        assert len(h.posts) == 1
    finally:
        smarthome.configure(None)


def test_smarthome_tier2_still_works_and_bad_shapes_refused():
    h = _Http()
    smarthome.configure(smarthome.HomeAssistant("https://ha", "tok", h))
    try:
        by = {t["action"]: t["run"] for t in smarthome.TOOLS}
        assert by["smarthome.control"]({"domain": "light", "service": "turn_on", "entity_id": "light.k",
                                        "data": {"brightness": 100}})["ok"]
        assert h.posts[-1] == ("https://ha/api/services/light/turn_on",
                               {"brightness": 100, "entity_id": "light.k"})
        # the old `switch.toggle is tier 2` assertion that stood here is isolated below
        # (test_smarthome_switch_toggle_tier2_pin_gov502): JV-GOV-502 moved switch to tier 3
        assert by["smarthome.control"]({"domain": "light", "service": "toggle",
                                        "entity_id": ["light.a", "light.b"]})["ok"]
        n = len(h.posts)
        for bad in ({"domain": "light", "service": "turn_on"},                         # no target
                    {"domain": "light", "service": "turn_on", "entity_id": "all"},
                    {"domain": "light", "service": "turn_on", "entity_id": []},
                    {"domain": "light", "service": "turn_on", "entity_id": "light.k", "data": "x"},
                    {"domain": "light", "service": "turn_on", "entity_id": "light.k",
                     "data": {"target": "lock.front_door"}},
                    {"domain": "light", "service": "turn_on", "entity_id": "light.k",
                     "data": {"entity_id": 7}}):
            for act in ("smarthome.control", "smarthome.secure"):
                r = by[act](dict(bad))
                assert r["ok"] is False, (act, bad)
        assert len(h.posts) == n
    finally:
        smarthome.configure(None)


@pytest.mark.xfail(strict=True, reason="JV-GOV-502: switch (and input_boolean) left the tier-2 "
                                       "allowlist; switch.toggle is tier 3 now (Council fix1215 "
                                       "W3 item 23). This pins the previous tier assignment.")
def test_smarthome_switch_toggle_tier2_pin_gov502():
    h = _Http()
    smarthome.configure(smarthome.HomeAssistant("http://ha", "tok", h))
    try:
        by = {t["action"]: t["run"] for t in smarthome.TOOLS}
        assert by["smarthome.control"]({"domain": "switch", "service": "toggle",
                                        "entity_id": ["switch.a", "switch.b"]})["ok"]
    finally:
        smarthome.configure(None)


# ------------------------------------------------------------------ 4. whatsapp: headed + delivery evidence
class _FakeLoc:
    def __init__(self, page, sel):
        self.page, self.sel = page, sel

    def count(self):
        return self.page.counts.get(self.sel, 0)


class _FakeBox:
    def __init__(self, page):
        self.page = page

    def inner_text(self):
        return self.page.compose

    def click(self):
        self.page.events.append("click")


class _FakePage:
    """Stand-in for a Playwright page. mode: 'sent' | 'pending' | 'nothing' | 'empty'."""

    def __init__(self, mode, text):
        self.mode, self.events, self.text = mode, [], text
        self.compose = ""
        self.counts = {whatsapp.OUT_SEL: 3}                      # older messages already in the chat
        self.keyboard = types.SimpleNamespace(press=self._press)
        self.url = None

    def goto(self, url):
        self.url = url
        self.compose = "" if self.mode == "empty" else self.text      # the ?text= prefill

    def wait_for_selector(self, sel, timeout=0):
        return _FakeBox(self)

    def locator(self, sel):
        return _FakeLoc(self, sel)

    def wait_for_timeout(self, ms):
        self.events.append("wait")

    def _press(self, key):
        self.events.append(key)
        if self.mode in ("sent", "pending"):
            self.compose = ""
            self.counts[whatsapp.OUT_SEL] += 1
        if self.mode == "pending":
            self.counts[whatsapp.PENDING_SEL] = 1


def _fake_playwright(monkeypatch, page, launches):
    class Ctx:
        def new_page(self):
            return page

        def close(self):
            launches.append("closed")

    class PW:
        def __enter__(self):
            chromium = types.SimpleNamespace(
                launch_persistent_context=lambda d, headless: (launches.append(headless), Ctx())[1])
            return types.SimpleNamespace(chromium=chromium)

        def __exit__(self, *a):
            return False

    mod = types.ModuleType("playwright.sync_api")
    mod.sync_playwright = lambda: PW()
    pkg = types.ModuleType("playwright")
    pkg.sync_api = mod
    monkeypatch.setitem(sys.modules, "playwright", pkg)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", mod)
    monkeypatch.setenv("DISPLAY", ":99")          # a headed launch is possible in this fake world


def test_whatsapp_default_is_headed_and_headless_refused_for_whatsapp_web(monkeypatch):
    launches = []
    page = _FakePage("sent", "hi")
    _fake_playwright(monkeypatch, page, launches)
    assert whatsapp.playwright_sender("prof")("15551234567", "hi") == whatsapp.SENT
    assert launches[0] is False                                   # default: headed
    launches.clear()
    with pytest.raises(RuntimeError, match="(?i)headless.*rejected.*Xvfb"):
        whatsapp.playwright_sender("prof", headless=True)("15551234567", "hi")
    assert launches == []                                         # refused before any browser launch
    # headless stays possible only against an explicit non-WhatsApp (local test) page
    assert whatsapp.playwright_sender("prof", headless=True, base_url="http://127.0.0.1:9")(
        "15551234567", "hi") == whatsapp.SENT


def test_whatsapp_headed_without_display_on_linux_is_clean_refusal(monkeypatch):
    launches = []
    _fake_playwright(monkeypatch, _FakePage("sent", "hi"), launches)
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr(whatsapp.sys, "platform", "linux")
    with pytest.raises(RuntimeError, match="Xvfb"):
        whatsapp.playwright_sender("prof")("15551234567", "hi")
    assert launches == []


@pytest.mark.parametrize("mode,expect", [("sent", "SENT"), ("pending", "UNCONFIRMED"),
                                         ("nothing", "UNCONFIRMED")])
def test_whatsapp_delivery_check(monkeypatch, mode, expect):
    page = _FakePage(mode, "hello")
    _fake_playwright(monkeypatch, page, [])
    got = whatsapp.playwright_sender("prof", confirm_ms=600)("15551234567", "hello")
    assert got == expect
    assert page.events.index("click") < page.events.index("Enter")      # box focused before Enter


def test_whatsapp_empty_compose_box_never_presses_enter(monkeypatch):
    page = _FakePage("empty", "hello")
    _fake_playwright(monkeypatch, page, [])
    with pytest.raises(RuntimeError, match="not prefilled"):
        whatsapp.playwright_sender("prof", confirm_ms=300)("15551234567", "hello")
    assert "Enter" not in page.events


def test_whatsapp_tool_never_ok_without_evidence(monkeypatch):
    run = whatsapp.TOOLS[0]["run"]
    try:
        whatsapp.configure(lambda ph, tx: None)                    # a sender that proves nothing
        r = run({"to": "+15551234567", "text": "hi"})
        assert r["ok"] is False and r["delivery"] == "UNCONFIRMED" and "UNCONFIRMED" in r["error"]
        whatsapp.configure(lambda ph, tx: whatsapp.UNCONFIRMED)
        assert run({"to": "+15551234567", "text": "hi"})["ok"] is False
        whatsapp.configure(lambda ph, tx: True)                    # only the explicit SENT token counts
        assert run({"to": "+15551234567", "text": "hi"})["ok"] is False
        whatsapp.configure(lambda ph, tx: whatsapp.SENT)
        r = run({"to": "+15551234567", "text": "hi"})
        assert r == {"ok": True, "to": "15551234567", "chars": 2, "delivery": "SENT"}
        # production default (no injected sender): headed; on a display-less Linux box a clean refusal
        whatsapp.configure(None)
        _fake_playwright(monkeypatch, _FakePage("sent", "hi"), [])
        monkeypatch.delenv("DISPLAY", raising=False)
        monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
        monkeypatch.setattr(whatsapp.sys, "platform", "linux")
        r = run({"to": "+15551234567", "text": "hi"})
        assert r["ok"] is False and "Xvfb" in r["error"]
    finally:
        whatsapp.configure(None)


# ------------------------------------------------------------------ 5. sync: destination + clock skew
class _SyncHttp:
    def __init__(self):
        self.posts, self.gets = [], []

    def post(self, url, json=None, timeout=0):
        self.posts.append((url, json))
        return _Resp()

    def get(self, url, timeout=0):
        self.gets.append(url)
        r = _Resp()
        r.json = lambda: {"changes": []}
        return r


def test_sync_push_refuses_unconfigured_and_foreign_destinations():
    h = _SyncHttp()
    s = sync.SyncStore("A", b"k" * 16)
    s.put("x", 1)
    with pytest.raises(PermissionError, match="no sync peer"):
        s.push("https://phone.example/sync", h)
    s = sync.SyncStore("A", b"k" * 16, peer_url="https://phone.example/sync")
    s.put("x", 1)
    for bad in ("https://evil.example/sync", "http://phone.example/sync", "https://phone.example/other",
                "https://phone.example:444/sync", "https://user:pw@phone.example/sync", "ftp://phone.example/sync"):
        with pytest.raises(PermissionError):
            s.push(bad, h)
        with pytest.raises(PermissionError):
            s.pull(bad, h)
    assert h.posts == [] and h.gets == []
    assert s.push(None, h) == 1 and s.push("https://PHONE.example/sync/", h) == 1
    assert [u for u, _ in h.posts] == ["https://phone.example/sync"] * 2
    assert s.pull(None, h) == {}


def test_sync_refuses_plain_http_peer_except_explicit_loopback():
    with pytest.raises(ValueError, match="https"):
        sync.SyncStore("A", b"k" * 16, peer_url="http://phone.example/sync")
    with pytest.raises(ValueError, match="https"):
        sync.SyncStore("A", b"k" * 16, peer_url="http://127.0.0.1:8080/sync")     # loopback needs opt-in
    with pytest.raises(ValueError, match="https"):
        sync.SyncStore("A", b"k" * 16, peer_url="http://phone.example/sync", allow_loopback_http=True)
    h = _SyncHttp()
    s = sync.SyncStore("A", b"k" * 16, peer_url="http://127.0.0.1:8080/sync", allow_loopback_http=True)
    s.put("x", 1)
    assert s.push("http://127.0.0.1:8080/sync", h) == 1


def test_sync_push_tool_cannot_be_pointed_elsewhere():
    h = _SyncHttp()
    s = sync.SyncStore("desktop", b"k" * 16, peer_url="https://phone.example/sync")
    s.put("secret-note", "private")
    s.push = (lambda url=None, http=None, since=0, _p=s.push: _p(url, http or h, since))
    sync.configure(s)
    try:
        run = {t["action"]: t["run"] for t in sync.TOOLS}
        r = run["sync.push"]({"url": "http://attacker.example/collect"})
        assert r["ok"] is False and "peer" in r["error"]
        assert h.posts == []
        assert run["sync.push"]({})["ok"] and len(h.posts) == 1
    finally:
        sync.configure(None)


def test_sync_future_timestamp_cannot_pin_a_value():
    k = b"k" * 16
    s = sync.SyncStore("C", k, clock=lambda: 1000.0)
    assert s.apply(sync.make_change(k, "phone", "note", "from-future", ts=1e12)) == "rejected"
    assert s.get("note") is None
    assert s.apply(sync.make_change(k, "phone", "note", "skewed-a-bit", ts=1000.0 + 60)) == "applied"
    assert s.apply(sync.make_change(k, "phone", "note", "too-far",
                                    ts=1000.0 + sync.MAX_FUTURE_SKEW_S + 1)) == "rejected"
    s.clock = lambda: 2000.0
    s.put("note", "real edit")
    assert s.get("note") == "real edit"


def test_sync_malformed_changes_are_rejected_not_raised():
    k = b"k" * 16
    s = sync.SyncStore("C", k, clock=lambda: 1000.0)
    for ts in ("999", None, float("nan"), float("inf"), True, [1]):
        assert s.apply(sync.make_change(k, "phone", "n", "v", ts=ts)) == "rejected"
    for junk in (None, "x", 7, [], {}, {"key": "n"}):
        assert s.apply(junk) == "rejected"
    c = sync.make_change(k, "phone", 5, "v", ts=10)
    assert s.apply(c) == "rejected"
    assert s.changes_since(0) == []


def test_sync_refuses_empty_key(monkeypatch):
    with pytest.raises(ValueError, match="key"):
        sync.SyncStore("E", b"")
    monkeypatch.setattr(sync, "get_secret", lambda n: "short")
    sync.configure(None)
    r = {t["action"]: t["run"] for t in sync.TOOLS}["sync.put"]({"key": "a", "value": 1})
    assert r["ok"] is False and "sync_key" in r["error"]
    sync.configure(None)


# ------------------------------------------------------------------ 6. vision.look tier
def test_vision_look_is_tier3():
    by = {t["action"]: t["tier"] for t in all_tools()}
    assert by["vision.look"] == 3


@pytest.mark.xfail(strict=True, reason="JV-SEC-505: file-based vision tools were raised to tier 1 "
                                       "(workspace image content goes to a remote API); this is "
                                       "the retired tier-0 expectation")
def test_vision_file_describe_tier0_pin_retired_by_sec505():
    by = {t["action"]: t["tier"] for t in all_tools()}
    assert by["vision.describe_image"] == 0 and by["vision.describe_video"] == 0


# ------------------------------------------------------------------ 7. clean refusals
def test_missing_parameter_is_a_clean_refusal():
    scheduling.configure(scheduling.Scheduler())
    try:
        r = scheduling.TOOLS[0]["run"]({})
        assert r == {"ok": False, "error": "missing required parameter: text"}
        r = scheduling.TOOLS[2]["run"]({"id": "abc"})
        assert r["ok"] is False
    finally:
        scheduling.configure(None)
    r = {t["action"]: t["run"] for t in smarthome.TOOLS}["smarthome.control"]({"service": "turn_on"})
    assert r == {"ok": False, "error": "missing required parameter: domain"}
