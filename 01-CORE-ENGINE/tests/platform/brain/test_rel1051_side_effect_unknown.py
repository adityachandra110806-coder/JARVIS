"""JV-REL-1051 (COUNCIL-fix1215-w3 item 18): a side effect that may already have happened is
`side_effect_unknown` (final at the dispatch boundary, never retried or revised), not an
ordinary retriable failure.

Covered: partial typing halted between chunks, a double-click halted between its two clicks,
and a Home Assistant POST that may have reached the server -- each through the tool, through
the dispatch boundary (check_result), and through the Mission Engine with a revision-capable
planner (attempted once, zero retries). Negative cases: a halt before any input, and a
confirmed pre-send Home Assistant failure, stay ordinary failures.

SIMULATED: the desktop backend, the tool-level kill switch and the HTTP transport are fakes.
"""
import pytest

from core.autonomy import AutonomyLevel
from core.idempotency import IdempotencyLedger
from core.mission_runner import MissionRunner, ledger_path
from jarvis_platform import __main__ as M
from jarvis_platform.mission import MissionState
from jarvis_platform.tools import computer as C
from jarvis_platform.tools.batch2 import smarthome
from jarvis_platform.tools.dispatcher import ToolDispatcher, daemon_principal
from jarvis_platform.tools.outcome import ToolFailed, ToolOutcomeUnknown, check_result
from tests.platform.tools1.test_computer_p4 import FakeKS, backend, sends

TYPE = next(t["run"] for t in C.TOOLS if t["action"] == "computer.type")
CLICK = next(t["run"] for t in C.TOOLS if t["action"] == "computer.click")
CONTROL = next(t["run"] for t in smarthome.TOOLS if t["action"] == "smarthome.control")
LIGHT = {"domain": "light", "service": "turn_on", "entity_id": "light.kitchen"}


def _with_desktop(ks, fn, args):
    be = backend()
    C.configure(backend=be, kill_switch=ks)
    try:
        return fn(dict(args)), be
    finally:
        C.configure(None, None)


# ------------------------------------------------------------------ computer: tool level
def test_type_partial_halt_is_side_effect_unknown():
    res, be = _with_desktop(FakeKS(after=2), TYPE, {"text": "x" * (C.CHUNK * 4)})
    assert res["ok"] is False and res["halted"] is True
    assert res["typed"] == 2 * C.CHUNK and res["side_effect_unknown"] is True
    assert len(sends(be.user32)) == 2
    with pytest.raises(ToolOutcomeUnknown):
        check_result("computer.type", res)


def test_type_halt_before_first_chunk_stays_ordinary():
    res, be = _with_desktop(FakeKS(halted=True), TYPE, {"text": "hello"})
    assert res["ok"] is False and res["halted"] is True and res["typed"] == 0
    assert "side_effect_unknown" not in res and be.user32.log == []
    with pytest.raises(Exception) as caught:          # the existing halted classification
        check_result("computer.type", res)
    assert not isinstance(caught.value, ToolOutcomeUnknown)


def test_double_click_halted_between_clicks_is_side_effect_unknown():
    # checks: before the move, before click 1 -> running; before click 2 -> halted
    res, be = _with_desktop(FakeKS(after=2), CLICK, {"x": 5, "y": 5, "double": True})
    assert res["ok"] is False and res["halted"] is True
    assert res["clicked"] == 1 and res["side_effect_unknown"] is True
    with pytest.raises(ToolOutcomeUnknown):
        check_result("computer.click", res)


def test_click_halt_before_input_stays_ordinary():
    res, be = _with_desktop(FakeKS(halted=True), CLICK, {"x": 5, "y": 5, "double": True})
    assert res["ok"] is False and res.get("halted") is True
    assert "side_effect_unknown" not in res and be.user32.log == []


# ------------------------------------------------------------------ smart home: tool level
class ReadTimeout(Exception):
    """Same class name as requests.exceptions.ReadTimeout: raised after the request was sent."""


class ConnectTimeout(Exception):
    """Same class name as requests.exceptions.ConnectTimeout: never connected."""


class NewConnectionError(Exception):
    pass


class MaxRetryError(Exception):
    def __init__(self, reason):
        super().__init__("max retries")
        self.reason = reason


class Resp:
    def __init__(self, status=200, body=None, bad_json=False):
        self.status_code, self._body, self._bad = status, body or [], bad_json

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        if self._bad:
            raise ValueError("not JSON")
        return self._body


class Http:
    def __init__(self, outcome):
        self.outcome, self.posts = outcome, 0

    def post(self, url, headers=None, json=None, timeout=None, **kw):   # allow_redirects (JV-SEC-513)
        self.posts += 1
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


def _control(outcome, token="tok"):
    http = Http(outcome)
    smarthome.configure(smarthome.HomeAssistant("https://ha", token, http))
    try:
        return CONTROL(dict(LIGHT)), http
    finally:
        smarthome.configure(None)


@pytest.mark.parametrize("outcome", [
    ReadTimeout("read timed out"),
    ConnectionError("Connection aborted: RemoteDisconnected"),
    Resp(status=502),
    Resp(status=200, bad_json=True),
], ids=["read-timeout", "connection-aborted", "http-5xx", "unreadable-2xx"])
def test_smarthome_ambiguous_post_is_side_effect_unknown(outcome):
    res, http = _control(outcome)
    assert http.posts == 1
    assert res["ok"] is False and res["side_effect_unknown"] is True
    assert res["error"].startswith("UNCONFIRMED:")
    with pytest.raises(ToolOutcomeUnknown):
        check_result("smarthome.control", res)


@pytest.mark.parametrize("outcome", [
    ConnectTimeout("connect timed out"),
    ConnectionError(MaxRetryError(NewConnectionError("connection refused"))),
    Resp(status=401),
], ids=["connect-timeout", "connection-refused", "http-4xx"])
def test_smarthome_confirmed_pre_send_or_refused_stays_ordinary(outcome):
    res, _ = _control(outcome)
    assert res["ok"] is False and "side_effect_unknown" not in res
    with pytest.raises(ToolFailed):
        check_result("smarthome.control", res)


def test_smarthome_no_token_is_ordinary_and_never_posts(monkeypatch):
    monkeypatch.setattr(smarthome, "get_secret", lambda name: None)
    res, http = _control(Resp(), token=None)
    assert res["ok"] is False and "side_effect_unknown" not in res and http.posts == 0


def test_smarthome_real_requests_classification():
    requests = pytest.importorskip("requests")
    from urllib3.exceptions import MaxRetryError as U3Max, NewConnectionError as U3New
    refused = requests.exceptions.ConnectionError(U3Max(None, "/x", U3New(None, "refused")))
    assert smarthome._never_sent(requests.exceptions.ConnectTimeout("x"))
    assert smarthome._never_sent(refused)
    assert not smarthome._never_sent(requests.exceptions.ReadTimeout("x"))
    assert not smarthome._never_sent(requests.exceptions.ConnectionError("Connection aborted."))


# ------------------------------------------------------------------ through the Mission Engine
def _engine_run(env, tools, planned_step, setup=None):
    class RevisingPlanner:
        calls = 0

        def plan(self, goal, context):
            RevisingPlanner.calls += 1
            step = dict(planned_step, step_id=f"s-{RevisingPlanner.calls}")
            return {"goal": goal, "steps": [step]}

    def approve_everything(step, reasons, **_kw):
        return True, "test operator approved", "test-operator"

    d = M.build_daemon(dispatcher=ToolDispatcher(tools, principal=daemon_principal()))
    d.rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    if setup is not None:
        setup()                                          # after build_daemon's own wiring
    disp = d.engine.planner.dispatcher
    d.engine.planner = RevisingPlanner()
    assert d.engine.max_retries >= 1                     # a revision would be possible
    d.engine.runner_factory = lambda mid: MissionRunner(
        d.rt, mid, disp, ledger=IdempotencyLedger(ledger_path(d.rt)), approver=approve_everything)
    rec = d.engine.run(d.engine.create("REL-1051 test goal"))
    return rec, RevisingPlanner.calls


def test_partial_typing_through_engine_is_attempted_once_and_never_revised(env, monkeypatch):
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    be = backend()
    try:
        rec, plans = _engine_run(env, C.TOOLS, {
            "action": "computer.type", "risk_tier": 3, "description": "type the note",
            "args": {"text": "x" * (C.CHUNK * 4)}},
            setup=lambda: C.configure(backend=be, kill_switch=FakeKS(after=2)))
    finally:
        C.configure(None, None)
    assert plans == 1 and rec.retries == 0 and rec.state is MissionState.FAILED
    assert "ToolOutcomeUnknown" in rec.reason
    assert len(sends(be.user32)) == 2                    # the two chunks, never re-typed


def test_ambiguous_smarthome_post_through_engine_is_attempted_once(env, monkeypatch):
    monkeypatch.setenv("JARVIS_PLANNER_PROVIDER", "fake")
    http = Http(ReadTimeout("read timed out"))
    smarthome.configure(smarthome.HomeAssistant("https://ha", "tok", http))
    try:
        rec, plans = _engine_run(env, smarthome.TOOLS, {
            "action": "smarthome.control", "risk_tier": 2, "description": "light on",
            "args": dict(LIGHT)})
    finally:
        smarthome.configure(None)
    assert http.posts == 1 and plans == 1 and rec.retries == 0
    assert rec.state is MissionState.FAILED and "ToolOutcomeUnknown" in rec.reason
