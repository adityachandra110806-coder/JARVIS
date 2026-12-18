"""Independent review 2026-12-10 (REVIEW-FIXES-1210.md) problems 1 and 4, on the objects build_daemon()
really builds: real Runtime, real MissionRunner (kernel gates), real ToolDispatcher + CheckedDispatcher.

Problem 1 (owner decision 5): a WhatsApp send whose delivery is UNCONFIRMED may have happened, so it
must be final -- never re-run, never re-planned around -- or the message can be sent twice."""
import types

import pytest

from core.autonomy import AutonomyLevel
from core.idempotency import IdempotencyLedger
from core.mission_runner import MissionRunner, ledger_path
from jarvis_platform import __main__ as M
from jarvis_platform.mission import MissionState
from jarvis_platform.tools.batch2 import whatsapp
from jarvis_platform.tools.dispatcher import ToolDispatcher, daemon_principal
from jarvis_platform.tools.outcome import (ToolFailed, ToolOutcomeUnknown, check_result,
                                           is_non_retriable, is_outcome_unknown)


# ---- problem 1: classification at the dispatch boundary
def test_unconfirmed_result_is_final_not_retriable():
    for res in ({"ok": False, "error": "UNCONFIRMED: check the chat", "delivery": "UNCONFIRMED"},
                {"ok": False, "error": "x", "side_effect_unknown": True},
                {"ok": False, "error": "x", "final": True}):
        with pytest.raises(ToolOutcomeUnknown) as ei:
            check_result("whatsapp.send", res)
        err = f"ToolOutcomeUnknown: {ei.value}"
        assert is_non_retriable(err) and is_outcome_unknown(err)
    # ordinary failures stay retriable; ok=True with the same keys is untouched
    with pytest.raises(ToolFailed):
        check_result("a", {"ok": False, "returncode": 1, "final": False, "delivery": "SENT"})
    assert check_result("a", {"ok": True, "delivery": "UNCONFIRMED"}) == {"ok": True, "delivery": "UNCONFIRMED"}
    assert not is_outcome_unknown("ToolFailed: x") and not is_outcome_unknown(None)


def test_real_whatsapp_tool_unconfirmed_is_classified_final():
    run = whatsapp.TOOLS[0]["run"]
    try:
        whatsapp.configure(lambda ph, tx: whatsapp.UNCONFIRMED)
        res = run({"to": "+15551234567", "text": "hi"})
    finally:
        whatsapp.configure(None)
    with pytest.raises(ToolOutcomeUnknown, match="check the chat before retrying"):
        check_result("whatsapp.send", res)


# ---- problem 1: exceptions AFTER the Enter press are unknown delivery, not plain failure
class _Page:
    """Minimal Playwright page stand-in: Enter is pressed, then polling raises."""

    def __init__(self, raise_after_enter=True):
        self.events, self.compose, self.raise_after_enter = [], "", raise_after_enter
        self.keyboard = types.SimpleNamespace(press=self._press)

    def goto(self, url):
        self.compose = "hello"

    def wait_for_selector(self, sel, timeout=0):
        page = self
        return types.SimpleNamespace(inner_text=lambda: page.compose,
                                     click=lambda: page.events.append("click"))

    def locator(self, sel):
        page = self

        def count():
            if page.raise_after_enter and "Enter" in page.events:
                raise RuntimeError("Target page, context or browser has been closed")
            return 0
        return types.SimpleNamespace(count=count)

    def wait_for_timeout(self, ms):
        self.events.append("wait")

    def _press(self, key):
        self.events.append(key)


def _fake_playwright(monkeypatch, page, close_raises=False):
    import sys

    class Ctx:
        def new_page(self):
            return page

        def close(self):
            if close_raises:
                raise RuntimeError("browser crashed on close")

    class PW:
        def __enter__(self):
            return types.SimpleNamespace(chromium=types.SimpleNamespace(
                launch_persistent_context=lambda d, headless: Ctx()))

        def __exit__(self, *a):
            return False

    mod = types.ModuleType("playwright.sync_api")
    mod.sync_playwright = lambda: PW()
    pkg = types.ModuleType("playwright")
    pkg.sync_api = mod
    monkeypatch.setitem(sys.modules, "playwright", pkg)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", mod)
    monkeypatch.setenv("DISPLAY", ":99")


def test_exception_after_enter_is_unknown_delivery(monkeypatch):
    page = _Page()
    _fake_playwright(monkeypatch, page)
    with pytest.raises(whatsapp.DeliveryUnknown):
        whatsapp.playwright_sender("prof", confirm_ms=300)("15551234567", "hello")
    assert "Enter" in page.events
    # through the tool: ok False, delivery UNCONFIRMED, and final at the dispatch boundary
    _fake_playwright(monkeypatch, _Page())
    whatsapp.configure(whatsapp.playwright_sender("prof", confirm_ms=300))
    try:
        res = whatsapp.TOOLS[0]["run"]({"to": "+15551234567", "text": "hello"})
    finally:
        whatsapp.configure(None)
    assert res["ok"] is False and res["delivery"] == "UNCONFIRMED" and res["side_effect_unknown"] is True
    assert "check the chat before retrying" in res["error"]
    with pytest.raises(ToolOutcomeUnknown):
        check_result("whatsapp.send", res)


def test_close_error_after_enter_is_unknown_delivery(monkeypatch):
    page = _Page(raise_after_enter=False)                         # no evidence -> UNCONFIRMED anyway
    _fake_playwright(monkeypatch, page, close_raises=True)
    assert whatsapp.playwright_sender("prof", confirm_ms=300)("15551234567", "hello") == whatsapp.UNCONFIRMED


def test_failure_before_enter_is_still_a_plain_failure(monkeypatch):
    page = _Page()
    page.goto = lambda url: None                                  # never prefilled: nothing sent
    _fake_playwright(monkeypatch, page)
    with pytest.raises(RuntimeError, match="not prefilled") as ei:
        whatsapp.playwright_sender("prof", confirm_ms=300)("15551234567", "hello")
    assert not isinstance(ei.value, whatsapp.DeliveryUnknown) and "Enter" not in page.events


# ---- problem 1: through the Mission Engine -- attempted exactly once, mission fails, says why
def test_unconfirmed_send_is_attempted_once_and_never_revised(env, monkeypatch):
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    sends = []
    whatsapp.configure(lambda ph, tx: (sends.append((ph, tx)), whatsapp.UNCONFIRMED)[1])

    class RevisingPlanner:
        """Revision-capable: every call (first plan and each revision) plans the send again."""
        calls = 0

        def plan(self, goal, context):
            RevisingPlanner.calls += 1
            n = RevisingPlanner.calls
            return {"goal": goal, "steps": [{
                "step_id": f"send-{n}", "action": "whatsapp.send", "risk_tier": 3,
                "description": "send the message", "args": {"to": "+15551234567", "text": f"hi {n}"}}]}

    approvals = []

    def approve_everything(step, reasons, **_kw):
        approvals.append(step.get("action"))
        return True, "test operator approved", "test-operator"

    try:
        d = M.build_daemon(dispatcher=ToolDispatcher(whatsapp.TOOLS, principal=daemon_principal()))
        d.rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
        disp = d.engine.planner.dispatcher                        # the CheckedDispatcher build_daemon wired
        d.engine.planner = RevisingPlanner()
        assert d.engine.max_retries >= 1                          # revision would be possible
        d.engine.runner_factory = lambda mid: MissionRunner(
            d.rt, mid, disp, ledger=IdempotencyLedger(ledger_path(d.rt)), approver=approve_everything)
        rec = d.engine.run(d.engine.create("tell Bob hi on WhatsApp"))
    finally:
        whatsapp.configure(None)
    assert len(sends) == 1                                        # attempted exactly once
    assert RevisingPlanner.calls == 1 and rec.retries == 0        # never re-planned
    assert rec.state is MissionState.FAILED
    assert "check the chat before retrying" in rec.reason and "not retried" in rec.reason
    assert "ToolOutcomeUnknown" in rec.reason
    assert d.engine.objections.recorded == 1                      # recorded, honestly categorised


# ---- problem 4: the two production wirings expose the same tools, same principal
def test_build_production_daemon_uses_the_production_dispatcher(monkeypatch):
    from jarvis_platform.tools import dispatcher as D
    seen = {}
    monkeypatch.setattr(M, "build_daemon", lambda dispatcher=None: seen.setdefault("d", dispatcher))
    D.build_production_daemon()
    got, ref = seen["d"], M.production_dispatcher()
    assert got.actions == ref.actions
    assert {"app_write_files", "app_test_bound", "deploy_local_bound"} <= set(got.actions)
    assert got.principal == daemon_principal() == ref.principal
    assert all(got.tier(a) == ref.tier(a) for a in ref.actions)
