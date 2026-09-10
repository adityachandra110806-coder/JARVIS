# G1 Review — F-009 connection-pinning fix

- **Cluster:** T2, F-009 (DNS-rebinding TOCTOU in `capabilities/research.py`)
- **Commit reviewed:** `17c5ab4`
- **Implementing agent:** Codex, Astra (`gpt-6-astra`), via direct `codex exec` invocation
- **Implementation model/provider:** GPT-6 Astra (OpenAI, via Codex CLI)
- **Reviewer:** Fablefy
- **Reviewer model/provider:** Fable 5.1 (Anthropic), fresh subagent (resumed once after a full-suite-run stall; verdict delivered after resume)
- **Date:** 2026-09-10
- **Independence status:** `ROLE_SEPARATION = INDEPENDENT`

## Verdict: **PASS**

Attacked the fix with independent instrumentation, not just re-reading the shipped tests:

1. **Reconstructed the pre-fix vulnerability** from `git show 17c5ab4~1` in an isolated scratch copy and ran the campaign's own `repro_dns_rebinding.py` technique against it — confirmed genuinely vulnerable (2 `getaddrinfo` calls, private target reached).
2. **Ran the same repro against current HEAD** — confirmed blocked, zero network attempts, matching the commit's own description.
3. **Own socket-consumption probe**: capped `socket.getaddrinfo` at one call and made `socket.create_connection` raise unconditionally; a real end-to-end fetch still succeeded — directly confirms the pinned connection never re-resolves.
4. **Own 5-case adversarial pin-reuse probe** against `_pin_for_request()` directly: stale cross-host pin, stale same-host-wrong-port pin, missing pin, pin-with-proxy-set, and correct pin — all five behaved correctly.
5. **Traced CPython stdlib source directly** (`ProxyHandler.__init__`, `Request.has_proxy`/`set_proxy`, `build_opener`'s dedup logic) to confirm proxy autodiscovery is structurally unreachable with `ProxyHandler({})`, not merely empirically off, and that no leftover unpinned handler path exists.
6. **Checked IPv4-mapped/NAT64 IPv6 edge cases** (`::ffff:127.0.0.1`, `64:ff9b::127.0.0.1`) for a new bypass class — both still correctly caught. Confirmed F-039 (CGNAT gap) remains open and untouched, as intended.
7. **Full suite run to completion inline**: 5 failed (same known pre-existing), 1251 passed, 2 skipped, 5 deselected — matches the Director's independently-reported baseline exactly.
8. Scope confirmed: only `capabilities/research.py` and `capabilities/tests/test_research.py` touched.

## Requirement-by-requirement disposition (all CONFIRMED)

| # | Requirement | Result |
|---|---|---|
| 1 | Validator returns consumed connection data, no shared mutable state | CONFIRMED |
| 2 | Validate entire answer set before selecting; fail closed | CONFIRMED |
| 3 | Real per-redirect-hop pinning, no stale-pin reuse | CONFIRMED (own adversarial probe) |
| 4 | Socket built from validated sockaddr, no re-resolution | CONFIRMED (own instrumentation) |
| 5 | Proxies robustly disabled | CONFIRMED (stdlib source trace) |
| 6 | Real TLS chain + hostname verification | CONFIRMED |
| 7 | Genuine, symmetric IPv4/IPv6 support | CONFIRMED, no new bypass class |
| 8 | Multi-address fallback limitation disclosed | CONFIRMED |
| 9 | Tests would fail against pre-fix code | CONFIRMED for the two most safety-critical categories |
| 10 | No regressions, scope limited to 2 files | CONFIRMED |
| 11 | F-039 correctly left untouched | CONFIRMED |

## Non-blocking observations

1. `capabilities/research.py:163` relies on undocumented `urllib.request.Request` internals (`req._tunnel_host`, `req.has_proxy()`'s selector semantics) — verified correct on the project's actual Python 3.12.10 runtime, but these are CPython implementation details that could shift in a future version. Worth a comment/version-pin note, not a fix requirement.
2. The `Host:` header and the SSRF-validated destination come from two different URL parsers (`req.host` vs. `_request_destination`'s `urlsplit`). Traced through and confirmed this cannot bypass the SSRF check — the actual socket destination is always `self._pin.sockaddr`, never `req.host` — at worst a hypothetical parser disagreement could send a wrong `Host:` header to an already-validated target. No action needed.

## Disposition

**F-009 → `FIXED`.**
