"""
SUPERSEDED (2026-12-15, JV-MNT-1008). This script is retired as an executable repro.
It is kept only as a record of the F-009 reproduction of 2026-09. It is stale against
the current capabilities/research.py, and running it unchanged could attempt a real
outbound connection (see the note about 8.8.8.8 below). Direct invocation now exits
with status 2 before any import of the research module, any socket use or any worker
thread, with or without --live. The regression tests for F-009 are the evidence now.
The original text follows unchanged.

Tranche 2 / F-009 fresh reproduction: DNS-rebinding TOCTOU against
capabilities.research.fetch_and_extract, run against the CURRENT canonical
tree (not a throwaway script from a prior session -- this one is committed
so the evidence is independently re-runnable).

Technique (matches capabilities/research.py's own docstring at lines 25-35,
which already discloses this exact residual gap): _check_url_is_not_ssrf_target
resolves the hostname once via socket.getaddrinfo() and rejects it if any
answer is private/loopback/etc. urllib.request then resolves the SAME
hostname AGAIN internally at TCP-connect time. If the two resolutions can be
made to disagree -- public at check time, private at connect time -- the
check is bypassed and fetch_and_extract() connects to the private target.

This script forces exactly that disagreement by monkeypatching
socket.getaddrinfo with a call-counting wrapper: the first call (the SSRF
pre-check) returns a public IP; every subsequent call (urllib's own
connect-time resolution) returns 127.0.0.1, where a real local HTTP server
is listening and serving content that identifies itself unambiguously.

Council review, 2026-09-10 (campaigns/T2-remediation/G0-design.md's
implementation-authorization ruling), found three rigor gaps in the first
version of this script, all fixed here:
  1. Success predicate accepted the marker OR status==200 -- a 200 alone
     doesn't prove the marker server was reached. Now requires BOTH the
     exact status and the exact marker.
  2. Automatic proxy discovery was left enabled -- an environment/system
     proxy could cause the "private" connection to go somewhere other than
     the intended loopback server, or the "public" pre-check lookup to be
     satisfied via a proxy instead of direct DNS. Now explicitly disabled
     for the duration of this script (urllib.request.getproxies patched to
     return {}), and restored in the same unconditional cleanup as
     socket.getaddrinfo.
  3. Cleanup (server shutdown/close, thread join, monkeypatch restore) was
     scattered across multiple return branches. Now centralized in a single
     try/finally so a failure partway through can't leak a live server
     thread or a permanently-patched socket.getaddrinfo.

Council also noted: this script is bounded to demonstrating the CURRENTLY
VULNERABLE baseline. If capabilities/research.py is ever fixed (connection
pinning, per the G0 design), re-running this UNCHANGED script would attempt
a real network connection to the public IP used as the resolve-time answer
(8.8.8.8) rather than cleanly failing -- that is expected and out of scope
to prevent here (fetch_and_extract's own timeout parameter bounds how long
that can hang). A SEPARATE regression test, to be added during
implementation, must verify the selected connection endpoint via mocking
rather than a real network attempt -- see G0-design.md.

Usage: python campaigns/T2-remediation/repro_dns_rebinding.py
Exit code 0 + "TOCTOU GAP CONFIRMED" printed = vulnerability reproduced.
Exit code 1 = vulnerability NOT reproduced (would mean F-009 is stale/fixed
-- investigate before believing this, it hasn't been fixed as of this
tranche's own G0 design).
"""

from __future__ import annotations

import sys as _sys

_SUPERSEDED = (
    "repro_dns_rebinding.py is SUPERSEDED and retired (JV-MNT-1008): it does not run. "
    "No network connection, server or worker thread was started. --live does not re-enable it."
)


def _refuse_superseded() -> "None":
    print(_SUPERSEDED, file=_sys.stderr)
    raise SystemExit(2)


if __name__ == "__main__":
    _refuse_superseded()

import http.server
import socket
import sys
import threading
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from capabilities.research import ResearchError, fetch_and_extract  # noqa: E402

_PRIVATE_TARGET_MARKER = b"THIS-IS-THE-PRIVATE-INTERNAL-TARGET-F-009-REPRO"


class _MarkerHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(_PRIVATE_TARGET_MARKER)

    def log_message(self, *args):
        pass  # keep test output clean


def main() -> int:
    _refuse_superseded()  # retired: nothing below runs
    server = http.server.HTTPServer(("127.0.0.1", 0), _MarkerHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    real_getaddrinfo = socket.getaddrinfo
    real_getproxies = urllib.request.getproxies
    call_count = {"n": 0}
    target_host = "f009-repro.example.invalid"

    def rigged_getaddrinfo(host, *args, **kwargs):
        if host != target_host:
            return real_getaddrinfo(host, *args, **kwargs)
        call_count["n"] += 1
        if call_count["n"] == 1:
            # SSRF pre-check's lookup: answer PUBLIC. NOTE: an RFC 5737
            # TEST-NET address (203.0.113.0/24 etc.) does NOT work here --
            # Python's ipaddress module classifies those as is_private=True
            # (confirmed directly this session), so _is_blocked_ip() would
            # correctly refuse it and the repro would prove nothing. Use a
            # real, stable, unambiguously public IP instead (Google Public
            # DNS) -- this script never actually sends it a packet, since
            # the fetch is redirected to the private target below before
            # any real connection is attempted.
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 80))]
        # urllib's own connect-time lookup (second+ call): answer PRIVATE --
        # the real local server above.
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]

    socket.getaddrinfo = rigged_getaddrinfo
    urllib.request.getproxies = lambda *a, **kw: {}  # Council review: proxy auto-discovery must not interfere

    try:
        url = f"http://{target_host}:{port}/"
        try:
            result = fetch_and_extract(url, timeout=5.0)
        except ResearchError as exc:
            print(f"BLOCKED (not reproduced): {exc}")
            return 1

        marker_present = _PRIVATE_TARGET_MARKER.decode() in result.text_excerpt
        if result.status == 200 and marker_present:
            print(
                f"PRIVATE INTERNAL TARGET REACHED -- TOCTOU GAP CONFIRMED "
                f"(status={result.status}, marker confirmed present, "
                f"resolve-time answer was 8.8.8.8 [public], connect-time "
                f"answer was 127.0.0.1:{port} [private])"
            )
            return 0
        print(
            f"UNEXPECTED: status={result.status} marker_present={marker_present} "
            f"-- neither a clean block nor a confirmed reproduction"
        )
        return 1
    finally:
        socket.getaddrinfo = real_getaddrinfo
        urllib.request.getproxies = real_getproxies
        server.shutdown()
        server.server_close()
        thread.join(timeout=5.0)


if __name__ == "__main__":
    raise SystemExit(main())
