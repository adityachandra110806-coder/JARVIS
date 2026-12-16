"""AUD-1211-009 / AUD-1211-010 (roadmap WP-00c, Owner Decision 39).

009: POST /api/halt used to answer 500 {"error": "TripPersistenceError"} on a host where the
     durable halt sinks cannot be confirmed (every Windows host; any host without the B6 root
     provisioning). The kernel latches the process BEFORE it raises, so the system IS halted.
     The route now answers 200 halted:true durable:false + a warning, and writes an audit row
     when it can. It never answers halted:false.
010: POST/GET /api/autonomy answer 503 "autonomy store unavailable" when the Runtime has no dial
     (store not opened) or the dial raises, instead of 500.

The kill switches below are test doubles EXCEPT in the two `real_kill_switch` tests, which use
the kernel KillSwitch: one unprovisioned (the host case from the audit) and one with the TEST-ONLY
emulated B6 binding from tests/platform/_b6_test_binding.py.
"""
import json
import os
import sqlite3
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from core.audit_log import AuditLog
from core.autonomy import AutonomyDial, AutonomyLevel, AutonomyViolation
from core.safety import KillSwitch, SinkResult, TripPersistenceError, TripResult
from jarvis_platform.api import ApiContext, make_server
from jarvis_platform.api import server as S
from jarvis_platform.daemon import DaemonState

TOK = "t" * 40


def trip_error(confirmed: int) -> TripPersistenceError:
    ok, bad = SinkResult("CONFIRMED", "commit", 1), SinkResult("FAILED", "binding", None, "OSError")
    code = ("NO_DURABLE_HALT_CONFIRMED", "HALT_PERSIST_DEGRADED")[confirmed]
    return TripPersistenceError(TripResult(code, "c0ffee", None, ok if confirmed else bad, bad))


class FakeSwitch:
    """latch_first=True models the kernel contract: trip() latches, then raises."""

    def __init__(self, raises=None, latch_first=True, status_raises=False):
        self.raises, self.latch_first, self.status_raises = raises, latch_first, status_raises
        self.halted, self.calls = False, []

    def trip(self, reason, by="operator"):
        self.calls.append((reason, by))
        if self.latch_first:
            self.halted = True
        if self.raises is not None:
            raise self.raises

    def status(self):
        if self.status_raises:
            raise OSError("cannot read")
        return SimpleNamespace(halted=self.halted, detail="")


class BrokenAudit:
    conn = None

    def record_authorization(self, *a, **k):
        raise sqlite3.OperationalError("readonly database")


class Api:
    def __init__(self, rt):
        self.rt = rt
        self.ctx = ApiContext(rt=rt, token=TOK, state=DaemonState())
        self.srv = make_server(self.ctx, "127.0.0.1", 0)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"X-Jarvis-Token": TOK})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def serve():
    made = []

    def _serve(**rt):
        api = Api(SimpleNamespace(**rt))
        made.append(api)
        return api
    yield _serve
    for api in made:
        api.close()


def api_rows(audit):
    return audit.conn.execute(
        "SELECT phase, actor, decision, reason FROM audit_log WHERE actor='api' ORDER BY seq").fetchall()


# ------------------------------------------------------------------ AUD-1211-009: halt
def test_halt_success_reports_durable_true(serve, tmp_path):
    audit = AuditLog(str(tmp_path / "au.db"))
    api = serve(kill_switch=FakeSwitch(), autonomy=None, audit=audit)
    assert api.call("POST", "/api/halt") == (200, {"halted": True, "durable": True})
    assert api.rt.kill_switch.calls == [("operator halt via local API", "api")]
    assert api_rows(audit) == []          # the durable trip is recorded by the kernel's own sinks


def test_halt_with_no_durable_sink_is_200_durable_false_with_warning_and_audit_row(serve, tmp_path):
    audit = AuditLog(str(tmp_path / "au.db"))
    api = serve(kill_switch=FakeSwitch(raises=trip_error(0)), autonomy=None, audit=audit)
    code, b = api.call("POST", "/api/halt")
    assert code == 200
    assert b["halted"] is True and b["durable"] is False
    assert b["code"] == "NO_DURABLE_HALT_CONFIRMED" and b["restart_refusal_confirmed"] is False
    assert "halted in this process only" in b["warning"] and "restart may not stay halted" in b["warning"]
    assert "HALT file" in b["warning"]
    assert b["audited"] is True
    rows = api_rows(audit)
    assert len(rows) == 1
    phase, actor, decision, reason = rows[0]
    assert (phase, actor, decision) == ("authorization", "api", "allow")     # review wp00c NIT 6
    assert reason.startswith(
        "api.halt.not_durable: halted in this process only (NO_DURABLE_HALT_CONFIRMED)")
    assert audit.verify_chain()["intact"] is True
    # the state route agrees: halted
    assert api.call("GET", "/api/state")[1]["halted"] is True


def test_halt_with_one_durable_sink_says_which_half_is_missing(serve, tmp_path):
    audit = AuditLog(str(tmp_path / "au.db"))
    api = serve(kill_switch=FakeSwitch(raises=trip_error(1)), autonomy=None, audit=audit)
    code, b = api.call("POST", "/api/halt")
    assert code == 200 and b["halted"] is True and b["durable"] is False
    assert b["code"] == "HALT_PERSIST_DEGRADED" and b["restart_refusal_confirmed"] is True
    assert "one of the two durable halt records was confirmed" in b["warning"]


@pytest.mark.parametrize("audit", [None, BrokenAudit()], ids=["no-audit-log", "audit-unwritable"])
def test_halt_still_answers_halted_when_the_audit_row_cannot_be_written(serve, audit):
    api = serve(kill_switch=FakeSwitch(raises=trip_error(0)), autonomy=None, audit=audit)
    code, b = api.call("POST", "/api/halt")
    assert code == 200 and b["halted"] is True and b["durable"] is False
    assert b["audited"] is False and b["warning"]


def test_persistence_error_is_reported_halted_even_if_status_cannot_be_read(serve):
    # TripPersistenceError means "latched" by the kernel contract; an unreadable status is
    # fail-closed (halted) anyway.
    ks = FakeSwitch(raises=trip_error(0), status_raises=True)
    api = serve(kill_switch=ks, autonomy=None, audit=None)
    code, b = api.call("POST", "/api/halt")
    assert code == 200 and b["halted"] is True and b["durable"] is False


def test_unexpected_trip_error_with_the_switch_reading_halted_is_still_a_halt(serve):
    api = serve(kill_switch=FakeSwitch(raises=OSError("disk")), autonomy=None, audit=None)
    code, b = api.call("POST", "/api/halt")
    assert code == 200 and b["halted"] is True and b["durable"] is False and b["code"] == "OSError"


def test_trip_that_fails_without_latching_is_an_honest_500_never_halted_false(serve):
    # Not the kernel's behaviour (it latches first); a broken switch must not be reported as a
    # successful halt, and the route still never says halted:false.
    api = serve(kill_switch=FakeSwitch(raises=OSError("disk"), latch_first=False), autonomy=None,
                audit=None)
    code, b = api.call("POST", "/api/halt")
    assert code == 500 and "halt FAILED" in b["error"]


def test_unknown_trip_error_plus_unreadable_status_is_500_not_a_claimed_halt(serve, tmp_path):
    # Review wp00c finding 2 (Decision 45): trip() raised something that is not the kernel's
    # "latched" error AND status() cannot be read. Nothing confirms a halt, so the route must
    # not answer halted:true. The gating read stays fail-closed (state still shows halted).
    audit = AuditLog(str(tmp_path / "au.db"))
    ks = FakeSwitch(raises=OSError("disk"), latch_first=False, status_raises=True)
    api = serve(kill_switch=ks, autonomy=None, audit=audit)
    code, b = api.call("POST", "/api/halt")
    assert code == 500 and "halt FAILED" in b["error"] and "OSError" in b["error"]
    assert "halted" not in b and "durable" not in b
    assert api_rows(audit) == []                      # no "halted in this process" row either
    assert api.call("GET", "/api/state")[1]["halted"] is True   # gating read: fail closed


def test_unknown_trip_error_with_a_non_true_halted_value_is_not_confirmed(serve):
    # The strict read needs status().halted to be exactly True.
    ks = FakeSwitch(raises=OSError("disk"), latch_first=False)
    ks.halted = None
    api = serve(kill_switch=ks, autonomy=None, audit=None)
    code, b = api.call("POST", "/api/halt")
    assert code == 500 and "halted" not in b
    assert "halted" not in b and "durable" not in b


def test_no_halt_answer_ever_carries_halted_false(serve):
    for ks in (FakeSwitch(), FakeSwitch(raises=trip_error(0)), FakeSwitch(raises=trip_error(1)),
               FakeSwitch(raises=OSError("x")), FakeSwitch(raises=OSError("x"), latch_first=False),
               FakeSwitch(raises=trip_error(0), latch_first=False)):
        _code, b = serve(kill_switch=ks, autonomy=None, audit=None).call("POST", "/api/halt")
        assert b.get("halted") is not False


def test_halt_still_needs_the_token(serve):
    api = serve(kill_switch=FakeSwitch(raises=trip_error(0)), autonomy=None, audit=None)
    req = urllib.request.Request(api.base + "/api/halt", data=b"", method="POST")
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(req, timeout=10)
    assert exc.value.code == 401 and api.rt.kill_switch.calls == []


REL1201_CHILD = "JARVIS_TEST_REL1201_SUBPROCESS"


def test_real_kill_switch_unprovisioned_host_halt_is_200_not_500(serve, tmp_path, request):
    """The audit's R3.9 case with the kernel KillSwitch and NO binding (nothing emulated).

    JV-REL-1201: an unbound KillSwitch sets core.safety's set-once process latch, which would
    halt every later test in this process. The body therefore runs in a fresh pytest process."""
    if os.environ.get(REL1201_CHILD) != "1":
        env = dict(os.environ, **{REL1201_CHILD: "1"})
        p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                            "--basetemp", str(tmp_path / "child"), request.node.nodeid],
                           cwd=str(request.config.rootpath), env=env, capture_output=True,
                           text=True, timeout=600, stdin=subprocess.DEVNULL)
        assert p.returncode == 0 and "1 passed" in p.stdout, p.stdout[-3000:] + p.stderr[-2000:]
        return
    (tmp_path / "halt").mkdir()
    ks = KillSwitch(str(tmp_path / "s.db"), str(tmp_path / "halt" / "HALT"))
    audit = AuditLog(str(tmp_path / "au.db"))
    api = serve(kill_switch=ks, autonomy=None, audit=audit)
    code, b = api.call("POST", "/api/halt")
    assert code == 200 and b["halted"] is True
    assert ks.status().halted is True
    if b["durable"] is False:      # expected wherever the B6 binding is not provisioned
        assert b["code"] in ("NO_DURABLE_HALT_CONFIRMED", "HALT_PERSIST_DEGRADED")
        assert b["audited"] is True and len(api_rows(audit)) == 1


def test_real_kill_switch_with_test_binding_reports_durable_true(serve, tmp_path, b6_binding):
    (tmp_path / "halt").mkdir()
    b6_binding(tmp_path / "s.db", tmp_path / "halt" / "HALT")   # TEST-ONLY emulated B6 binding
    ks = KillSwitch(str(tmp_path / "s.db"), str(tmp_path / "halt" / "HALT"))
    api = serve(kill_switch=ks, autonomy=None, audit=None)
    assert api.call("POST", "/api/halt") == (200, {"halted": True, "durable": True})
    assert ks.status().halted is True


# ------------------------------------------------------------------ AUD-1211-010: autonomy
class RaisingDial:
    def __init__(self, on):
        self.on = on

    def current(self):
        if self.on == "current":
            raise sqlite3.OperationalError("unable to open database file")
        return AutonomyLevel.PROPOSE

    def set_level(self, *a, **k):
        if self.on == "violation":
            raise AutonomyViolation("not allowed")
        raise sqlite3.OperationalError("database is locked")


@pytest.mark.parametrize("level", ["OBSERVE", "ACT_AND_REPORT"])
def test_autonomy_post_without_a_dial_is_503_not_500(serve, level):
    api = serve(kill_switch=FakeSwitch(), autonomy=None, audit=None)
    assert api.call("POST", "/api/autonomy", {"level": level}) == (
        503, {"error": "autonomy store unavailable"})
    assert S.AUTONOMY_UNAVAILABLE == "autonomy store unavailable"


def test_autonomy_post_runtime_without_the_attribute_is_503(serve):
    api = serve(kill_switch=FakeSwitch(), audit=None)
    assert api.call("POST", "/api/autonomy", {"level": "OBSERVE"})[0] == 503


@pytest.mark.parametrize("on", ["current", "set_level"])
def test_autonomy_post_with_a_dial_that_raises_is_503(serve, on):
    api = serve(kill_switch=FakeSwitch(), autonomy=RaisingDial(on), audit=None)
    assert api.call("POST", "/api/autonomy", {"level": "OBSERVE"}) == (
        503, {"error": "autonomy store unavailable"})


def test_autonomy_get_without_a_dial_or_with_a_raising_dial_is_503(serve):
    for dial in (None, RaisingDial("current")):
        api = serve(kill_switch=FakeSwitch(), autonomy=dial, audit=None)
        assert api.call("GET", "/api/autonomy") == (503, {"error": "autonomy store unavailable"})


def test_autonomy_validation_and_refusals_are_unchanged(serve, tmp_path):
    # bad input is still 400 even with no store; a violation is still 403; a raise is still 403.
    api = serve(kill_switch=FakeSwitch(), autonomy=None, audit=None)
    assert api.call("POST", "/api/autonomy", {"level": "GODMODE"})[0] == 400
    assert api.call("POST", "/api/autonomy", {})[0] == 400
    api = serve(kill_switch=FakeSwitch(), autonomy=RaisingDial("violation"), audit=None)
    assert api.call("POST", "/api/autonomy", {"level": "OBSERVE"}) == (403, {"error": "not allowed"})
    dial = AutonomyDial(str(tmp_path / "a.db"))
    dial.set_level(AutonomyLevel.PROPOSE, "t", operator=True)
    api = serve(kill_switch=FakeSwitch(), autonomy=dial, audit=None)
    assert api.call("POST", "/api/autonomy", {"level": "ACT_AND_REPORT"})[0] == 403
    assert dial.current() is AutonomyLevel.PROPOSE                       # never raised by the API
    assert api.call("POST", "/api/autonomy", {"level": "OBSERVE"}) == (200, {"level": "OBSERVE"})
    assert api.call("GET", "/api/autonomy") == (200, {"level": "OBSERVE"})


def test_state_route_still_reports_observe_when_the_store_is_unavailable(serve):
    api = serve(kill_switch=FakeSwitch(), autonomy=None, audit=None)
    code, st = api.call("GET", "/api/state")
    assert code == 200 and st["autonomy"] == "OBSERVE"


# ------------------------------------------------------------------ contract
def test_new_answers_match_the_api_contract(serve):
    from tests.platform.api.test_api_contract_p7 import check
    api = serve(kill_switch=FakeSwitch(raises=trip_error(0)), autonomy=None, audit=None)
    check("POST /api/halt", *api.call("POST", "/api/halt"))
    check("POST /api/autonomy", *api.call("POST", "/api/autonomy", {"level": "OBSERVE"}))
    check("GET /api/autonomy", *api.call("GET", "/api/autonomy"))
    ok = serve(kill_switch=FakeSwitch(), autonomy=None, audit=None)
    check("POST /api/halt", *ok.call("POST", "/api/halt"))
    bad = serve(kill_switch=FakeSwitch(raises=OSError("x"), latch_first=False), autonomy=None,
                audit=None)
    check("POST /api/halt", *bad.call("POST", "/api/halt"))
