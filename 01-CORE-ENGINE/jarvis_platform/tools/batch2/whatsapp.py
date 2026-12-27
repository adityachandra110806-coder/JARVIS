"""WhatsApp send via WhatsApp Web (Playwright, persistent profile). Tier 3 always.

First-time QR scan is manual. Playwright is lazily imported.

Audit 2026-12-10 (FIX-P4B):
  * The browser is HEADED by default. capabilities/messaging_whatsapp.py records that two real
    runs found both headless modes rejected by WhatsApp Web's own browser-support check, so a
    headless sender aimed at WhatsApp Web is refused up front with a clear error instead of
    timing out. On a display-less Linux host (the Ubuntu deployment target) a headed browser
    needs a virtual display (Xvfb); without DISPLAY the send is refused with that message.
  * A send is reported ok ONLY with evidence: after Enter, a NEW outgoing message bubble must
    appear, with no pending (clock) marker, and the compose box must be empty. Otherwise the
    result is UNCONFIRMED (ok False) -- never "ok" on the strength of "Enter was pressed".
  * UNVERIFIED AGAINST LIVE WHATSAPP WEB: the selectors below (compose box, outgoing bubble,
    pending icon) and the whole flow have only been exercised against fakes and the sim's
    local HTML page. No real WhatsApp account has ever been driven by this code.
"""
from __future__ import annotations

import os
import re
import sys
from typing import Any, Callable, Optional
from urllib.parse import quote, urlsplit

from ._common import fail, ok, safe, tool

PROFILE_ENV = "JARVIS_WHATSAPP_PROFILE"
_PHONE = re.compile(r"^\+?[0-9]{7,15}$")
MAX_LEN = 4000

SENT, UNCONFIRMED = "SENT", "UNCONFIRMED"
DEFAULT_HEADLESS = False
COMPOSE_SEL = 'footer div[contenteditable="true"]'
OUT_SEL = "div.message-out"                                    # an outgoing message bubble
PENDING_SEL = 'div.message-out span[data-icon="msg-time"]'     # clock icon: not yet accepted
POLL_MS = 250


def normalize_phone(raw: str) -> str:
    s = re.sub(r"[\s\-().]", "", str(raw))
    if not _PHONE.match(s):
        raise ValueError("invalid phone number")
    return s.lstrip("+")


def default_profile_dir() -> str:
    return os.environ.get(PROFILE_ENV) or os.path.join(os.path.expanduser("~"), ".jarvis", "whatsapp-profile")


def _is_whatsapp_host(base_url: str) -> bool:
    host = (urlsplit(base_url).hostname or "").lower()
    return host == "whatsapp.com" or host.endswith(".whatsapp.com")


def _check_browser_mode(headless: bool, base_url: str) -> None:
    """Refuse, before any browser launch, the modes known not to work."""
    if headless and _is_whatsapp_host(base_url):
        raise RuntimeError("headless browser is rejected by WhatsApp Web (its browser-support check); "
                           "whatsapp.send needs a headed browser: on a server without a display run "
                           "the daemon under Xvfb")
    if not headless and sys.platform.startswith("linux") \
            and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        raise RuntimeError("no display available: WhatsApp Web needs a headed browser; run the daemon "
                           "under Xvfb (e.g. xvfb-run) or set DISPLAY")


def _compose_text(box: Any, after_send: bool = False) -> str:
    try:
        return (box.inner_text() or "").strip()
    except Exception:
        if after_send:          # the box was re-rendered away: cannot tell, treat as not-empty
            return "?"
        raise


class DeliveryUnknown(RuntimeError):
    """Raised by a sender when something failed AFTER the message may have been submitted (the
    Enter press). The send must be reported UNCONFIRMED (final, never retried), not as a plain
    failure: a retry could send the message twice (owner decision 5, 2026-12-10)."""


def deliver(page: Any, timeout_ms: int, confirm_ms: int, state: Optional[dict] = None) -> str:
    """On an opened chat page with the text prefilled: focus, press Enter, look for evidence.

    Returns SENT only when a new outgoing bubble appeared, nothing is pending and the compose
    box emptied within confirm_ms; UNCONFIRMED otherwise. Raises (nothing sent) when the
    compose box never shows up or never gets the prefilled text. Any exception from the Enter
    press onwards raises DeliveryUnknown instead (the message may have gone). `state`, when
    given, gets state["submitted"] = True just before the Enter press.
    """
    box = page.wait_for_selector(COMPOSE_SEL, timeout=timeout_ms)
    if box is None:
        raise RuntimeError("not logged in: scan the QR code manually once (headed profile)")
    waited = 0
    while not _compose_text(box):
        if waited >= confirm_ms:
            raise RuntimeError("compose box not prefilled: nothing was sent")
        page.wait_for_timeout(POLL_MS)
        waited += POLL_MS
    before = page.locator(OUT_SEL).count()
    box.click()                                   # focus the compose box before Enter
    if state is not None:
        state["submitted"] = True
    try:
        page.keyboard.press("Enter")
        waited = 0
        while True:
            if page.locator(OUT_SEL).count() > before and page.locator(PENDING_SEL).count() == 0 \
                    and not _compose_text(box, after_send=True):
                return SENT
            if waited >= confirm_ms:
                return UNCONFIRMED
            page.wait_for_timeout(POLL_MS)
            waited += POLL_MS
    except Exception as exc:
        raise DeliveryUnknown(f"{type(exc).__name__} after the message was submitted") from exc


def playwright_sender(profile_dir: str, headless: bool = DEFAULT_HEADLESS, timeout_ms: int = 60000,
                      base_url: str = "https://web.whatsapp.com", confirm_ms: int = 15000):
    """Returns send(phone, text) -> SENT | UNCONFIRMED. Headed by default (see module docstring);
    headless is accepted only for a non-WhatsApp base_url (a local test page)."""
    def send(phone: str, text: str) -> str:
        _check_browser_mode(headless, base_url)
        from playwright.sync_api import sync_playwright  # lazy
        state: dict = {}
        outcome: list = []
        try:
            with sync_playwright() as pw:
                ctx = pw.chromium.launch_persistent_context(profile_dir, headless=headless)
                try:
                    page = ctx.new_page()
                    page.goto(f"{base_url.rstrip('/')}/send?phone={phone}&text={quote(text)}")
                    outcome.append(deliver(page, timeout_ms, confirm_ms, state))
                finally:
                    ctx.close()
        except DeliveryUnknown:
            raise
        except Exception as exc:
            if outcome:              # deliver() already decided; a later close/teardown error
                return outcome[0]    # does not change what happened to the message
            if state.get("submitted"):
                raise DeliveryUnknown(f"{type(exc).__name__} after the message was submitted") from exc
            raise                    # failed before the Enter press: nothing was sent
        return outcome[0]
    return send


# A sender returns SENT only when it has evidence of delivery; anything else means unconfirmed.
_SENDER: Optional[Callable[[str, str], Any]] = None


def configure(sender: Optional[Callable[[str, str], Any]]) -> None:
    global _SENDER
    _SENDER = sender


def probe(screenshot_path: str, timeout_ms: int = 30000) -> Any:
    """Reuse capabilities' login-boundary probe when present."""
    from capabilities.messaging_whatsapp import probe_whatsapp_web_login_boundary
    return probe_whatsapp_web_login_boundary(screenshot_path, timeout_ms)


@safe
def _send(p: dict) -> dict:
    phone = normalize_phone(p.get("to", ""))
    text = str(p.get("text", ""))
    if not text.strip() or len(text) > MAX_LEN:
        return fail("empty or too long message")
    sender = _SENDER or playwright_sender(default_profile_dir())
    try:
        res = sender(phone, text)
    except DeliveryUnknown as exc:
        # failed after the message may have been submitted: unknown delivery, never a plain
        # (retriable) failure. delivery=UNCONFIRMED makes the dispatch boundary treat it as final.
        return fail(f"UNCONFIRMED: {str(exc)[:120]}; the message may have been sent; check the "
                    "chat before retrying (a retry may send it twice)",
                    delivery=UNCONFIRMED, side_effect_unknown=True, to=phone)
    if not (isinstance(res, str) and res == SENT):
        return fail("UNCONFIRMED: the message was submitted but no delivery evidence was seen; "
                    "check the chat before retrying (a retry may send it twice)",
                    delivery=UNCONFIRMED, side_effect_unknown=True, to=phone)
    return ok(to=phone, chars=len(text), delivery=SENT)


TOOLS = [tool("whatsapp.send", 3, ["messaging.whatsapp"], _send,
              "Send a WhatsApp message via WhatsApp Web (tier 3, needs approval).")]
