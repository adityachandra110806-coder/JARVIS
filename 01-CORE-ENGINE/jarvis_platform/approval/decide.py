"""Operator decision helper (the only writer of decisions).

Trust root is the OS: sudo + PAM (pam_u2f touch + password) gates who can run
this helper as the broker account. Code here calls an injectable
`Authenticator`; the principal comes from SUDO_UID -> enrollment, never from
input. Windows always denies.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from typing import Callable, Mapping, Protocol, TextIO

from .errors import AuthenticationError, StoreError
from .protocol import ChallengeBody, Decision, parse_strict
from .store import DecisionStore


class Authenticator(Protocol):
    def authenticate(self, uid: int, principal: str) -> bool: ...


class FakeAuthenticator:
    """Test double. Real deployments rely on the OS (sudo + pam_u2f)."""
    def __init__(self, ok: bool = True):
        self.ok = ok
        self.calls: list[tuple[int, str]] = []

    def authenticate(self, uid: int, principal: str) -> bool:
        self.calls.append((uid, principal))
        return self.ok


class OsAssertedAuthenticator:
    """Production stand-in: authentication already happened in sudo/PAM before
    this process started; we only assert the invoking context (SUDO_UID present
    and a tty). It cannot perform FIDO2 itself."""
    def __init__(self, has_tty: Callable[[], bool] = lambda: sys.stdin.isatty()):
        self._has_tty = has_tty

    def authenticate(self, uid: int, principal: str) -> bool:
        return bool(self._has_tty())


@dataclass(frozen=True)
class Enrollment:
    """uid -> (principal, generation); `live` maps principal -> live generation."""
    entries: Mapping[int, tuple[str, int]]
    live: Mapping[str, int]

    def lookup(self, uid: int):
        return self.entries.get(uid)

    def generation_live(self, principal: str, generation: int) -> bool:
        return self.live.get(principal) == generation

    @classmethod
    def from_json(cls, text: str) -> "Enrollment":
        data = parse_strict(text)
        entries, live = {}, {}
        for item in data["principals"]:
            if set(item) != {"uid", "principal", "generation"}:
                raise ValueError("bad enrollment entry")
            entries[int(item["uid"])] = (str(item["principal"]), int(item["generation"]))
            live[str(item["principal"])] = int(item["generation"])
        return cls(entries, live)


def display_id(value: str) -> str:
    """One ID as the operator display shows it (JV-SEC-1050, Council fix1215-w1 item 8): a JSON
    string literal in printable ASCII only. A planner-chosen mission_id or step_id therefore
    cannot start a new display line (no raw CR/LF or any other line separator) and cannot send a
    terminal escape (no raw control character, DEL included). json.loads() gives the ID back."""
    return json.dumps(value, ensure_ascii=True).replace("\x7f", "\\u007f")


def render(row: dict) -> str:
    """The text the operator reads before deciding. One fact per line; every model-influenced
    value (both IDs, the step, the dispatch, each reason) is JSON-escaped, so the only `gate:`
    line is the one written here. Consumers (api/server.py enrich_pending) decode this format and
    treat a display with more than one gate line as malformed."""
    body = ChallengeBody.from_dict(parse_strict(row["body_json"]))
    lines = [
        f"challenge: {row['challenge_id']}",
        f"gate: {body.gate}  tier: {body.effective_risk_tier}",
        f"mission: {display_id(body.mission_id)}  index: {body.index}  "
        f"step_id: {display_id(body.step_id)}",
        "step: " + json.dumps(body.step, sort_keys=True, ensure_ascii=True),
        "dispatch: " + json.dumps(dict(body.dispatch), sort_keys=True, ensure_ascii=True),
    ]
    lines += [f"reason[{i}]: {json.dumps(r, ensure_ascii=True)}"
              for i, r in enumerate(body.reasons)]
    lines.append(f"digest: {row['full_digest']}")
    return "\n".join(lines)


def confirmation_phrase(row: dict) -> str:
    return "APPROVE " + row["full_digest"][:8]


def decide(store: DecisionStore, challenge_id: str, *, sudo_uid: int | None,
           enrollment: Enrollment, authenticator: Authenticator,
           tty: str, boot_id: str, read_line: Callable[[], str],
           out: TextIO | None = None,
           log: Callable[[Decision], None] | None = None,
           platform_ok: bool | None = None) -> Decision:
    """Run one decision. Raises on any failure (fail closed, nothing written)."""
    if platform_ok is None:
        platform_ok = sys.platform != "win32"
    if not platform_ok:
        raise AuthenticationError("approval unavailable on this platform")
    if sudo_uid is None:
        raise AuthenticationError("no SUDO_UID")
    ent = enrollment.lookup(sudo_uid)
    if ent is None:
        raise AuthenticationError("uid not enrolled")
    principal, generation = ent
    if not enrollment.generation_live(principal, generation):
        raise AuthenticationError("enrollment revoked")
    if not authenticator.authenticate(sudo_uid, principal):
        raise AuthenticationError("authentication failed")
    row = store.get(challenge_id)
    if row is None:
        raise StoreError("unknown challenge")
    if out is not None:
        out.write(render(row) + "\n")
        out.write(f"Type '{confirmation_phrase(row)}' to approve, anything else denies: ")
    typed = read_line().rstrip("\r\n")
    approved = typed == confirmation_phrase(row)  # exact; anything else denies
    decision_id = store.decide(challenge_id, approved, principal=principal,
                               generation=generation, sudo_uid=sudo_uid, tty=tty)
    dec = Decision(challenge_id, "approved" if approved else "denied", principal,
                   generation, sudo_uid, tty, boot_id, store._clock(), decision_id)
    if log is not None:
        log(dec)
    return dec
