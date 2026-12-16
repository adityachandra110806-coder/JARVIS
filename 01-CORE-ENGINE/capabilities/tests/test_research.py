import http.server
import socket
import threading
import urllib.request

import pytest

from capabilities import research
from capabilities.research import ResearchError, fetch_and_extract
from capabilities.tests._io_guard import io_guard  # noqa: F401  (JV-SEC-1202 fixture)


def test_rejects_non_http_scheme(tmp_path):
    # Landed from a real mutation-testing pass (C6-RESEARCH-1.0 contract
    # review): the original version of this test targeted a hardcoded
    # "/etc/passwd" path, which doesn't exist on Windows — so it passed
    # even with the scheme check completely disabled, incidentally caught
    # by urllib's own file-not-found URLError rather than by scheme
    # rejection. Confirmed by direct reproduction (mutation disabled):
    # fetch_and_extract() against a real, existing local file via a
    # file:// URL genuinely reads and returns its real content — the
    # scheme check is the ONLY thing preventing local file disclosure
    # through this module's use of urllib's native file:// support. Fixed:
    # targets a real file created by this test, so a disabled check would
    # make the fetch genuinely SUCCEED (proving the gap), not merely
    # "raise a different exception for an unrelated reason."
    secret = tmp_path / "secret.txt"
    secret.write_text("SECRET_PROBE_CONTENT")
    with pytest.raises(ResearchError):
        fetch_and_extract(secret.as_uri())


def test_rejects_ftp_scheme():
    with pytest.raises(ResearchError):
        fetch_and_extract("ftp://example.com/file")


def test_rejects_negative_timeout():
    # Found while extending this campaign's mutation-testing coverage: a
    # negative timeout let a raw ValueError leak from urllib's own
    # socket-timeout validation instead of ResearchError.
    with pytest.raises(ResearchError):
        fetch_and_extract("http://127.0.0.1:1", timeout=-1)


def test_rejects_non_str_url():
    # Found while extending this campaign's mutation-testing coverage: a
    # non-str url let a raw AttributeError leak from url.startswith(...)
    # instead of ResearchError.
    with pytest.raises(ResearchError):
        fetch_and_extract(None)


def test_connection_refused_raises_researcherror():
    # Real local TCP connection attempt (no external network dependency):
    # port 1 is a reserved, non-listening port, so this deterministically
    # gets a real connection-refused from the OS, exercising the real
    # URLError -> ResearchError path without needing internet access.
    with pytest.raises(ResearchError):
        fetch_and_extract("http://127.0.0.1:1/", timeout=2.0, allow_private_networks=True)


# ---------------------------------------------------------------------------
# Real local HTTP server (hermetic — no external network) — exercises real
# HTML parsing/extraction/truncation behavior, not example.com's fixed page.
# ---------------------------------------------------------------------------

_PAGE_BODY = "word " * 800  # deliberately longer than the default max_excerpt


class _CannedHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # keep test output quiet

    def do_GET(self):
        html = (
            "<html><head><title>Local Test Page</title>"
            "<style>body { color: red; }</style>"
            "<script>var x = 'should not appear';</script>"
            "</head><body><h1>Heading</h1><p>" + _PAGE_BODY + "</p></body></html>"
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(html)


@pytest.fixture
def local_http_server():
    server = http.server.HTTPServer(("127.0.0.1", 0), _CannedHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/"
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_extracts_title_from_real_local_page(local_http_server):
    result = fetch_and_extract(local_http_server, allow_private_networks=True)
    assert result.title == "Local Test Page"
    assert result.status == 200


def test_script_and_style_content_excluded_from_extracted_text(local_http_server):
    result = fetch_and_extract(local_http_server, allow_private_networks=True)
    assert "should not appear" not in result.text_excerpt
    assert "color: red" not in result.text_excerpt


def test_text_excerpt_is_truncated_to_max_excerpt_boundary(local_http_server):
    result = fetch_and_extract(local_http_server, max_excerpt=50, allow_private_networks=True)
    assert len(result.text_excerpt) <= 50


def test_response_exceeding_max_response_bytes_raises_researcherror(local_http_server):
    # Landed from COUNCIL_REVIEW_2026-08-22.md: no cap on response size
    # existed at all (an 83.9 MB response was pulled in under a second).
    with pytest.raises(ResearchError, match="max_response_bytes"):
        fetch_and_extract(local_http_server, max_response_bytes=100, allow_private_networks=True)


def test_response_within_max_response_bytes_succeeds(local_http_server):
    result = fetch_and_extract(local_http_server, max_response_bytes=10_000_000, allow_private_networks=True)
    assert result.byte_count > 0


def test_byte_count_matches_real_response_size(local_http_server):
    result = fetch_and_extract(local_http_server, allow_private_networks=True)
    assert result.byte_count > len(_PAGE_BODY)  # includes HTML markup overhead


# ---------------------------------------------------------------------------
# Landed from FABLE_REVIEW_SESSION_2026-08-22.md Area 3: `timeout=` only
# bounded each individual socket read, not the total wall-clock time of the
# fetch — a slow-drip server could hold the connection open far longer than
# the caller's declared budget.
# ---------------------------------------------------------------------------

class _SlowDripHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        import time

        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        for _ in range(20):
            self.wfile.write(b"x" * 20)
            self.wfile.flush()
            time.sleep(0.2)


@pytest.fixture
def slow_drip_server():
    server = http.server.HTTPServer(("127.0.0.1", 0), _SlowDripHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/"
    finally:
        server.shutdown()
        thread.join(timeout=5)


class _HeadersThenHangHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.flush()
        import time

        time.sleep(1.5)  # hangs well past the caller's 0.5s timeout below


@pytest.fixture
def headers_then_hang_server():
    server = http.server.HTTPServer(("127.0.0.1", 0), _HeadersThenHangHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/"
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_full_hang_after_headers_raises_researcherror_not_raw_timeouterror(headers_then_hang_server):
    # Landed from FABLE_REVIEW_SESSION_2026-08-22.md's follow-up
    # verification: a server that sends headers then never sends body bytes
    # made resp.read1() raise a raw TimeoutError instead of this module's
    # documented ResearchError contract.
    with pytest.raises(ResearchError) as excinfo:
        fetch_and_extract(headers_then_hang_server, timeout=0.5, allow_private_networks=True)
    assert not isinstance(excinfo.value, TimeoutError)


def test_slow_drip_response_is_bounded_by_total_timeout_not_per_read(slow_drip_server):
    import time as _time

    started = _time.monotonic()
    with pytest.raises(ResearchError):
        fetch_and_extract(slow_drip_server, timeout=1.0, allow_private_networks=True)
    elapsed = _time.monotonic() - started
    # Real proof: the fetch is genuinely aborted near the declared budget,
    # not left to run the full ~4s the slow-drip server would otherwise take.
    assert elapsed < 2.5, f"fetch was not bounded by the total timeout: took {elapsed:.2f}s"


# ---------------------------------------------------------------------------
# F-C6-2 RESOLVED: real SSRF protection (resolve-then-check-IP, re-checked
# on every redirect hop). Every test below is a real DNS resolution / real
# local server — no mocking of the check itself.
# ---------------------------------------------------------------------------


def test_loopback_target_refused_by_default():
    with pytest.raises(ResearchError, match="SSRF protection"):
        fetch_and_extract("http://127.0.0.1:1/")


def test_loopback_target_allowed_with_explicit_opt_out(local_http_server):
    # Positive control: proves allow_private_networks=True genuinely opens
    # the path (not merely that the default-deny test above looks right in
    # isolation) — same real local server, same host, opt-out flag only.
    result = fetch_and_extract(local_http_server, allow_private_networks=True)
    assert result.status == 200


def test_link_local_target_refused_by_default(io_guard):
    with pytest.raises(ResearchError, match="SSRF protection"):
        fetch_and_extract("http://169.254.169.254/", timeout=1.0)


def test_unresolvable_host_raises_researcherror():
    with pytest.raises(ResearchError, match="DNS resolution failed"):
        fetch_and_extract("http://this-host-does-not-exist.invalid/")


def test_redirect_to_internal_target_is_refused_mid_fetch():
    # A real end-to-end fetch can't hermetically exercise "public url
    # redirects to private url" — every local test server IS a private
    # target, and allowing the outer hop (allow_private_networks=True)
    # would also disarm the redirect-hop re-check, since both hops share
    # the same caller-supplied flag by design (the flag means "I trust
    # private targets for this fetch", not "only the first hop"). So this
    # calls the REAL, unmocked `_SSRFSafeRedirectHandler.redirect_request`
    # directly — the actual production re-check logic, exercised at the
    # boundary where it actually runs, without the outer-hop confound.
    handler = research._SSRFSafeRedirectHandler(allow_private_networks=False)
    fake_req = urllib.request.Request("http://example.com/start")
    with pytest.raises(ResearchError, match="SSRF protection"):
        handler.redirect_request(
            fake_req, None, 302, "Found", {}, "http://127.0.0.1:1/internal-target"
        )


def test_redirect_to_public_target_is_allowed_by_the_same_check():
    # Positive control for the test above: proves redirect_request's real
    # behavior is "check and allow", not "always raise" — same handler, a
    # destination classified public. A literal IP (8.8.8.8, a well-known
    # public address) keeps this hermetic: ip_address() classification
    # needs no DNS lookup for a literal IP host, so no live network access
    # is required.
    handler = research._SSRFSafeRedirectHandler(allow_private_networks=False)
    fake_req = urllib.request.Request("http://example.com/start")
    result = handler.redirect_request(
        fake_req, None, 302, "Found", {}, "http://8.8.8.8/landed"
    )
    assert result.full_url == "http://8.8.8.8/landed"


@pytest.mark.live
def test_real_fetch_against_example_com():
    result = fetch_and_extract("https://example.com")
    assert result.status == 200
    assert "Example Domain" in result.title
    assert result.byte_count > 0
    assert "illustrative" in result.text_excerpt.lower() or "example" in result.text_excerpt.lower()


# Public test-only certificate/key; never used outside hermetic TLS tests.
_TLS_CERT = '-----BEGIN CERTIFICATE-----\nMIIDRjCCAi6gAwIBAgIUbonfXjK45StlrD6G1dbpIW/K/cYwDQYJKoZIhvcNAQEL\nBQAwITEfMB0GA1UEAwwWcGlubmVkLmV4YW1wbGUuaW52YWxpZDAeFw0yNjA5MTAx\nMDA2NThaFw0zNjA5MDcxMDA2NThaMCExHzAdBgNVBAMMFnBpbm5lZC5leGFtcGxl\nLmludmFsaWQwggEiMA0GCSqGSIb3DQEBAQUAA4IBDwAwggEKAoIBAQDowZXMLl/a\n6E2CEwSo8gCeNhXJzlGI01ZXmXF7iL0VPxOxlMsw4r5HuZAn9jYp+YaeVOriZC7Z\n3Jq3tPJPwDZWxItWGp1Ve1+hrfbRSZW+EVHIn5d1g/nmWuQ9kD9XtbYUW1Vla2MD\nmyGFWVrbGOgiH5Zbs4IeCMuTYv+5O0FBNrT6QoSRM5Rdo7QXbUgRX7Dlo+ymWmxX\nOadKIyzrabtDy3MfbDbqTwQHFyFiVoUamidIuEXQxcEddZ5LVQWvmz3qfkUmkIRP\nogaFCDbWsbb3D/OuWkvvW9EMtufPxcip3f2h1Kw2rs9thkbNXmprkKvZjwN4xgzA\nizb22b+L0KvfAgMBAAGjdjB0MB0GA1UdDgQWBBRzb+VH4RQuKdqQBfbF+38nCjWF\nnjAfBgNVHSMEGDAWgBRzb+VH4RQuKdqQBfbF+38nCjWFnjAPBgNVHRMBAf8EBTAD\nAQH/MCEGA1UdEQQaMBiCFnBpbm5lZC5leGFtcGxlLmludmFsaWQwDQYJKoZIhvcN\nAQELBQADggEBAKw18aMLug8EDhR/7ee/qd/XPfDmmc29N5JlAvSIaB4weKEMHb9Q\n6/UrRrxos/g/HF/pcWWqIW4eW3nWYUgFk/aFwx7NpnfmfvVVK7fjCOilImSD1Jjh\nq3OZqQVkJo3KiVGe7bFwXb5iNaJT0xZbJFkglO/OlL55gedznvs1x0Yv0SvoDDUR\nCIZdjWd04hYNusLX3+YsI3fCcPr7fJIS/Au8mYSoYdmiW19VCKHM0Tqcuo7OZbDa\nA9OwC1dOW0emBodMKP/dtNXYZ5ZIcRDnqakNNGw83ANyXsDTRo+bhfAVajRtzvU/\nz5OBOF2Y8OR0UoATHzKUE2mIFlrFg84T2Jw=\n-----END CERTIFICATE-----\n'
_TLS_KEY = '-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQDowZXMLl/a6E2C\nEwSo8gCeNhXJzlGI01ZXmXF7iL0VPxOxlMsw4r5HuZAn9jYp+YaeVOriZC7Z3Jq3\ntPJPwDZWxItWGp1Ve1+hrfbRSZW+EVHIn5d1g/nmWuQ9kD9XtbYUW1Vla2MDmyGF\nWVrbGOgiH5Zbs4IeCMuTYv+5O0FBNrT6QoSRM5Rdo7QXbUgRX7Dlo+ymWmxXOadK\nIyzrabtDy3MfbDbqTwQHFyFiVoUamidIuEXQxcEddZ5LVQWvmz3qfkUmkIRPogaF\nCDbWsbb3D/OuWkvvW9EMtufPxcip3f2h1Kw2rs9thkbNXmprkKvZjwN4xgzAizb2\n2b+L0KvfAgMBAAECggEACwWr0dT6XhP1I61B4bxAEj3ubzWRf+C+LHzMNnTlu11W\n0eiBbMm4CA5+CJ5stzUlTlcoHltvKor7Wqq7dNJd4GMDVCsDe1pRz4a88vFAoZUR\nYeZI1lxPF70DJPUxQraMrk8a7qgUssWEY1u1ZT27NG55gNMx3Lk+5rZf9MYdE3js\nHOlws5m9aXMRZ5PCfGgvC/mHq9iu1vOIWozveKLzw/SkKlLx2BVV7qLeQy98Zciu\nYeEf+m5OOOEzpnGqSbNt7cuZKY/AXCURncOd6DOFr4kpr4hhgO5tJ3pqp1fwhDJS\nHbOw0CC3se53M9gTrgVDnmdOCmpzlLzQeJSAcO+79QKBgQD7hjCyG2Ruj7eaI0XH\naEhrgMUgVWEwDV6VDp7Ep5B3RKuARSasMTa9G9sUV7deobGgrOx5/jNP4T5Tj4+r\nGozidEfCrIB2u7QRJkNKbcPY9tTPT/hPs160F/ueotq8sG36dZfkS6VdkxPsEssy\nGHg6TocgLRMB7zaTpOnSOQcyXQKBgQDs5eXjXeSCyx6N9d98W39VN/MT94cj0eNg\nlrl8d/IkyFxcW2WTDUy84NuMhYHxXowLKThnGcbPLFfpzHLY4bXWZBA9LJKjIuLi\nNKPfg/2sQZLZaaMGENqApmdimfV+NVZAIROJM4p4Rmjbd12vBB5J5N2zOoBam9iZ\nzS0B3i0rawKBgQCeLsZxPMjsv3W4enZn8i2ZbmKK8ycsETxqgcdX5gn0+DrjcJnh\nsRG73MjrAj9QRGBxrE8MadHbaszHwIGaGhiAUqDOza38/g9Auc+X/3AsAw/TUXfY\np/XnTS3xlnn6MPr5iPr9mJVnRBhDX45q8vipsrlIgxBxJwAr2osyqqrcAQKBgC9E\nH34h+bnu9QW2DQUu7FUAeMt/E8Od2RQofpHLDNEx+NukkLuqZ6k35BZBfQ+/oYmI\ni+xmRDiJzHCljjSftDw2ctcB0bAjAcnIXvn1x+NaogYnAZPwQOhySyZtOYIY+kCJ\nWPCDDBm7UqiXRGXrGG/97g4Ymgt6FNl7CoPY5IJJAoGAMngVNU4+Xlbf9tggq4Gz\nQvecPphmv11bpSePw0OkQfHSL0fWLz4MzRG2VFtNtjFQ5HFVm7S0ztQ35x8/ZHGW\nebHzLaZP7MKqjrNKYpz+4l6nUReiYCjoYSPjv3fW19HAVUTeITqegjkCUeN+bkKm\nmKz5maNj6x+JTnP6UAmVw3E=\n-----END PRIVATE KEY-----\n'


def _answer(ip, port, family=None):
    import socket
    family = family or socket.AF_INET
    sockaddr = (ip, port, 0, 0) if family == socket.AF_INET6 else (ip, port)
    return (family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", sockaddr)


@pytest.mark.parametrize("family,ip", [(socket.AF_INET, "8.8.8.8"), (socket.AF_INET6, "2606:4700:4700::1111")])
def test_actual_socket_consumes_validated_endpoint(monkeypatch, family, ip):
    import socket
    calls = []
    class RecordingSocket:
        def __init__(self, af, kind):
            calls.append((af, kind))
        def settimeout(self, timeout):
            calls.append(timeout)
        def connect(self, address):
            calls.append(address)
            raise OSError("instrumented stop: no external network")
        def close(self):
            calls.append("closed")
    answer = _answer(ip, 8123, family)
    lookups = []
    def resolve(host, port, **kwargs):
        lookups.append((host, port))
        # A second lookup would reveal the private rebinding destination.
        return [answer if len(lookups) == 1 else _answer("127.0.0.1", port)]
    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(socket, "socket", RecordingSocket)
    monkeypatch.setattr(socket, "create_connection", lambda *a, **kw: pytest.fail("unpinned connect"))
    with pytest.raises(ResearchError, match="instrumented stop"):
        fetch_and_extract("http://pin.example.invalid:8123", timeout=1.25)
    assert calls[0] == (family, socket.SOCK_STREAM)
    assert all(0 < timeout <= 1.25 for timeout in calls[1:-2])
    assert calls[-2:] == [answer[4], "closed"]
    assert lookups == [("pin.example.invalid", 8123)]


def test_rebinding_does_not_trigger_second_resolution(monkeypatch, local_http_server):
    import socket
    port = urllib.parse.urlsplit(local_http_server).port
    lookups = []
    def resolve(host, requested_port, **kwargs):
        lookups.append((host, requested_port))
        return [_answer("127.0.0.1", port if len(lookups) == 1 else 1)]
    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    result = fetch_and_extract(f"http://rebind.example.invalid:{port}/", allow_private_networks=True)
    assert result.title == "Local Test Page"
    assert lookups == [("rebind.example.invalid", port)]


@pytest.mark.parametrize("same_host", [False, True])
def test_redirect_hop_uses_fresh_pin(monkeypatch, same_host):
    import socket
    seen = []
    class RedirectHandler(_CannedHandler):
        def do_GET(self):
            seen.append((self.path, self.headers["Host"]))
            if self.path == "/start":
                self.send_response(302)
                host = "first.example.invalid" if same_host else "second.example.invalid"
                self.send_header("Location", f"http://{host}:{destination.server_port}/end")
                self.end_headers()
            else:
                super().do_GET()
    servers = [http.server.HTTPServer(("127.0.0.1", 0), RedirectHandler) for _ in range(2)]
    source, destination = servers
    threads = [threading.Thread(target=s.serve_forever, daemon=True) for s in servers]
    for t in threads:
        t.start()
    lookups, connections = [], []
    real_connect = research._PinnedHTTPConnection.connect
    def resolve(host, port, **kwargs):
        lookups.append((host, port))
        return [_answer("127.0.0.1", port)]
    def connect(conn):
        connections.append(conn._pin)
        real_connect(conn)
    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(research._PinnedHTTPConnection, "connect", connect)
    try:
        result = fetch_and_extract(f"http://first.example.invalid:{source.server_port}/start", allow_private_networks=True)
        assert result.status == 200
        assert len(lookups) == len(connections) == 2
        assert [p.sockaddr for p in connections] == [("127.0.0.1", s.server_port) for s in servers]
        assert [(p.hostname, p.port) for p in connections] == lookups
        assert seen[-1] == ("/end", f"{lookups[-1][0]}:{destination.server_port}")
    finally:
        for s, t in zip(servers, threads):
            s.shutdown()
            s.server_close()
            t.join(timeout=5)


@pytest.mark.parametrize("blocked", ["127.0.0.1", "::1"])
def test_mixed_public_private_answers_rejected(monkeypatch, blocked):
    import socket
    family = socket.AF_INET6 if ":" in blocked else socket.AF_INET
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **kw: [_answer("8.8.8.8", 80), _answer(blocked, 80, family)])
    monkeypatch.setattr(socket, "socket", lambda *a: pytest.fail("must validate all answers before connecting"))
    with pytest.raises(ResearchError, match="SSRF protection"):
        fetch_and_extract("http://mixed.example.invalid/")


@pytest.mark.parametrize("answers", [[], [_answer("not-an-ip", 80)], [(999, 1, 6, "", ("8.8.8.8", 80))], [_answer("8.8.8.8", 81)]])
def test_invalid_dns_answers_fail_closed(monkeypatch, answers):
    monkeypatch.setattr(research.socket, "getaddrinfo", lambda *a, **kw: answers)
    with pytest.raises(ResearchError):
        fetch_and_extract("http://invalid.example.invalid/")


def test_proxy_discovery_cannot_change_endpoint(monkeypatch, local_http_server):
    for name in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):
        monkeypatch.setenv(name, "http://proxy.example.invalid:9999")
    monkeypatch.setattr(urllib.request, "getproxies", lambda: pytest.fail("proxy discovery must be disabled"))
    connections = []
    real_connect = research._PinnedHTTPConnection.connect
    def connect(conn):
        connections.append(conn._pin.sockaddr)
        real_connect(conn)
    monkeypatch.setattr(research._PinnedHTTPConnection, "connect", connect)
    assert fetch_and_extract(local_http_server, allow_private_networks=True).status == 200
    assert connections == [("127.0.0.1", urllib.parse.urlsplit(local_http_server).port)]


@pytest.fixture
def local_tls_server(tmp_path):
    import ssl
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    cert.write_text(_TLS_CERT)
    key.write_text(_TLS_KEY)
    hosts, sni = [], []
    class TLSHandler(_CannedHandler):
        def do_GET(self):
            hosts.append(self.headers["Host"])
            super().do_GET()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    context.set_servername_callback(lambda sock, name, ctx: sni.append(name))
    server = http.server.HTTPServer(("127.0.0.1", 0), TLSHandler)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port, cert, hosts, sni
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.mark.parametrize("hostname,trusted,success", [("pinned.example.invalid", True, True), ("wrong.example.invalid", True, False), ("pinned.example.invalid", False, False)])
def test_real_tls_checks_original_hostname_and_trust(monkeypatch, local_tls_server, hostname, trusted, success):
    import ssl
    port, cert, hosts, sni = local_tls_server
    monkeypatch.setattr(research.socket, "getaddrinfo", lambda *a, **kw: [_answer("127.0.0.1", port)])
    real_context = ssl.create_default_context
    contexts = []
    def context_factory():
        context = real_context(cafile=str(cert)) if trusted else ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        contexts.append(context)
        return context
    monkeypatch.setattr(ssl, "create_default_context", context_factory)
    monkeypatch.setattr(urllib.request, "getproxies", lambda: pytest.fail("HTTPS proxy discovery"))
    url = f"https://{hostname}:{port}/"
    if success:
        assert fetch_and_extract(url, allow_private_networks=True).title == "Local Test Page"
        assert hosts == [f"{hostname}:{port}"]
    else:
        with pytest.raises(ResearchError) as error:
            fetch_and_extract(url, allow_private_networks=True)
        assert "CERTIFICATE_VERIFY_FAILED" in str(error.value)
        assert hosts == []
    assert sni == [hostname]
    assert all(c.check_hostname and c.verify_mode == ssl.CERT_REQUIRED for c in contexts)


def test_redirect_limit_still_enforced(monkeypatch):
    class LoopHandler(_CannedHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", "/loop")
            self.end_headers()
    server = http.server.HTTPServer(("127.0.0.1", 0), LoopHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with pytest.raises(ResearchError, match="redirect error"):
            fetch_and_extract(f"http://127.0.0.1:{server.server_port}/loop", allow_private_networks=True)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.mark.parametrize("address,blocked", [
    ("10.0.0.1", True),
    ("127.0.0.1", True),
    ("169.254.1.1", True),
    ("224.0.0.1", True),
    ("240.0.0.1", True),
    ("8.8.8.8", False),
    ("100.64.0.0", True),
    ("100.64.0.1", True),
    ("100.64.128.1", True),
    ("100.127.255.254", True),
    ("100.127.255.255", True),
    ("100.63.255.255", False),
    ("100.128.0.0", False),
    ("100.128.0.1", False),
    ("::ffff:100.64.0.0", True),
    ("::ffff:100.64.0.1", True),
    ("::ffff:100.64.128.1", True),
    ("::ffff:100.127.255.254", True),
    ("::ffff:100.127.255.255", True),
    ("::ffff:100.63.255.255", False),
    ("::ffff:100.128.0.0", False),
    ("::ffff:100.128.0.1", False),
    ("64:ff9b::1", True),
    ("64:ff9b::127.0.0.1", True),
    ("::ffff:127.0.0.1", True),
    ("::ffff:169.254.1.1", True),
    ("::ffff:224.0.0.1", True),
    ("::ffff:240.0.0.1", True),
])
def test_f039_address_classification_matrix(address, blocked):
    import ipaddress

    # Literal policy expectations from G0-design-F039.md, including NAT64
    # regressions and both representations of the CGNAT range boundaries.
    assert research._is_blocked_ip(ipaddress.ip_address(address)) is blocked


@pytest.mark.parametrize("address,blocked", [
    ("::ffff:100.63.255.255", False),
    ("::ffff:100.64.0.0", True),
    ("::ffff:100.64.0.1", True),
    ("::ffff:100.127.255.255", True),
    ("::ffff:100.128.0.0", False),
])
def test_f039_mapped_policy_with_python_3123_properties(monkeypatch, address, blocked):
    import ipaddress

    # 3.12.3 reports is_reserved=True and is_global=True for mapped addresses.
    # The classifier must use embedded IPv4 properties, including for CGNAT.
    original_reserved = ipaddress.IPv6Address.is_reserved
    original_global = ipaddress.IPv6Address.is_global
    monkeypatch.setattr(ipaddress.IPv6Address, "is_reserved", property(
        lambda ip: True if ip.ipv4_mapped is not None else original_reserved.fget(ip)))
    monkeypatch.setattr(ipaddress.IPv6Address, "is_global", property(
        lambda ip: True if ip.ipv4_mapped is not None else original_global.fget(ip)))
    assert research._is_blocked_ip(ipaddress.ip_address(address)) is blocked


@pytest.mark.parametrize("family,address", [
    (socket.AF_INET, "100.64.128.1"),
    (socket.AF_INET6, "::ffff:100.64.128.1"),
])
def test_f039_mixed_public_cgnat_answers_rejected_before_socket(monkeypatch, family, address):
    lookups = []

    def resolve(host, port, **kwargs):
        lookups.append((host, port))
        return [_answer("8.8.8.8", port), _answer(address, port, family)]

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(socket, "socket", lambda *a, **kw: pytest.fail(
        "must reject the entire public/CGNAT answer set before creating a socket"
    ))
    with pytest.raises(ResearchError, match="SSRF protection"):
        fetch_and_extract("http://mixed-cgnat.example.invalid/")
    assert lookups == [("mixed-cgnat.example.invalid", 80)]


@pytest.mark.parametrize("family,address", [
    (socket.AF_INET, "100.64.128.1"),
    (socket.AF_INET6, "::ffff:100.64.128.1"),
])
def test_f039_redirect_to_cgnat_refused_before_target_connection(monkeypatch, family, address):
    requests, lookups, connections = [], [], []

    class RedirectHandler(_CannedHandler):
        def do_GET(self):
            requests.append(self.path)
            self.send_response(302)
            self.send_header("Location", "http://cgnat.example.invalid/end")
            self.end_headers()

    server = http.server.HTTPServer(("127.0.0.1", 0), RedirectHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    source_endpoint = ("8.8.8.8", server.server_port)
    real_connect = socket.socket.connect

    def resolve(host, port, **kwargs):
        lookups.append((host, port))
        if host == "source.example.invalid":
            return [_answer("8.8.8.8", port)]
        assert host == "cgnat.example.invalid"
        return [_answer(address, port, family)]

    def connect(sock, endpoint):
        connections.append(endpoint)
        assert endpoint == source_endpoint, "connection attempted to CGNAT redirect target"
        # Route only the public source's transport to the hermetic server;
        # both hops still run the real SSRF policy with its default enabled.
        return real_connect(sock, ("127.0.0.1", server.server_port))

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(socket.socket, "connect", connect)
    try:
        with pytest.raises(ResearchError, match="SSRF protection"):
            fetch_and_extract(f"http://source.example.invalid:{server.server_port}/start")
        assert requests == ["/start"]
        assert lookups == [
            ("source.example.invalid", server.server_port),
            ("cgnat.example.invalid", 80),
        ]
        assert connections == [source_endpoint]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _existing_ipv6_zone() -> str:
    """Name a network interface that exists on this host.

    A hard-coded ``eth0`` is absent on hosts with predictable interface names
    (Ubuntu 24.04 on the Gate B VM names its NIC ``enp0s3``), so glibc rejected
    ``fe80::1%eth0`` and the case skipped for a reason unrelated to SSRF
    filtering. Loopback is preferred because it always exists.
    """
    try:
        names = [name for _index, name in socket.if_nameindex()]
    except (AttributeError, OSError):
        return "1"
    for preferred in ("lo", "lo0"):
        if preferred in names:
            return preferred
    return names[0] if names else "1"


@pytest.mark.parametrize("host", [
    f"fe80::1%{_existing_ipv6_zone()}", "2130706433", "0177.0.0.1", "0x7f000001",
], ids=["ipv6-zone", "decimal-ipv4", "octal-ipv4", "hex-ipv4"])
def test_ssrf_matrix_ipv6_zone_and_encoded_ipv4_host_support(host, monkeypatch):
    # Windows on this development host rejects these at resolution. That
    # does not prove SSRF filtering on the Ubuntu/glibc production target.
    try:
        answers = socket.getaddrinfo(host, 80, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        pytest.skip(
            f"host resolver rejects {host!r}: {exc}; resolved-address SSRF "
            "coverage remains unverified here; rerun on Ubuntu/glibc"
        )
    assert answers, "resolver returned no addresses"
    monkeypatch.setattr(socket, "socket", lambda *a, **kw: pytest.fail(
        "SSRF target must be rejected before creating a socket"
    ))
    authority = f"[{host}]" if ":" in host else host
    with pytest.raises(ResearchError, match="SSRF protection"):
        fetch_and_extract(f"http://{authority}/")
