"""P4 (2026-12-10): World Model + ambient presence wired into the production build_daemon().

Real Runtime, real build_daemon wiring; the only stand-in is the strict-preflight result (the
in-process DI hook other platform tests use: this host has no root-owned HALT file)."""
import json
import os

import pytest

from jarvis_platform import __main__ as M
from jarvis_platform.ambient import (AmbientPresence, FakeBackend, TTSBackend,
                                     build_default_presence)
from jarvis_platform.bus import Envelope, InMemoryBus, new_correlation_id
from jarvis_platform.mission.engine import NO_APPROVER_MARK
from jarvis_platform.world import WorldFeed, WorldModel
from jarvis_platform.world import feed as feed_mod
from jarvis_platform.world.model import MAX_APPLIED_IDS


def ev(t, **p):
    return Envelope(type=t, source="test", correlation_id=new_correlation_id(), payload=p)


def daemon():
    d = M.build_daemon()
    d._preflight = lambda: {"blockers": []}     # SIMULATED preflight pass (in-process DI hook)
    d.initiative_interval = 0                   # check initiative on every tick
    return d


# ------------------------------------------------------------------ wiring
def test_build_daemon_wires_persistent_world_and_presence(env):
    d = daemon()
    assert isinstance(d.world, WorldFeed)
    assert d.initiative.world is d.world.world            # the SAME model initiative reads
    assert d.world.world.store_path == os.path.join(str(env.data), "world_state.json")
    assert isinstance(d.presence, AmbientPresence)
    d.start()
    snap = d.state.snapshot()
    assert snap["world"]["store"] == "world_state.json" and snap["world"]["load_error"] is None
    assert snap["ambient"]["console"] == "available"
    for name in ("tts", "home_assistant_light", "ntfy"):
        assert snap["ambient"][name].startswith("UNAVAILABLE: ")
    d.stop()


# ------------------------------------------------------------------ end to end
def test_world_alert_fires_end_to_end_through_the_daemon_tick(env):
    d = daemon()
    d.start()
    d.bus.publish(ev("world.device.updated", entity_id="boiler", attrs={"alert": "pressure high"}))
    r1 = d.tick()                                  # world step applies the event
    assert r1["world"]["applied"] >= 1 and d.world.world.get("device", "boiler") is not None
    r2 = d.tick()                                  # initiative sees it
    assert "world:device:boiler" in r2["notices"]
    notice = [n for n in d.state.notices if n["key"] == "world:device:boiler"][-1]
    assert notice["kind"] == "world_alert" and "pressure high" in notice["message"]
    # delivered through AmbientPresence; unconfigured backends say so, nothing pretends success
    assert notice["delivery"]["console"] == "delivered"
    assert notice["delivery"]["ntfy"] == "UNAVAILABLE: ntfy not configured (ntfy_url secret not set)"
    assert notice["delivery"]["tts"].startswith("UNAVAILABLE: ")
    assert notice["delivery"]["home_assistant_light"].startswith("UNAVAILABLE: home assistant not configured")
    assert "world:device:boiler" not in d.tick()["notices"]    # cooldown: raised once
    d.stop()


def test_real_scheduler_failure_becomes_a_world_alert_and_clears(env, monkeypatch):
    d = daemon()
    d.start()
    real = d.scheduler.check_due
    monkeypatch.setattr(d.scheduler, "check_due", lambda *a, **k: (_ for _ in ()).throw(OSError("disk")))
    r1 = d.tick()
    assert "OSError: disk" in r1["scheduler_error"]
    ent = d.world.world.get("state", "scheduler")
    assert ent.attrs["status"] == "error" and "OSError: disk" in ent.attrs["alert"]
    assert "world:state:scheduler" in d.tick()["notices"]
    monkeypatch.setattr(d.scheduler, "check_due", real)
    d.tick()
    ent = d.world.world.get("state", "scheduler")
    assert ent.attrs["status"] == "ok" and ent.attrs["alert"] == ""
    assert d.world.world.get("state", "daemon").attrs["phase"] == "running"
    d.stop()


def test_world_state_survives_a_daemon_restart(env):
    d = daemon()
    d.start()
    d.bus.publish(ev("world.environment.updated", entity_id="lab",
                     attrs={"temp_c": 21, "api_token": "s3cr3t-value"}))
    d.tick()
    assert d.world.world.get("environment", "lab").attrs["temp_c"] == 21
    d.stop()
    raw = (env.data / "world_state.json").read_text(encoding="utf-8")
    assert "s3cr3t-value" not in raw and "api_token" not in raw          # nothing secret persisted
    d2 = daemon()                                                       # a fresh process' wiring
    assert d2.world.world.get("environment", "lab").attrs == {"temp_c": 21}
    assert d2.world.world.get("state", "daemon") is not None
    d2.start()
    d2.tick()
    assert d2.world.world.get("environment", "lab").attrs == {"temp_c": 21}
    d2.stop()


def test_corrupt_world_store_is_reported_not_fatal(env):
    (env.data / "world_state.json").write_text("{not json", encoding="utf-8")
    d = daemon()
    assert d.world.world.load_error and d.world.world.query() == []
    assert (env.data / "world_state.json.corrupt").exists()            # kept, not overwritten
    d.start()
    assert d.state.snapshot()["world"]["load_error"]
    d.stop()


# ------------------------------------------------------------------ feed + model units
def test_mission_events_feed_the_world_and_awaiting_approval_alerts():
    assert feed_mod._NO_APPROVER_MARK == NO_APPROVER_MARK
    bus, w = InMemoryBus(), WorldModel()
    w.attach(bus)
    f = WorldFeed(bus, w).attach()
    bus.publish(ev("mission.running", mission_id="m1", **{"from": "planned"}))
    f.step()
    assert w.get("state", "missions").attrs["last_state"] == "running"
    bus.publish(ev("mission.failed", mission_id="m1",
                   reason=f"awaiting approval: {NO_APPROVER_MARK} (F-102 pending); step 0"))
    f.step()
    assert "m1" in w.get("state", "missions").attrs["alert"]
    bus.publish(ev("mission.done", mission_id="m2"))
    bus.publish(ev("mission.step", mission_id="m2", index=0))           # not a state change
    f.step()
    a = w.get("state", "missions").attrs
    assert a["last_state"] == "done" and a["alert"] == ""


def test_feed_work_is_bounded_per_step():
    bus, w = InMemoryBus(), WorldModel()
    w.attach(bus)
    f = WorldFeed(bus, w, max_per_step=3).attach()
    for i in range(7):
        bus.publish(ev("world.device.updated", entity_id=f"d{i}", attrs={"n": i}))
    assert f.step()["applied"] == 3 and f.step()["applied"] == 3 and f.step()["applied"] == 1


def test_applied_event_ids_are_bounded():
    w = WorldModel()
    for i in range(MAX_APPLIED_IDS + 10):
        w.apply(ev("world.state.updated", entity_id="x", attrs={"i": i}))
    assert len(w._applied) == MAX_APPLIED_IDS


def test_flush_writes_only_on_change(tmp_path):
    p = str(tmp_path / "w.json")
    w = WorldModel(store_path=p)
    assert w.flush() is False and not os.path.exists(p)
    w.apply(ev("world.device.updated", entity_id="lamp", attrs={"on": True, "password": "x"}))
    assert w.flush() is True and w.flush() is False
    data = json.loads(open(p, encoding="utf-8").read())
    assert data["entities"][0]["attrs"] == {"on": True}
    assert WorldModel(store_path=p).get("device", "lamp").attrs == {"on": True}


# ------------------------------------------------------------------ ambient honesty
def test_default_presence_reports_unavailable_without_backends(env):
    p = build_default_presence()
    out = p.notice("disk almost full", "high", "anomaly")
    assert out["console"] == "delivered"
    assert out["tts"] == "UNAVAILABLE: not enabled (set JARVIS_AMBIENT_TTS=1)"
    assert out["ntfy"] == "UNAVAILABLE: ntfy not configured (ntfy_url secret not set)"
    assert out["home_assistant_light"] == ("UNAVAILABLE: home assistant not configured (missing: "
                                           "ha_url secret, ha_token secret, JARVIS_AMBIENT_LIGHT_ENTITY)")
    assert not any(v == "delivered" for k, v in out.items() if k != "console")


def test_tts_enabled_but_pyttsx3_missing_is_unavailable(env, monkeypatch):
    import importlib.util
    if importlib.util.find_spec("pyttsx3") is not None:
        pytest.skip("pyttsx3 is installed on this host")
    monkeypatch.setenv("JARVIS_AMBIENT_TTS", "1")
    assert TTSBackend(require_opt_in=True).availability() == "pyttsx3 not installed"


def test_notice_outcomes_skipped_and_failed_are_distinct():
    ok, bad = FakeBackend(True), FakeBackend(False)
    bad.name = "fake2"
    p = AmbientPresence([ok, bad])
    assert p.notice("hello", "info") == {"fake": "delivered", "fake2": "failed"}
    tts = TTSBackend(engine_factory=lambda: None)
    assert AmbientPresence([tts]).notice("x", "info") == {"tts": "skipped: speak not used for info notices"}
