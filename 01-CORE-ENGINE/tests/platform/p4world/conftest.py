from types import SimpleNamespace

import pytest


@pytest.fixture
def env(tmp_path, monkeypatch, b6_binding):
    """Kernel environment in a temp dir (same layout as tests/platform/brain/conftest.py), with no
    ambient backend configured: no ntfy/Home Assistant secrets, TTS not enabled."""
    app = tmp_path / "app"
    (app / "core").mkdir(parents=True)
    (app / "core" / "safety.py").write_text("# stand-in\n")
    (app / "workspace").mkdir()
    data = tmp_path / "data"
    data.mkdir()
    halt_dir = tmp_path / "halt"
    halt_dir.mkdir()
    halt_file = halt_dir / "HALT"
    b6_binding(data / "jarvis_safety.db", halt_file)  # TEST-ONLY emulated B6 binding; no-op without B6
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("JARVIS_APP", str(app))
    monkeypatch.setenv("JARVIS_WORKSPACE", str(app / "workspace"))
    monkeypatch.setenv("JARVIS_DATA", str(data))
    monkeypatch.setenv("JARVIS_HALT_FILE", str(halt_file))
    monkeypatch.setenv("JARVIS_SAFETY_DB", str(data / "jarvis_safety.db"))
    monkeypatch.setenv("JARVIS_AUTONOMY_DB", str(data / "jarvis_autonomy.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(data / "jarvis_audit.db"))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    for name in ("JARVIS_AMBIENT_TTS", "JARVIS_AMBIENT_LIGHT_ENTITY", "JARVIS_SECRET_NTFY_URL",
                 "JARVIS_SECRET_HA_URL", "JARVIS_SECRET_HA_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    # No keyring entry may leak in from the host either: no secret is configured in these tests.
    from jarvis_platform.ambient import backends
    monkeypatch.setattr(backends, "get_secret", lambda name: None)
    return SimpleNamespace(tmp=tmp_path, data=data, halt_file=halt_file)
