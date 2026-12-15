# Certification Contract C6-RESEARCH-1.0

> **SUPERSEDED as a statement of current status (banner added 2026-12-15, JV-MNT-614 stale-document rule).** This document is a historical record of its own date. What it says exists, is open, is verified or is not built may no longer be true. For current status read [`CURRENT-STATUS-2026-12-15.md`](../../CURRENT-STATUS-2026-12-15.md). The scope of this banner is current-status claims only; the text below is unchanged and stays the record of what was written at the time.

**Capability:** #6 — Internet research / web access (Tier-1 product list)
**Contract ID:** `C6-RESEARCH-1.0`
**Status:** DRAFT CONTRACT — not yet evaluated, not yet certified.
**Author/session:** Claude, 2026-08-22 (Wave 2, first contract; continues
directly from Wave 1's `C2`/`C3`/`C5`, per `CAMPAIGN_STATE_2026-08-22.md`'s
recorded safe-next-action — does not depend on the open F-C2-3 decision).

---

## 0. What this contract is actually certifying

**`capabilities.research.fetch_and_extract(url, timeout, max_excerpt,
max_response_bytes) -> FetchResult`** — a single stdlib-only (`urllib.request`)
HTTP(S) GET, with a wall-clock timeout, a response-size cap, and HTML text
extraction that discards `<script>`/`<style>` content.

**Structurally different from `C2`/`C3`/`C5` in one load-bearing way, not
previously written down explicitly: this function is never invoked through
`core.mission_runner.MissionRunner` or `capabilities.local_dispatcher.LocalDispatcher`
anywhere in the repository.** `grep` for `research`/`fetch_and_extract`
across `capabilities/` returns only `research.py` itself, its own test
file, and one unrelated match in `cross_device_sync.py`. No `run_python`
step, no dispatcher action, no demo harness path calls this function. It
has real execution evidence (below) but **zero evidence of running under
any H0 gate** — no kill switch check, no autonomy check, no scope check, no
audit row, no idempotency ledger has ever wrapped a call to this function.
Every prior campaign report described this capability as "VERIFIED — REAL
ENVIRONMENT," which is true for the fetch mechanism itself, but that
phrasing does not distinguish "real HTTP fetch works" from "real HTTP fetch
works *under the safety-gate sequence*" — this contract makes that
distinction explicit because C2/C3/C5 do not share this gap and a reader
moving between contracts should not assume uniformity.

**Precise contract name:** *an ungated, standalone, bounded HTTP(S) GET and
HTML-text-extraction primitive.* Not "internet research" in any
agentic/autonomous sense — nothing decides what to fetch, follows a
research goal, or chains fetches together.

## 1. Interface, as implemented

```
fetch_and_extract(
    url: str,
    timeout: float = 10.0,
    max_excerpt: int = 2000,
    max_response_bytes: int = 10_000_000,
) -> FetchResult(url, status, title, text_excerpt, byte_count)

raises: ResearchError  # non-http(s) scheme, connection failure, timeout
                       # (both per-op and full-hang), oversized response
```

Real mechanics (`research.py:86-163`): scheme allowlist (`http`/`https`
only) checked before any network call; `resp.read1()`-based chunked read
loop (not `resp.read()`) with an explicit `time.monotonic()` wall-clock
deadline, checked every chunk — closes the gap where a per-socket-read
timeout doesn't bound total fetch time; a running byte counter enforces
`max_response_bytes` mid-read, not after the fact; both `urllib.error.URLError`
and a bare socket `TimeoutError` (the full-hang-after-headers case) are
caught and re-wrapped as `ResearchError`, not left to leak raw.

## 2. Dimension-by-dimension evaluation

| # | Dimension | Requirement | Evidence | Level | Citation | Gap |
|---|---|---|---|---|---|---|
| 1 | Contract | Precise, bounded scope | This document | — | this file | First written this session |
| 2 | Real execution | Real HTTP fetch, real network/local-server I/O | `test_extracts_title_from_real_local_page`, `test_byte_count_matches_real_response_size` (real local HTTP server, not mocked) plus `test_real_fetch_against_example_com` and (new, F-C6-1) `test_web_fetch_real_fetch_dispatches_successfully_through_missionrunner` (both live-marked, both actually run and passed this session against real internet, not merely written) | E4 | `test_research.py:65,94,183`; `capabilities/tests/test_demo_harness.py` | Real execution now demonstrated BOTH standalone and through the real MissionRunner gate sequence (F-C6-1 resolved) |
| 3 | Negative testing | Refuses out-of-contract input/conditions | `test_rejects_non_http_scheme` (strengthened this session, F-C6-3 — see §5), `test_rejects_ftp_scheme`, `test_connection_refused_raises_researcherror`, `test_response_exceeding_max_response_bytes_raises_researcherror` | E3 | `test_research.py:9,14,19,82` | The scheme check is now demonstrated, not merely asserted, to be the load-bearing boundary preventing local file disclosure (F-C6-3) |
| 4 | Adversarial testing | Independent reviewer attempted to break it | Fable (twice): reproduced the slow-drip wall-clock gap and the full-hang `TimeoutError` leak, both fixed and re-verified. Council: reproduced the missing response-size cap (an 83.9 MB response pulled in under a second) | E4 | `FABLE_REVIEW_SESSION_2026-08-22.md`; `CAMPAIGN_REPORT_SESSION_2026-08-22.md` items 6, 9, 13 | Strong — three real, independently-found-and-fixed defects, all with regression tests |
| 5 | Failure handling | Defined behavior for partial/complete failure | `URLError`, full-hang `TimeoutError`, and the size-cap `ResearchError` are all uniformly wrapped — no known raw-exception leak remains as of this session (F-C2/C5-style leak already closed for this module last session) | E3 | `research.py:141-151`; `test_research.py:160` | — |
| 6 | Recovery | Resume/retry/reconcile/compensate/abort | **Task E (2026-08-24): now an explicit documented design decision, not a new mechanism.** No retry/partial-content salvage exists, by design: `fetch_and_extract()`'s docstring now states this explicitly — the function only ever returns a complete `FetchResult` after the full body is read; any failure raises and returns nothing, so a caller never observes a partial/truncated result | E2 | `research.py` `fetch_and_extract` docstring | Upgraded from "undecided/undocumented" to "decided and documented"; still genuinely no retry/backoff mechanism, which remains correct scope for a stateless single-shot function |
| 7 | Replay/duplicate semantics | Explicit semantic per call | **Task E (2026-08-24): now an explicit documented design decision.** `fetch_and_extract()`'s docstring states the "intentionally repeatable" claim explicitly, names its actual owner (`IdempotencyLedger`, keyed on `(mission_id, step_id, payload_hash)`, not this module), and names the real limit: the claim holds only insofar as the target URL's server actually treats GET as read-only, which this module cannot verify — a caller declaring `side_effect_free: True` for a `web_fetch` step is asserting that fact about the specific target, not something this function proves | E2 | `research.py` `fetch_and_extract` docstring; `capabilities/demo_harness.py`'s `web_fetch` steps | Upgraded from "undocumented rather than wrong" to documented; the residual limit (server-side GET-safety is unverifiable from here) is a real, named, permanent constraint, not a gap to close |
| 8 | State | Owner of persisted state | None — the function is pure I/O, no persistence | E3 | — | Matches doctrine's required clarity trivially (nothing to own) |
| 9 | Authorization | Step-level tier / approval binding | **F-C6-1 RESOLVED: `fetch_and_extract()` is now wired into `LocalDispatcher` as `web_fetch` (`risk_tier: 1`)**, routed through the real `MissionRunner` gate sequence like every other action | E3 | `capabilities/local_dispatcher.py` `web_fetch` block; `test_web_fetch_step_produces_real_authorization_and_audit_rows` | `risk_tier` remains plan-author-declared, same limitation as every other action (not specific to C6) |
| 10 | Audit | Complete, tamper-evident record | **F-C6-1 RESOLVED.** Real INTENT/AUTHORIZATION/OUTCOME rows confirmed via direct query against `rt.audit.conn` for both the refusal case (hermetic) and the successful-dispatch case (live, real internet fetch, actually run this session) | E3 | `test_web_fetch_step_produces_real_authorization_and_audit_rows`; `test_web_fetch_real_fetch_dispatches_successfully_through_missionrunner` | Same root cause as dimension 9, now closed the same way |
| 11 | Observability | Can actual behavior be established after the fact | The returned `FetchResult` (status, title, byte_count, excerpt) is the only record; nothing external persists it | E1 | `research.py:77-84` | Ephemeral — a caller that doesn't itself log the result leaves no trace this ever happened |
| 12 | Resource/boundary | CPU/memory/disk/output/concurrency limits | Wall-clock timeout (both per-fetch and the read-loop's own deadline check) and a response-size cap, both real and tested (dimension 3/4) | E3 | `research.py:37,90,123-134` | No concurrency limit — nothing prevents many simultaneous `fetch_and_extract()` calls from a caller that has one; out of this single-function's scope to enforce, but not currently enforced anywhere else either (no caller exists to enforce it) |
| 13 | Independent verification | External check beyond self-report | Council's own reproduction of the size-cap gap (an actual 83.9 MB payload, actually measured); Fable's own re-measurement of the slow-drip timing (3.6s against a declared 1.0s budget) | E4 | `COUNCIL_REVIEW_2026-08-22.md`; `FABLE_REVIEW_SESSION_2026-08-22.md` | Strong for the properties actually probed; no independent check of the HTML-extraction correctness itself (title/text parsing) beyond the module's own tests |
| 14 | Mutation testing | Removing a protection breaks the tests meant to catch it | **Formally performed this session for four protections, one with a genuine finding (F-C6-3, CLOSED).** (0) The scheme check mutated to a no-op: `test_rejects_non_http_scheme` (original version) incorrectly kept passing — real local-file-disclosure risk directly confirmed by reproduction, test fixed to target a real file, re-verified now correctly failing against the same mutation. Then, for the three fixes already in place before this session: (1) Size cap (`total_bytes > max_response_bytes`) mutated to a no-op: exactly `test_response_exceeding_max_response_bytes_raises_researcherror` failed. (2) Wall-clock deadline check (`time.monotonic() > deadline`) mutated to a no-op: exactly `test_slow_drip_response_is_bounded_by_total_timeout_not_per_read` failed, `test_full_hang_after_headers_raises_researcherror_not_raw_timeouterror` unaffected (different mechanism, confirming the two tests are independent, not redundant). (3) `except TimeoutError` mutated to `except ValueError`: `test_full_hang_after_headers_raises_researcherror_not_raw_timeouterror` failed with a raw `TimeoutError` leaking, exactly as expected. All four reverted; full `test_research.py` re-run clean each time (11 passed, 1 deselected) | E4 | `test_research.py:9,82,160,170` | One real test-quality gap found and closed (F-C6-3) — the scheme check's own test was the weak one, not the three size/timeout fixes, which were clean |
| 15 | Evidence provenance | Contract ID/version, code revision, environment, timestamps | §3 below | E2 | this file | — |
| 16 | Certification freshness | Prior evidence validity after code changes | `capabilities/research.py` is untracked, unmodified this session (no diff since last session's fixes) | E2 | `git status` | — |

## 3. Untrusted-data boundary (doctrine §15/§16)

The module's own docstring (`research.py:5-10`) already states the
governing principle: fetched content is "UNTRUSTED DATA only... never
executed, never eval'd, never fed anywhere that would let a fetched page's
content be interpreted as instructions." **This is currently true only
because nothing consumes the output at all** — no planner, no LLM prompt
assembly, no downstream capability reads a `FetchResult`. The boundary is
accidental (nothing exists to violate it), not structurally enforced by
this module or anything wrapping it — the same shape of caveat
`SESSION_HANDOFF_2026-08-22.md` §8 already records for `run_python`'s
trusted/untrusted separation. No prompt-injection test exists because there
is nothing to inject into yet.

## 4. Evidence provenance

- **Contract ID/version:** `C6-RESEARCH-1.0` (first version)
- **Code revision:** `HEAD=cb6261d` + uncommitted working tree (this
  module itself unmodified this session)
- **Environment:** Windows dev host, this session; hermetic local-HTTP-server
  tests plus one `@pytest.mark.live` test against `example.com` (excluded
  from the default hermetic run, per `pytest.ini`)
- **Test suite:** 12 tests in `capabilities/tests/test_research.py` (11
  hermetic + 1 live), all passing as of this session's 497-passed hermetic
  run
- **Timestamp:** 2026-08-22

## 5. Findings

- **F-C6-5 — FIXED this session, found by direct reproduction.** A
  negative `timeout` (e.g. `-1`) let a raw `ValueError`
  (`"Timeout value out of range"`) leak from `urllib`'s own socket-timeout
  validation instead of `ResearchError` (`timeout=0` happened to already
  be caught via a different code path — this closes the negative case and
  makes both explicit). Fixed: added a positive-number check alongside the
  scheme/url-type checks; added `test_rejects_negative_timeout`;
  mutation-tested (disabled, confirmed the raw `ValueError` leaks,
  reverted, confirmed restoration).
- **F-C6-4 — FIXED this session, found by direct reproduction.** A non-str
  `url` (e.g. `None`) let a raw `AttributeError`
  (`'NoneType' object has no attribute 'startswith'`) leak instead of
  `ResearchError`. Fixed: added an `isinstance` check before the scheme
  check; added `test_rejects_non_str_url`; mutation-tested (disabled,
  confirmed the raw `AttributeError` leaks, reverted, confirmed
  restoration).
- **F-C6-3 — FIXED this session, the most severe finding of this contract,
  found by real mutation testing.** The scheme check
  (`if not url.startswith(("http://", "https://"))`) is the **only** thing
  preventing local file disclosure through this module — `urllib.request`
  natively supports `file://` URLs. Direct reproduction with the check
  disabled: `fetch_and_extract()` against a real local file via a `file://`
  URL genuinely read and returned its actual content (confirmed with a
  planted secret string, then deleted). **The existing test
  (`test_rejects_non_http_scheme`) did not actually prove this on Windows**
  — it targeted a hardcoded `/etc/passwd` path, which doesn't exist on this
  host, so it passed even with the check fully disabled, incidentally
  caught by urllib's own file-not-found error rather than by scheme
  rejection. On the documented Ubuntu 24.04 production target,
  `/etc/passwd` *does* exist — meaning a regression in this check would
  have been silently invisible to this test suite on the dev host while
  being a real local-file-read vulnerability on production. Fixed: the
  test now targets a real file it creates itself, so a disabled check
  makes the fetch genuinely succeed (a real, unambiguous test failure),
  not merely raise a coincidental, unrelated error. Re-verified against the
  same mutation: now correctly caught.
- **F-C6-1 (RESOLVED, 2026-08-23, TRUTH-FIRST CERTIFICATION CAMPAIGN):**
  `fetch_and_extract()` had never been wired into `LocalDispatcher`'s
  action allowlist or any `MissionRunner` step — zero authorization, audit,
  kill-switch, or autonomy-gate coverage. Fixed: added `web_fetch`
  (`risk_tier: 1` — read-only network I/O, no filesystem mutation, no code
  execution, bounded by real SSRF protection that plan `args` cannot
  disable) to `LocalDispatcher`'s allowlist
  (`capabilities/local_dispatcher.py`). Real evidence, not merely wiring:
  `test_web_fetch_step_produces_real_authorization_and_audit_rows`
  (hermetic — queries `audit_log` directly for real INTENT/AUTHORIZATION/
  OUTCOME rows) and `test_web_fetch_real_fetch_dispatches_successfully_
  through_missionrunner` (`@pytest.mark.live` — actually run this session
  against real internet, confirmed a real `status=dispatched` outcome with
  a real audit `("outcome", "ok", "executor")` row). `demo_web_research_
  correctly_refuses_private_network_target` added to `demo_harness.py`'s
  hermetic demo suite for the same evidence without a live dependency.
- **F-C6-2 (RESOLVED, 2026-08-23, TRUTH-FIRST CERTIFICATION CAMPAIGN):**
  no SSRF/destination-address protection existed. Fixed:
  `_check_url_is_not_ssrf_target()` resolves the hostname and refuses any
  address classified private/loopback/link-local/reserved/multicast/
  unspecified by `ipaddress`'s own classifiers, by default; the SAME check
  re-runs on every HTTP redirect hop via a custom
  `_SSRFSafeRedirectHandler`, so a redirect to an internal address mid-fetch
  is also refused, not just the initial URL. `allow_private_networks=True`
  is a real, named, explicit opt-out this module's own hermetic tests use
  — it is NOT exposed through `LocalDispatcher`'s `web_fetch` args, so a
  plan step cannot self-authorize past it (F-C6-1's wiring hardcodes
  `allow_private_networks=False`, proven by
  `test_web_fetch_args_cannot_override_the_private_network_block`).
  Mutation-tested twice: (1) `_is_blocked_ip` mutated to always return
  `False` — `test_loopback_target_refused_by_default` and
  `test_link_local_target_refused_by_default` both failed for the correct
  reason (a real connection attempt proceeded and failed at the OS/network
  layer instead of being refused by the check); reverted, confirmed clean.
  (2) The dispatcher's hardcoded `allow_private_networks=False` mutated to
  `True` — the two dispatcher-level SSRF tests failed the same way;
  reverted, confirmed clean. **Residual gap, honestly not closed:** this is
  resolve-then-check, not connection pinning — a DNS-rebinding attacker
  (public IP at resolve time, private IP at the connect `urllib` performs
  internally) is NOT defended against. Documented in `research.py`'s own
  module docstring; flagged for anyone considering this module safe against
  a DNS-controlling adversary specifically, not merely a URL-choosing one.

## 6. Proposed classification (PROPOSAL ONLY)

- **The fetch/extract mechanism itself, standalone:** evidence supports
  approximately **E4** (real execution, strong adversarial history, five
  independently-found-and-fixed defects including two with genuine
  security relevance — F-C6-3 local-file-disclosure and F-C6-2 SSRF, both
  now closed with mutation-tested evidence). Residual: DNS-rebinding TOCTOU
  is a known, honestly-documented, unfixed gap (not overstated as closed);
  dimension 6/7 (recovery/replay) are now documented design decisions
  (Task E, 2026-08-24 — see §6/§7 rows above), not new mechanisms.
- **"Internet research" as a gated, auditable, authorized capability
  reachable through the safety architecture:** F-C6-1 resolved — real
  Authorization/Audit evidence now exists (dimensions 9/10, both E3),
  where none existed at all before. No longer categorically different from
  C2/C3/C5's integration position.
- **Recommended terminal disposition today:** candidate for GREEN, pending
  the campaign's final evaluation pass — both structural gaps this
  contract's evidence table previously called "central findings" (F-C6-1
  wiring, F-C6-2 SSRF) are now resolved with real, mutation-tested
  evidence. The DNS-rebinding residual gap is the one honestly-disclosed
  limitation remaining; whether it blocks GREEN is an evaluation
  determination, not decided in this document (doctrine §1).
- **Integration/autonomy status:** same as C2/C3/C5 now — real dispatch
  through the actual gate sequence, demonstrated both hermetically
  (refusal case) and live (real internet fetch, actually run this
  session). No planner exists anywhere in the repo, so autonomy-eligibility
  (a *planner* choosing to invoke this) remains N/A regardless.

## 7. Next steps (not authorized by this document)

1. Write `C9-SCHEDULING-1.0.md` and `C4-MESSAGING-1.0.md` to complete Wave
   2 (order per doctrine §21: #6 → #9 → #4).
2. F-C6-1 (no gate-sequence wiring) is worth the operator's attention
   alongside F-C2-3/F-C5-2, but does not block further contract-writing —
   consistent with the execution-control addendum's "a human decision
   about one issue must not unnecessarily freeze the entire campaign."
