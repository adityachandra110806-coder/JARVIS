import io
import json
import pathlib

from jarvis_platform.ambient import (AmbientPresence, ConsoleBackend, DaemonState, FakeBackend,
                                     HomeAssistantLightBackend, NtfyBackend, TTSBackend)

ROOT = pathlib.Path(__file__).resolve().parents[4]


def test_states_map_and_dedupe():
    f = FakeBackend()
    p = AmbientPresence([f])
    assert p.set_state("working") == {"fake": True}
    assert p.set_state("working") == {}
    p.set_state(DaemonState.HALTED, "kill switch")
    assert f.calls[-1][0] == "halted" and "kill switch" in f.calls[-1][1]
    assert len(f.calls) == 2


def test_failing_backend_does_not_raise():
    class Boom(FakeBackend):
        name = "boom"   # its own name: with the shared name "fake" the two results collided

        def send(self, *a):
            raise RuntimeError("x")
    ok = FakeBackend()
    p = AmbientPresence([Boom(), ok])
    assert p.set_state("idle") == {"boom": False, "fake": True}
    assert p.set_state("halted") == {"boom": False, "fake": True}
    assert [c[0] for c in ok.calls] == ["idle", "halted"]


def test_console():
    s = io.StringIO()
    AmbientPresence([ConsoleBackend(s)]).set_state("needs-approval")
    assert "needs your approval" in s.getvalue()


def test_tts_fake_engine_and_gating():
    spoken = []

    class Eng:
        def say(self, m): spoken.append(m)
        def runAndWait(self): pass
    tts = TTSBackend(engine_factory=Eng)
    p = AmbientPresence([tts])
    p.set_state("idle")
    assert spoken == []
    p.set_state("halted")
    assert spoken == ["JARVIS is halted."]


def test_tts_unavailable_returns_false():
    def bad():
        raise ImportError("no pyttsx3")
    assert TTSBackend(engine_factory=bad).send("halted", "m", {"speak": True}) is False


def test_light_posts_and_never_logs_token(caplog):
    seen = {}

    def poster(url, data, headers, timeout=5.0):
        seen.update(url=url, body=json.loads(data), headers=headers)
        return 200
    b = HomeAssistantLightBackend(entity_id="light.desk", poster=poster,
                                  url="http://ha.local:8123/", token="SECRET-TOKEN")
    assert AmbientPresence([b]).set_state("halted") == {"home_assistant_light": True}
    assert seen["url"] == "http://ha.local:8123/api/services/light/turn_on"
    assert seen["body"]["rgb_color"] == [255, 0, 0]
    assert "SECRET-TOKEN" not in caplog.text


def test_light_failure_is_quiet_and_not_configured(monkeypatch, caplog):
    def poster(*a, **k):
        raise OSError("down SECRET-TOKEN")
    b = HomeAssistantLightBackend(entity_id="light.d", poster=poster, url="http://x", token="SECRET-TOKEN")
    assert b.send("halted", "m", {"light": {"rgb": (1, 2, 3)}}) is False
    assert "SECRET-TOKEN" not in caplog.text
    monkeypatch.setattr("jarvis_platform.ambient.backends.get_secret", lambda n: None)
    assert HomeAssistantLightBackend(entity_id="light.d").send("x", "m", {"light": {"off": True}}) is False


def test_ntfy():
    seen = {}

    def poster(url, data, headers, timeout=5.0):
        seen.update(url=url, data=data, headers=headers)
        return 200
    b = NtfyBackend(poster=poster, url="https://ntfy.example/topic")
    assert b.send("halted", "stop", {"notify": True, "priority": 5}) is True
    assert seen["headers"]["Priority"] == "5"
    assert b.send("idle", "m", {"notify": False}) is False


def test_systemd_unit_hardening_keys():
    text = (ROOT / "deploy/systemd/jarvis-platform.service").read_text()
    for key in ("NoNewPrivileges=true", "ProtectSystem=strict", "PrivateTmp=true", "User=jarvis",
                "EnvironmentFile=/etc/jarvis/jarvis.env", "ProtectHome=true",
                "python -m jarvis_platform daemon"):
        assert key in text, key
    # The kernel preflight needs the workspace writable; data-only made every start refuse.
    rw = [ln for ln in text.splitlines() if ln.startswith("ReadWritePaths=")]
    # Decision 34 (W8) as narrowed: the interlock write path is the cp0708 drop-in's shared
    # parent (Council COUNCIL-b6r1-interlock-v2-r6), never the base unit's.
    assert rw == ["ReadWritePaths=/srv/jarvis/app/workspace /srv/jarvis/data /srv/jarvis/backups"
                  " /srv/jarvis-repos"]   # Council B1
    assert "/var/lib/jarvis-interlock" not in text and "/var/lib/jarvis-clean-exit" not in text
    assert "User=root" not in text
    assert "\r" not in text


def test_deploy_files_exist_and_lf():
    for rel in ("deploy/wsl/setup-wsl.ps1", "deploy/wsl/bootstrap-in-wsl.sh",
                "deploy/check/enforcement-check.sh", "deploy/check/enforcement_check.py",
                "deploy/systemd/jarvis-platform-compose.service"):
        assert (ROOT / rel).exists(), rel
    assert b"\r" not in (ROOT / "deploy/wsl/bootstrap-in-wsl.sh").read_bytes()


def test_enforcement_summarize():
    import importlib.util
    spec = importlib.util.spec_from_file_location("ec", ROOT / "deploy/check/enforcement_check.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    # The kernel never prints the word ENFORCED; a made-up string must not be accepted.
    # (Real kernel output is exercised in tests/platform/deploy/test_enforcement_check_fix.py.)
    assert m.summarize(0, "ok", 0, "kill switch ENFORCED")[0] == "ADVISORY"
    assert m.summarize(0, "ok", 0, "kill switch NOT ENFORCED")[0] == "ADVISORY"
    v, b = m.summarize(0, "ok", 0, "scope guard ADVISORY")
    assert v == "ADVISORY" and b
    assert m.summarize(1, "bad", 0, "")[0] == "ADVISORY"
    assert m.summarize(2, "could not run: x", 0, "")[0] == "UNKNOWN"
