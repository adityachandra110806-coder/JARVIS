"""JV-SEC-501 (Council fix1215 W3 item 22): research_synthesize host allowlist + URL cap.

The allowlist is the root-set JARVIS_RESEARCH_HOSTS; empty = every fetch refused. Checks run
before any connection, for the initial URL and for redirect targets. Hermetic: fake fetchers, or
loopback HTTP servers reached through capabilities.research with its named test opt-out."""
import http.server
import threading

import pytest

from jarvis_platform.tools import research
from jarvis_platform.tools._common import ToolError


@pytest.fixture
def fake_fetch():
    calls = []

    def fetch(url):
        calls.append(url)
        return {"url": url, "status": 200, "title": "T", "text": "body"}
    research.configure(fetcher=fetch, summarizer=lambda q, s: f"{q}:{len(s)}")
    yield calls
    research.configure()


def _run(urls):
    return research.run({"question": "q", "urls": urls})


@pytest.mark.parametrize("value", [None, "", "  ,  ", "*.example.org", "https://example.org",
                                   "example.org:443", "example.org/path", "good.example, bad/entry"])
def test_research_refuses_everything_when_allowlist_empty_or_invalid(monkeypatch, fake_fetch, value):
    if value is None:
        monkeypatch.delenv("JARVIS_RESEARCH_HOSTS", raising=False)
    else:
        monkeypatch.setenv("JARVIS_RESEARCH_HOSTS", value)
    with pytest.raises(ToolError, match="no fetch hosts are allowlisted"):
        _run(["https://good.example/a"])
    assert fake_fetch == []


@pytest.mark.parametrize("url", [
    "https://evil.example/a",
    "https://docs.example.org.evil.example/a",       # suffix lookalike
    "https://sub.docs.example.org/a",                # subdomain is not an exact match
    "https://xdocs.example.org/a",                   # prefix lookalike
    "https://docs.example.org@evil.example/a",       # userinfo confusion
    "https://evil.example/?h=docs.example.org",
])
def test_research_refuses_host_not_allowlisted(monkeypatch, fake_fetch, url):
    monkeypatch.setenv("JARVIS_RESEARCH_HOSTS", "docs.example.org")
    with pytest.raises(ToolError, match="refused"):
        _run(["https://docs.example.org/ok", url])
    assert fake_fetch == [], "one refused URL refuses the step before any fetch"


def test_research_url_length_cap(monkeypatch, fake_fetch):
    monkeypatch.setenv("JARVIS_RESEARCH_HOSTS", "docs.example.org")
    base = "https://docs.example.org/?q="
    at_cap = base + "a" * (research.MAX_URL_CHARS - len(base))
    assert len(at_cap) == 2048
    assert _run([at_cap])["ok"] is True
    fake_fetch.clear()
    with pytest.raises(ToolError, match="longer than 2048"):
        _run([at_cap + "a"])
    assert fake_fetch == []


def test_research_allowlisted_fetch_with_fake_transport_records_hosts(monkeypatch, fake_fetch):
    monkeypatch.setenv("JARVIS_RESEARCH_HOSTS", "Docs.Example.ORG., other.example")
    r = _run(["https://DOCS.example.org/a", "http://other.example:8080/b"])
    assert r["ok"] is True and r["summary"] == "q:2"
    assert len(fake_fetch) == 2
    assert r["destinations"] == ["docs.example.org", "other.example"]
    assert r["fetched_hosts"] == ["docs.example.org", "other.example"]


def test_research_failure_names_hosts_in_evidence_and_error(monkeypatch):
    monkeypatch.setenv("JARVIS_RESEARCH_HOSTS", "docs.example.org")

    def boom(url):
        raise RuntimeError("down")
    research.configure(fetcher=boom)
    try:
        r = _run(["https://docs.example.org/a"])
    finally:
        research.configure()
    assert r["ok"] is False and r["destinations"] == ["docs.example.org"]
    assert r["errors"][0]["host"] == "docs.example.org"
    assert "docs.example.org" in r["error"]          # the text the audit OUTCOME row carries


def test_research_fetcher_reported_final_url_must_be_allowlisted(monkeypatch):
    monkeypatch.setenv("JARVIS_RESEARCH_HOSTS", "docs.example.org")
    research.configure(fetcher=lambda u: {"url": "https://evil.example/landed", "title": "",
                                          "text": "secret"})
    try:
        r = _run(["https://docs.example.org/a"])
    finally:
        research.configure()
    assert r["ok"] is False and r["sources"] == []
    assert "evil.example" in r["errors"][0]["error"]


def test_default_fetch_passes_the_allowlist_check_to_the_ssrf_fetcher(monkeypatch):
    import capabilities.research as cap
    seen = {}

    def fake(url, **kw):
        seen.update(kw, url=url)
        return cap.FetchResult(url=url, status=200, title="t", text_excerpt="x", byte_count=1)
    monkeypatch.setattr(cap, "fetch_and_extract", fake)
    monkeypatch.setenv("JARVIS_RESEARCH_HOSTS", "docs.example.org")
    assert research._default_fetch("https://docs.example.org/a")["status"] == 200
    assert seen["destination_check"] is research._check_redirect_or_initial
    assert "allow_private_networks" not in seen, "the SSRF default (deny private) is untouched"
    with pytest.raises(cap.ResearchError, match="evil.example"):
        seen["destination_check"]("https://evil.example/x")


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.hits.append(self.path)
        target = self.server.redirect_to
        if target and self.path == "/start":
            self.send_response(302)
            self.send_header("Location", target)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = b"<html><title>Landed</title><body>ok</body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture
def two_servers():
    servers = []
    for _ in range(2):
        s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        s.hits, s.redirect_to = [], None
        threading.Thread(target=s.serve_forever, daemon=True).start()
        servers.append(s)
    yield servers
    for s in servers:
        s.shutdown()
        s.server_close()


def test_research_off_list_redirect_refused_before_connecting(monkeypatch, two_servers):
    """127.0.0.1 is allowlisted, `localhost` is not: the redirect hop is refused by the allowlist
    before any connection, so the second server sees no request."""
    from capabilities.research import ResearchError, fetch_and_extract
    first, second = two_servers
    first.redirect_to = f"http://localhost:{second.server_address[1]}/landed"
    monkeypatch.setenv("JARVIS_RESEARCH_HOSTS", "127.0.0.1")
    with pytest.raises(ResearchError, match="'localhost' is not in JARVIS_RESEARCH_HOSTS"):
        fetch_and_extract(f"http://127.0.0.1:{first.server_address[1]}/start",
                          allow_private_networks=True,
                          destination_check=research._check_redirect_or_initial)
    assert first.hits == ["/start"] and second.hits == []


def test_research_on_list_redirect_still_followed(monkeypatch, two_servers):
    from capabilities.research import fetch_and_extract
    first, second = two_servers
    first.redirect_to = f"http://127.0.0.1:{second.server_address[1]}/landed"
    monkeypatch.setenv("JARVIS_RESEARCH_HOSTS", "127.0.0.1")
    r = fetch_and_extract(f"http://127.0.0.1:{first.server_address[1]}/start",
                          allow_private_networks=True,
                          destination_check=research._check_redirect_or_initial)
    assert r.status == 200 and r.title == "Landed" and second.hits == ["/landed"]


def test_research_initial_url_checked_before_dns(monkeypatch):
    """Off-list initial URL through the real fetcher: refused with no DNS lookup, and the SSRF
    check still refuses an allowlisted private target (the allowlist does not replace it)."""
    import capabilities.research as cap
    lookups = []
    monkeypatch.setattr(cap, "_bounded_getaddrinfo",
                        lambda host, port, budget: lookups.append(host) or (_ for _ in ()).throw(
                            OSError("no dns in test")))
    monkeypatch.setenv("JARVIS_RESEARCH_HOSTS", "docs.example.org, 127.0.0.1")
    with pytest.raises(cap.ResearchError, match="evil.example"):
        research._default_fetch("https://evil.example/a")
    assert lookups == []
    monkeypatch.undo()
    monkeypatch.setenv("JARVIS_RESEARCH_HOSTS", "127.0.0.1")
    with pytest.raises(cap.ResearchError, match="SSRF protection"):
        research._default_fetch("http://127.0.0.1:9/a")
