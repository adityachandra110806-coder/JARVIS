import http.server
import threading
import urllib.request

import pytest

from capabilities import research
from capabilities.research import ResearchError, fetch_and_extract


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


def test_link_local_target_refused_by_default():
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
