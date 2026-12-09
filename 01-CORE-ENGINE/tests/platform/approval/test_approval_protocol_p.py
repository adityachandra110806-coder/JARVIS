import copy

import pytest

from _approval_helpers import make_body
from jarvis_platform.approval import protocol as P
from jarvis_platform.approval.errors import ProtocolError


def test_body_canonical_bytes_stable():
    a = P.ChallengeBody.from_dict(make_body())
    b = P.ChallengeBody.from_dict(dict(reversed(list(make_body().items()))))
    assert a.canonical_bytes() == b.canonical_bytes()
    assert b'", "' not in a.canonical_bytes() and b'": ' not in a.canonical_bytes()


@pytest.mark.parametrize("raw", [
    b'{"a":1,"a":2}', b'{"a":NaN}', b'{"a":Infinity}', b'{"a":-Infinity}', b'\xff', b'[',
])
def test_parser_rejects_duplicate_keys_nan_nonstring_keys(raw):
    with pytest.raises(ProtocolError):
        P.parse_strict(raw)


def test_parser_rejects_nested_duplicate():
    with pytest.raises(ProtocolError):
        P.parse_strict('{"x":{"k":1,"k":1}}')


def test_nonstring_key_rejected_in_body():
    body = make_body()
    body["step"] = {1: "x"}
    with pytest.raises(ProtocolError):
        P.ChallengeBody.from_dict(body)


def test_frame_cap_256k():
    P.encode_frame({"x": "a" * 1000})
    with pytest.raises(ProtocolError):
        P.encode_frame({"x": "a" * (P.MAX_FRAME_BYTES + 1)})
    with pytest.raises(ProtocolError):
        P.decode_frame_length((P.MAX_FRAME_BYTES + 1).to_bytes(4, "big"))
    with pytest.raises(ProtocolError):
        P.decode_frame_length((0).to_bytes(4, "big"))


def test_frame_roundtrip_and_truncation():
    full = P.encode_frame({"verb": "LIST"})

    def reader(buf):
        pos = [0]

        def recv(n):
            chunk = buf[pos[0]:pos[0] + n]
            pos[0] += len(chunk)
            return chunk
        return recv
    assert P.read_frame(reader(full)) == {"verb": "LIST"}
    with pytest.raises(ProtocolError):
        P.read_frame(reader(full[:-2]))


_FIELDS = [
    ("gate", "G5"), ("mission_id", "m2"), ("index", 1), ("step_id", "s2"),
    ("step", {"action": "other"}), ("route_digest", "z" * 16),
    ("approval_content_sha256", "cd" * 32), ("effective_risk_tier", 2),
    ("reasons", ["tier 3"]), ("dispatch", {"executable": "x", "model": "m",
                                           "sandbox_mode": "ro", "timeout_seconds": 60}),
]


@pytest.mark.parametrize("field,value", _FIELDS)
def test_body_digest_changes_on_each_field(field, value):
    base = P.ChallengeBody.from_dict(make_body()).digest()
    changed = P.ChallengeBody.from_dict(make_body(**{field: value})).digest()
    assert base != changed


def test_reason_order_matters():
    a = P.ChallengeBody.from_dict(make_body(reasons=["a", "b"])).digest()
    b = P.ChallengeBody.from_dict(make_body(reasons=["b", "a"])).digest()
    assert a != b


def test_body_rejects_extra_missing_and_truncated_hash():
    body = make_body()
    body["extra"] = 1
    with pytest.raises(ProtocolError):
        P.ChallengeBody.from_dict(body)
    body = make_body()
    del body["reasons"]
    with pytest.raises(ProtocolError):
        P.ChallengeBody.from_dict(body)
    with pytest.raises(ProtocolError):
        P.ChallengeBody.from_dict(make_body(approval_content_sha256="ab" * 8))
    with pytest.raises(ProtocolError):
        P.ChallengeBody.from_dict(make_body(index=True))
    with pytest.raises(ProtocolError):
        P.ChallengeBody.from_dict(make_body(gate="G9"))


def test_challenge_id_format():
    assert P.is_challenge_id("chal_" + "0" * 32)
    for bad in ("chal_" + "0" * 31, "chal_" + "G" * 32, "x", 5, None, "chal_" + "0" * 32 + "\n"):
        assert not P.is_challenge_id(bad)


def test_request_strict_keys():
    P.Request.from_dict({"verb": "LIST"})
    with pytest.raises(ProtocolError):
        P.Request.from_dict({"verb": "LIST", "x": 1})
    with pytest.raises(ProtocolError):
        P.Request.from_dict({"verb": "RAISE"})
    with pytest.raises(ProtocolError):
        P.Request.from_dict({"verb": "STATUS", "challenge_id": "nope"})
    with pytest.raises(ProtocolError):
        P.Request.from_dict({"verb": "CONSUME", "challenge_id": "chal_" + "0" * 32,
                             "body_digest": "short", "gate": "G4"})
    P.Request.from_dict({"verb": "PROPOSE", "body": make_body()})


def test_no_raise_verb_and_constants():
    assert "RAISE" not in P.VERBS and not any("DECIDE" in v for v in P.VERBS)
    assert (P.DECISION_TTL_S, P.PENDING_TTL_S) == (900, 600)
    assert (P.MAX_PENDING_PER_PEER, P.MAX_PENDING_TOTAL) == (8, 64)


def test_no_third_party_imports():
    import ast
    import pathlib
    import sys
    root = pathlib.Path(P.__file__).parent
    for f in root.glob("*.py"):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            mods = []
            if isinstance(node, ast.Import):
                mods = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                mods = [node.module.split(".")[0]]
            for m in mods:
                assert m in sys.stdlib_module_names or m == "__future__", (f.name, m)
