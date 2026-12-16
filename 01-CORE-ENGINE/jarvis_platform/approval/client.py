"""Broker client and BrokerApprover. Every transport fault -> (False, reason, None);
an unclassifiable reply shape -> MalformedApproval (BLOCKED)."""
from __future__ import annotations

import hashlib
import socket
import struct
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from .errors import ApprovalError, MalformedApproval, ProtocolError, UnavailableError
from .protocol import (
    BODY_KIND, BODY_VERSION, ChallengeBody, Request, canonical_json, encode_frame,
    is_challenge_id, parse_strict, read_frame,
)

CONNECT_TIMEOUT_S = 5.0
REPLY_TIMEOUT_S = 10.0
UNAVAILABLE_REASON = "approval broker unavailable on this platform"

# transport: request dict -> (reply object, peer uid)
Transport = Callable[[dict], "tuple[Any, int]"]


def platform_supported() -> bool:
    return hasattr(socket, "AF_UNIX") and hasattr(socket, "SO_PEERCRED")


class UnixTransport:
    def __init__(self, path: str, connect_timeout: float = CONNECT_TIMEOUT_S,
                 reply_timeout: float = REPLY_TIMEOUT_S):
        if not platform_supported():
            raise UnavailableError(UNAVAILABLE_REASON)
        self.path, self.ct, self.rt = path, connect_timeout, reply_timeout

    def __call__(self, request: dict):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            s.settimeout(self.ct)
            s.connect(self.path)
            s.settimeout(self.rt)
            raw = s.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
            _pid, uid, _gid = struct.unpack("3i", raw)
            s.sendall(encode_frame(request))
            return read_frame(s.recv), uid
        finally:
            s.close()


def step_content_sha256(step: Any, effective_risk_tier: int) -> str:
    """Full SHA-256 over the approval-relevant content of one step (canonical JSON).
    Raises ProtocolError for a step that is not a plain JSON object."""
    if not isinstance(step, Mapping):
        raise ProtocolError("step must be an object")
    payload = {
        "action": step.get("action"), "service": step.get("service"),
        "write_paths": step.get("write_paths"), "args": step.get("args"),
        "effective_risk_tier": effective_risk_tier,
        "side_effect_free": bool(step.get("side_effect_free", False)),
        "verifier": step.get("verifier"),
        "dependencies_healthy": bool(step.get("dependencies_healthy", False)),
    }
    return hashlib.sha256(canonical_json(payload)).hexdigest()


@dataclass(frozen=True)
class ApproverBinding:
    """Construction-time facts about the ONE step a challenge covers. They come from the
    process that proposed the challenge, never from the step or from the model."""
    mission_id: str
    index: int
    route_digest: str
    dispatch: Mapping[str, Any]
    gate: str = "G4"


def build_context(step: Any, reasons: Any, binding: Any, *,
                  effective_risk_tier: int | None = None) -> ChallengeBody:
    """Build the canonical challenge body from the step itself plus the binding. The
    proposer and BrokerApprover both use this, so their digests agree exactly; any
    difference in the step, the reasons or the binding gives a different digest.
    Raises ProtocolError on anything that cannot be represented (fail closed)."""
    if not isinstance(binding, ApproverBinding):
        raise ProtocolError("no approver binding")
    if not isinstance(step, Mapping):
        raise ProtocolError("step must be an object")
    if not isinstance(reasons, (list, tuple)):
        raise ProtocolError("reasons must be a list")
    # JSON round trip: tuples become lists exactly as they will on the wire, and anything
    # that is not plain JSON (objects, NaN, non-string keys) is refused here.
    plain = parse_strict(canonical_json(dict(step)))
    tier = plain.get("risk_tier") if effective_risk_tier is None else effective_risk_tier
    if isinstance(tier, bool) or not isinstance(tier, int):
        raise ProtocolError("step has no integer risk tier")
    step_id = plain.get("step_id")
    if not isinstance(step_id, str) or not step_id:
        raise ProtocolError("step has no step_id")
    return ChallengeBody.from_dict({
        "v": BODY_VERSION, "kind": BODY_KIND, "gate": binding.gate,
        "mission_id": binding.mission_id, "index": binding.index, "step_id": step_id,
        "step": plain, "route_digest": binding.route_digest,
        "approval_content_sha256": step_content_sha256(plain, tier),
        "effective_risk_tier": tier, "reasons": list(reasons),
        "dispatch": parse_strict(canonical_json(dict(binding.dispatch))),
    })


class BrokerApprover:
    """Gate-4 approver. Constructed with a challenge_id (and, for use by the kernel, an
    ApproverBinding); never a principal. Returns (approved, reason_or_decision_id, principal).

    The kernel calls an approver as ``approver(step, reasons)`` (core/mission_runner.py). In
    that form the challenge body is rebuilt from the step and reasons the kernel is asking
    about plus the construction-time binding, and the broker releases the decision only if
    that body has the digest the human approved. A caller that already holds the body may
    still pass ``context=``. Every failure denies; nothing here can approve by default."""
    accepts_context = True

    def __init__(self, challenge_id: str, transport: Transport | None, *,
                 expected_uid: int | None, supported: bool | None = None,
                 binding: ApproverBinding | None = None):
        self.challenge_id = challenge_id
        self._transport = transport
        self._expected_uid = expected_uid
        self._supported = platform_supported() if supported is None else supported
        self._binding = binding

    def __call__(self, step: Any = None, reasons: Any = None, *, context: Any):
        # Review B F4 (COUNCIL-fix1215-w1 item 12): `context` is required and
        # keyword-only, so the kernel's ApprovalContext is never skipped.
        if not self._supported or self._transport is None:
            return (False, UNAVAILABLE_REASON, None)
        if not is_challenge_id(self.challenge_id):
            return (False, "bad challenge id", None)
        try:
            if context is None:
                body = build_context(step, reasons, self._binding)
            else:
                body = context if isinstance(context, ChallengeBody) \
                    else ChallengeBody.from_dict(context)
        except Exception:  # anything unbuildable denies; a body is never guessed
            return (False, "context could not be built", None)
        try:
            req = Request("CONSUME", challenge_id=self.challenge_id,
                          body_digest=body.digest(), gate=body.gate).to_dict()
            reply, uid = self._transport(req)
        except (OSError, ApprovalError) as exc:
            return (False, f"broker transport fault: {type(exc).__name__}", None)
        if self._expected_uid is None or uid != self._expected_uid:
            return (False, "broker peer uid mismatch", None)
        return self._classify(reply)

    @staticmethod
    def _classify(reply: Any):
        if not isinstance(reply, Mapping) or reply.get("ok") not in (True, False):
            raise MalformedApproval("unclassifiable broker reply")
        if reply["ok"] is False:
            err = reply.get("err")
            if not isinstance(err, str):
                raise MalformedApproval("unclassifiable broker error")
            return (False, err, None)
        approved = reply.get("approved")
        if approved is True:
            did, principal = reply.get("decision_id"), reply.get("principal")
            if not (isinstance(did, str) and isinstance(principal, str)
                    and set(reply) == {"ok", "approved", "decision_id", "principal"}):
                raise MalformedApproval("approved reply has wrong shape")
            return (True, did, principal)
        if approved is False:
            reason = reply.get("reason")
            if not isinstance(reason, str):
                raise MalformedApproval("denied reply has wrong shape")
            return (False, reason, None)
        raise MalformedApproval("unclassifiable broker reply")


def propose(transport: Transport, body: dict, expected_uid: int) -> tuple[str, str]:
    """Phase-1 helper: returns (challenge_id, digest) or raises ApprovalError."""
    reply, uid = transport(Request("PROPOSE", body=body).to_dict())
    if uid != expected_uid:
        raise UnavailableError("broker peer uid mismatch")
    if not isinstance(reply, Mapping) or reply.get("ok") is not True \
            or not is_challenge_id(reply.get("challenge_id")):
        raise ApprovalError(f"propose refused: {reply.get('err') if isinstance(reply, Mapping) else 'bad reply'}")
    return reply["challenge_id"], reply["digest"]
