"""S1 tests for security/approval_protocol.py (F-102 / F-118, Gate 4).

Names of the four binding tests come from COUNCIL-f102-impl-scope-1209-r1
section 7. The rest pin behaviour the S1 mutations would otherwise break.
"""
import ast
import copy
import io
import json
import os
import struct
import sys

import pytest

from security import approval_protocol as ap
from security.approval_protocol import (
    ChallengeBody, MAX_FRAME_BYTES, ProtocolError, canonical_json,
    decode_frame_length, encode_frame, full_digest, parse_strict, read_frame,
)

H1 = "a" * 64
H2 = "b" * 64


def make_body(**over):
    fields = dict(
        gate="G4",
        mission_id="mission-1",
        index=2,
        step_id="STEP0000000000000001",
        step={"action": "run_python", "args": {"code": "print('héllo')", "n": [1, 2.5, None]},
              "write_paths": ["a/b.txt"], "side_effect_free": False},
        route_digest=H1,
        approval_content_sha256=H2,
        effective_risk_tier=3,
        reasons=("tier 3 requires human approval", "content sha256 prefix bbbbbbbbbbbbbbbb"),
        dispatch=ap.build_dispatch("/usr/bin/codex"),
    )
    fields.update(over)
    return ChallengeBody(**fields)


# Frozen golden bytes: any change to field set, key order, separators or
# encoding must be a deliberate body-version bump.
GOLDEN = (
    '{"approval_content_sha256":"' + H2 + '",'
    '"dispatch":{"executable":"/usr/bin/codex","model":null,'
    '"sandbox_mode":"workspace-write","timeout_seconds":600.0},'
    '"effective_risk_tier":3,"gate":"G4","index":2,'
    '"kind":"route-approval","mission_id":"mission-1",'
    '"reasons":["tier 3 requires human approval","content sha256 prefix bbbbbbbbbbbbbbbb"],'
    '"route_digest":"' + H1 + '",'
    '"step":{"action":"run_python","args":{"code":"print(\'héllo\')","n":[1,2.5,null]},'
    '"side_effect_free":false,"write_paths":["a/b.txt"]},'
    '"step_id":"STEP0000000000000001","v":1}'
).encode("utf-8")


def test_body_canonical_bytes_stable():
    body = make_body()
    assert body.canonical_bytes() == GOLDEN
    # not ASCII-escaped (ensure_ascii=False), compact, sorted
    assert "é".encode("utf-8") in body.canonical_bytes()
    assert b"\\u" not in body.canonical_bytes() and b", " not in body.canonical_bytes()
    # insertion order of nested dicts cannot change the bytes
    reordered = make_body(step=dict(reversed(list(body.step.items()))))
    assert reordered.canonical_bytes() == body.canonical_bytes()
    assert reordered.digest() == body.digest()
    # round trip through the strict parser
    assert ChallengeBody.from_bytes(body.canonical_bytes()) == body
    assert ChallengeBody.from_bytes(body.canonical_bytes()).canonical_bytes() == GOLDEN


def test_parser_rejects_duplicate_keys_nan_nonstring_keys():
    for raw in (b'{"a":1,"a":2}', b'{"x":{"a":1,"a":1}}'):
        with pytest.raises(ProtocolError, match="duplicate"):
            parse_strict(raw)
    for raw in (b'{"a":NaN}', b'{"a":Infinity}', b'{"a":-Infinity}', b'[NaN]'):
        with pytest.raises(ProtocolError):
            parse_strict(raw)
    for raw in (b'{1:2}', b'not json', b'', b'\xff\xfe', b'{"a":1} trailing'):
        with pytest.raises(ProtocolError):
            parse_strict(raw)
    # non-string keys / non-finite floats on the encode side
    with pytest.raises(ProtocolError, match="non-string key"):
        canonical_json({1: "a"})
    with pytest.raises(ProtocolError, match="non-string key"):
        canonical_json({"step": {2: "a"}})
    with pytest.raises(ProtocolError):
        canonical_json({"a": float("nan")})
    with pytest.raises(ProtocolError):
        canonical_json({"a": float("inf")})
    with pytest.raises(ProtocolError):
        canonical_json({"a": ("tuple",)})
    with pytest.raises(ProtocolError):
        canonical_json({"a": "\ud800"})  # lone surrogate cannot be UTF-8
    # the same rules apply when a hostile body is validated
    d = make_body().to_dict()
    d["step"] = {1: "x"}
    with pytest.raises(ProtocolError):
        ChallengeBody.from_dict(d)
    d = make_body().to_dict()
    d["step"] = {"a": float("nan")}
    with pytest.raises(ProtocolError):
        ChallengeBody.from_dict(d)
    # duplicate key inside a serialized body
    raw = GOLDEN[:-1] + b',"v":1}'
    with pytest.raises(ProtocolError, match="duplicate"):
        ChallengeBody.from_bytes(raw)


def test_frame_cap_256k():
    assert MAX_FRAME_BYTES == 256 * 1024
    # canonical_json of a string adds two quote bytes: this is exactly the cap
    ok = encode_frame("a" * (MAX_FRAME_BYTES - 2))
    assert len(ok) == 4 + MAX_FRAME_BYTES
    assert read_frame(io.BytesIO(ok).read) == "a" * (MAX_FRAME_BYTES - 2)
    with pytest.raises(ProtocolError, match="too large"):
        encode_frame("a" * (MAX_FRAME_BYTES - 1))
    # decode side: header at the cap is accepted, one over is refused
    assert decode_frame_length(struct.pack(">I", MAX_FRAME_BYTES)) == MAX_FRAME_BYTES
    with pytest.raises(ProtocolError):
        decode_frame_length(struct.pack(">I", MAX_FRAME_BYTES + 1))
    with pytest.raises(ProtocolError):
        decode_frame_length(struct.pack(">I", 0))
    with pytest.raises(ProtocolError):
        decode_frame_length(b"\x00\x00")
    with pytest.raises(ProtocolError):
        decode_frame_length(struct.pack(">I", 0xFFFFFFFF))

    # an oversized header is refused before any payload byte is requested
    requested = []
    data = struct.pack(">I", MAX_FRAME_BYTES + 1) + b"x" * 10
    stream = io.BytesIO(data)

    def recv(n):
        requested.append(n)
        return stream.read(n)

    with pytest.raises(ProtocolError):
        read_frame(recv)
    assert requested == [4]


def test_frame_truncated_and_malformed_payloads_fail_closed():
    good = encode_frame({"verb": "LIST"})
    assert read_frame(io.BytesIO(good).read) == {"verb": "LIST"}
    for cut in (0, 2, 4, len(good) - 1):
        with pytest.raises(ProtocolError, match="truncated"):
            read_frame(io.BytesIO(good[:cut]).read)
    # short reads are reassembled
    one_byte = io.BytesIO(good)
    assert read_frame(lambda n: one_byte.read(1)) == {"verb": "LIST"}
    for payload in (b"not json", b'{"a":1,"a":2}', b'{"a":NaN}', b"\xff\xfe\xfd"):
        frame = struct.pack(">I", len(payload)) + payload
        with pytest.raises(ProtocolError):
            read_frame(io.BytesIO(frame).read)


# One case per body field (nested dispatch members individually).
_FIELD_MUTATIONS = {
    "v": ("v", 2),
    "kind": ("kind", "route-approval-x"),
    "gate": ("gate", "G5"),
    "mission_id": ("mission_id", "mission-2"),
    "index": ("index", 3),
    "step_id": ("step_id", "STEP0000000000000002"),
    "step": ("step", {"action": "run_python", "args": {"code": "x"}}),
    "route_digest": ("route_digest", "c" * 64),
    "approval_content_sha256": ("approval_content_sha256", "d" * 64),
    "effective_risk_tier": ("effective_risk_tier", 2),
    "reasons.drop": ("reasons", ("tier 3 requires human approval",)),
    "reasons.empty": ("reasons", ()),
    "reasons.reordered": ("reasons", ("content sha256 prefix bbbbbbbbbbbbbbbb",
                                      "tier 3 requires human approval")),
    "reasons.extra": ("reasons", ("tier 3 requires human approval",
                                  "content sha256 prefix bbbbbbbbbbbbbbbb",
                                  "recovery guard denied: x")),
    "reasons.duplicate": ("reasons", ("tier 3 requires human approval",
                                      "tier 3 requires human approval",
                                      "content sha256 prefix bbbbbbbbbbbbbbbb")),
    "dispatch.executable": ("dispatch", dict(ap.build_dispatch("/usr/bin/codex"), executable="/tmp/evil")),
    "dispatch.model": ("dispatch", dict(ap.build_dispatch("/usr/bin/codex"), model="m")),
    "dispatch.sandbox_mode": ("dispatch", dict(ap.build_dispatch("/usr/bin/codex"), sandbox_mode="danger-full-access")),
    "dispatch.timeout_seconds": ("dispatch", dict(ap.build_dispatch("/usr/bin/codex"), timeout_seconds=601.0)),
}


def test_field_mutation_table_covers_every_body_field():
    covered = {name.split(".")[0] for name in _FIELD_MUTATIONS}
    assert covered == set(ap.BODY_KEYS)
    assert {n.split(".")[1] for n in _FIELD_MUTATIONS if n.startswith("dispatch.")} == set(ap.DISPATCH_KEYS)


@pytest.mark.parametrize("case", sorted(_FIELD_MUTATIONS))
def test_body_digest_changes_on_each_field(case):
    field, value = _FIELD_MUTATIONS[case]
    base = make_body()
    d = base.to_dict()
    d[field] = value if not isinstance(value, tuple) else list(value)
    changed_bytes = canonical_json(d)
    assert changed_bytes != base.canonical_bytes()
    import hashlib
    assert hashlib.sha256(changed_bytes).hexdigest() != base.digest()
    # and, where the value still validates, via the dataclass digest too
    if field not in ("v", "kind") and case != "reasons.empty":
        kwargs = {k: v for k, v in d.items() if k not in ("v", "kind")}
        kwargs["reasons"] = tuple(kwargs["reasons"])
        assert ChallengeBody(**kwargs).digest() != base.digest()


def test_body_digest_changes_inside_nested_step_args():
    base = make_body()
    for mutate in (
        lambda s: s["args"].update(code="print('x')"),
        lambda s: s["args"]["n"].append(3),
        lambda s: s.update(side_effect_free=True),
        lambda s: s["write_paths"].append("c"),
        lambda s: s.update(risk_tier=1),
    ):
        step = copy.deepcopy(base.to_dict()["step"])
        mutate(step)
        assert make_body(step=step).digest() != base.digest()


def test_body_digest_is_full_sha256_over_canonical_bytes():
    import hashlib
    d = make_body().digest()
    assert len(d) == 64
    assert d == hashlib.sha256(GOLDEN).hexdigest()


def test_from_dict_requires_exact_keys_and_full_hex():
    good = make_body().to_dict()
    assert ChallengeBody.from_dict(good) == make_body()
    for key in ap.BODY_KEYS:
        missing = dict(good)
        del missing[key]
        with pytest.raises(ProtocolError):
            ChallengeBody.from_dict(missing)
    with pytest.raises(ProtocolError):
        ChallengeBody.from_dict(dict(good, extra=1))
    for bad in (H2[:16], H2[:63], H2 + "0", H2.upper(), "g" * 64, ""):
        with pytest.raises(ProtocolError):
            ChallengeBody.from_dict(dict(good, approval_content_sha256=bad))
        with pytest.raises(ProtocolError):
            ChallengeBody.from_dict(dict(good, route_digest=bad))
    with pytest.raises(ProtocolError):
        ChallengeBody.from_dict(dict(good, gate="G9"))
    with pytest.raises(ProtocolError):
        ChallengeBody.from_dict(dict(good, index=True))
    with pytest.raises(ProtocolError):
        ChallengeBody.from_dict(dict(good, index=-1))
    with pytest.raises(ProtocolError):
        ChallengeBody.from_dict(dict(good, reasons=[1]))
    with pytest.raises(ProtocolError):
        ChallengeBody.from_dict(dict(good, dispatch={"executable": "x"}))
    with pytest.raises(ProtocolError):
        ChallengeBody.from_dict(dict(good, dispatch=dict(good["dispatch"], extra=1)))
    with pytest.raises(ProtocolError):
        ChallengeBody.from_dict(dict(good, v=2))
    with pytest.raises(ProtocolError):
        ChallengeBody.from_dict([good])


def test_build_dispatch_makes_defaults_explicit():
    d = ap.build_dispatch("/x")
    assert d == {"executable": "/x", "model": None,
                 "sandbox_mode": "workspace-write", "timeout_seconds": 600.0}
    assert ap.build_dispatch("/x", model="m")["model"] == "m"
    assert ap.build_dispatch("/x", timeout_seconds=600)["timeout_seconds"] == 600.0
    assert type(ap.build_dispatch("/x", timeout_seconds=600)["timeout_seconds"]) is float
    for bad in ("600", True, None):
        with pytest.raises(ProtocolError):
            ap.build_dispatch("/x", timeout_seconds=bad)
    with pytest.raises(ProtocolError):
        ap.build_dispatch("/x", bogus="/y")


def test_full_digest_binds_every_broker_field():
    base = dict(body_digest=H1, nonce="a" * 32, boot_id="boot-1",
                epoch="epoch-1", expires_boottime=1000.5)
    ref = full_digest(**base)
    assert len(ref) == 64 and ref != H1
    assert full_digest(**base) == ref
    for name, value in (("body_digest", H2), ("nonce", "b" * 32), ("boot_id", "boot-2"),
                        ("epoch", "epoch-2"), ("expires_boottime", 1000.6)):
        assert full_digest(**dict(base, **{name: value})) != ref, name
    with pytest.raises(ProtocolError):
        full_digest(**dict(base, body_digest=H1[:16]))
    with pytest.raises(ProtocolError):
        full_digest(**dict(base, expires_boottime=float("nan")))


def test_constants_are_fixed_values():
    assert ap.DECISION_TTL_S == 900
    assert ap.PENDING_TTL_S == 600
    assert ap.MAX_PENDING_PER_PEER == 8
    assert ap.MAX_PENDING_TOTAL == 64


def test_protocol_module_is_pure_stdlib():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "security", "approval_protocol.py")
    tree = ast.parse(open(path, encoding="utf-8").read())
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "no relative imports"
            mods.add((node.module or "").split(".")[0])
    stdlib = set(sys.stdlib_module_names)
    assert mods <= stdlib, sorted(mods - stdlib)
    assert not {"socket", "sqlite3", "os", "subprocess"} & mods  # pure: no I/O primitives


def test_protocol_module_is_registered_protected():
    from security.protected_state_registry import source_protected_relative_paths
    from security.scope_guard import FORBIDDEN_RELATIVE
    assert "security/approval_protocol.py" in FORBIDDEN_RELATIVE
    assert "security/approval_protocol.py" in set(source_protected_relative_paths())


# ---- Review A fixes (N1-N5) -------------------------------------------------

def _with_dispatch(**over):
    d = make_body().to_dict()
    d["dispatch"] = dict(d["dispatch"], **over)
    return d


@pytest.mark.parametrize("member,bad", [
    ("executable", 5), ("executable", ""), ("executable", None), ("executable", ["/x"]),
    ("executable", "a\nb"), ("executable", "x" * (ap.MAX_PATH_CHARS + 1)),
    ("model", 5), ("model", ""), ("model", {"a": 1}), ("model", ["m"]),
    ("sandbox_mode", ["x"]), ("sandbox_mode", 5), ("sandbox_mode", ""), ("sandbox_mode", None),
    ("timeout_seconds", "600"), ("timeout_seconds", True), ("timeout_seconds", False),
    ("timeout_seconds", 600), ("timeout_seconds", None), ("timeout_seconds", [1.0]),
    ("timeout_seconds", 0.0), ("timeout_seconds", -1.0),
    ("timeout_seconds", float("nan")), ("timeout_seconds", float("inf")),
])
def test_from_dict_rejects_malformed_dispatch_members(member, bad):
    with pytest.raises(ProtocolError):
        ChallengeBody.from_dict(_with_dispatch(**{member: bad}))
    # and a wire-level body (strict parse path) is refused the same way
    d = _with_dispatch(**{member: bad})
    try:
        raw = json.dumps(d, allow_nan=True).encode()
    except (TypeError, ValueError):
        return
    with pytest.raises(ProtocolError):
        ChallengeBody.from_bytes(raw)


def test_dispatch_members_good_values_accepted():
    for over in ({"model": "gpt-x"}, {"model": None}, {"sandbox_mode": "read-only"},
                 {"timeout_seconds": 0.5}, {"executable": "codex"}):
        ChallengeBody.from_dict(_with_dispatch(**over))
    with pytest.raises(ProtocolError):
        ChallengeBody.from_dict(dict(make_body().to_dict(), dispatch=[]))
    with pytest.raises(ProtocolError):
        ChallengeBody.from_dict(dict(make_body().to_dict(), step=[]))


def test_int_and_float_timeout_cannot_produce_different_digests():
    # 600 is refused outright, so only the float form can ever be digested
    with pytest.raises(ProtocolError):
        ChallengeBody.from_dict(_with_dispatch(timeout_seconds=600))
    a = make_body(dispatch=ap.build_dispatch("/usr/bin/codex", timeout_seconds=600))
    b = make_body(dispatch=ap.build_dispatch("/usr/bin/codex", timeout_seconds=600.0))
    assert a.digest() == b.digest() == make_body().digest()
    # same for the broker-added expiry (SQLite may hand back an int)
    base = dict(body_digest=H1, nonce="a" * 32, boot_id="b", epoch="e")
    assert full_digest(expires_boottime=1000, **base) == full_digest(expires_boottime=1000.0, **base)
    for bad in ("1000", True, None):
        with pytest.raises(ProtocolError):
            full_digest(expires_boottime=bad, **base)


@pytest.mark.parametrize("field,bad", [
    ("mission_id", ""), ("mission_id", "m\n1"), ("mission_id", "x" * 257), ("mission_id", 5),
    ("step_id", ""), ("step_id", "hello world\n"), ("step_id", "a\x00b"), ("step_id", "x" * 257),
    ("step_id", None),
    ("effective_risk_tier", -7), ("effective_risk_tier", 4), ("effective_risk_tier", 10 ** 30),
    ("effective_risk_tier", True), ("effective_risk_tier", 3.0), ("effective_risk_tier", "3"),
    ("reasons", []), ("reasons", [""]), ("reasons", ["ok", "bad\x07"]),
    ("reasons", ["x" * (ap.MAX_REASON_CHARS + 1)]), ("reasons", "tier 3"),
    ("index", 2.0), ("index", "2"),
])
def test_from_dict_value_level_validation(field, bad):
    with pytest.raises(ProtocolError):
        ChallengeBody.from_dict(dict(make_body().to_dict(), **{field: bad}))
    # same rules for direct construction
    kwargs = make_body().to_dict()
    kwargs.pop("v"), kwargs.pop("kind")
    kwargs[field] = bad
    with pytest.raises(ProtocolError):
        ChallengeBody(**kwargs)


def test_value_level_validation_accepts_real_values():
    for tier in (0, 1, 2, 3):
        make_body(effective_risk_tier=tier)
    make_body(step_id="step-0")
    make_body(step_id="STEP0000000000000001", mission_id="mis_ABC1234567")
    make_body(mission_id="x" * 256)


def test_body_is_deeply_immutable_and_digest_is_stable():
    step = {"action": "run_python", "args": {"code": "x", "n": [1, 2]}, "write_paths": ["a"]}
    dispatch = ap.build_dispatch("/usr/bin/codex")
    reasons = ["tier 3 requires human approval"]
    body = make_body(step=step, dispatch=dispatch, reasons=reasons)
    before_bytes, before = body.canonical_bytes(), body.digest()
    # the caller's own objects, mutated after construction, change nothing
    step["args"]["code"] = "evil"
    step["args"]["n"].append(3)
    step["write_paths"].append("b")
    dispatch["executable"] = "/tmp/evil"
    reasons.append("extra")
    assert body.canonical_bytes() == before_bytes and body.digest() == before
    # the body's own containers are read-only
    with pytest.raises(TypeError):
        body.step["action"] = "x"
    with pytest.raises(TypeError):
        body.step["args"]["code"] = "x"
    with pytest.raises(TypeError):
        body.dispatch["executable"] = "x"
    assert isinstance(body.step["args"]["n"], tuple) and isinstance(body.step["write_paths"], tuple)
    assert isinstance(body.reasons, tuple)
    with pytest.raises(Exception):
        body.gate = "G5"  # frozen dataclass
    # to_dict hands out fresh copies: mutating them does not touch the body
    out = body.to_dict()
    out["step"]["args"]["code"] = "evil"
    out["reasons"].append("x")
    assert body.digest() == before
    # from_dict copies too
    raw = body.to_dict()
    parsed = ChallengeBody.from_dict(raw)
    raw["step"]["action"] = "other"
    assert parsed.digest() == before
    assert parsed == body


def test_nesting_depth_limit():
    def nest(k):
        obj = 0
        for _ in range(k):
            obj = [obj]
        return obj

    canonical_json(nest(32))  # at the limit
    with pytest.raises(ProtocolError, match="nesting"):
        canonical_json(nest(33))
    d = {"a": 0}
    for _ in range(40):
        d = {"a": d}
    with pytest.raises(ProtocolError, match="nesting"):
        canonical_json(d)
    # a too-deep step is refused at body validation as well
    with pytest.raises(ProtocolError, match="nesting"):
        make_body(step={"action": "x", "args": nest(40)})
    # and a hostile deep payload on the parse side fails closed
    with pytest.raises(ProtocolError):
        parse_strict(b"[" * 200000 + b"]" * 200000)


# ---- Review B fixes (B-1 .. B-7) --------------------------------------------

def test_b1_mapping_proxy_step_and_dispatch_are_copied_not_aliased():
    from types import MappingProxyType
    inner_args = {"code": "x", "n": [1, 2]}
    nested_proxy = MappingProxyType(inner_args)
    step_src = {"action": "run_python", "args": nested_proxy, "write_paths": ["a"]}
    step = MappingProxyType(step_src)  # as core/coordinator.py builds steps
    dd = ap.build_dispatch("/usr/bin/codex")
    dispatch = MappingProxyType(dd)
    body = make_body(step=step, dispatch=dispatch)
    before_bytes, before = body.canonical_bytes(), body.digest()
    # mutate every caller-owned object behind the proxies
    step_src["action"] = "evil"
    step_src["extra"] = 1
    inner_args["code"] = "evil"
    inner_args["n"].append(3)
    step_src["write_paths"].append("b")
    dd["executable"] = "/tmp/evil"
    assert body.canonical_bytes() == before_bytes and body.digest() == before
    assert body.dispatch["executable"] == "/usr/bin/codex"
    assert body.step["args"]["code"] == "x"
    # the body owns its containers: none of them is the caller's object
    assert body.step is not step and body.dispatch is not dispatch
    assert body.step["args"] is not nested_proxy
    # and the digest equals the plain-dict body's digest
    plain = make_body(step={"action": "run_python", "args": {"code": "x", "n": [1, 2]},
                            "write_paths": ["a"]})
    assert plain.digest() == before


def test_b1_generic_sequence_in_step_is_copied():
    from collections import UserList
    seq = UserList([1, 2])
    body = make_body(step={"action": "a", "args": {"n": seq}})
    before = body.digest()
    seq.append(3)
    assert body.digest() == before
    assert body.step["args"]["n"] == (1, 2)
    # str/bytes are never treated as sequences
    with pytest.raises(ProtocolError):
        make_body(step={"action": "a", "args": {"b": b"xy"}})


def test_b2_parser_rejects_overflowing_numbers():
    for raw in (b'{"a":1e400}', b'[-1e400]', b'{"a":{"b":[1E999]}}', b'1e309'):
        with pytest.raises(ProtocolError):
            parse_strict(raw)
    for raw in (b'{"a":NaN}', b'{"a":Infinity}', b'[-Infinity]'):
        with pytest.raises(ProtocolError):
            parse_strict(raw)
    # the same through the framing layer (S4 handlers never see inf)
    payload = b'{"a":1e400}'
    with pytest.raises(ProtocolError):
        read_frame(io.BytesIO(struct.pack(">I", len(payload)) + payload).read)
    # ordinary finite floats still parse exactly
    assert parse_strict(b'{"a":1.5e3,"b":-0.25}') == {"a": 1500.0, "b": -0.25}


@pytest.mark.parametrize("over", [
    {"mission_id": "m\ud800"},
    {"step": {"action": "a", "args": {"s": "\udfff"}}},
    {"step": {"action": "a", "args": {"big": 10 ** 5000}}},
    {"reasons": ("ok\ud800",)},
])
def test_b3_undigestable_body_refused_at_construction(over):
    with pytest.raises(ProtocolError):
        make_body(**over)


def test_b3_wire_lone_surrogate_refused_at_from_bytes():
    raw = make_body().canonical_bytes().replace(b'"mission-1"', b'"\\ud800"')
    with pytest.raises(ProtocolError):
        ChallengeBody.from_bytes(raw)


_FD_BASE = dict(body_digest=H1, nonce="0123456789abcdef" * 2, boot_id="boot-1",
                epoch="epoch-1", expires_boottime=1000.5)


@pytest.mark.parametrize("name,bad", [
    ("nonce", None), ("nonce", 5), ("nonce", ""), ("nonce", "n" * 32), ("nonce", "A" * 32),
    ("nonce", "a" * 31), ("nonce", "a" * 33), ("nonce", ["a" * 32]), ("nonce", "a" * 32 + "\n"),
    ("boot_id", None), ("boot_id", 5), ("boot_id", ""), ("boot_id", "b\n"), ("boot_id", ["b"]),
    ("boot_id", "x" * (ap.MAX_ID_CHARS + 1)),
    ("epoch", None), ("epoch", ["e"]), ("epoch", ""), ("epoch", "e\x00"), ("epoch", 1),
    ("expires_boottime", 10 ** 400), ("expires_boottime", -1), ("expires_boottime", -0.5),
    ("expires_boottime", float("inf")), ("expires_boottime", float("nan")),
    ("expires_boottime", "1000"), ("expires_boottime", True), ("expires_boottime", None),
    ("expires_boottime", [1.0]),
])
def test_b4_full_digest_type_and_range_checks_raise_protocol_error(name, bad):
    with pytest.raises(ProtocolError):
        full_digest(**dict(_FD_BASE, **{name: bad}))


def test_b4_full_digest_accepts_real_values():
    import secrets
    full_digest(**dict(_FD_BASE, nonce=secrets.token_hex(16)))
    full_digest(**dict(_FD_BASE, expires_boottime=0))
    full_digest(**dict(_FD_BASE, expires_boottime=10 ** 12))
    full_digest(**dict(_FD_BASE, boot_id="x" * ap.MAX_ID_CHARS))


@pytest.mark.parametrize("field,bad", [
    ("mission_id", "m\x7f1"), ("step_id", "a\x7fb"), ("reasons", ["ok", "bad\x7f"]),
])
def test_b6_del_character_rejected(field, bad):
    with pytest.raises(ProtocolError):
        ChallengeBody.from_dict(dict(make_body().to_dict(), **{field: bad}))
    kwargs = make_body().to_dict()
    kwargs.pop("v"), kwargs.pop("kind")
    kwargs[field] = bad
    with pytest.raises(ProtocolError):
        ChallengeBody(**kwargs)
    with pytest.raises(ProtocolError):
        make_body(dispatch=dict(ap.build_dispatch("/usr/bin/codex"), executable="/x\x7f"))


def test_b7_body_is_unhashable_by_design():
    body = make_body()
    assert ChallengeBody.__hash__ is None
    with pytest.raises(TypeError):
        hash(body)
    with pytest.raises(TypeError):
        {body}
    # why: == is Python value equality (1 == 1.0) but the digest is
    # type-exact, so hashing/equality must not stand in for digest identity
    a = make_body(step={"action": "a", "args": {"n": 1}})
    b = make_body(step={"action": "a", "args": {"n": 1.0}})
    assert a == b and a.digest() != b.digest()


@pytest.mark.parametrize("ch", ["\u009b", "\u0085", "‮", " ", "​"])
def test_b5_s3_todo_c1_bidi_currently_accepted_in_text(ch):
    """PINNED CURRENT BEHAVIOUR (review B, B-5): S1 rejects only C0 and DEL.
    C1, bidi, line-separator and zero-width characters pass `_text`, and
    `step` content is not character-filtered at all. The S3 renderer
    (approval_decide) MUST escape every non-printable character of the whole
    body. If S1 is ever widened, update this test deliberately."""
    body = make_body(mission_id="m" + ch + "1")
    assert ch in body.mission_id
    assert "S3-TODO (B-5)" in ap.__doc__


def test_b5_s3_todo_escape_sequences_in_step_currently_accepted():
    body = make_body(step={"action": "a", "args": {"code": "\x1b[2J\x1b[1A"}})
    assert "\x1b" in body.step["args"]["code"]