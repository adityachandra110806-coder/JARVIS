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
"""
from __future__ import annotations

import hashlib
import json
import re
import struct
from dataclasses import dataclass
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


def parse_strict(raw: bytes | str) -> Any:
    """Parse JSON rejecting duplicate keys, NaN/Infinity and invalid UTF-8."""
    try:
        text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw
        return json.loads(
            text, object_pairs_hook=_no_duplicate_keys,
            parse_constant=_reject_constant,
        )
    except ProtocolError:
        raise
    except (ValueError, TypeError, RecursionError) as exc:  # UnicodeDecodeError is a ValueError
        raise ProtocolError(f"invalid JSON: {exc}") from exc


# ------------------------------------------------------------ challenge body

def build_dispatch(executable: str, **overrides: Any) -> dict:
    """The `dispatch` object with every default made explicit."""
    unknown = set(overrides) - set(DISPATCH_DEFAULTS)
    if unknown:
        raise ProtocolError(f"unknown dispatch keys: {sorted(unknown)}")
    out = {"executable": executable}
    out.update(DISPATCH_DEFAULTS)
    out.update(overrides)
    return out


@dataclass(frozen=True)
class ChallengeBody:
    """Canonical body v1 (design section 4). Every field is in the digest."""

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

    def to_dict(self) -> dict:
        return {
            "v": self.v,
            "kind": self.kind,
            "gate": self.gate,
            "mission_id": self.mission_id,
            "index": self.index,
            "step_id": self.step_id,
            "step": dict(self.step),
            "route_digest": self.route_digest,
            "approval_content_sha256": self.approval_content_sha256,
            "effective_risk_tier": self.effective_risk_tier,
            "reasons": list(self.reasons),
            "dispatch": dict(self.dispatch),
        }

    def canonical_bytes(self) -> bytes:
        return canonical_json(self.to_dict())

    def digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_dict(cls, data: Any) -> "ChallengeBody":
        """Strict validation: exact key set, exact types, full-length digests."""
        if not isinstance(data, dict) or set(data) != BODY_KEYS:
            raise ProtocolError("body keys must match exactly")
        _check_plain(data)

        def need(name: str, typ: type):
            value = data[name]
            if isinstance(value, bool) or not isinstance(value, typ):
                raise ProtocolError(f"body field {name} has wrong type")
            return value

        if need("v", int) != BODY_VERSION:
            raise ProtocolError("unsupported body version")
        if need("kind", str) != BODY_KIND:
            raise ProtocolError("wrong kind")
        gate = need("gate", str)
        if gate not in GATES:
            raise ProtocolError("unknown gate")
        mission_id = need("mission_id", str)
        index = need("index", int)
        if index < 0:
            raise ProtocolError("negative index")
        step_id = need("step_id", str)
        step = need("step", dict)
        route_digest = need("route_digest", str)
        if not SHA256_RE.match(route_digest):
            raise ProtocolError("route_digest must be full sha256 hex")
        content = need("approval_content_sha256", str)
        if not SHA256_RE.match(content):  # full 64 hex, never a prefix
            raise ProtocolError("approval_content_sha256 must be full sha256 hex")
        tier = need("effective_risk_tier", int)
        reasons = need("reasons", list)
        if not all(isinstance(r, str) for r in reasons):
            raise ProtocolError("reasons must be strings")
        dispatch = need("dispatch", dict)
        if set(dispatch) != DISPATCH_KEYS:
            raise ProtocolError("dispatch keys must match exactly")
        return cls(gate, mission_id, index, step_id, step, route_digest,
                   content, tier, tuple(reasons), dispatch)

    @classmethod
    def from_bytes(cls, raw: bytes | str) -> "ChallengeBody":
        return cls.from_dict(parse_strict(raw))


def full_digest(body_digest: str, nonce: str, boot_id: str, epoch: str,
                expires_boottime: float) -> str:
    """SHA-256 over the body digest plus the broker-added fields (R2)."""
    if not (isinstance(body_digest, str) and SHA256_RE.match(body_digest)):
        raise ProtocolError("body_digest must be full sha256 hex")
    payload = canonical_json({
        "body_sha256": body_digest,
        "nonce": nonce,
        "boot_id": boot_id,
        "epoch": epoch,
        "expires_boottime": expires_boottime,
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
