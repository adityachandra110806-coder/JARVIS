"""A3 (fable squad 2026-10-18) -- capabilities/research.py SSRF policy at
unit level: URL-authority parsing (userinfo / fragment confusion, ports,
IPv6 literals), the full address-classification predicate beyond the F-039
matrix, the redirect handler and the connection-pin binding. No network: DNS
is replaced with a fake and no socket is ever created.

PROPOSAL tests: new file only; no product code changed. Complements
capabilities/tests/test_research.py.
"""
import ipaddress
import socket
import urllib.request

import pytest

from capabilities import research
from capabilities.research import ResearchError


def _answer(ip, port):
    if ":" in ip:
        return (socket.AF_INET6, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, port, 0, 0))
    return (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, port))


@pytest.fixture
def fake_dns(monkeypatch):
    """Resolve every host literally (an IP literal resolves to itself);
    record lookups; forbid sockets. `lookups.bounded` records the budget each
    bounded (fetch-path) lookup received."""

    class Lookups(list):
        pass

    lookups = Lookups()
    lookups.bounded = []

    def resolve(host, port, **kwargs):
        lookups.append((host, port))
        try:
            ipaddress.ip_address(host)
        except ValueError:
            return [_answer("93.184.216.34", port)]  # any public answer
        return [_answer(host, port)]

    monkeypatch.setattr(research.socket, "getaddrinfo", resolve)
    # Resolve synchronously in the calling thread: no resolver worker, no real
    # deadline wait and no process-wide resolver-cap state, so a slow host
    # cannot turn a policy rejection into a timeout and no worker can outlive
    # this fixture. The bounded resolver itself is covered by
    # tests/test_f113_deadline.py.
    def bounded(host, port, budget):
        lookups.bounded.append(budget)
        return resolve(host, port, type=socket.SOCK_STREAM)

    monkeypatch.setattr(research, "_bounded_getaddrinfo", bounded)
    # Fixed monotonic clock: the fetch deadline can never expire mid-test, so
    # a paused process cannot turn the expected policy rejection into a timeout.
    monkeypatch.setattr(research, "_monotonic", lambda: 1000.0)
    monkeypatch.setattr(research.socket, "socket",
                        lambda *a, **k: pytest.fail("no socket may be created"))
    return lookups


# ------------------------------------------------------ URL authority parsing


@pytest.mark.parametrize("url,expected", [
    ("http://h.example/", ("http", "h.example", 80)),
    ("https://h.example/", ("https", "h.example", 443)),
    ("http://h.example:8080/x", ("http", "h.example", 8080)),
    ("https://H.EXAMPLE/", ("https", "h.example", 443)),
    ("http://[::1]:81/", ("http", "::1", 81)),
    ("http://8.8.8.8@127.0.0.1/", ("http", "127.0.0.1", 80)),
    ("http://user:pw@10.0.0.1:9/", ("http", "10.0.0.1", 9)),
    ("http://127.0.0.1#@8.8.8.8/", ("http", "127.0.0.1", 80)),
    ("http://127.0.0.1?@8.8.8.8/", ("http", "127.0.0.1", 80)),
])
def test_request_destination_uses_the_real_authority_host(url, expected):
    assert research._request_destination(url) == expected


@pytest.mark.parametrize("url", [
    "http://h.example:99999/",
    "http://h.example:-1/",
    "http://h.example:abc/",
    "http:///no-host",
    "ftp://h.example/",
    "http://[::1/",
])
def test_request_destination_malformed_is_researcherror(url):
    with pytest.raises(ResearchError):
        research._request_destination(url)


@pytest.mark.parametrize("url,resolved_host", [
    ("http://8.8.8.8@127.0.0.1/", "127.0.0.1"),
    ("http://8.8.8.8:80@10.1.2.3/", "10.1.2.3"),
    ("http://169.254.169.254#@8.8.8.8/", "169.254.169.254"),
    ("http://[::1]/", "::1"),
    ("http://[::ffff:127.0.0.1]/", "::ffff:127.0.0.1"),
])
def test_userinfo_and_fragment_confusion_cannot_launder_a_private_target(fake_dns, url, resolved_host):
    with pytest.raises(ResearchError, match="SSRF protection"):
        research.fetch_and_extract(url)
    assert fake_dns == [(resolved_host, 80)]
    # The fetch path used the bounded resolver with a real budget object.
    assert len(fake_dns.bounded) == 1 and fake_dns.bounded[0] is not None


def test_opt_out_returns_the_pin_for_the_resolved_answer(fake_dns):
    pin = research._check_url_is_not_ssrf_target("http://127.0.0.1:8123/", True)
    assert (pin.scheme, pin.hostname, pin.port, pin.family, pin.sockaddr) == (
        "http", "127.0.0.1", 8123, socket.AF_INET, ("127.0.0.1", 8123))


@pytest.mark.parametrize("url", ["HTTP://8.8.8.8/", " http://8.8.8.8/", "file:///etc/passwd"])
def test_fetch_requires_lowercase_http_prefix(fake_dns, url):
    with pytest.raises(ResearchError, match="non-http"):
        research.fetch_and_extract(url)
    assert fake_dns == []


# ------------------------------------------------ address classification


@pytest.mark.parametrize("address", [
    "0.0.0.0", "255.255.255.255", "192.0.2.1", "198.18.0.1", "203.0.113.9",
    "192.168.1.1", "172.16.0.1", "172.31.255.255",
    "::", "::1", "fc00::1", "fd12:3456::1", "fe80::1", "ff02::1", "ff0e::1",
    "2001:db8::1", "100::1", "::ffff:0:0",
    "::127.0.0.1",       # IPv4-compatible (deprecated) form of loopback
    "2002:7f00:1::1",    # 6to4 embedding 127.0.0.1
    "2001:0:7f00:1::",   # Teredo
], ids=lambda a: a)
def test_non_global_addresses_are_blocked(address):
    assert research._is_blocked_ip(ipaddress.ip_address(address)) is True


@pytest.mark.parametrize("address", [
    "8.8.8.8", "1.1.1.1", "172.32.0.1", "2606:4700:4700::1111", "::ffff:8.8.8.8",
], ids=lambda a: a)
def test_public_addresses_are_allowed(address):
    assert research._is_blocked_ip(ipaddress.ip_address(address)) is False


@pytest.mark.xfail(strict=True, reason=(
    "A3-FC-5 (recorded under F-040, which Council closed with no blocklist "
    "change; this pin is not a policy decision): deprecated IPv6 site-local "
    "fec0::/10 (RFC 3879) reports is_global=True / is_private=False on "
    "Python 3.12.10, so _is_blocked_ip() lets fec0::1 through. It XPASSes if "
    "fec0::1 becomes blocked, by a separately decided policy change or by a "
    "change in Python's address classification"))
def test_deprecated_site_local_ipv6_is_blocked():
    assert research._is_blocked_ip(ipaddress.ip_address("fec0::1")) is True


# ------------------------------------------------- redirect handler / pins


def _req(url):
    return urllib.request.Request(url)


@pytest.mark.parametrize("newurl", ["file:///etc/passwd", "ftp://8.8.8.8/x",
                                    "gopher://8.8.8.8/", "//8.8.8.8/x"])
def test_redirect_to_non_http_scheme_is_refused_before_dns(fake_dns, newurl):
    handler = research._SSRFSafeRedirectHandler(allow_private_networks=True)
    with pytest.raises(ResearchError, match="non-http"):
        handler.redirect_request(_req("http://8.8.8.8/"), None, 302, "Found", {}, newurl)
    assert fake_dns == []


def test_redirect_to_private_target_is_refused_even_from_public_source(fake_dns):
    handler = research._SSRFSafeRedirectHandler(allow_private_networks=False)
    with pytest.raises(ResearchError, match="SSRF protection"):
        handler.redirect_request(_req("http://8.8.8.8/"), None, 302, "Found", {},
                                 "http://169.254.169.254/latest/meta-data/")
    assert fake_dns == [("169.254.169.254", 80)]


def test_redirect_attaches_a_fresh_pin_for_the_new_host(fake_dns):
    handler = research._SSRFSafeRedirectHandler(allow_private_networks=False)
    old = _req("http://8.8.8.8/")
    old._fetch_budget = None
    new = handler.redirect_request(old, None, 302, "Found", {}, "http://1.1.1.1:8080/next")
    assert new is not None
    assert (new._connection_pin.hostname, new._connection_pin.port) == ("1.1.1.1", 8080)
    assert research._pin_for_request(new) is new._connection_pin


def test_pin_for_request_refuses_missing_pin():
    with pytest.raises(ResearchError, match="connection pin"):
        research._pin_for_request(_req("http://8.8.8.8/"))


@pytest.mark.parametrize("url", ["http://1.1.1.1/", "http://8.8.8.8:81/", "https://8.8.8.8/"])
def test_pin_for_request_refuses_a_pin_for_a_different_destination(url):
    req = _req(url)
    req._connection_pin = research._ConnectionPin(
        "http", "8.8.8.8", 80, socket.AF_INET, ("8.8.8.8", 80))
    with pytest.raises(ResearchError, match="mismatched connection pin"):
        research._pin_for_request(req)


def test_pin_for_request_refuses_a_proxied_request():
    req = _req("http://8.8.8.8/")
    req._connection_pin = research._ConnectionPin(
        "http", "8.8.8.8", 80, socket.AF_INET, ("8.8.8.8", 80))
    req.set_proxy("proxy.example.invalid:3128", "http")
    with pytest.raises(ResearchError, match="connection pin"):
        research._pin_for_request(req)


# ------------------------------------------------------ text extraction


def test_extractor_drops_script_and_style_and_keeps_title_separate():
    p = research._TextExtractor()
    p.feed("<html><head><title> T1 </title><style>x{}</style></head>"
           "<body>a<script>evil()</script> b <p>c</p></body></html>")
    assert p.title == " T1 "
    assert p.text == "a b c"
