# Certification Contract C4-MESSAGING-1.0

> **SUPERSEDED as a statement of current status (banner added 2026-12-15, JV-MNT-614 stale-document rule).** This document is a historical record of its own date. What it says exists, is open, is verified or is not built may no longer be true. For current status read [`CURRENT-STATUS-2026-12-15.md`](../../CURRENT-STATUS-2026-12-15.md). The scope of this banner is current-status claims only; the text below is unchanged and stays the record of what was written at the time.

**Capability:** #4 — Messaging automation (WhatsApp via Playwright/UI
automation) (Tier-1 product list)
**Contract ID:** `C4-MESSAGING-1.0`
**Status:** DRAFT CONTRACT — not yet evaluated, not yet certified.
**Author/session:** Claude, 2026-08-22 (Wave 2, third and final contract).

---

## 0. What this contract is actually certifying

**`capabilities.messaging_whatsapp.probe_whatsapp_web_login_boundary()`** —
launches a real Playwright/Chromium browser, navigates to the real
`web.whatsapp.com`, and detects (via real, tested, body-text heuristics,
not title-based — see §2 dimension 4) whether the real QR-login surface
rendered. **No send or receive function exists anywhere in this module or
this repository.** The product contract implied by the capability's name
("messaging automation") — composing and sending a real message, or
retrieving a real received one — has **zero implementation**, not merely
an untested one. This contract can only certify the pre-authentication
probe; the send/receive contract does not exist to be scored.

**Precise contract name:** *real browser navigation to the real WhatsApp
Web login surface, with correct detection of whether that surface actually
rendered.* Not "messaging automation."

## 1. Interface, as implemented

```
probe_whatsapp_web_login_boundary(screenshot_path, timeout_ms=30000)
  -> WhatsAppProbeResult(title, reached_login_surface, screenshot_path,
                          visible_text_excerpt)
```

Requires `channel="chromium"`, `headless=False` — both headless-shell and
full-Chromium headless builds are rejected by WhatsApp Web's own
browser-support check (real automation-detection, reproduced directly, not
assumed). Login-surface detection is body-text-only (`"scan"`/`"qr"`/
`"log in"`), deliberately not title-based (§2 dimension 4).

## 2. Dimension-by-dimension evaluation

| # | Dimension | Requirement | Evidence | Level | Citation | Gap |
|---|---|---|---|---|---|---|
| 1 | Contract | Precise, bounded scope | This document | — | this file | First written this session |
| 2 | Real execution | Real browser reaches the real login page | `test_real_browser_reaches_whatsapp_qr_login_surface` (live-marked, real Playwright/Chromium against real `web.whatsapp.com`) | E3 | `test_messaging_whatsapp.py:103` | Real for the probe itself. **E0 for the actual product contract** (send/receive) — no implementation exists |
| 3 | Negative testing | Correctly refuses to call the wrong page "login" | `test_detect_login_surface_false_on_unsupported_browser_interstitial`, `test_detect_login_surface_false_on_generic_network_error_page`, `test_detect_login_surface_false_when_only_title_says_whatsapp` | E2 | `test_messaging_whatsapp.py:21,43,70` | Solid at the hermetic decision-logic level; only one real-browser test exists (dimension 2), so the negative cases are hermetic simulations of real pages, not independently re-confirmed live each time |
| 4 | Adversarial testing | Independent reviewer attempted to break the detection logic | Fable found (initial pass) a title-based check would misreport the real interstitial as login; the fix moved to body-only detection. **Fable's own follow-up live re-test then found the specific claimed root cause doesn't reproduce** (real interstitial title is empty, not "WhatsApp") — a CRITICAL finding on the fix's *causal narrative*, not its correctness. The narrative was retracted; the body-only design itself was kept and is independently defensible regardless of which exact page prompted it | E4 | `FABLE_REVIEW_SESSION_2026-08-22.md` Area 2; `messaging_whatsapp.py:60-74` | This retraction is itself evidence of process integrity (an incorrect causal claim was found and corrected rather than left standing) — recorded here as a strength, not hidden as a weakness |
| 5 | Failure handling | Defined behavior for partial/complete failure | `browser.close()` in a `finally` block ensures cleanup even if `page.goto`/`screenshot` raises. **F-C4-1 CLOSED this session:** any `playwright.sync_api.Error` (including its `TimeoutError` subclass) raised anywhere inside the probe — launch, navigation, screenshot — is now caught and re-raised as `MessagingError`, matching every other capability module's uniform error-contract pattern | E2 | `messaging_whatsapp.py` (`PlaywrightError` catch); `test_messaging_whatsapp.py` (`test_probe_wraps_playwright_error_as_messagingerror`, hermetic via a patched `sync_playwright`) | Closed. |
| 6 | Recovery | Resume/retry/reconcile/compensate/abort | None — single-shot probe, no persistence, no retry | E0 | — | Same as C6/C9's stateless single-call modules; not necessarily wrong, just undecided |
| 7 | Replay/duplicate semantics | Explicit semantic per call | Each call launches a fresh browser instance; no shared session state between calls, so "replay" is naturally just "run again" — undocumented as a deliberate decision but consistent with the module's stateless design | E1 | — | Undocumented rather than wrong |
| 8 | State | Owner of persisted state | `screenshot_path` is the only artifact written to disk, and it is **caller-supplied and completely unconfined by this module** (already documented, Council, `messaging_whatsapp.py:16-21`) — no `_confine()`-equivalent exists here at all | E1 | `messaging_whatsapp.py:16-21` | Known, documented, unfixed — a caller could point `screenshot_path` anywhere the OS user can write, unlike every filesystem action in `C5-FS-1.0` |
| 9 | Authorization | Step-level tier / approval binding | **N/A — same structural gap as C6/C9 (never a `Step`, never dispatched through `MissionRunner`)** | E0 | — | Consistent with the pattern established in `C6`/`C9` |
| 10 | Audit | Complete, tamper-evident record | None — same root cause | E0 | — | — |
| 11 | Observability | Can actual behavior be established after the fact | `WhatsAppProbeResult` (title, `reached_login_surface`, screenshot path, text excerpt) is real and returned; the screenshot itself is real photographic evidence of what actually rendered | E3 | `messaging_whatsapp.py:44-49` | Strongest observability evidence of the three Wave 2 contracts — a screenshot is harder to fake than a return value |
| 12 | Resource/boundary | Limits on scope | `timeout_ms` bounds the page-load wait; no limit on screenshot file size, no limit on how many browser instances a caller could launch concurrently | E1 | `messaging_whatsapp.py:80,96` | Not previously documented as a resource-boundary question; recorded here (F-C4-2, below) |
| 13 | Independent verification | External check beyond self-report | Fable's own live re-test of the interstitial-title claim (dimension 4) is real independent verification — and it *disproved* part of the original narrative, which is a stronger form of independent verification than confirmation would have been | E4 | `FABLE_REVIEW_SESSION_2026-08-22.md` | — |
| 14 | Mutation testing | Removing the detection logic breaks the tests meant to catch it | **Formally performed this session:** `_detect_login_surface()` mutated to unconditionally return `False`. All 4 "should detect login" tests correctly failed; all "should NOT detect" tests (interstitial, network-error, title-only) correctly unaffected — the negative-case tests are not merely tautological with the positive ones | E4 | `test_messaging_whatsapp.py` (4 tests) | Reverted; full `test_messaging_whatsapp.py` re-run clean (11 passed, 1 deselected) |
| 15 | Evidence provenance | — | §3 below | E2 | this file | — |
| 16 | Certification freshness | — | `capabilities/messaging_whatsapp.py` untracked, unmodified this session | E2 | `git status` | — |

## 3. The credential-equivalence finding (carried forward, restated for completeness)

Already documented (Council, `messaging_whatsapp.py:16-21`), not
rediscovered: a WhatsApp Web screenshot is a **credential-equivalent
artifact** — a QR code is a pairing credential, and a paired session's
screenshot could contain real message content. `screenshot_path` being
caller-supplied and unconfined (dimension 8) compounds this: nothing in
this module treats the file it writes with any elevated handling. Restated
here because this contract's dimension 8/12 evaluation depends on it
directly, not as a new finding.

## 4. The headless-display production blocker (carried forward, restated)

Already documented (Council): `headless=False` requires a real display;
`CLAUDE.md`'s deployment target is a headless Ubuntu 24.04 systemd service
with no display. This is a **second, structurally distinct** blocker from
"no authenticated account" — even a hypothetically authenticated session
could not run this probe unmodified on the documented production target
without adding a virtual display (e.g. Xvfb). Restated for this contract's
completeness.

## 5. Findings

- **F-C4-3 — FIXED this session, found by real mutation testing, and more
  significant than initially assumed.** `screenshot_path` had no upfront
  validation. The expected failure mode (a raw exception leak from a
  malformed path) is **not** what actually happens: Playwright's
  `page.screenshot(path=None, ...)` silently treats `None` as "don't save
  a file" and succeeds anyway, returning a `WhatsAppProbeResult` with
  `screenshot_path=None` and no error — a real **silent-wrong-success**
  case (the same failure class this campaign's directive elsewhere treats
  as most serious), not merely an untested error path. Direct
  reproduction during mutation testing (disabled the new check): the
  `None`-path test took a real 12.6-second browser launch and then
  genuinely did not raise — confirming the silent-success behavior, not a
  crash. (An empty-string path, by contrast, does raise via Playwright's
  own file-write error, correctly caught by F-C4-1's wrapper below — so
  this finding is specific to `None`/non-str values, not empty strings.)
  Fixed: validated up front, before the real browser launch, so a
  malformed caller gets an immediate `MessagingError` instead of an
  ambiguous, silent, screenshot-less "success." Two tests added, both
  hermetic (fail before any browser launch — confirmed by 0.57s total
  runtime for the whole module's 13 tests vs. the mutated run's real
  12.6s).
- **F-C4-1 — FIXED this session.** Unlike every other capability module
  hardened this campaign, `messaging_whatsapp.py` had never received an
  error-wrapping pass. Closed: `probe_whatsapp_web_login_boundary()` now
  wraps any `PlaywrightError` (launch/navigation/screenshot) as
  `MessagingError`; a hermetic test (patched `sync_playwright`, no real
  browser needed) proves the wrapping itself.
- **F-C4-2 (resource/boundary — documented, not fixed):** no limit on
  screenshot file size or concurrent browser-launch count. Recorded so a
  future resource-exhaustion probe has a named target, consistent with
  F-C5-3/F-C9-1's framing for other capabilities.

## 6. Proposed classification (PROPOSAL ONLY)

- **Pre-authentication login-boundary probe:** evidence supports
  approximately **E3–E4** (real browser, real page, strong adversarial
  history including a genuine self-correction). Not GREEN — F-C4-1's
  unwrapped-exception gap and F-C4-2's unbounded resource use remain.
- **The actual product contract (send/receive a message):** **zero
  evidence, zero implementation.** Not "blocked pending evidence" — there
  is no code to evaluate.
- **Recommended terminal disposition today:** **BLOCKED**, matching every
  prior session's classification (`SESSION_HANDOFF_2026-08-22.md` §6,
  `CAMPAIGN_REPORT_SESSION_2026-08-22.md` §I) — genuine external dependency
  (no authenticated account) **plus** a second genuine architectural gap
  (no display on the documented production target) **plus** zero
  implementation of the send/receive contract itself. This is the most
  cleanly BLOCKED of any Wave 1/2 capability — no ordinary engineering
  defect is hiding behind the label.
- **Integration/autonomy status:** INELIGIBLE — same structural gap as
  C6/C9, moot in any case since the product contract has no implementation
  to integrate.

## 7. Wave 2 complete

`C6-RESEARCH-1.0.md`, `C9-SCHEDULING-1.0.md`, `C4-MESSAGING-1.0.md` are now
all written, alongside Wave 1's `C2`/`C3`/`C5`. Per campaign order (doctrine
§21), Wave 3 (`C11A`, `C12A`) is next. `CAMPAIGN_STATE_2026-08-22.md` is
updated separately to reflect this.
