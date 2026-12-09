"""WhatsApp send via WhatsApp Web (Playwright, persistent profile). Tier 3 always.

First-time QR scan is manual (run headed once). Playwright is lazily imported.
"""
from __future__ import annotations

import os
import re
from typing import Any, Callable, Optional
from urllib.parse import quote

from ._common import fail, ok, safe, tool

PROFILE_ENV = "JARVIS_WHATSAPP_PROFILE"
_PHONE = re.compile(r"^\+?[0-9]{7,15}$")
MAX_LEN = 4000


def normalize_phone(raw: str) -> str:
    s = re.sub(r"[\s\-().]", "", str(raw))
    if not _PHONE.match(s):
        raise ValueError("invalid phone number")
    return s.lstrip("+")


def default_profile_dir() -> str:
    return os.environ.get(PROFILE_ENV) or os.path.join(os.path.expanduser("~"), ".jarvis", "whatsapp-profile")


def playwright_sender(profile_dir: str, headless: bool = True, timeout_ms: int = 60000,
                      base_url: str = "https://web.whatsapp.com"):
    def send(phone: str, text: str) -> None:
        from playwright.sync_api import sync_playwright  # lazy
        with sync_playwright() as pw:
            ctx = pw.chromium.launch_persistent_context(profile_dir, headless=headless)
            try:
                page = ctx.new_page()
                page.goto(f"{base_url.rstrip('/')}/send?phone={phone}&text={quote(text)}")
                box = page.wait_for_selector('footer div[contenteditable="true"]', timeout=timeout_ms)
                if box is None:
                    raise RuntimeError("not logged in: scan QR manually once (headed profile)")
                page.keyboard.press("Enter")
                page.wait_for_timeout(1500)
            finally:
                ctx.close()
    return send


_SENDER: Optional[Callable[[str, str], None]] = None


def configure(sender: Optional[Callable[[str, str], None]]) -> None:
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
    sender(phone, text)
    return ok(to=phone, chars=len(text))


TOOLS = [tool("whatsapp.send", 3, ["messaging.whatsapp"], _send,
              "Send a WhatsApp message via WhatsApp Web (tier 3, needs approval).")]
