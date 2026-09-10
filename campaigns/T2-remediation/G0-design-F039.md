# G0 Design — Tranche 2, F-039 (address-classification gap: CGNAT/shared address space)

## Background

Found during Council's review of F-009's G0 design: `capabilities/research.py`'s `_is_blocked_ip()` is a blocklist policy (`is_private or is_loopback or is_link_local or is_reserved or is_multicast or is_unspecified`), not a positive proof of global reachability. Council: *"The current predicate is a blocked-address policy, not a positive hostname allowlist or proof of global reachability... That fourth question deserves a bounded review against the supported Python version."*

## Bounded review (this session, Python 3.12.10 — the project's actual runtime)

**Council correction, 2026-09-10** (this section was materially wrong in its first submission — corrected here, not silently, per this campaign's own discipline): Council independently re-verified this review and found it was not the complete, accurate sweep it claimed to be. Specifically:

- **A second real gap was missed**: `::ffff:100.64.0.0/106`, the IPv4-mapped-IPv6 representation of the CGNAT range, is *also* unblocked today (`is_global=False`, not caught) — this review's first draft only checked native IPv6 ranges and the bare CGNAT range, not the mapped combination of the two. Confirmed directly: `::ffff:100.64.0.1` → current predicate `False`, `is_global` `False`.
- **The `192.0.0.0/24` "blocked" claim was wrong for the whole range**: only tested `.1`. `192.0.0.9` and `192.0.0.10` (real, allocated sub-ranges within that /24) are `is_global=True` and are **not** blocked by either the current or proposed predicate — this range has internal carve-outs, it is not uniformly anything.
- **The "NAT64 isn't blocked as a bare prefix" phrasing was imprecise/wrong**: the actual address `64:ff9b::` (not a prefix/network object, a real address) *is* blocked today (`is_reserved=True`). The correct point (unchanged, still true) is that `64:ff9b::/96` has `is_reserved=True` **and** `is_global=True` simultaneously — that coexistence, not "unblocked as a prefix," is what makes a naive `not is_global`-only replacement unsafe (see "first draft" below).
- **"Checked every IANA range" was unsupported.** This review did not have complete, dated coverage of the IANA special-purpose registries — real omissions include IPv4 sub-allocations and IPv6 ranges such as `64:ff9b:1::/48`, exceptions within `2001::/23`, `2620:4f:8000::/48`, `3fff::/20`, `100:0:0:1::/64`, and `5f00::/16`. This review's completeness claim is narrowed below to what was actually checked, not everything that exists.
- **New, separately-tracked residual identified by Council**: Python's `ipaddress` classifies `192.88.99.0/24` (the deprecated 6to4 relay anycast range) as `is_global=True`, but current IANA registry status treats that specific allocation as not globally reachable in practice. This is a real discrepancy between Python's stdlib classification and current real-world routing/registry status — independent of this fix, not resolved by it, and this review's original "genuinely public, globally-routable infrastructure" characterization of that whole range overstated it. Recorded as a new residual (see "New finding" below), not silently accepted.

**What was actually and correctly established** (Council independently re-verified these): the core CGNAT gap is real; the additive-fix regression risk with NAT64 is real and the corrected fix avoids it; the corrected fix is provably conservative (see below) on this runtime. What was **not** established: a complete IANA-registry sweep, or that every unblocked range is definitely legitimate (the 6to4-relay residual above is a specific counter-example).

**Revised scope statement**: this review checked a working list of commonly-cited IPv4/IPv6 special-purpose ranges against this project's actual Python 3.12.10 runtime — not a complete, dated IANA registry audit. Treat any claim of "every range checked" anywhere else in this document's history as superseded by this correction.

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

**Council correction**: the original claim "exactly one behavior change (100.64.0.1)" against "all 33 addresses" was also wrong, for the same reason the review above was incomplete — it missed the mapped-CGNAT case. Council independently proved the correct, general property instead: for the additive predicate, `new(ip) = old(ip) OR NOT ip.is_global`, so **`old(ip) = True` always implies `new(ip) = True`** — this is a structural proof (true for any address, not dependent on which ones happen to be sampled), not an enumeration claim. Council: *"This proves conservative behavior relative to the existing predicate on the same runtime; it does not depend on sampling."* The concrete newly-blocked sets Council identified: `100.64.0.0/10` (native CGNAT) and its IPv4-mapped-IPv6 form, `::ffff:100.64.0.0/106` — both correctly closed by the same one-line fix, no code change needed beyond what was already proposed.

**Disclosed limitation, not resolved by this design**: `is_global`'s exact classification is a CPython stdlib implementation detail that has changed between Python versions historically (Council's own observation) and could change again. This design was verified only against the project's actual runtime (Python 3.12.10) — Council: *"The installed development runtime is confirmed as 3.12.10; that observation alone does not establish a CI or production pin."* No cross-version testing was performed or is proposed here.

## Council's implementation-authorization ruling, 2026-09-10

**Implementation is authorized** for the additive fix exactly as written above — Council: *"There is no objection to the specific one-line addition... Implementation may proceed with the additive expression unchanged."* Conditions:

1. **Correct the review's scope and behavior claims** as part of the implementation submission (done above) — closure requires those corrections plus passing verification.
2. **Required test coverage** (Council's own specification, the originally-proposed "parametrized table" was ruled insufficient as described):
   - A concrete address matrix with **explicit, independently-precomputed expected outcomes** — "Expected outcomes must not simply be calculated using the implementation under test" (i.e., do not derive the expected value by calling `_is_blocked_ip()` or `is_global` inside the test and asserting equality with itself — hardcode the expected boolean per address, decided from this design document's own analysis).
   - Native and IPv4-mapped CGNAT boundary coverage: first address, a representative interior address, last address, and immediately adjacent addresses just outside each range (both `100.64.0.0/10` and `::ffff:100.64.0.0/106`).
   - Explicit NAT64 regression cases: `64:ff9b::1` and `64:ff9b::127.0.0.1` must remain blocked (both representations), plus mapped-loopback and mapped-multicast controls.
   - CGNAT rejection through the actual production validation path (`_check_url_is_not_ssrf_target`/`fetch_and_extract`), including a mixed public/CGNAT DNS answer set and a redirect hop landing on a CGNAT target — assert the SSRF rejection and that no connection is ever attempted. Cover the mapped representation too.
   - Run the full existing `capabilities/tests/test_research.py` suite (SSRF, redirects, mixed answers, connection pinning, the `allow_private_networks` opt-out) and record the interpreter version and any skipped tests.
3. **No exhaustive address enumeration or cross-version audit required** for this narrowly-scoped change — Council explicit: *"No exhaustive address enumeration or cross-version audit is required for this narrowly scoped change."*
4. **F-039 stays `OPEN` until implementation + this required verification is complete and reviewed** — Council: *"This ruling approves a conservative address-policy improvement; it does not establish actual global reachability or complete SSRF protection."*

## New finding from this review: F-040

Council identified a residual, independent of this fix: Python's `ipaddress` classifies `192.88.99.0/24` (the deprecated 6to4 relay anycast range) as `is_global=True`, but current IANA registry status treats that specific allocation as not globally reachable in practice — a real discrepancy between stdlib classification and current real-world routing/registry status. Not resolved by the F-039 fix (which only adds coverage where `is_global=False`; this is the inverse case — `is_global=True` but arguably shouldn't be trusted). Recorded as F-040 in `FINDINGS.md`, tracked separately, out of scope for this fix.

## Explicitly out of scope

Any change to `capabilities/research.py` beyond this one predicate function. Re-litigating F-009's connection-pinning fix (already `FIXED`, independently reviewed). A full cross-Python-version compatibility audit (disclosed as unresolved above). F-040 (the 6to4-relay classification discrepancy) — tracked, not fixed here.

## Next step

Commission implementation (Codex/Astra as Worker) against this corrected design + Council's required test coverage above, following the same implement → independently verify → Fablefy review cycle used for F-009.
