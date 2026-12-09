"""Canonical challenge body, digests and wire framing for the F-102 approval broker.

S1 of the F-102 / F-118 (Gate 4) implementation, scope ruled by
COUNCIL-f102-impl-scope-1209-r1 and the r1a design (section 4). Standard
library only. This module is pure: it opens no socket, no file and no
database, reads no environment variable and imports nothing from `core/`.

What lives here (and nothing else):
  * R1 -- the canonical challenge body v1, its canonical bytes and digest,
    and a strict parser (duplicate keys, NaN/Infinity and non-string keys are
    rejected).
  * R2 -- the stored full digest (body digest plus the broker-added fields)
    and length-prefixed framing with a 256 KiB cap.

The constants below are deliberately module constants, not configurable from
the environment or from any payload (owner answers Q5, 2026-12-09).

S3-TODO (B-5) (review B, 2026-12-10): the S1 text check rejects only C0
controls and DEL. C1 controls (e.g. U+009B, U+0085), bidi overrides
(U+202E), U+2028/U+2029 and zero-width characters (U+200B) are accepted, and
`step` content is not character-filtered at all (ESC sequences pass). The
digest binds the exact bytes, so this is not a binding weakness, but it is a
display-spoofing risk: the S3 renderer (approval_decide) MUST escape every
non-printable character of the whole body, step included, before showing it
to the operator. tests/test_approval_protocol.py pins the current behaviour
(test_b5_s3_todo_*).
"""
from __future__ import annotations

import hashlib
import json
import re
import struct
from dataclasses import dataclass
from types import MappingProxyType
from collections.abc import Sequence
from typing import Any, Callable, Mapping

# Decision TTL: 900 s of CLOCK_BOOTTIME. Pending TTL: 600 s. Caps: 8 per peer
# UID, 64 in total. Enforced by the broker (S3); fixed here so there is one
# definition.
DECISION_TTL_S = 900
PENDING_TTL_S = 600
MAX_PENDING_PER_PEER = 8
MAX_PENDING_TOTAL = 64

MAX_FRAME_BYTES = 256 * 1024
_MAX_DEPTH = 32
MAX_ID_CHARS = 256
MAX_PATH_CHARS = 4096
MAX_REASON_CHARS = 4096
MAX_RISK_TIER = 3

BODY_VERSION = 1
BODY_KIND = "route-approval"
GATES = ("G4", "G5")  # G5 is reserved: the first slice never spends a G5 challenge.

# Explicit dispatch defaults, mirroring core.route_entrypoint.build_dispatcher
# (sandbox_mode, model, timeout_seconds). `executable` has no default: it is
# always the runtime's resolved codex executable.
DISPATCH_DEFAULTS: Mapping[str, Any] = {
    "model": None,
    "sandbox_mode": "workspace-write",
    "timeout_seconds": 600.0,
}

BODY_KEYS = frozenset({
    "v", "kind", "gate", "mission_id", "index", "step_id", "step",
    "route_digest", "approval_content_sha256", "effective_risk_tier",
    "reasons", "dispatch",
})
DISPATCH_KEYS = frozenset({"executable", "model", "sandbox_mode", "timeout_seconds"})

SHA256_RE = re.compile(r"\A[0-9a-f]{64}\Z")
NONCE_RE = re.compile(r"\A[0-9a-f]{32}\Z")  # secrets.token_hex(16)


class ProtocolError(ValueError):
    """Malformed frame, body or JSON. Every instance maps to a denial."""


# ------------------------------------------------------------ canonical JSON

def _check_plain(obj: Any, depth: int = 0) -> None:
    """Reject anything that is not plain JSON data with string keys.

    json.dumps(sort_keys=True) would silently stringify an int key, which
    would let two different objects share canonical bytes; so refuse here.
    """
    if depth > _MAX_DEPTH:
        raise ProtocolError("nesting too deep")
    if obj is None or isinstance(obj, (bool, str, int)):
        return
    if isinstance(obj, float):
        if obj != obj or obj in (float("inf"), float("-inf")):
            raise ProtocolError("non-finite float")
        return
    if isinstance(obj, list):
        for item in obj:
            _check_plain(item, depth + 1)
        return
    if isinstance(obj, dict):
        for key, value in obj.items():
            if not isinstance(key, str):
                raise ProtocolError("non-string key")
            _check_plain(value, depth + 1)
        return
    raise ProtocolError(f"unsupported type {type(obj).__name__}")


def canonical_json(obj: Any) -> bytes:
    """sort_keys, compact separators, allow_nan=False, ensure_ascii=False."""
    _check_plain(obj)
    try:
        return json.dumps(
            obj, sort_keys=True, separators=(",", ":"),
            allow_nan=False, ensure_ascii=False,
        ).encode("utf-8")
    except (TypeError, ValueError, RecursionError) as exc:
        raise ProtocolError(f"not canonicalizable: {exc}") from exc


def _no_duplicate_keys(pairs):
    out = {}
    for key, value in pairs:
        if not isinstance(key, str):  # defensive; JSON object keys are always str
            raise ProtocolError("non-string key")
        if key in out:
            raise ProtocolError(f"duplicate key: {key!r}")
        out[key] = value
    return out


def _reject_constant(name):
    raise ProtocolError(f"non-finite constant not allowed: {name}")


def _finite_float(text: str) -> float:
    """parse_float hook: an overflowing literal such as 1e400 would otherwise
    silently become Infinity."""
    value = float(text)
    if value != value or value in (float("inf"), float("-inf")):
        raise ProtocolError(f"non-finite number not allowed: {text[:32]}")
    return value


def parse_strict(raw: bytes | str) -> Any:
    """Parse JSON rejecting duplicate keys, NaN/Infinity (literal or by
    overflow, e.g. 1e400) and invalid UTF-8."""
    try:
        text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw
        return json.loads(
            text, object_pairs_hook=_no_duplicate_keys,
            parse_constant=_reject_constant, parse_float=_finite_float,
        )
    except ProtocolError:
        raise
    except (ValueError, TypeError, RecursionError) as exc:  # UnicodeDecodeError is a ValueError
        raise ProtocolError(f"invalid JSON: {exc}") from exc


# ------------------------------------------------------------ challenge body

def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def build_dispatch(executable: str, **overrides: Any) -> dict:
    """The `dispatch` object with every default made explicit.

    `timeout_seconds` is always a float (600 and 600.0 would otherwise hash
    differently), mirroring build_dispatcher's float() coercion.
    """
    unknown = set(overrides) - set(DISPATCH_DEFAULTS)
    if unknown:
        raise ProtocolError(f"unknown dispatch keys: {sorted(unknown)}")
    out = {"executable": executable}
    out.update(DISPATCH_DEFAULTS)
    out.update(overrides)
    if not _is_number(out["timeout_seconds"]):
        raise ProtocolError("timeout_seconds must be a number")
    out["timeout_seconds"] = float(out["timeout_seconds"])
    return out


_NOT_SEQUENCES = (str, bytes, bytearray, memoryview)


def _is_sequence(obj: Any) -> bool:
    return isinstance(obj, Sequence) and not isinstance(obj, _NOT_SEQUENCES)


def _freeze(obj: Any) -> Any:
    """Deep-immutable owned copy: every Mapping (dict, MappingProxyType, ...)
    -> a read-only mapping over a fresh dict; every Sequence other than
    str/bytes -> tuple. Nothing of the caller's containers is kept."""
    if isinstance(obj, Mapping):
        return MappingProxyType({k: _freeze(v) for k, v in obj.items()})
    if _is_sequence(obj):
        return tuple(_freeze(v) for v in obj)
    return obj


def _thaw(obj: Any) -> Any:
    """Plain owned copy: every Mapping -> dict, every Sequence other than
    str/bytes -> list."""
    if isinstance(obj, Mapping):
        return {k: _thaw(v) for k, v in obj.items()}
    if _is_sequence(obj):
        return [_thaw(v) for v in obj]
    return obj


def _text(name: str, value: Any, limit: int) -> str:
    """Non-empty str, bounded, no control characters (they would be hidden
    from the operator's console rendering)."""
    if not isinstance(value, str) or not value or len(value) > limit:
        raise ProtocolError(f"{name} must be a non-empty string up to {limit} chars")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value):
        raise ProtocolError(f"{name} contains control characters")
    return value


@dataclass(frozen=True)
class ChallengeBody:
    """Canonical body v1 (design section 4). Every field is in the digest.

    Validated and deep-frozen at construction (direct construction and
    from_dict alike), so the digest cannot change afterwards and a caller's
    later mutation of any Mapping/Sequence it passed in (including a
    MappingProxyType over a live dict) has no effect.
    """

    gate: str
    mission_id: str
    index: int
    step_id: str
    step: Mapping[str, Any]
    route_digest: str
    approval_content_sha256: str
    effective_risk_tier: int
    reasons: tuple
    dispatch: Mapping[str, Any]
    v: int = BODY_VERSION
    kind: str = BODY_KIND

    def __post_init__(self) -> None:
        def sset(name, value):
            object.__setattr__(self, name, value)

        def integer(name, value):
            if isinstance(value, bool) or not isinstance(value, int):
                raise ProtocolError(f"body field {name} must be an integer")
            return value

        if integer("v", self.v) != BODY_VERSION:
            raise ProtocolError("unsupported body version")
        if self.kind != BODY_KIND:
            raise ProtocolError("wrong kind")
        if self.gate not in GATES:
            raise ProtocolError("unknown gate")
        _text("mission_id", self.mission_id, MAX_ID_CHARS)
        if integer("index", self.index) < 0:
            raise ProtocolError("negative index")
        _text("step_id", self.step_id, MAX_ID_CHARS)
        for name in ("route_digest", "approval_content_sha256"):
            value = getattr(self, name)  # full 64 hex, never a prefix
            if not (isinstance(value, str) and SHA256_RE.match(value)):
                raise ProtocolError(f"{name} must be full sha256 hex")
        if not 0 <= integer("effective_risk_tier", self.effective_risk_tier) <= MAX_RISK_TIER:
            raise ProtocolError("effective_risk_tier out of range")

        if isinstance(self.reasons, (str, bytes)) or not isinstance(self.reasons, (list, tuple)):
            raise ProtocolError("reasons must be a list")
        reasons = tuple(self.reasons)  # owned copy: validate what is stored
        if not reasons:
            raise ProtocolError("reasons must not be empty")
        for reason in reasons:
            _text("reason", reason, MAX_REASON_CHARS)

        if not isinstance(self.step, Mapping):
            raise ProtocolError("step must be an object")
        if not isinstance(self.dispatch, Mapping):
            raise ProtocolError("dispatch keys must match exactly")
        # Owned plain copies, taken once (any Mapping/Sequence, including a
        # MappingProxyType over a live caller dict). Everything below checks
        # and freezes these copies, never the caller's objects.
        step = _thaw(self.step)
        d = _thaw(self.dispatch)
        if set(d) != DISPATCH_KEYS:
            raise ProtocolError("dispatch keys must match exactly")
        _text("dispatch.executable", d["executable"], MAX_PATH_CHARS)
        if d["model"] is not None:
            _text("dispatch.model", d["model"], MAX_ID_CHARS)
        _text("dispatch.sandbox_mode", d["sandbox_mode"], MAX_ID_CHARS)
        timeout = d["timeout_seconds"]
        # float only: an int 600 and a float 600.0 would hash differently
        if (not isinstance(timeout, float) or isinstance(timeout, bool)
                or timeout != timeout or timeout in (float("inf"), float("-inf"))
                or timeout <= 0):
            raise ProtocolError("dispatch.timeout_seconds must be a finite positive float")

        # Plain-JSON check on the whole body before freezing (non-string keys,
        # NaN/Infinity, unsupported types, nesting depth).
        _check_plain({"step": step, "dispatch": d, "reasons": list(reasons)})
        sset("step", _freeze(step))
        sset("dispatch", _freeze(d))
        sset("reasons", reasons)
        # B-3: a body that cannot be canonically encoded (lone surrogates,
        # ints beyond the int-to-str limit) is refused here, not at digest().
        canonical_json(self.to_dict())

    # Unhashable by design (B-7): == is dataclass value equality, under
    # which 1 == 1.0 == True, while the digest is type-exact. A hash/set/dict
    # key would therefore conflate bodies with different digests. Compare
    # digest() for identity.
    __hash__ = None  # type: ignore[assignment]

    def to_dict(self) -> dict:
        return {
            "v": self.v,
            "kind": self.kind,
            "gate": self.gate,
            "mission_id": self.mission_id,
            "index": self.index,
            "step_id": self.step_id,
            "step": _thaw(self.step),
            "route_digest": self.route_digest,
            "approval_content_sha256": self.approval_content_sha256,
            "effective_risk_tier": self.effective_risk_tier,
            "reasons": list(self.reasons),
            "dispatch": _thaw(self.dispatch),
        }

    def canonical_bytes(self) -> bytes:
        return canonical_json(self.to_dict())

    def digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_dict(cls, data: Any) -> "ChallengeBody":
        """Strict: exact key set and exact types (see __post_init__)."""
        if not isinstance(data, dict) or set(data) != BODY_KEYS:
            raise ProtocolError("body keys must match exactly")
        _check_plain(data)
        if not isinstance(data["reasons"], list):
            raise ProtocolError("reasons must be a list")
        if not isinstance(data["step"], dict):
            raise ProtocolError("step must be an object")
        if not isinstance(data["dispatch"], dict):
            raise ProtocolError("dispatch must be an object")
        return cls(**{k: data[k] for k in BODY_KEYS})

    @classmethod
    def from_bytes(cls, raw: bytes | str) -> "ChallengeBody":
        return cls.from_dict(parse_strict(raw))


def full_digest(body_digest: str, nonce: str, boot_id: str, epoch: str,
                expires_boottime: float) -> str:
    """SHA-256 over the body digest plus the broker-added fields (R2).

    expires_boottime is normalized to float so a value that round-trips
    through SQLite as an int cannot change the digest. Every malformed field
    raises ProtocolError (never OverflowError/TypeError): nonce is 32
    lowercase hex (128-bit, R2), boot_id/epoch are bounded control-free
    strings, expires_boottime is a finite number >= 0.
    """
    if not (isinstance(body_digest, str) and SHA256_RE.match(body_digest)):
        raise ProtocolError("body_digest must be full sha256 hex")
    if not (isinstance(nonce, str) and NONCE_RE.match(nonce)):
        raise ProtocolError("nonce must be 32 lowercase hex")
    _text("boot_id", boot_id, MAX_ID_CHARS)
    _text("epoch", epoch, MAX_ID_CHARS)
    if not _is_number(expires_boottime):
        raise ProtocolError("expires_boottime must be a number")
    try:
        expires = float(expires_boottime)
    except OverflowError as exc:
        raise ProtocolError("expires_boottime out of range") from exc
    if expires != expires or expires in (float("inf"), float("-inf")) or expires < 0:
        raise ProtocolError("expires_boottime must be finite and >= 0")
    payload = canonical_json({
        "body_sha256": body_digest,
        "nonce": nonce,
        "boot_id": boot_id,
        "epoch": epoch,
        "expires_boottime": expires,
    })
    return hashlib.sha256(payload).hexdigest()

# ------------------------------------------------------------------ framing

def encode_frame(obj: Any) -> bytes:
    """4-byte big-endian length, then canonical JSON; payload capped at 256 KiB."""
    payload = canonical_json(obj)
    if len(payload) > MAX_FRAME_BYTES:
        raise ProtocolError("frame too large")
    return struct.pack(">I", len(payload)) + payload


def decode_frame_length(header: bytes) -> int:
    if len(header) != 4:
        raise ProtocolError("truncated header")
    (length,) = struct.unpack(">I", header)
    if length == 0 or length > MAX_FRAME_BYTES:
        raise ProtocolError("frame length out of range")
    return length


def read_frame(recv: Callable[[int], bytes]) -> Any:
    """Read one frame via recv(n) -> bytes; the payload is parsed strictly.

    The length is validated before any payload byte is requested, so an
    oversized header is refused without reading or allocating the body.
    """
    def exact(n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = recv(n - len(buf))
            if not chunk:
                raise ProtocolError("truncated frame")
            buf += chunk
        return buf

    length = decode_frame_length(exact(4))
    return parse_strict(exact(length))
