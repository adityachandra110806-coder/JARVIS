"""WP-C: core.safety_reader (CONTRACT-B6-R1 1.4, 3.6, 3.7; Council
COUNCIL-b6r1-trip-sweeprole-r1 Q1).

Hermetic (W): emulated protocol-2 store seen from the reader role
(tests/_cp0708_service_worker.setup_reader: the store directory cannot be
pinned by the reader) and a scripted writer transport.
Covers C-T8, C-T10, C-T27, C-T29 (reader methods), switch_for_environment.
"""

import pytest

from core import safety, safety_binding as binding
from core import safety_reader as sr
from core import state_client as sc
from core import state_protocol as sp
from core.safety import HaltSource, KillSwitch, TripPersistenceError
from tests._cp0708_service_worker import setup_reader
from tests._r1_support import DAEMON_UID, STORE_GID, ScriptedTransport, status_result

SUFFIX = sp.TRUNCATION_SUFFIX


class Env:
    pass


@pytest.fixture
def env(tmp_path, monkeypatch):
    db, halt = setup_reader(tmp_path / "safety" / "jarvis_safety.db", tmp_path / "etc" / "HALT",
                            monkeypatch)
    e = Env()
    e.db, e.halt, e.binding = db, halt, binding.load_binding()
    e.overrides = {}
    e.error = None
    e.trip_reply = None
    e.events = []

    def handler(verb, args):
        e.events.append((verb, safety.process_latch_reason()))
        if e.error is not None:
            raise e.error
        if verb == "SAFETY_STATUS":
            over = e.overrides(args) if callable(e.overrides) else e.overrides
            return status_result(args["nonce"], e.binding, **over)
        if verb == "TRIP":
            if isinstance(e.trip_reply, Exception):
                raise e.trip_reply
            return e.trip_reply
        raise AssertionError(verb)

    e.transport = ScriptedTransport(handler)
    e.client = sc.StateClient(DAEMON_UID, STORE_GID, transport=e.transport)
    e.reader = lambda **kw: sr.SafetyReader(e.client, _defer_status=True, **kw)
    return e


def detail_of(env, **overrides):
    env.overrides = overrides
    return env.reader().status()


# ------------------------------------------------------------------ C-T8
def test_c_t8_armed(env):
    st = detail_of(env)
    assert st.halted is False and st.detail == "armed"
    assert safety.process_latch_reason() is None


@pytest.mark.parametrize("overrides,source,detail", [
    ({"binding_verified": False, "binding_detail": "store moved"}, HaltSource.FAIL_CLOSED,
     "safety binding unavailable: writer: store moved"),
    ({"db": {"ok": False, "error": "OperationalError: locked"}}, HaltSource.FAIL_CLOSED,
     "safety DB unavailable: OperationalError: locked"),
    ({"db": {"ok": True, "epoch": 1, "phase": "ACTIVE", "switch": "TRIPPED"}},
     HaltSource.DATABASE, "safety_state.KILL_SWITCH = TRIPPED"),
    ({"db": {"ok": True, "epoch": 1, "phase": "PENDING", "switch": "ARMED"}},
     HaltSource.FAIL_CLOSED, "safety enrollment is pending"),
    ({"witness": {"ok": False, "error": "BindingError: bad"}}, HaltSource.FAIL_CLOSED,
     "safety witness unavailable: BindingError: bad"),
    ({"witness": {"ok": True, "epoch": 1, "state": "TRIPPED"}}, HaltSource.WITNESS,
     "safety witness is TRIPPED"),
    ({"witness": {"ok": True, "epoch": 2, "state": "ARMED"}}, HaltSource.FAIL_CLOSED,
     "DB and witness epochs differ"),
    ({"writer_latched": True, "writer_latch_reason": "tripped by x"}, HaltSource.FAIL_CLOSED,
     "state writer latched: tripped by x"),
])
def test_c_t8_reply_field_cases(env, overrides, source, detail):
    st = detail_of(env, **overrides)
    assert st.halted and st.sources == [source] and st.detail == detail
    assert safety.process_latch_reason() == detail


@pytest.mark.parametrize("make,code", [
    (lambda e: {"nonce": "0" * 32}, "NONCE"),
    (lambda e: {"protocol": 1}, "PROTOCOL"),
    (lambda e: {"installation_id": "f" * 32}, "INSTALLATION"),
    (lambda e: {"manifest_sha256": "0" * 64}, "DIGEST"),
    (lambda e: {"binding_verified": "yes"}, "MALFORMED"),
    (lambda e: {"db": {"ok": True}}, "MALFORMED"),
    # REVIEW-C1 F-6: closed value sets
    (lambda e: {"db": {"ok": True, "epoch": 1, "phase": "ACTIVE", "switch": "OFF"}}, "MALFORMED"),
    (lambda e: {"db": {"ok": True, "epoch": 1, "phase": 7, "switch": "ARMED"}}, "MALFORMED"),
    (lambda e: {"witness": {"ok": True, "epoch": 1, "state": "tripped"}}, "MALFORMED"),
])
def test_c_t8_writer_mismatch_codes(env, make, code):
    st = detail_of(env, **make(env))
    assert st.sources == [HaltSource.FAIL_CLOSED]
    assert st.detail == f"state writer unavailable: {code}"


@pytest.mark.parametrize("code", ["CONNECT", "TIMEOUT", "EOF", "SOCKET_PATH", "MALFORMED", "PEER"])
def test_c_t8_transport_codes(env, code):
    env.error = sc.TransportError(code)
    st = env.reader().status()
    assert st.detail == f"state writer unavailable: {code}"


def test_c_t8_stale_reply(env):
    ticks = iter([0.0, 2.5])
    reader = sr.SafetyReader(env.client, _defer_status=True, clock=lambda: next(ticks))
    assert reader.status().detail == "state writer unavailable: STALE"


def test_c_t8_local_binding_failure(env, monkeypatch):
    def refuse(self):
        raise binding.BindingError("reader holds the safety store group")

    monkeypatch.setattr(binding.SafetyBinding, "require_reader", refuse)
    st = env.reader().status()
    assert st.detail == "safety binding unavailable: reader holds the safety store group"
    assert [v for v, _ in env.events] == []          # never asked the writer


def test_c_t8_halt_checked_locally_last(env):
    env.halt.write_bytes(b"")
    st = detail_of(env)
    halt_detail = f"halt file present: {binding.ANCHOR / binding.HALT}"
    assert st.sources == [HaltSource.HALT_FILE] and st.detail == halt_detail
    safety._LATCH_REASON = None
    st = detail_of(env, writer_latched=True, writer_latch_reason="x")
    assert st.detail.split("; ") == ["state writer latched: x", halt_detail]


def test_c_t8_latch_reported_first(env):
    safety.process_latch("earlier halt")
    st = detail_of(env)
    assert st.sources == [HaltSource.PROCESS_LATCH] and st.detail == "earlier halt"


# ----------------------------------------------------------------- C-T10
def _trip_reply(code="TRIPPED", outcome="CONFIRMED"):
    sink = {"outcome": outcome, "stage": "done", "epoch": 1, "error": None}
    return {"code": code, "correlation_id": "c" * 32, "installation_id": "x", "witness": sink,
            "database": dict(sink)}


TRIPPED_STATUS = {"db": {"ok": True, "epoch": 1, "phase": "ACTIVE", "switch": "TRIPPED"},
                  "witness": {"ok": True, "epoch": 1, "state": "TRIPPED"}}


def test_c_t10_trip_confirmed_latch_first_and_normalized_text(env):
    env.trip_reply = _trip_reply()
    env.overrides = TRIPPED_STATUS
    nul, fffd, rocket = chr(0), chr(0xFFFD), chr(0x1F680)
    pair = chr(0xD83D) + chr(0xDE80)          # real surrogate pair, two code points (F-7)
    reason = "boom" + nul + pair + chr(0xDC00) + "r" * 700
    by = "op" + nul + chr(0xD800) + "b" * 300
    result = env.reader().trip(reason, by=by)
    assert result.code == "TRIPPED"
    verbs = [v for v, _ in env.events]
    assert verbs == ["TRIP", "SAFETY_STATUS"]
    assert env.events[0][1] == reason                     # local latch set before the send
    sent = [a for _, v, a in env.transport.sent if v == "TRIP"][0]
    expected_reason = ("boom" + nul + rocket + fffd + "r" * 700)[:500 - len(SUFFIX)] + SUFFIX
    expected_by = ("op" + fffd + fffd + "b" * 300)[:100 - len(SUFFIX)] + SUFFIX
    assert sent == {"reason": expected_reason, "by": expected_by}
    assert len(sent["reason"]) == 500 and len(sent["by"]) == 100
    assert safety.process_latch_reason() == reason        # never cleared


def test_c_t10_lost_reply_uncertain(env):
    env.trip_reply = sc.TransportError("TIMEOUT")
    with pytest.raises(TripPersistenceError) as err:
        env.reader().trip("halt now")
    assert err.value.result.witness.outcome == "UNCERTAIN"
    assert err.value.result.database.outcome == "UNCERTAIN"
    assert safety.process_latch_reason() == "halt now"


@pytest.mark.parametrize("code", ["CONNECT", "SOCKET_PATH"])
def test_c_t10_trip_never_delivered_is_failed(env, code):
    env.trip_reply = sc.TransportError(code)
    with pytest.raises(TripPersistenceError) as err:
        env.reader().trip("halt now")
    assert err.value.result.witness.outcome == "FAILED"
    assert err.value.result.witness.error == code


def test_c_t10_writer_reports_failed_sink(env):
    reply = _trip_reply(code="HALT_PERSIST_DEGRADED")
    reply["witness"] = {"outcome": "FAILED", "stage": "write", "epoch": None, "error": "OSError"}
    env.trip_reply = reply
    env.overrides = TRIPPED_STATUS
    with pytest.raises(TripPersistenceError) as err:
        env.reader().trip("halt now")
    assert err.value.result.code == "HALT_PERSIST_DEGRADED"
    assert err.value.result.witness.outcome == "FAILED"
    assert err.value.result.database.outcome == "CONFIRMED"


def test_c_t10_writer_tripped_but_status_unconfirmed(env):
    env.trip_reply = _trip_reply()
    env.overrides = {}          # status still ARMED: not confirmed
    with pytest.raises(TripPersistenceError) as err:
        env.reader().trip("halt now")
    assert err.value.result.witness.outcome == "UNCERTAIN"
    assert err.value.result.database.outcome == "UNCERTAIN"


def test_c_t10_binding_failure_before_send(env, monkeypatch):
    def refuse(self):
        raise binding.BindingError("nope")

    monkeypatch.setattr(binding.SafetyBinding, "require_reader", refuse)
    with pytest.raises(TripPersistenceError) as err:
        env.reader().trip("halt now")
    assert err.value.result.witness == err.value.result.database
    assert err.value.result.witness.outcome == "FAILED"
    assert err.value.result.witness.stage == "binding"
    assert env.events == [] and safety.process_latch_reason() == "halt now"


def test_c_t10_writer_refusal_is_failed(env):
    env.error = None
    env.trip_reply = None

    def handler(verb, args):
        return ("ERR", sp.ERR_MALFORMED)

    env.client.transport = ScriptedTransport(handler)
    with pytest.raises(TripPersistenceError) as err:
        env.reader().trip("halt now")
    assert err.value.result.witness.outcome == "FAILED"


# ----------------------------------------------------------------- C-T27
def test_c_t27_binding_report_reads_restart_block_locally(env):
    report = env.reader().binding_report()
    assert report == {"verified": True, "manifest_sha256": env.binding.digest,
                      "restart_block": "ABSENT", "service_enforcement": "UNVERIFIED"}
    (binding.ANCHOR / "RESTART_BLOCK").write_bytes(b"")
    env.overrides = {"restart_block": "ABSENT"}     # the writer's view is not used
    assert env.reader().binding_report()["restart_block"] == "PRESENT"
    env.overrides = {"binding_verified": False, "binding_detail": "moved"}
    report = env.reader().binding_report()
    assert report["verified"] is False and report["detail"] == "writer: moved"
    env.error = sc.TransportError("CONNECT")
    assert env.reader().binding_report()["detail"] == "state writer unavailable: CONNECT"


def test_c_t27_enforcement_report_uses_require_reader(env, monkeypatch):
    calls = []
    original = binding.SafetyBinding.require_reader

    def spy(self):
        calls.append("reader")
        return original(self)

    monkeypatch.setattr(binding.SafetyBinding, "require_reader", spy)
    report = env.reader().enforcement_report()
    assert set(report) == {"halt_file", "halt_dir_exists", "halt_dir_writable_by_this_process",
                           "safety_db_writable_by_this_process", "os_enforced", "verdict"}
    assert calls == ["reader"]


# ----------------------------------------------------------------- C-T29
def test_c_t29_reader_never_touches_store_or_killswitch(env, monkeypatch):
    store = env.db.parent
    pins = []
    current_pin = binding.pin_directory

    def pin_spy(path, **policy):
        pins.append(str(path))
        assert str(path) != str(store), "reader pinned the store"
        return current_pin(path, **policy)

    def forbid(name):
        def boom(*a, **k):
            raise AssertionError(f"reader called {name}")
        return boom

    monkeypatch.setattr(binding, "pin_directory", pin_spy)
    for owner, name in ((binding.SafetyBinding, "store"), (binding.SafetyBinding, "read_witness"),
                        (binding.SafetyBinding, "db_inventory"), (KillSwitch, "status"),
                        (KillSwitch, "binding_report"), (KillSwitch, "trip"),
                        (KillSwitch, "enforcement_report"), (KillSwitch, "__init__")):
        monkeypatch.setattr(owner, name, forbid(name))
    monkeypatch.setattr(safety, "_read_db", forbid("_read_db"))
    env.trip_reply = _trip_reply()
    env.overrides = TRIPPED_STATUS
    reader = env.reader()
    reader.status()
    reader.binding_report()
    reader.enforcement_report()
    reader.trip("spy trip")
    assert pins and all(p != str(store) for p in pins)
    assert not issubclass(sr.SafetyReader, KillSwitch)


# ------------------------------------------------------ switch selection
def test_switch_for_environment_modes(env, monkeypatch, tmp_path):
    monkeypatch.setattr(sr, "r1_required", lambda: False)
    assert type(sr.switch_for_environment()) is KillSwitch
    monkeypatch.setattr(sr, "r1_required", lambda: True)
    monkeypatch.delenv("JARVIS_STATE", raising=False)
    missing = sr.switch_for_environment()
    assert isinstance(missing, sr.SafetyReader)
    st = missing.status()
    assert st.halted and "state writer unavailable: R1_STATE_MISSING" in st.detail

    def undetermined():
        raise sc.R1Undetermined("x")

    monkeypatch.setattr(sr, "r1_required", undetermined)
    assert sr.switch_for_environment().status().halted
