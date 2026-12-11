"""Owner decision 2026-12-10: LAN (phone over Wi-Fi) bind is refused until the API serves HTTPS."""
import pytest

from jarvis_platform.api import server


@pytest.mark.parametrize("value", ["1", "true", "yes"])
def test_lan_bind_refused_without_tls_p7(monkeypatch, value):
    monkeypatch.setenv("JARVIS_API_BIND_LAN", value)
    with pytest.raises(server.LanBindRefused):
        server._bind()


def test_default_bind_is_loopback_p7(monkeypatch):
    monkeypatch.delenv("JARVIS_API_BIND_LAN", raising=False)
    host, _port = server._bind()
    assert host == "127.0.0.1"


def test_lan_zero_still_loopback_p7(monkeypatch):
    monkeypatch.setenv("JARVIS_API_BIND_LAN", "0")
    assert server._bind()[0] == "127.0.0.1"