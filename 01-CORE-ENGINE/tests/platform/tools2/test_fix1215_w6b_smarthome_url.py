"""fix1215 W6b round 3: JV-SEC-513 (COUNCIL-fix1215-w6b-RULING item 28)."""
from __future__ import annotations

import pytest

from jarvis_platform.tools.batch2 import smarthome


class _Resp:
    def __init__(self, status=200, body=None):
        self.status_code, self._body = status, body if body is not None else []

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._body


class FakeClient:
    """Records every request; answers with `resp`. A real client would follow a redirect only
    when allow_redirects is not False, so the test asserts that flag on every call."""

    def __init__(self, resp):
        self.resp, self.calls = resp, []

    def get(self, url, **kw):
        self.calls.append(("GET", url, kw))
        return self.resp

    def post(self, url, **kw):
        self.calls.append(("POST", url, kw))
        return self.resp


@pytest.mark.parametrize("url", ["http://ha.lan:8123", "http://192.168.1.10:8123",
                                 "http://homeassistant.local:8123", "ftp://ha.lan",
                                 "https://user:pw@ha.lan", "https://", "not a url"])
def test_sec513_cleartext_lan_and_malformed_urls_are_refused(url):
    with pytest.raises(ValueError):
        smarthome.HomeAssistant(url, token="tok", http=FakeClient(_Resp()))


def test_sec513_environment_url_is_checked_too(monkeypatch):
    monkeypatch.setenv("JARVIS_HA_URL", "http://ha.lan")
    with pytest.raises(ValueError):
        smarthome.HomeAssistant(token="tok", http=FakeClient(_Resp()))
    monkeypatch.setenv("JARVIS_HA_URL", "https://ha.lan:8123/")
    assert smarthome.HomeAssistant(token="tok").base == "https://ha.lan:8123"


def test_sec513_default_url_is_https(monkeypatch):
    monkeypatch.delenv("JARVIS_HA_URL", raising=False)
    assert smarthome.HomeAssistant(token="tok").base.startswith("https://")


@pytest.mark.parametrize("url", ["https://ha.lan:8123", "http://127.0.0.1:8123",
                                 "http://localhost:8123", "http://[::1]:8123"])
def test_sec513_https_and_loopback_urls_are_accepted(url):
    c = FakeClient(_Resp(body=[{"entity_id": "light.k", "state": "on"}]))
    ha = smarthome.HomeAssistant(url, token="tok", http=c)
    assert ha.entities() == [{"entity_id": "light.k", "state": "on"}]


def test_sec513_a_redirect_is_not_followed_and_is_an_error():
    c = FakeClient(_Resp(status=302))
    ha = smarthome.HomeAssistant("https://ha.lan", token="tok", http=c)
    with pytest.raises(RuntimeError, match="redirect"):
        ha.entities()
    with pytest.raises(RuntimeError, match="redirect"):
        ha.call("light", "turn_on", "light.k")
    assert len(c.calls) == 2
    assert all(kw.get("allow_redirects") is False for _, _, kw in c.calls)
