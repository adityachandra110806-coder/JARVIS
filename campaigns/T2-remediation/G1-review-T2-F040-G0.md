# G1 Independent Review — T2-F040 G0 Investigation

**Scope:** `campaigns/T2-remediation/G0-design-F040.md` (final reviewed state, before the
Option C correction: commit `8602608`) — the G0 investigation of the `192.88.99.0/24`
(deprecated 6to4 relay anycast) `is_global` classification discrepancy in
`capabilities/research.py`. Pre-implementation governance gate; no code was changed.

**Reviewer:** Fablefy (Fable 5.1), via the `Agent` tool, `ROLE_SEPARATION = INDEPENDENT`.

**Author:** Claude (Director, direct — investigation/design, not code).

**Date:** 2026-09-11.

## Verdict: PASS (with one corrected scoping gap)

Fablefy independently re-verified every checkable claim rather than trusting the document's
narrative — a standing discipline in this campaign after prior G0 documents (F-014, F-011)
were found to contain false claims, and after an earlier Fablefy review in this same campaign
included an unverified, factually wrong constructed example. No repeat of that pattern here:
every citation, code read, and reproduction claim in this document was independently
re-executed by the reviewer.

## What was independently verified

**A. Registry ground truth.** The reviewer fetched IANA's IPv4 Special-Purpose Address
Registry directly and confirmed every claimed field for `192.88.99.0/24` matches exactly: Name
"Deprecated (6to4 Relay Anycast)", RFC 7526, Allocation Date 2001-06, Termination Date
2015-03, Source/Destination/Forwardable/Reserved-by-Protocol all False, Globally Reachable
False.

**B. Python-version behavior.** The reviewer independently ran
`campaigns/T2-remediation/repro_f040_6to4_classification.py` on their own environment: Python
3.12.10, 5/5 addresses inside the block `is_global=True`, both control addresses outside it
correctly unaffected — matching the document's table exactly. The reviewer independently read
`ipaddress.py:1569-1600` and confirmed `192.88.99.0/24` is genuinely absent from
`_IPv4Constants._private_networks`. The reviewer independently fetched
`python/cpython#113171` and confirmed it covers `100.64.0.0/10`, `192.0.0.0/24`, `192.0.0.8/32`,
and IPv6 ranges, but never mentions `192.88.99.0/24` — confirming rather than merely repeating
the document's citation claim.

**C. Application policy.** The reviewer confirmed the quoted `_is_blocked_ip()` is byte-for-
byte identical to the current `capabilities/research.py:55-64`. **One scoping gap found:** the
document's first draft presented Options A and B as the complete decision space, while a third,
more systematic option (maintaining a local table mirroring IANA's full "Globally Reachable"
column, rather than a one-off hardcoded range) was implicitly acknowledged in the document's
own text ("without waiting for a broader `is_global` redesign") but never formalized as a
named, weighable choice for Council. This narrowed Council's visible decision space more than
necessary. **Corrected**: Option C added explicitly to §3, with §5's recommendation updated to
reference it and note it was not fully scoped by this investigation.

**D. Operational relevance.** The reviewer independently confirmed `allow_private_networks=
False` is passed at `capabilities/local_dispatcher.py:564`, that `web_fetch` is in
`_ALLOWED_ACTIONS`, and that `LocalDispatcher.__call__` is exactly the callable
`core/mission_runner.py:1434` invokes as `self.dispatcher(step)` — a genuine, live dispatch
path. The reviewer independently confirmed via grep that `_is_blocked_ip`/`is_global` have no
other consumer anywhere in the repository. The reviewer then actively tried to break the
document's central "no internal exposure" conclusion via three angles — DNS rebinding, F-009's
redirect-pinning interaction, and legacy 6to4 auto-tunneling side channels — and found none of
them hold: the redirect handler re-validates via the same `_is_blocked_ip()` on every hop (no
bypass), and legacy Windows 6to4 auto-tunneling is irrelevant to the actual Ubuntu 24.04 LTS
deployment target. No missed exposure pathway was found; the document's central conclusion
stands under adversarial pressure.

**E. Disposition and scope discipline.** The reviewer confirmed via `git show 8602608
--name-status` that only the two intended files were added, no code touched. `FINDINGS.md`
correctly still showed F-040 as `OPEN`/`CODE-READ-ONLY` at review time (pre-this-commit state,
not self-updated). Section 5's recommendation is adequately supported by Section 4's evidence
and is explicitly framed as a recommendation, not a decision.

## Recommendation

**PASS**, with the Option C correction applied. This is a marked improvement over this
campaign's earlier F-014/F-011 G0 documents — no factual errors, false citations, or
unverified claims survived independent re-verification; the one real gap found was a scoping
completeness issue (an implicit third option not formalized), not a factual defect, and has
been corrected with a visible marker. Ready for Council's disposition ruling.
