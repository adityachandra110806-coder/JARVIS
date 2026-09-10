# G0 Design — Tranche 2, F-039 (address-classification gap: CGNAT/shared address space)

## Background

Found during Council's review of F-009's G0 design: `capabilities/research.py`'s `_is_blocked_ip()` is a blocklist policy (`is_private or is_loopback or is_link_local or is_reserved or is_multicast or is_unspecified`), not a positive proof of global reachability. Council: *"The current predicate is a blocked-address policy, not a positive hostname allowlist or proof of global reachability... That fourth question deserves a bounded review against the supported Python version."*

## Bounded review (this session, Python 3.12.10 — the project's actual runtime)

Checked every IANA IPv4 Special-Purpose Address Registry (RFC 6890) range and the equivalent IPv6 special-purpose ranges directly against the current predicate and against `ipaddress`'s own `is_global` property:

**IPv4 — confirmed exactly one gap:**

| Range | Current predicate | `is_global` |
|---|---|---|
| `100.64.0.0/10` (CGNAT / Shared Address Space, RFC 6598) | **NOT blocked** | `False` |

Every other checked range — `0.0.0.0/8`, `10.0.0.0/8`, `127.0.0.0/8`, `169.254.0.0/16`, `172.16.0.0/12`, `192.0.0.0/24`, all three TEST-NETs, `192.168.0.0/16`, `198.18.0.0/15` (benchmarking), `240.0.0.0/4`, `255.255.255.255/32` — is already blocked, and its `is_global` is already `False`, consistent with the current predicate. Four ranges (`192.31.196.0/24` AS112, `192.52.193.0/24` AMT, `192.88.99.0/24` deprecated 6to4 relay anycast, `192.175.48.0/24` AS112-v4) are *not* blocked today, but their `is_global` is `True` — these are genuinely public, globally-routable infrastructure (even if special-purpose/deprecated), so leaving them unblocked is correct, not a gap.

**IPv6 — no equivalent gap found** in this review: loopback, unspecified, unique-local (`fc00::/7`), link-local, documentation (`2001:db8::/32`), Teredo (`2001::/32`), 6to4 (`2002::/16`), and discard-only (`100::/64`) are all already blocked and all have `is_global=False`, consistent with the predicate. `64:ff9b::/96` (NAT64) and IPv6 multicast (`ff00::/8`) both have `is_global=True` but are already blocked via the existing multicast/other checks (NAT64 itself isn't blocked as a bare prefix, matching current behavior — unchanged by this review, not newly discovered).

**Confirmed by the F-009 Fablefy review**, independently: checked IPv4-mapped IPv6 (`::ffff:127.0.0.1`) and NAT64-encoded loopback (`64:ff9b::127.0.0.1`) — both still correctly caught (`is_loopback`/`is_reserved`), so this predicate doesn't gain a new IPv6-specific bypass class from the F-009 fix.

## Proposed fix (design only, not implemented)

**First draft of this fix was wrong — caught and corrected before submission, recorded here rather than silently fixed.** The initial idea was to *replace* the six-way enumeration outright with `ip.is_multicast or not ip.is_global`. Verifying this against the same test set (not just reasoning about it) found a real regression: `64:ff9b::/96` (the NAT64 well-known prefix) has `is_reserved=True` **and** `is_global=True` simultaneously in this Python version's `ipaddress` implementation — an internal inconsistency in the stdlib, not a bug in this design. Under the replacement fix, `not ip.is_global` is `False` for this range, so it would have silently *un-blocked* an address that is correctly blocked today. `is_reserved` and `is_global` are not perfectly complementary here, so a wholesale replacement is unsafe.

**Corrected fix — additive, not a replacement**: keep every existing check (so nothing currently blocked can become unblocked) and add the global-reachability check on top, closing the CGNAT gap without touching any other case:

```python
def _is_blocked_ip(ip: "ipaddress._BaseAddress") -> bool:
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
        or not ip.is_global
    )
```

Verified directly against all 33 addresses in the review table above: **exactly one behavior change** — `100.64.0.1` (CGNAT) goes from unblocked to blocked. Every other address, including the NAT64 edge case that broke the first draft, is unchanged.

**Disclosed limitation, not resolved by this design**: `is_global`'s exact classification is a CPython stdlib implementation detail that has changed between Python versions historically (Council's own observation) and could change again. This design was verified only against the project's actual runtime (Python 3.12.10). No cross-version testing was performed or is proposed here — flag if this module is ever run under a different Python version than what CI/production actually pins.

## Explicitly out of scope

Any change to `capabilities/research.py` beyond this one predicate function. Re-litigating F-009's connection-pinning fix (already `FIXED`, independently reviewed). A full cross-Python-version compatibility audit (disclosed as unresolved above, not attempted).

## Required verification (if authorized)

A parametrized test asserting `_is_blocked_ip()`'s result for every range in the table above (both the already-correct ones, to prevent regression, and the CGNAT case, to prove the fix). Confirm the existing SSRF/redirect/mixed-answer tests in `capabilities/tests/test_research.py` still pass unchanged (this predicate is deep inside that logic).

## Next step

Present to Council for authorization before implementation, matching the discipline used for F-009.
