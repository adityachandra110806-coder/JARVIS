"""Internet research — Capability #6 MMI.

Real HTTP retrieval over the real network (stdlib `urllib.request` only —
no new dependency needed for this one). Per the campaign directive's
security boundary: all retrieved content is treated as UNTRUSTED DATA only
— extracted and returned as plain text, never executed, never eval'd,
never fed anywhere that would let a fetched page's content be interpreted
as instructions. This module does not talk to any planner/LLM; it exists
to prove genuine external retrieval works and to give a real, safe primitive
a future planner-facing tool could call.

F-C6-2 SSRF protection (RESOLVED, 2026-08-23, TRUTH-FIRST CERTIFICATION
CAMPAIGN): `fetch_and_extract()` now resolves the URL's hostname and
refuses to connect if any resolved address is private/loopback/link-local/
reserved/multicast/unspecified (`_check_url_is_not_ssrf_target`, via
`ipaddress`'s own `is_private`/`is_loopback`/etc. classifiers — not a
hand-maintained CIDR list). The SAME check re-runs on every HTTP redirect
hop (`_SSRFSafeRedirectHandler`) so a public URL that redirects to an
internal address is refused mid-fetch, not just at the start. Default is
deny; `allow_private_networks=True` is the explicit, named opt-out this
module's own hermetic tests use to reach their local test servers — the
opt-out is a real parameter with a real caller (tests), not a bypass that
exists for no reason.

F-009 connection pinning: each request and redirect resolves once, validates
all answers, and connects directly to one validated numeric socket address.
IPv4 and IPv6 are supported; HTTPS verifies the original hostname and chain.
Automatic proxies are disabled for this path. Known availability limitation:
only the first validated address is attempted; multi-address fallback is
not implemented.
"""

from __future__ import annotations

import http.client
import ipaddress
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser

_READ_CHUNK_BYTES = 65536
_DEFAULT_MAX_RESPONSE_BYTES = 10_000_000  # 10 MB
_monotonic = time.monotonic
_RESOLVER_WORKER_CAP = 8
_resolver_lock = threading.Lock()


class _ResolverSlot:
    def __init__(self):
        self.started = threading.Event()
        self.failed = threading.Event()
        self.abandoned = threading.Event()


# A reservation stays counted until start fails or the started worker exits.
_resolver_workers = {}  # thread -> _ResolverSlot
_resolver_cap_refusals = 0


def _reap_resolvers_locked():
    for worker, slot in tuple(_resolver_workers.items()):
        if slot.failed.is_set() or (slot.started.is_set() and not worker.is_alive()):
            del _resolver_workers[worker]


def resolver_worker_counts() -> dict[str, int]:
    """Process-wide bounded counts; return no URL, hostname, or address."""
    with _resolver_lock:
        _reap_resolvers_locked()
        return {"live": sum(worker.is_alive() for worker in _resolver_workers),
                "abandoned_live": sum(slot.abandoned.is_set() and worker.is_alive()
                                      for worker, slot in _resolver_workers.items()),
                "cap_refusals": _resolver_cap_refusals}


def _wait_for_resolution(done, remaining):
    return done.wait(remaining)


def _bounded_getaddrinfo(host, port, budget):
    global _resolver_cap_refusals
    budget.check()
    done = threading.Event()
    result = []

    def resolve():
        try:
            try:
                result.append((True, socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)))
            except BaseException as exc:
                result.append((False, exc))
        finally:
            done.set()

    worker = threading.Thread(target=resolve, daemon=True, name="research-resolver")
    remaining = budget.deadline - _monotonic()
    if remaining <= 0 or not _resolver_lock.acquire(timeout=remaining):
        raise ResearchError("DNS resolution exceeded total timeout")
    try:
        budget.check()
        _reap_resolvers_locked()
        if len(_resolver_workers) >= _RESOLVER_WORKER_CAP:
            _resolver_cap_refusals = min(_resolver_cap_refusals + 1, 2**31 - 1)
            raise ResearchError("resolver worker capacity exhausted")
        slot = _ResolverSlot()
        _resolver_workers[worker] = slot  # Reserve atomically with the cap check.
    finally:
        _resolver_lock.release()
    try:
        budget.check()
    except BaseException:
        slot.failed.set()
        raise
    try:
        worker.start()
    except BaseException as exc:
        if worker.is_alive():
            slot.started.set()
            slot.abandoned.set()
        else:
            slot.failed.set()
        raise ResearchError("DNS resolver worker failed to start") from exc
    slot.started.set()
    remaining = budget.deadline - _monotonic()
    if remaining <= 0 or not _resolver_lock.acquire(timeout=remaining):
        slot.abandoned.set()
        raise ResearchError("DNS resolution exceeded total timeout")
    try:
        budget.check()
    except ResearchError:
        slot.abandoned.set()
        raise
    finally:
        _resolver_lock.release()
    if not _wait_for_resolution(done, max(0.0, budget.deadline - _monotonic())):
        slot.abandoned.set()
        raise ResearchError("DNS resolution exceeded total timeout")
    try:
        budget.check()  # A completed but late answer is never validated or pinned.
    except ResearchError:
        slot.abandoned.set()
        raise
    ok, value = result[0]
    if not ok:
        if isinstance(value, OSError):
            raise ResearchError(f"DNS resolution failed for host {host!r}: {value}") from value
        raise value
    return value


class ResearchError(RuntimeError):
    pass


# JV-SEC-1607: the address classes this guard denies, written out (IANA special-purpose
# registries), so they do not depend on the interpreter's ipaddress tables. Every listed
# network was verified fully denied by the predicate below on Python 3.12.10 before this list
# existed, except fec0::/10 and 3fff::/20 (ruled additions). 192.0.0.9 and 192.0.0.10
# (globally reachable anycast) and 192.88.99.0/24 (F-040's documented limitation, closed by the
# Council with no blocklist change) are deliberately left out.
_DENY_NETWORKS = {
    4: tuple(ipaddress.ip_network(n) for n in (
        "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16",
        "172.16.0.0/12", "192.0.2.0/24", "192.168.0.0/16", "198.18.0.0/15",
        "198.51.100.0/24", "203.0.113.0/24", "224.0.0.0/4", "240.0.0.0/4",
        "192.0.0.8/32", "192.0.0.11/32"))
    + tuple(ipaddress.ip_network("192.0.0.0/24").address_exclude(
        ipaddress.ip_network("192.0.0.8/30"))),
    6: tuple(ipaddress.ip_network(n) for n in (
        "::/96",             # unspecified, loopback and the deprecated IPv4-compatible form
        "64:ff9b::/96", "64:ff9b:1::/48",   # NAT64 translation prefixes
        "100::/64",          # discard-only
        "2001::/32",         # Teredo
        "2001:2::/48",       # benchmarking
        "2001:10::/28",      # deprecated ORCHID
        "2001:db8::/32",     # documentation
        "2002::/16",         # 6to4
        "3fff::/20",         # documentation (RFC 9637)
        "5f00::/16",         # SRv6 SIDs
        "fc00::/7",          # unique local
        "fe80::/10",         # link-local
        "fec0::/10",         # deprecated site-local (RFC 3879)
        "ff00::/8")),        # multicast
}


def _is_blocked_ip(ip: "ipaddress._BaseAddress") -> bool:
    # Classify IPv4-mapped IPv6 by its embedded IPv4 address on every runtime.
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    # F-040 documented limitation: on the investigated Python runtimes only
    # (3.12.10 on this dev machine; 3.12.3-1ubuntu0.15 in a real Ubuntu 24.04
    # WSL environment), every address in 192.88.99.0/24 was verified to report
    # ipaddress.is_global=True and this predicate returns False (not blocked).
    # IANA explicitly declares Globally Reachable=False for 192.88.99.2/32
    # (RFC 6751, "6a44-relay anycast address"); Python's classification on
    # those runtimes does not reflect that declaration. The parent
    # 192.88.99.0/24 registry row leaves its extended fields, including
    # Globally Reachable, blank/unpopulated: no declared value, not False.
    # This finding establishes only Python classification and this predicate's
    # behavior; actual deployment network topology and routing were not
    # verified, so it establishes neither routability nor exposure or its absence.
    # See campaigns/T2-remediation/G0-design-F040.md for the full investigation
    # and Section 4 for reassessment triggers for this documented limitation.
    # JV-SEC-1607: the explicit list first; the ipaddress predicates stay as a second net (OR),
    # so no previously denied address becomes allowed.
    if any(ip in net for net in _DENY_NETWORKS[ip.version]):
        return True
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
        or not ip.is_global
    )


@dataclass(frozen=True)
class _ConnectionPin:
    scheme: str
    hostname: str
    port: int
    family: int
    sockaddr: tuple


def _request_destination(url: str) -> tuple[str, str, int]:
    try:
        parsed = urllib.parse.urlsplit(url)
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise ResearchError(f"invalid URL {url!r}: {exc}") from exc
    if parsed.scheme not in ("http", "https") or not host:
        raise ResearchError(f"cannot determine http(s) host for {url!r}")
    return parsed.scheme, host, port if port is not None else (443 if parsed.scheme == "https" else 80)


def _check_url_is_not_ssrf_target(url: str, allow_private_networks: bool,
                                  budget=None) -> _ConnectionPin:
    scheme, host, port = _request_destination(url)
    if budget is not None:
        budget.check()
    try:
        addrinfos = (_bounded_getaddrinfo(host, port, budget) if budget is not None
                     else socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
    except OSError as exc:
        raise ResearchError(f"DNS resolution failed for host {host!r}: {exc}") from exc
    if not addrinfos:
        raise ResearchError(f"DNS resolution returned no addresses for host {host!r}")
    validated = []
    for answer in addrinfos:
        sockaddr = None
        try:
            family, socktype, proto, _canonname, sockaddr = answer
            ip = ipaddress.ip_address(sockaddr[0])
            if (family not in (socket.AF_INET, socket.AF_INET6)
                    or socktype != socket.SOCK_STREAM
                    or proto not in (0, socket.IPPROTO_TCP)
                    or ip.version != (4 if family == socket.AF_INET else 6)
                    or not isinstance(sockaddr, tuple)
                    or len(sockaddr) != (2 if family == socket.AF_INET else 4)
                    or sockaddr[1] != port
                    or (family == socket.AF_INET6 and (
                        not isinstance(sockaddr[2], int) or not 0 <= sockaddr[2] <= 0xfffff
                        or not isinstance(sockaddr[3], int) or not 0 <= sockaddr[3] <= 0xffffffff))):
                raise ValueError("unsupported or inconsistent socket address")
        except (ValueError, TypeError, IndexError) as exc:
            raise ResearchError(f"invalid DNS address for host {host!r}: {sockaddr!r}") from exc
        if not allow_private_networks and _is_blocked_ip(ip):
            raise ResearchError(
                f"refusing to fetch {url!r}: host {host!r} resolves to "
                f"{ip} (private/loopback/link-local/reserved/multicast — "
                f"SSRF protection). Pass allow_private_networks=True to "
                f"override for a known-trusted internal target."
            )
        validated.append(_ConnectionPin(scheme, host, port, family, sockaddr))
    # Selection happens only AFTER the entire answer set has passed policy.
    if budget is not None:
        budget.check()
    return validated[0]


class _FetchBudget:
    """Interrupt socket I/O at one deadline across headers, body and redirects."""
    def __init__(self, deadline):
        self.deadline = deadline
        self._sockets = []
        self._lock = threading.Lock()
        self._timer = None

    def remaining(self):
        self.check()
        return max(0.001, self.deadline - _monotonic())

    def __enter__(self):
        self.check()
        self._timer = threading.Timer(self.remaining(), self._expire)
        self._timer.daemon = True
        self._timer.start()
        return self

    def __exit__(self, *exc):
        if self._timer is not None:
            self._timer.cancel()

    def check(self):
        if _monotonic() >= self.deadline:
            raise ResearchError("fetch exceeded total timeout")

    def watch(self, sock):
        with self._lock:
            self.check()
            self._sockets.append(sock)
            sock.settimeout(self.remaining())

    def _expire(self):
        with self._lock:
            for sock in self._sockets:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host, *, pin: _ConnectionPin, budget=None, **kwargs):
        super().__init__(host, **kwargs)
        self._pin = pin
        self._budget = budget

    def connect(self):
        if self._tunnel_host:
            raise ResearchError("proxies are unsupported by the pinned connection path")
        sock = socket.socket(self._pin.family, socket.SOCK_STREAM)
        try:
            sock.settimeout(self.timeout)
            if self._budget is not None:
                self._budget.watch(sock)
            sock.connect(self._pin.sockaddr)
        except BaseException:
            sock.close()
            raise
        self.sock = sock


class _PinnedHTTPSConnection(_PinnedHTTPConnection):
    default_port = 443

    def connect(self):
        context = ssl.create_default_context()
        if not context.check_hostname or context.verify_mode != ssl.CERT_REQUIRED:
            raise ResearchError("pinned HTTPS requires certificate and hostname verification")
        super().connect()
        try:
            self.sock = context.wrap_socket(
                self.sock, server_hostname=self._pin.hostname, do_handshake_on_connect=False,
            )
            if self._budget is not None:
                self._budget.watch(self.sock)
            self.sock.do_handshake()
        except BaseException:
            self.close()
            raise


def _pin_for_request(req) -> _ConnectionPin:
    pin = getattr(req, "_connection_pin", None)
    if (not isinstance(pin, _ConnectionPin)
            or (pin.scheme, pin.hostname, pin.port) != _request_destination(req.full_url)
            or req.has_proxy() or req._tunnel_host):
        raise ResearchError("missing or mismatched connection pin (proxies unsupported)")
    return pin


class _PinnedHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_PinnedHTTPConnection, req, pin=_pin_for_request(req),
                            budget=getattr(req, "_fetch_budget", None))


class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_PinnedHTTPSConnection, req, pin=_pin_for_request(req),
                            budget=getattr(req, "_fetch_budget", None))


class _SSRFSafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Re-runs the same SSRF check on every redirect hop. Without this, a
    URL that passes the initial check could redirect to an internal
    address and `urllib`'s default redirect handling would follow it with
    no re-validation at all."""

    def __init__(self, allow_private_networks: bool, destination_check=None) -> None:
        self._allow_private_networks = allow_private_networks
        self._destination_check = destination_check

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        budget = getattr(req, "_fetch_budget", None)
        if budget is not None:
            budget.check()
        if not newurl.startswith(("http://", "https://")):
            raise ResearchError(f"refusing redirect to non-http(s) url: {newurl!r}")
        if self._destination_check is not None:
            # JV-SEC-501: caller policy (host allowlist, URL cap) runs on every redirect hop
            # BEFORE the DNS lookup and before any connection to the new destination.
            self._destination_check(newurl)
        pin = _check_url_is_not_ssrf_target(newurl, self._allow_private_networks, budget)
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is not None:
            redirected._connection_pin = pin
            redirected._fetch_budget = budget
            if budget is not None:
                budget.check()
        return redirected


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.title = ""
        self._in_title = False
        self._in_script_or_style = False
        self._text_parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        if tag in ("script", "style"):
            self._in_script_or_style = True

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in ("script", "style"):
            self._in_script_or_style = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._in_script_or_style:
            stripped = data.strip()
            if stripped:
                self._text_parts.append(stripped)

    @property
    def text(self) -> str:
        return " ".join(self._text_parts)


@dataclass
class FetchResult:
    url: str
    status: int
    title: str
    text_excerpt: str
    byte_count: int


def fetch_and_extract(
    url: str,
    timeout: float = 10.0,
    max_excerpt: int = 2000,
    max_response_bytes: int = _DEFAULT_MAX_RESPONSE_BYTES,
    allow_private_networks: bool = False,
    destination_check=None,
) -> FetchResult:
    """Task E (C6-RESEARCH-1.0.md dimensions 6/7 — Recovery and Replay/
    duplicate semantics): explicit design decision, documentation only, no
    new retry/dedup mechanism added here.

    Recovery (dimension 6): this function is stateless and single-shot by
    design. `raw`/`chunks` are only ever assembled into the returned
    `FetchResult` after the full response body has been read to completion
    — any error along the way (size cap, wall-clock timeout, `URLError`,
    socket `TimeoutError`) raises `ResearchError` and returns nothing.
    There is no partial-content salvage and no internal resumption of a
    truncated download: a caller either gets a complete result or an
    exception, never a partial one. This mirrors `write_file`'s atomic-
    replace contract (Task D) in spirit — no observable half-done state —
    but by construction (nothing is persisted until the end), not by an
    explicit temp-file/rename mechanism, since there is nothing on disk to
    protect.

    Replay/duplicate semantics (dimension 7): calling this function twice
    with the same `url` always re-fetches; there is no request cache,
    dedup, or idempotency key at this layer. Deduplication across a crash/
    resume boundary is NOT this module's job — it belongs one layer up, in
    `core.idempotency.IdempotencyLedger`, keyed on
    `(mission_id, step_id, payload_hash)`. This function's contribution to
    that contract is a factual claim about safety, not a mechanism: an
    ordinary `HTTP GET` is naturally repeatable from the caller's
    perspective (this module has no memory between calls, so nothing here
    can be corrupted or duplicated by a retry). `capabilities/
    demo_harness.py`'s `web_fetch` steps declare `side_effect_free: True`
    on this basis, which is what lets `IdempotencyLedger.resume_action()`
    return RUN (safe to retry) rather than VERIFY_FIRST/ESCALATE for an
    interrupted fetch.

    That claim has a real, named limit: it holds only insofar as the
    target URL's server actually treats GET as read-only, which this
    module has no way to verify — a URL whose GET handler has side effects
    server-side (a tracking pixel, a rate-limited endpoint, a
    misdesigned "GET that mutates" API) would NOT be safe to silently
    retry, despite matching this function's own read-only contract on the
    client side. A caller declaring `side_effect_free: True` for a
    `web_fetch` step is asserting that fact about the SPECIFIC target URL,
    not something this function proves for them.
    """
    started = _monotonic()
    if not isinstance(url, str):
        # Landed from a real, directly-reproduced gap found while extending
        # this campaign's mutation-testing coverage: a non-str url (e.g.
        # None) let a raw AttributeError ("'NoneType' object has no
        # attribute 'startswith'") leak instead of this module's own
        # ResearchError contract.
        raise ResearchError(f"url must be a str, got {type(url).__name__}")
    if not url.startswith(("http://", "https://")):
        raise ResearchError(f"refusing non-http(s) url: {url!r}")
    if destination_check is not None:
        # JV-SEC-501: optional caller policy, called with the initial URL here and with every
        # redirect target (see _SSRFSafeRedirectHandler) before DNS and before connecting. It
        # refuses by raising; it can only ADD a refusal: the SSRF checks below always run.
        destination_check(url)
    import math
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
        # Landed from a real, directly-reproduced gap found while extending
        # this campaign's mutation-testing coverage: a negative timeout let
        # a raw ValueError ("Timeout value out of range") leak from
        # urllib's own socket-timeout validation instead of ResearchError.
        # (timeout=0 happened to already be caught by the existing
        # URLError handler via a different code path — this check closes
        # the negative-timeout case specifically, and makes both explicit.)
        raise ResearchError(f"timeout must be a positive number, got {timeout!r}")
    budget = _FetchBudget(started + timeout)
    budget.check()
    pin = _check_url_is_not_ssrf_target(url, allow_private_networks, budget)
    budget.check()
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _PinnedHTTPHandler(),
        _PinnedHTTPSHandler(),
        _SSRFSafeRedirectHandler(allow_private_networks, destination_check),
    )
    budget.check()
    req = urllib.request.Request(url, headers={"User-Agent": "jarvis-research-mmi/0.1"})
    req._connection_pin = pin
    req._fetch_budget = budget
    budget.check()
    # `timeout=` passed to urlopen only bounds each individual blocking
    # socket operation, not the total wall-clock time of resp.read() — a
    # slow/malicious server can drip small chunks, each comfortably inside
    # the per-read timeout, and hold the fetch open far longer than the
    # caller's declared budget (real, reproduced finding:
    # FABLE_REVIEW_SESSION_2026-08-22.md Area 3 — a 1.0s timeout took 3.6s
    # against a real slow-drip local server). Reading in bounded chunks
    # with an explicit wall-clock deadline closes that gap.
    try:
        with budget, opener.open(req, timeout=budget.remaining()) as resp:
            budget.check()
            status = resp.status
            chunks = []
            total_bytes = 0
            while True:
                budget.check()
                # read1(), unlike read(), returns as soon as any data is
                # available from a single underlying recv — plain read(n)
                # keeps blocking internally until n bytes accumulate or the
                # connection closes, which is exactly what let a slow-drip
                # server hold the fetch open past its declared timeout
                # (confirmed by direct measurement: read(65536) against this
                # exact drip pattern did not return until connection close,
                # ~4s, regardless of the 1s timeout).
                chunk = resp.read1(_READ_CHUNK_BYTES)
                budget.check()
                if not chunk:
                    break
                chunks.append(chunk)
                total_bytes += len(chunk)
                if total_bytes > max_response_bytes:
                    # Real, reproduced finding (independent Council
                    # architectural review, COUNCIL_REVIEW_2026-08-22.md):
                    # this module had no response-size cap at all — an
                    # 83.9 MB response was pulled in under a second, well
                    # inside a normal timeout budget. A large/malicious
                    # response could exhaust memory regardless of how fast
                    # it arrives.
                    raise ResearchError(
                        f"response for {url!r} exceeded max_response_bytes="
                        f"{max_response_bytes} — aborting fetch"
                    )
                budget.check()
            raw = b"".join(chunks)
    except urllib.error.URLError as exc:
        raise ResearchError(f"fetch failed for {url!r}: {exc}") from exc
    except TimeoutError as exc:
        # Landed from FABLE_REVIEW_SESSION_2026-08-22.md's follow-up
        # verification of the slow-drip fix (a newly-discovered adjacent
        # gap, real and reproduced): a server that sends headers then hangs
        # completely (zero body bytes) makes resp.read1() raise a raw
        # socket TimeoutError once the per-op timeout elapses — this is not
        # a urllib.error.URLError, so it was leaking past the wrapper above
        # instead of honoring this module's ResearchError contract.
        raise ResearchError(f"fetch timed out for {url!r}: {exc}") from exc
    except (OSError, http.client.HTTPException) as exc:
        raise ResearchError(f"fetch failed for {url!r}: {exc}") from exc

    budget.check()
    html = raw.decode("utf-8", errors="replace")
    budget.check()
    parser = _TextExtractor()
    parser.feed(html)
    budget.check()
    text = re.sub(r"\s+", " ", parser.text).strip()
    budget.check()
    return FetchResult(
        url=url,
        status=status,
        title=parser.title.strip(),
        text_excerpt=text[:max_excerpt],
        byte_count=len(raw),
    )
