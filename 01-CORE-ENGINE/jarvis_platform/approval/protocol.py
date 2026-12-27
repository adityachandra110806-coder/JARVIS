"""Wire protocol and canonical body for the F-102 approval broker (stdlib only)."""
from __future__ import annotations

import hashlib
import json
import re
import struct
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from .errors import ProtocolError

# Fixed constants. Deliberately not configurable from env or payload.
DECISION_TTL_S = 900
PENDING_TTL_S = 600
MAX_PENDING_PER_PEER = 8
MAX_PENDING_TOTAL = 64
MAX_FRAME_BYTES = 256 * 1024
BODY_VERSION = 1
BODY_KIND = "route-approval"
GATES = ("G4", "G5")
VERBS = ("PROPOSE", "STATUS", "CONSUME", "SHOW", "LIST")

CHALLENGE_ID_RE = re.compile(r"\Achal_[0-9a-f]{32}\Z")
SHA256_RE = re.compile(r"\A[0-9a-f]{64}\Z")

BODY_KEYS = frozenset({
    "v", "kind", "gate", "mission_id", "index", "step_id", "step",
    "route_digest", "approval_content_sha256", "effective_risk_tier",
    "reasons", "dispatch",
})
DISPATCH_KEYS = frozenset({"executable", "model", "sandbox_mode", "timeout_seconds"})


def is_challenge_id(value: Any) -> bool:
    return isinstance(value, str) and CHALLENGE_ID_RE.match(value) is not None


def canonical_json(obj: Any) -> bytes:
    try:
        return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                          allow_nan=False, ensure_ascii=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ProtocolError(f"not canonicalizable: {exc}") from exc


def _no_dupes(pairs):
    out = {}
    for k, v in pairs:
        if not isinstance(k, str):  # defensive; JSON keys are always str
            raise ProtocolError("non-string key")
        if k in out:
            raise ProtocolError(f"duplicate key: {k!r}")
        out[k] = v
    return out


def _bad_const(name):
    raise ProtocolError(f"non-finite constant not allowed: {name}")


def parse_strict(raw: bytes | str) -> Any:
    """Parse JSON rejecting duplicate keys, NaN/Infinity and invalid UTF-8."""
    try:
        text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw
        return json.loads(text, object_pairs_hook=_no_dupes, parse_constant=_bad_const)
    except ProtocolError:
        raise
    except (ValueError, UnicodeDecodeError, RecursionError) as exc:
        raise ProtocolError(f"invalid JSON: {exc}") from exc


def _check_plain(obj: Any, depth: int = 0) -> None:
    if depth > 32:
        raise ProtocolError("nesting too deep")
    if obj is None or isinstance(obj, (bool, str, int)):
        return
    if isinstance(obj, float):
        if obj != obj or obj in (float("inf"), float("-inf")):
            raise ProtocolError("non-finite float")
        return
    if isinstance(obj, list):
        for x in obj:
            _check_plain(x, depth + 1)
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            if not isinstance(k, str):
                raise ProtocolError("non-string key")
            _check_plain(v, depth + 1)
        return
    raise ProtocolError(f"unsupported type {type(obj).__name__}")


@dataclass(frozen=True)
class ChallengeBody:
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
            "v": self.v, "kind": self.kind, "gate": self.gate,
            "mission_id": self.mission_id, "index": self.index,
            "step_id": self.step_id, "step": dict(self.step),
            "route_digest": self.route_digest,
            "approval_content_sha256": self.approval_content_sha256,
            "effective_risk_tier": self.effective_risk_tier,
            "reasons": list(self.reasons), "dispatch": dict(self.dispatch),
        }

    def canonical_bytes(self) -> bytes:
        return canonical_json(self.to_dict())

    def digest(self) -> str:
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @classmethod
    def from_dict(cls, d: Any) -> "ChallengeBody":
        if not isinstance(d, dict) or set(d) != BODY_KEYS:
            raise ProtocolError("body keys must match exactly")
        _check_plain(d)

        def need(name, typ):
            val = d[name]
            if isinstance(val, bool) or not isinstance(val, typ):
                raise ProtocolError(f"body field {name} has wrong type")
            return val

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
        content = need("approval_content_sha256", str)
        if not SHA256_RE.match(content):  # full 64 hex, never truncated
            raise ProtocolError("approval_content_sha256 must be full sha256 hex")
        tier = need("effective_risk_tier", int)
        reasons = need("reasons", list)
        if not all(isinstance(r, str) for r in reasons):
            raise ProtocolError("reasons must be strings")
        dispatch = need("dispatch", dict)
        if set(dispatch) != DISPATCH_KEYS:
            raise ProtocolError("dispatch keys must match exactly")
        return cls(gate, mission_id, index, step_id, step, route_digest, content,
                   tier, tuple(reasons), dispatch)


def full_digest(body_digest: str, nonce: str, boot_id: str, epoch: str,
                expires_boottime: float) -> str:
    """SHA-256 over the body digest plus the broker-added fields."""
    payload = canonical_json({
        "body_sha256": body_digest, "nonce": nonce, "boot_id": boot_id,
        "epoch": epoch, "expires_boottime": expires_boottime,
    })
    return hashlib.sha256(payload).hexdigest()


# ---- request / decision dataclasses ---------------------------------------

@dataclass(frozen=True)
class Request:
    verb: str
    challenge_id: str | None = None
    body: Mapping[str, Any] | None = None
    body_digest: str | None = None
    gate: str | None = None

    def to_dict(self) -> dict:
        d: dict = {"verb": self.verb}
        for k in ("challenge_id", "body", "body_digest", "gate"):
            v = getattr(self, k)
            if v is not None:
                d[k] = v
        return d

    @classmethod
    def from_dict(cls, d: Any) -> "Request":
        if not isinstance(d, dict):
            raise ProtocolError("request must be an object")
        _check_plain(d)
        verb = d.get("verb")
        if verb not in VERBS:
            raise ProtocolError("unknown verb")
        allowed = {
            "PROPOSE": {"verb", "body"},
            "STATUS": {"verb", "challenge_id"},
            "SHOW": {"verb", "challenge_id"},
            "LIST": {"verb"},
            "CONSUME": {"verb", "challenge_id", "body_digest", "gate"},
        }[verb]
        if set(d) != allowed:
            raise ProtocolError(f"{verb} keys must be exactly {sorted(allowed)}")
        cid = d.get("challenge_id")
        if cid is not None and not is_challenge_id(cid):
            raise ProtocolError("bad challenge_id")
        if verb == "PROPOSE":
            ChallengeBody.from_dict(d["body"])
        if verb == "CONSUME":
            if not (isinstance(d["body_digest"], str) and SHA256_RE.match(d["body_digest"])):
                raise ProtocolError("bad body_digest")
            if d["gate"] not in GATES:
                raise ProtocolError("bad gate")
        return cls(verb, cid, d.get("body"), d.get("body_digest"), d.get("gate"))


@dataclass(frozen=True)
class Decision:
    challenge_id: str
    decision: str  # "approved" | "denied"
    principal: str
    generation: int
    sudo_uid: int
    tty: str
    boot_id: str
    decided_at: float
    decision_id: str = field(default="")


# ---- framing ----------------------------------------------------------------

def encode_frame(obj: Any) -> bytes:
    payload = canonical_json(obj)
    if len(payload) > MAX_FRAME_BYTES:
        raise ProtocolError("frame too large")
    return struct.pack(">I", len(payload)) + payload


def decode_frame_length(header: bytes) -> int:
    if len(header) != 4:
        raise ProtocolError("truncated header")
    (n,) = struct.unpack(">I", header)
    if n == 0 or n > MAX_FRAME_BYTES:
        raise ProtocolError("frame length out of range")
    return n


def read_frame(recv: Callable[[int], bytes]) -> Any:
    """Read one frame using recv(n)->bytes; strict parse of the payload."""
    def exact(n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = recv(n - len(buf))
            if not chunk:
                raise ProtocolError("truncated frame")
            buf += chunk
        return buf
    n = decode_frame_length(exact(4))
    return parse_strict(exact(n))
