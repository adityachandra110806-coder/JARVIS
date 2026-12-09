"""Broker client and BrokerApprover. Every transport fault -> (False, reason, None);
an unclassifiable reply shape -> MalformedApproval (BLOCKED)."""
from __future__ import annotations

import socket
import struct
from typing import Any, Callable, Mapping

from .errors import ApprovalError, MalformedApproval, ProtocolError, UnavailableError
from .protocol import (
    ChallengeBody, Request, encode_frame, is_challenge_id, read_frame,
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


class BrokerApprover:
    """Gate-4 approver. Constructed with a challenge_id only; never a principal.
    Returns (approved, reason_or_decision_id, principal)."""
    accepts_context = True

    def __init__(self, challenge_id: str, transport: Transport | None, *,
                 expected_uid: int | None, supported: bool | None = None):
        self.challenge_id = challenge_id
        self._transport = transport
        self._expected_uid = expected_uid
        self._supported = platform_supported() if supported is None else supported

    def __call__(self, *_args, context: Any = None, **_kw):
        if not self._supported or self._transport is None:
            return (False, UNAVAILABLE_REASON, None)
        if not is_challenge_id(self.challenge_id):
            return (False, "bad challenge id", None)
        try:
            body = context if isinstance(context, ChallengeBody) \
                else ChallengeBody.from_dict(context)
        except ProtocolError:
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
