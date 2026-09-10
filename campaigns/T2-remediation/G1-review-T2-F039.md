# G1 Review — F-039 fix (CGNAT/shared-address-space classification gap)

- **Cluster:** T2, F-039
- **Commit reviewed:** `51671f1`
- **Implementing agent:** Codex, Astra (`gpt-6-astra`), via direct `codex exec` invocation
- **Reviewer:** Fablefy (Fable 5.1), fresh subagent
- **Date:** 2026-09-10
- **Independence status:** `ROLE_SEPARATION = INDEPENDENT`

## Verdict: **PASS**

Commit implements exactly the Council-authorized fix (`campaigns/T2-remediation/G0-design-F039.md`), no deviation, no scope creep. Reviewer independently reconstructed the math, the rejected first-draft's regression, and the boundary arithmetic rather than trusting the commit message:

1. **Structural conservativeness** confirmed both by inspection (six original checks byte-for-byte unchanged) and by testing 5 addresses of its own choosing not in the shipped test file — including the real-world Alibaba Cloud metadata IP `100.100.100.200` (inside CGNAT), concretely demonstrating the closed gap.
2. **No self-referential test expectations**: the 23-case matrix uses literal hardcoded `True`/`False`, never computed by calling the implementation under test against itself.
3. **NAT64 regression proven real, not just present**: rebuilt the rejected first-draft fix (`is_multicast or not is_global`, a replacement rather than addition) and confirmed it evaluates to `False` for `64:ff9b::1` — i.e., it really would have silently unblocked a currently-blocked address. The shipped fix correctly keeps it blocked via `is_reserved`.
4. **Boundary arithmetic verified by hand**: confirmed `100.64.0.0/10` genuinely spans `100.64.0.0`–`100.127.255.255` and the adjacent just-outside addresses are correctly on each side, for both native and IPv4-mapped-IPv6 forms.
5. **Production-path tests are rigorous, not decorative**: the mixed-answer test instruments `socket.socket` itself to fail if constructed (not an inference); the redirect test asserts the connection endpoint on every call; the `"SSRF protection"` match string occurs at exactly one place in the source, so an unrelated failure couldn't satisfy the assertion.
6. **Scope confirmed clean**: exactly the one authorized line in `capabilities/research.py`, pure test additions at EOF, nothing else touched.
7. **F-040 correctly untouched** — confirmed the added condition cannot affect that finding's range at all.

Test execution: targeted 62/62 passed; full suite completed in 154s (no stall risk this time) — 5 failed (same known pre-existing, none in `test_research.py`), 1278 passed, 2 skipped, 5 deselected.

## Findings

None.

## Disposition

**F-039 → `FIXED`.**
