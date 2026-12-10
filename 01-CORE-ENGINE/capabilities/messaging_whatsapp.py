"""Messaging automation (WhatsApp via UI automation) — Capability #4 MMI.

No authenticated WhatsApp account/session is available in this automation
environment, and this module must not, and does not, attempt to bypass
authentication or substitute the official WhatsApp Business API for the
UI-automation capability the campaign directive specifically asked for.

What IS real here: Playwright (installed this campaign, along with its
Chromium binary) genuinely launches a real browser, navigates to the real
`web.whatsapp.com`, and waits for the real login surface to render. That is
the actual, reproducible boundary this capability hits — captured as a
screenshot and the real page title/visible-text evidence — not a guess
about what the page would show.

Two additional honest notes (independent Council architectural review,
COUNCIL_REVIEW_2026-08-22.md), neither fixed here:
1. `screenshot_path` is caller-supplied and unconfined by this module — and
   a WhatsApp Web screenshot is a credential-equivalent artifact (a QR code
   is a pairing credential; a paired session's screenshot could contain
   real message content). Callers should treat the resulting file with the
   same care as a credential, not as an ordinary debug image.
2. This probe launches `headless=False` (a real, visible browser window —
   required because WhatsApp rejects both headless builds; see below).
   `CLAUDE.md` states the deployment target is Ubuntu 24.04 with "daemon
   runs as an unprivileged systemd service" — a headless server with no
   display. The fix that lets this probe reach the QR page at all is
   therefore not viable on the documented production target without also
   adding a virtual display (e.g. Xvfb) to that deployment — a real,
   separate, unrecorded blocker distinct from "no authenticated account."
"""

from __future__ import annotations

from dataclasses import dataclass

class MessagingError(RuntimeError):
    pass


def _load_playwright():
    """AUD-1211-023: playwright is an OPTIONAL dependency, imported lazily so
    that importing this module works on a host without it. A missing
    playwright is reported as MessagingError at call time (the probe fails;
    nothing is simulated)."""
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError as exc:
        raise MessagingError(
            f"playwright is not installed; the WhatsApp probe is unavailable: {exc}"
        ) from exc
    return Error, sync_playwright


def __getattr__(name: str):
    # PEP 562: keeps `module.PlaywrightError` / `module.sync_playwright`
    # readable (and monkeypatchable) exactly as when they were top-level
    # imports, without importing playwright at module import time.
    if name in ("PlaywrightError", "sync_playwright"):
        try:
            error_cls, sync_pw = _load_playwright()
        except MessagingError as exc:
            raise AttributeError(str(exc)) from exc
        return error_cls if name == "PlaywrightError" else sync_pw
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


@dataclass
class WhatsAppProbeResult:
    title: str
    reached_login_surface: bool
    screenshot_path: str
    visible_text_excerpt: str


def _detect_login_surface(title: str, body_text: str) -> bool:
    """Pure decision logic for "did the page we landed on look like the
    WhatsApp Web login/QR surface" — split out from the live browser probe
    so this specific, real contract boundary can be exercised hermetically
    (no network/browser) with both real positive and real negative cases,
    e.g. WhatsApp's own "unsupported browser" interstitial, which is a real
    page this probe can land on (see module docstring) and must NOT count
    as having reached the login surface.

    Deliberately does NOT check the page title. An earlier version of this
    function OR'd in a title check on the theory that the real
    "unsupported browser" interstitial (the page headless=True is rejected
    to — see module docstring) also titles itself "WhatsApp", making a
    title-based check unable to distinguish it from the real QR login
    surface. CORRECTION (independent Fable review, 2026-08-22,
    FABLE_REVIEW_SESSION_2026-08-22.md Area 2): a live re-test found the
    real interstitial's title is actually the empty string, not "WhatsApp"
    — so that specific factual claim does not reproduce and should not be
    treated as settled (WhatsApp's page is not under this repo's control
    and could differ by A/B cohort, region, or date; this was not
    re-verified further). The body-only design is kept regardless — it is
    still the more robust check on its own merits, title aside — but the
    causal "found this exact defect" narrative is retracted, not restated
    as fact.
    """
    body_lower = body_text.lower()
    return "scan" in body_lower or "qr" in body_lower or "log in" in body_lower


def probe_whatsapp_web_login_boundary(screenshot_path: str, timeout_ms: int = 30000) -> WhatsAppProbeResult:
    """Launches a real browser, navigates to the real WhatsApp Web login
    page, and stops there — no authentication is attempted or bypassed."""
    if not isinstance(screenshot_path, str) or not screenshot_path:
        # Landed while extending this campaign's mutation-testing
        # coverage to this module for consistency with the other
        # capabilities' str-argument checks: validated up front, before a
        # real (slow) browser launch is even attempted, so a malformed
        # caller gets an immediate MessagingError instead of failing deep
        # inside a real network operation for an unrelated reason.
        raise MessagingError(
            f"screenshot_path must be a non-empty str, got {screenshot_path!r}"
        )
    _default_error, _default_sync_playwright = _load_playwright()
    # A module-level `sync_playwright` / `PlaywrightError` (set by a test)
    # takes precedence, exactly as when both were top-level imports.
    sync_playwright = globals().get("sync_playwright", _default_sync_playwright)
    PlaywrightError = globals().get("PlaywrightError", _default_error)
    try:
        with sync_playwright() as p:
            # Found by running this probe for real, twice: BOTH Playwright's
            # headless-shell build AND full Chromium in headless=True mode get
            # rejected by WhatsApp Web's own browser-support check ("WhatsApp
            # works with Google Chrome 100+ ... update your browser") instead
            # of showing the QR page — real automation-detection, not a
            # missing feature. `headless=False` (a real, visible browser
            # window, still fully scriptable) reaches the actual QR login
            # surface. This does not touch or bypass authentication — it only
            # changes which page renders before any login step.
            browser = p.chromium.launch(headless=False, channel="chromium")
            try:
                page = browser.new_page()
                page.goto("https://web.whatsapp.com", timeout=timeout_ms, wait_until="domcontentloaded")
                page.wait_for_timeout(4000)  # let the SPA render its login surface
                title = page.title()
                body_text = page.inner_text("body")[:500]
                reached_login = _detect_login_surface(title, body_text)
                page.screenshot(path=screenshot_path, full_page=False)
            finally:
                browser.close()
    except PlaywrightError as exc:
        # Landed from C4-MESSAGING-1.0 contract review (F-C4-1): this was
        # the one capability module in the campaign that never received an
        # error-wrapping pass — a raw Playwright TimeoutError/Error (e.g.
        # page.goto() exceeding timeout_ms, or the browser failing to
        # launch) previously propagated unwrapped, inconsistent with every
        # other capability's uniform *Error contract. MessagingError already
        # existed as a class; it was simply never raised anywhere.
        raise MessagingError(f"WhatsApp probe failed: {exc}") from exc

    return WhatsAppProbeResult(
        title=title,
        reached_login_surface=reached_login,
        screenshot_path=screenshot_path,
        visible_text_excerpt=body_text,
    )
