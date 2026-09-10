# G0 Design — Tranche 2, F-009 (DNS-rebinding TOCTOU in `capabilities/research.py`)

## Authorization

Council ruling, 2026-09-10 (final Tranche 1 governance review, full text in `HANDOVER.md` SS102): *"Council selects F-009 as the primary Tranche 2 candidate and authorizes preparation of a bounded G0 remediation design and fresh reproduction plan. Its reported reachability through the live dispatch path warrants priority over hardening dormant components. Its prior exploit remains historical evidence until freshly reproduced; this ruling does not upgrade its evidence state."* And: *"This is scope/design authorization, not approval of an unseen implementation, activation, deployment, or merge."*

**This document and its accompanying reproduction script are the full extent of what is authorized right now.** No fix is implemented here. Implementation requires a separate, subsequent Council authorization on this specific design, per the same G0 → implementation → adversarial testing → G1 review → merge cycle Tranche 1 used.

## Fresh reproduction (this session, against canonical tree, not carried forward from SS101)

`campaigns/T2-remediation/repro_dns_rebinding.py` — a committed, independently re-runnable script (not a throwaway). Technique: monkeypatch `socket.getaddrinfo` to answer differently on successive calls for the same hostname — the first call (the SSRF pre-check, `_check_url_is_not_ssrf_target`) gets a genuinely public IP (`8.8.8.8`); every subsequent call (urllib's own internal resolution at TCP-connect time) gets `127.0.0.1`, where a real local HTTP server serves an unambiguous marker.

**Result, run this session:**
```
PRIVATE INTERNAL TARGET REACHED -- TOCTOU GAP CONFIRMED (status=200, resolve-time answer was 8.8.8.8 [public], connect-time answer was 127.0.0.1:52790 [private])
```

`fetch_and_extract()` returned a successful `FetchResult` from the private local server despite the SSRF pre-check having genuinely run and genuinely passed against a public-looking answer. **F-009's evidence state moves from `NOT-YET-VERIFIED` to `REPRODUCED`.**

**One correction to record from this reproduction attempt itself** (in the same evidence-rigor spirit as this campaign's Tranche 1 corrections): the first version of this script used an RFC 5737 TEST-NET address (`203.0.113.5`) as the "looks public" resolve-time answer. That failed — Python's `ipaddress` module classifies TEST-NET/TEST-NET-2/TEST-NET-3 ranges as `is_private = True` (confirmed directly: `ipaddress.ip_address("203.0.113.5").is_private == True`), so `_check_url_is_not_ssrf_target` correctly refused it and the reproduction attempt initially failed with `BLOCKED (not reproduced)`. This was a bug in the reproduction script, not evidence the vulnerability doesn't exist — corrected by switching to a real public IP (`8.8.8.8`), after which the gap reproduced immediately. Recorded here so this correction is visible rather than silently fixed and forgotten, matching this campaign's established discipline.

## Problem statement

`capabilities/research.py`'s own docstring (lines 25-35) already discloses this gap precisely and honestly — this is not a hidden defect, it is a disclosed, deliberately-unfixed residual:

> "this is resolve-then-check, not connection pinning — a DNS answer that is public at resolve time and private at TCP-connect time (classic DNS-rebinding TOCTOU) is NOT defended against, because `urllib.request` resolves again internally at connect time and this module does not control that connection at the socket level. Closing that requires connecting directly to the already-validated IP while still presenting the correct Host header/SNI — a materially larger change (a custom `HTTPConnection`/`HTTPSConnection` subclass) not attempted here."

`_check_url_is_not_ssrf_target()` (research.py:69-87) calls `socket.getaddrinfo(host, None)` once and validates every returned address via `ipaddress`'s `is_private`/`is_loopback`/`is_link_local`/`is_reserved`/`is_multicast`/`is_unspecified` classifiers. If validation passes, `fetch_and_extract()` proceeds to `opener.open(req, timeout=timeout)` (research.py:230), which internally calls `urllib.request`'s own connection machinery — which resolves the hostname **again**, independently, at actual TCP-connect time. Nothing links the validated IP from the first resolution to the IP actually connected to in the second. An attacker who controls DNS answers for the target hostname (a malicious or compromised authoritative nameserver, or a rebinding attack against a short-TTL record) can serve a public/benign IP to the first lookup and a private/internal IP to the second.

**Reachability**: `capabilities/research.py`'s `fetch_and_extract` is the `web_fetch` action, reachable through `LocalDispatcher` → `MissionRunner` (per SS101's original finding #13 and CLAUDE.md's capabilities-layer description) — i.e., this is reachable through the real, H0-gated mission-dispatch path, not an orphaned/dead code path. No other H0 gate (KillSwitch/AutonomyDial/ScopeGuard/AuditLog/RecoveryAuthorizer) defends against network egress at all — `research.py`'s own resolve-then-check is the *only* defense, and it is exactly the one with this gap.

## Proposed remediation architecture (design only — not implemented)

The module's own docstring already names the correct shape: **connection pinning**. Concretely:

1. Resolve the hostname once via `socket.getaddrinfo()`, exactly as today, and validate every answer via the existing `_is_blocked_ip()` logic — unchanged.
2. Select one validated IP from the resolved set (the existing code does not currently pin to a specific one when multiple are returned; this should probably be the first non-blocked answer, deterministically, rather than leaving that ambiguous).
3. Construct the HTTP(S) connection using that **exact validated IP**, not a fresh hostname resolution — via a custom `http.client.HTTPConnection`/`HTTPSConnection` subclass whose `connect()` override calls `socket.create_connection((validated_ip, port), ...)` directly, bypassing `socket.getaddrinfo(hostname, ...)` entirely at connect time.
4. Critically, still present the **original hostname** as the `Host` header (already default `urllib.request.Request` behavior since the `Request` object is still built from the original URL) and, for HTTPS, as the **SNI server_name** in the TLS handshake (`ssl.SSLContext.wrap_socket(..., server_hostname=original_host)`) — otherwise virtual-hosted targets and certificate validation would break even for legitimate public targets.
5. `urllib.request.build_opener()` needs a custom `HTTPHandler`/`HTTPSHandler` pair that uses this pinned-connection class instead of the stock one, wired in alongside the existing `_SSRFSafeRedirectHandler`.
6. The existing per-redirect-hop re-check (`_SSRFSafeRedirectHandler`) stays as-is — each redirect hop re-resolves and re-validates the new host, and the pinning fix applies independently to each hop's actual connection too (the same TOCTOU gap would otherwise reappear on the redirect target).

**Open design questions for a future implementation round** (not resolved here, since this is design-only):
- Multi-IP hosts: if `getaddrinfo` returns several validated addresses, should the pinned connection use the first, or attempt each in order (matching typical happy-eyeballs/fallback behavior)? Current code validates all of them but doesn't structurally commit to using any specific one for the actual connection — pinning requires picking one.
- IPv6: `_is_blocked_ip()`'s classifiers apply to `ipaddress.ip_address()` generically (handles both families), but the connection-pinning `HTTPConnection` subclass needs to handle both `AF_INET` and `AF_INET6` correctly (address family, and IPv6 literal formatting in the connection call).
- Certificate validation against a raw IP: `ssl.SSLContext.wrap_socket(sock, server_hostname=original_host)` should validate the certificate against `server_hostname`, not the connected IP — needs an explicit test proving this actually works as expected with Python's stdlib `ssl` module in this exact configuration, not just assumed.
- Whether the existing `is_private`/TEST-NET classification behavior (confirmed this session: `ipaddress` treats RFC 5737 TEST-NET ranges as `is_private`) has any other surprising classifications worth auditing before this ships, since the whole design depends on that classifier being correct.

## Explicitly out of scope for this G0 document

Implementation of the above. Any code change to `capabilities/research.py`. Marking this finding `FIXED` or `MITIGATED`. Activation of anything. Per Council's ruling, a separate authorization is required before implementation begins.

## Next step

Present this G0 design (problem statement, confirmed fresh reproduction, proposed architecture, open design questions) to Council/Human Principal for a ruling on whether to authorize implementation, before any code is written.
