"""WP-B (CONTRACT-B6-R1 section 3): state-writer protocol, hermetic (W).

B-T1 verb table, B-T2 framing, B-T3 (unit part) caps, B-T3b Unicode,
credential parsing (3.2) and the 3.4b exception mapping.
"""

import json
import socket

import pytest

from core import state_protocol as sp
from core.safety_binding import canonical

HEX = "0123456789abcdef0123456789abcdef"


def test_b_t1_verb_table_is_exactly_the_17_verbs_with_sockets():
    expected = {
        "PING": {"control", "state"}, "SAFETY_STATUS": {"control"}, "TRIP": {"control"},
        "AUDIT_RECORD": {"state"}, "AUDIT_VERIFY": {"state"}, "AUDIT_READ_RECENT": {"state"},
        "AUDIT_RECORD_OUTCOME_OVERSIZE": {"state"}, "AUDIT_READ_BY_CORRELATION": {"state"},
        "AUTONOMY_CURRENT": {"state"}, "AUTONOMY_LOWER": {"state"}, "LEDGER_LOOKUP": {"state"},
        "LEDGER_RESUME_ACTION": {"state"}, "LEDGER_CLAIM": {"state"}, "LEDGER_COMPLETE": {"state"},
        "LEDGER_COMPLETE_OVERSIZE": {"state"}, "LEDGER_FAIL": {"state"}, "SWEEP_PASS": {"state"},
    }
    assert {name: set(entry[0]) for name, entry in sp.VERBS.items()} == expected
    assert len(sp.VERBS) == 17
    for name in sp.VERBS:
        for forbidden in ("ARM", "RESET", "RAISE", "DELETE", "CLEAR", "SET", "BEGIN", "REWRITE"):
            assert forbidden not in name.split("_"), name
            assert forbidden not in name, name


def test_b_t1_args_schemas_exact():
    assert sp.VERBS["LEDGER_CLAIM"][1] == ("mission_id", "step_id", "payload", "side_effect_free",
                                           "has_verifier", "correlation_id")
    assert "lease_seconds" not in sp.VERBS["LEDGER_CLAIM"][1]
    assert "max_attempts" not in sp.VERBS["LEDGER_RESUME_ACTION"][1]
    assert sp.VERBS["SWEEP_PASS"][1] == ("role", "preflight_go", "report_sha256")
    assert sp.AUDIT_RECORD_PHASES["OUTCOME"] == ("phase", "correlation_id", "result", "error", "actor")


def _req(verb, args, rid=HEX):
    return canonical({"v": 1, "id": rid, "verb": verb, "args": args})


@pytest.mark.parametrize("raw", [
    b'{"v": 1, "id": "%s", "verb": "PING", "args": {}}\n' % HEX.encode(),   # non-canonical
    _req("PING", {})[:-1],                                                   # no newline
    canonical({"v": 1, "id": HEX, "verb": "PING", "args": {}, "x": 1}),      # extra key
    canonical({"v": 1, "id": HEX, "verb": "PING"}),                          # missing key
    canonical({"id": HEX, "v": 1, "verb": "PING", "args": {}}),              # key order
    canonical({"v": "1", "id": HEX, "verb": "PING", "args": {}}),            # wrong type
    canonical({"v": 1, "id": HEX.upper(), "verb": "PING", "args": {}}),      # bad id
    canonical({"v": 1, "id": HEX[:-1], "verb": "PING", "args": {}}),         # bad id
    canonical({"v": 1, "id": HEX, "verb": 7, "args": {}}),                   # verb type
    canonical({"v": 1, "id": HEX, "verb": "PING", "args": []}),              # args type
    '{"v":1,"id":"%s","verb":"PING","args":{"x":"अ"}}\n'.replace("%s", HEX).encode("utf-8"),
    canonical({"v": 1, "id": HEX, "verb": "PING", "args": {"a": [[[[[1]]]]]}}),  # depth 7
    b'{"v":1,"id":"%s","verb":"PING","args":{"x":NaN}}\n' % HEX.encode(),
    b"",
    b"\xff",
])
def test_b_t2_framing_malformed(raw):
    with pytest.raises(sp.ProtocolError) as info:
        sp.decode_request(raw)
        # envelope ok -> args still checked by the schema
        sp.validate_args("PING", sp.decode_request(raw)[2])
    assert info.value.code == sp.ERR_MALFORMED


def test_b_t2_envelope_depth_limit_is_six_and_payload_depth_32():
    six = canonical({"v": 1, "id": HEX, "verb": "PING", "args": {"a": [[[[1]]]]}})
    assert sp.decode_request(six)[1] == "PING"          # depth 6 passes the envelope rule
    seven = canonical({"v": 1, "id": HEX, "verb": "PING", "args": {"a": [[[[[1]]]]]}})
    with pytest.raises(sp.ProtocolError) as info:
        sp.decode_request(seven)
    assert info.value.code == sp.ERR_MALFORMED
    deep = 1
    for _ in range(32):
        deep = [deep]
    args = {"mission_id": "m", "step_id": "s", "payload": deep}
    sp.decode_request(canonical({"v": 1, "id": HEX, "verb": "LEDGER_LOOKUP", "args": args}))
    sp.validate_args("LEDGER_LOOKUP", args)               # payload depth 32 accepted
    args["payload"] = [deep]
    with pytest.raises(sp.ProtocolError) as info:
        sp.validate_args("LEDGER_LOOKUP", args)
    assert info.value.code == sp.ERR_MALFORMED


def test_b_t2_unknown_verb_and_schema_errors():
    with pytest.raises(sp.ProtocolError) as info:
        sp.decode_request(_req("ARM", {}))
    assert info.value.code == sp.ERR_UNKNOWN_VERB
    for verb in ("LEDGER_BEGIN", "RAISE", "DELETE", "CLEAR", "AUTONOMY_RAISE"):
        with pytest.raises(sp.ProtocolError) as info:
            sp.decode_request(_req(verb, {}))
        assert info.value.code == sp.ERR_UNKNOWN_VERB
    for verb, args in [
        ("PING", {"x": 1}),
        ("AUTONOMY_LOWER", {"by": "a", "level": "OBSERVE"}),            # order
        ("AUTONOMY_LOWER", {"level": "observe", "by": "a"}),            # not a name
        ("LEDGER_CLAIM", {"mission_id": "m", "step_id": "s", "payload": {}, "side_effect_free": 1,
                          "has_verifier": False, "correlation_id": "c"}),
        ("LEDGER_CLAIM", {"mission_id": "m", "step_id": "s", "payload": {}, "side_effect_free": False,
                          "has_verifier": False, "correlation_id": "c", "lease_seconds": 1}),
        ("AUDIT_RECORD", {"phase": "intent", "correlation_id": "c", "actor": "a", "tool": "t",
                          "payload": {}}),
        ("AUDIT_READ_RECENT", {"limit": 0}), ("AUDIT_READ_RECENT", {"limit": 201}),
        ("AUDIT_READ_RECENT", {"limit": True}),
        ("AUDIT_READ_BY_CORRELATION", {"ids": ["a", "b"]}),
        ("AUDIT_READ_BY_CORRELATION", {"ids": ["c"] * 51}),
        ("SAFETY_STATUS", {"nonce": HEX.upper()}),
        ("SWEEP_PASS", {"role": "full", "preflight_go": True, "report_sha256": "0" * 64}),
        ("SWEEP_PASS", {"role": "reconciliation_sweep", "preflight_go": False,
                        "report_sha256": "0" * 64}),
        ("SWEEP_PASS", {"role": "reconciliation_sweep", "preflight_go": True,
                        "report_sha256": "0" * 64, "now": 1.0}),
        ("LEDGER_COMPLETE_OVERSIZE", {"key": "k", "result_fingerprint": "0" * 64,
                                      "bytes": 131073, "lease_token": None}),
        ("AUDIT_RECORD_OUTCOME_OVERSIZE", {"correlation_id": "c", "bytes": 131072,
                                           "sha256": "0" * 64, "error": None, "actor": "a"}),
        ("AUDIT_RECORD_OUTCOME_OVERSIZE", {"correlation_id": "c", "bytes": 131073,
                                           "sha256": "0" * 32, "error": None, "actor": "a"}),
        ("LEDGER_FAIL", {"key": "k", "lease_token": "bad token"}),
        ("AUDIT_RECORD", {"phase": "AUTHORIZATION", "correlation_id": "c", "decision": "allow",
                          "reason": "r", "risk_tier": 4, "actor": "a"}),
        ("LEDGER_LOOKUP", {"mission_id": "m\x00", "step_id": "s", "payload": {}}),
    ]:
        with pytest.raises(sp.ProtocolError) as info:
            sp.validate_args(verb, args)
        assert info.value.code == sp.ERR_MALFORMED, (verb, args)


def test_b_t3_unit_caps_payload_and_reason():
    at_cap = "x" * (sp.VALUE_CAP - 2)          # json string adds two quotes
    assert len(sp.value_bytes(at_cap)) == sp.VALUE_CAP
    base = {"mission_id": "m", "step_id": "s", "payload": at_cap}
    sp.validate_args("LEDGER_LOOKUP", base)
    with pytest.raises(sp.ProtocolError) as info:
        sp.validate_args("LEDGER_LOOKUP", {**base, "payload": at_cap + "x"})
    assert info.value.code == sp.ERR_TOO_LARGE
    auth = {"phase": "AUTHORIZATION", "correlation_id": "c", "decision": "allow",
            "reason": "r" * sp.TEXT_CAP, "risk_tier": 1, "actor": "a"}
    sp.validate_args("AUDIT_RECORD", auth)
    with pytest.raises(sp.ProtocolError) as info:
        sp.validate_args("AUDIT_RECORD", {**auth, "reason": "r" * (sp.TEXT_CAP + 1)})
    assert info.value.code == sp.ERR_TOO_LARGE


def test_b_t3_request_and_reply_caps():
    with pytest.raises(sp.ProtocolError) as info:
        sp.decode_request(b"x" * (sp.REQUEST_CAP + 1))
    assert info.value.code == sp.ERR_TOO_LARGE
    huge = {"blob": "y" * sp.REPLY_CAP}
    reply = sp.encode_reply(HEX, True, huge)
    assert len(reply) <= sp.REPLY_CAP
    assert sp.decode_reply(reply, HEX) == (False, None, sp.ERR_REPLY_TOO_LARGE)


def test_b_t3b_unicode_round_trip_and_wire_ascii():
    text = "नमस्ते \U0001F600"
    raw = sp.encode_request("AUDIT_RECORD", {
        "phase": "AUTHORIZATION", "correlation_id": "c1", "decision": "allow",
        "reason": text, "risk_tier": None, "actor": "अ"})
    raw.decode("ascii")  # wire bytes are ASCII
    rid, verb, args = sp.decode_request(raw)
    sp.validate_args(verb, args)
    assert args["reason"] == text and args["actor"] == "अ"
    payload = {"kअ": [text, {"e": "\U0001F680"}]}
    raw = sp.encode_request("LEDGER_LOOKUP", {"mission_id": "m", "step_id": "s", "payload": payload})
    assert sp.decode_request(raw)[2]["payload"] == payload


@pytest.mark.parametrize("args", [
    {"mission_id": "\ud800", "step_id": "s", "payload": {}},
    {"mission_id": "m", "step_id": "s", "payload": {"x": "\udfff"}},
    {"mission_id": "m", "step_id": "s", "payload": {"\ud800": 1}},
])
def test_b_t3b_lone_surrogate_is_malformed(args):
    raw = canonical({"v": 1, "id": HEX, "verb": "LEDGER_LOOKUP", "args": args})
    _, verb, decoded = sp.decode_request(raw)
    with pytest.raises(sp.ProtocolError) as info:
        sp.validate_args(verb, decoded)
    assert info.value.code == sp.ERR_MALFORMED


def test_encode_request_orders_args_and_rejects_unknown():
    raw = sp.encode_request("AUTONOMY_LOWER", {"by": "x", "level": "OBSERVE"}, HEX)
    assert raw == canonical({"v": 1, "id": HEX, "verb": "AUTONOMY_LOWER",
                             "args": {"level": "OBSERVE", "by": "x"}})
    with pytest.raises(sp.ProtocolError):
        sp.encode_request("LEDGER_BEGIN", {})


def test_decode_reply_checks_id_keys_and_codes():
    ok = sp.encode_reply(HEX, True, {"a": 1})
    assert sp.decode_reply(ok, HEX) == (True, {"a": 1}, None)
    for bad in (sp.encode_reply("f" * 32, True, {}),
                canonical({"v": 1, "id": HEX, "ok": False, "result": None, "error": "ERR_NEW"}),
                canonical({"v": 1, "id": HEX, "ok": True, "result": None, "error": "ERR_PEER"}),
                canonical({"v": 1, "id": HEX, "ok": True, "result": None})):
        with pytest.raises(sp.ProtocolError):
            sp.decode_reply(bad, HEX)


def test_credentials_parsing_exactly_one_record():
    record = sp.pack_ucred(10, 1001, 1001)
    level = socket.SOL_SOCKET
    assert sp.parse_credentials([(level, sp.SCM_CREDENTIALS, record)]) == (10, 1001, 1001)
    for ancdata in ([], [(level, sp.SCM_CREDENTIALS, record)] * 2,
                    [(level, sp.SCM_CREDENTIALS, record[:-1])],
                    [(level, sp.SCM_CREDENTIALS, record + b"\0")],
                    [(level, 1, b"\0\0\0\0")]):
        with pytest.raises(sp.ProtocolError) as info:
            sp.parse_credentials(ancdata)
        assert info.value.code == sp.ERR_PEER


class _FakeSock:
    def __init__(self, data, flags=0, anc=()):
        self.result = (data, list(anc), flags, None)

    def recvmsg(self, size, ancsize):
        self.size = size
        return self.result


def test_recv_message_refuses_truncation_and_oversize():
    sock = _FakeSock(b"x")
    assert sp.recv_message(sock, 10)[0] == b"x" and sock.size == 11
    for sock, code in ((_FakeSock(b"x" * 11), sp.ERR_TOO_LARGE),
                       (_FakeSock(b"x", flags=sp.MSG_TRUNC), sp.ERR_TOO_LARGE),
                       (_FakeSock(b"x", flags=sp.MSG_CTRUNC), sp.ERR_PEER)):
        with pytest.raises(sp.ProtocolError) as info:
            sp.recv_message(sock, 10)
        assert info.value.code == code
    with pytest.raises(EOFError):
        sp.recv_message(_FakeSock(b""), 10)


def test_exception_mapping_3_4b():
    assert isinstance(sp.exception_for(sp.ERR_TOO_LARGE, "AUDIT_RECORD"), sp.StateWriterRefused)
    assert isinstance(sp.exception_for(sp.ERR_PEER, "PING"), sp.StateWriterUnauthenticated)
    assert isinstance(sp.exception_for(sp.ERR_INTERNAL, "AUDIT_RECORD"), sp.StateWriterUncertain)
    assert isinstance(sp.exception_for(sp.ERR_INTERNAL, "AUDIT_VERIFY"), sp.StateWriterUnavailable)
    for code in (sp.ERR_UNKNOWN_VERB, sp.ERR_MALFORMED, sp.ERR_WRONG_SOCKET, sp.ERR_REPLAY,
                 sp.ERR_RATE, sp.ERR_SWEEP_PEER, sp.ERR_SWEEP_RATE):
        assert isinstance(sp.exception_for(code, "SWEEP_PASS"), sp.StateWriterRefused)


def test_truncate_text_cq12_rule():
    assert sp.truncate_text("a" * sp.TEXT_CAP) == "a" * sp.TEXT_CAP
    long = "अ" * (sp.TEXT_CAP + 1)
    cut = sp.truncate_text(long)
    assert cut == "अ" * sp.TRUNCATION_KEEP + sp.TRUNCATION_SUFFIX and len(cut) <= sp.TEXT_CAP
    budget = 1000
    cut = sp.truncate_text(long, lambda c: len(json.dumps(c)) <= budget)
    assert cut.endswith(sp.TRUNCATION_SUFFIX) and len(json.dumps(cut)) <= budget
