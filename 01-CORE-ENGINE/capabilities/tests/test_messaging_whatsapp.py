import os

import pytest

from capabilities.messaging_whatsapp import (
    MessagingError,
    WhatsAppProbeResult,
    _detect_login_surface,
    probe_whatsapp_web_login_boundary,
)


# ---------------------------------------------------------------------------
# Hermetic: real decision logic, no network/browser. Added because the prior
# campaign's Fable review found this module had zero hermetic coverage (only
# a @pytest.mark.live test existed, excluded from the default `pytest` run).
# No live account is needed to exercise the boundary this logic actually
# decides.
# ---------------------------------------------------------------------------

def test_detect_login_surface_false_when_only_title_says_whatsapp():
    # Robustness property: title alone must never be sufficient, regardless
    # of what any specific real page's title happens to be — see
    # _detect_login_surface's docstring for the corrected history of why
    # (an earlier version relied on title; the specific real-page claim
    # that motivated dropping it was later found not to independently
    # reproduce — see test below).
    assert _detect_login_surface("WhatsApp", "loading...") is False


def test_detect_login_surface_true_when_body_mentions_scan():
    assert _detect_login_surface("Untitled", "Scan the QR code with your phone") is True


def test_detect_login_surface_true_when_body_mentions_qr():
    assert _detect_login_surface("Untitled", "Point your camera at this QR image") is True


def test_detect_login_surface_true_when_body_mentions_log_in():
    assert _detect_login_surface("Untitled", "please Log in to continue") is True


def test_detect_login_surface_false_on_unsupported_browser_interstitial():
    # Real page this probe can land on per the module docstring: WhatsApp's
    # own browser-support check, shown instead of the QR surface when
    # headless=True is used. The body text below is real, captured by an
    # independent Fable live re-test (2026-08-22,
    # FABLE_REVIEW_SESSION_2026-08-22.md Area 2): three separate real
    # headless=True runs against https://web.whatsapp.com all landed here
    # with this exact body text and an EMPTY title (not "WhatsApp" — an
    # earlier, uncorrected version of this comment claimed otherwise; that
    # claim did not independently reproduce and is retracted). `title="?"`
    # is used here anyway, deliberately, as the defensive/robustness case:
    # even a title that happened to be misleading must not flip this
    # result — see test_detect_login_surface_false_when_only_title_says_whatsapp
    # for that property in isolation.
    title = "?"
    body = "WhatsApp works with Google Chrome 100+. Update Google Chrome."
    assert _detect_login_surface(title, body) is False


def test_detect_login_surface_false_on_unsupported_browser_interstitial_real_empty_title():
    # The actual real title Fable observed live, three times, with two
    # methodologies (polling page.title(), inspecting raw HTML for a
    # <title> tag at all): the empty string.
    body = "WhatsApp works with Google Chrome 100+. Update Google Chrome."
    assert _detect_login_surface("", body) is False


def test_detect_login_surface_false_on_generic_network_error_page():
    # A DNS failure / connection-refused page has neither a WhatsApp title
    # nor any login-surface keyword in its body.
    assert _detect_login_surface("This site can't be reached", "ERR_CONNECTION_REFUSED") is False


def test_detect_login_surface_is_case_insensitive():
    assert _detect_login_surface("WHATSAPP", "SCAN this code") is True


def test_whatsapp_probe_result_is_a_plain_dataclass_with_expected_fields():
    result = WhatsAppProbeResult(
        title="WhatsApp",
        reached_login_surface=True,
        screenshot_path="/tmp/shot.png",
        visible_text_excerpt="Scan the QR code",
    )
    assert result.title == "WhatsApp"
    assert result.reached_login_surface is True
    assert result.screenshot_path == "/tmp/shot.png"
    assert result.visible_text_excerpt == "Scan the QR code"


def test_messaging_error_is_a_runtime_error_subclass():
    assert issubclass(MessagingError, RuntimeError)


# ---------------------------------------------------------------------------
# C4-MESSAGING-1.0 contract review, F-C4-1: a raw Playwright exception
# (TimeoutError/Error) previously propagated unwrapped from
# probe_whatsapp_web_login_boundary — inconsistent with every other
# capability module's uniform *Error contract. Hermetic: no
# network/browser needed to prove the wrapping itself works, since
# sync_playwright() is patched to raise before any real launch happens.
# ---------------------------------------------------------------------------


def test_probe_rejects_non_str_screenshot_path():
    # Validated before any browser launch, so this is hermetic (no
    # network/browser needed).
    with pytest.raises(MessagingError):
        probe_whatsapp_web_login_boundary(None)


def test_probe_rejects_empty_screenshot_path():
    with pytest.raises(MessagingError):
        probe_whatsapp_web_login_boundary("")


def test_probe_wraps_playwright_error_as_messagingerror(tmp_path, monkeypatch):
    pytest.importorskip("playwright", reason="requires playwright (optional; capabilities/requirements.txt)")
    import capabilities.messaging_whatsapp as mod

    class _FakeContext:
        def __enter__(self):
            raise mod.PlaywrightError("real browser could not be launched")

        def __exit__(self, *exc_info):
            return False

    monkeypatch.setattr(mod, "sync_playwright", lambda: _FakeContext())
    with pytest.raises(MessagingError):
        probe_whatsapp_web_login_boundary(str(tmp_path / "shot.png"))


def test_probe_honours_a_module_level_playwright_error(tmp_path, monkeypatch):
    # REVIEW-wp00b finding 6: after the lazy import, a module-level
    # `PlaywrightError` (set by a test) must still be the class the probe
    # catches, as it was when the name was a top-level import. Hermetic and
    # independent of playwright being installed: the loader is replaced.
    import capabilities.messaging_whatsapp as mod

    class _LoaderError(Exception):
        pass

    class _PatchedError(Exception):
        pass

    class _FakeContext:
        def __enter__(self):
            raise _PatchedError("patched error class was raised")

        def __exit__(self, *exc_info):
            return False

    monkeypatch.setattr(mod, "_load_playwright", lambda: (_LoaderError, lambda: _FakeContext()))
    # Set explicitly: a real `sync_playwright` left in the module globals by
    # an earlier test must never be used here (it would launch a browser).
    monkeypatch.setattr(mod, "sync_playwright", lambda: _FakeContext(), raising=False)
    monkeypatch.setattr(mod, "PlaywrightError", _PatchedError, raising=False)
    with pytest.raises(MessagingError, match="WhatsApp probe failed: patched error class"):
        probe_whatsapp_web_login_boundary(str(tmp_path / "shot.png"))


# ---------------------------------------------------------------------------
# Live: real browser + real network to web.whatsapp.com. Excluded from the
# default hermetic `pytest` run by pytest.ini's `addopts = -m "not live"`.
# ---------------------------------------------------------------------------

@pytest.mark.live
def test_real_browser_reaches_whatsapp_qr_login_surface(tmp_path):
    pytest.importorskip("playwright", reason="requires playwright (optional; capabilities/requirements.txt)")
    shot = str(tmp_path / "whatsapp_probe.png")
    result = probe_whatsapp_web_login_boundary(shot)
    assert result.reached_login_surface is True
    assert os.path.getsize(shot) > 0
    assert "scan" in result.visible_text_excerpt.lower()
