"""Operator decision helper body for the F-102 approval broker (R4).

S3 of the F-102 implementation, scope ruled by COUNCIL-f102-impl-scope-1209-r1
(section 6 row S3; required behaviour R4) and the r1a design section 3
("The human act"). Standard library only. Nothing here imports `core/`.

Installed (S6, not here) as /usr/local/sbin/jarvis-approve-decide, run as
the jarvis-approval UID and reachable only through
`sudo -u jarvis-approval jarvis-approve-decide <id>` for members of
jarvis-operators, with timestamp_timeout=0 and a PAM stack that requires
pam_u2f (FIDO2 touch) AND the account password (owner answer Q2). The OS
authentication is the trust root; this module only does what comes after it:

  1. the principal comes from SUDO_UID -> enrollment, never from input;
  2. the stored challenge is re-read and re-rendered from this helper's own
     DB read (every non-printable character escaped, the step included);
  3. only the exact typed line `APPROVE <first 8 hex of the digest>`
     approves; anything else (including EOF or an input error) denies;
  4. the decision is committed with principal, enrollment generation,
     SUDO_UID, tty, boot id and CLOCK_BOOTTIME decision time, and appended
     to the decision log, in one BEGIN IMMEDIATE transaction that re-checks
     everything first.

If anything needed for a decision is missing or malformed (SUDO_UID, the
enrollment, the tty, the clock, the boot id, the stored challenge), the
helper refuses and writes nothing. Decisions are written ONLY here: the
broker store (security.approval_broker) has no approve or deny verb.

FIDO2 hardware is not available yet: every hermetic test drives this module
through injected stand-ins for SUDO_UID, the tty and the operator's typed
line. The installed touch tests (S6) stay NOT TESTED until the key exists.
"""
from __future__ import annotations

import hmac
import json
import os
import re
import sys
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Optional

from security.approval_broker import (
    APPROVED,
    CHALLENGE_ID_RE,
    DEFAULT_DB_PATH,
    DENIED,
    MAX_UID,
    PENDING,
    PRINCIPAL_RE,
    RESERVED_PRINCIPALS,
    Enrollee,
    Enrollment,
    _read_boot,
    _read_now,
    boottime_clock,
    connect,
    current_epoch,
    immediate,
    load_enrollment_file,
    new_decision_id,
    read_boot_id,
    row_integrity_ok,
)
from security.approval_protocol import DECISION_TTL_S, ChallengeBody

APPROVE_PREFIX_HEX = 8
SUDO_UID_RE = re.compile(r"\A[0-9]{1,10}\Z")  # ASCII digits only
MAX_TTY_CHARS = 256
# JV-SEC-1050 (COUNCIL-fix1215-w1 item 8, applied to the item 12 renderer): the
# same explicit step_id rule as core.mission_runner._STEP_ID_PATTERN. A stored
# challenge whose step_id breaks it, or whose display has other than exactly
# one gate line, is a malformed display and is refused before any decision.
DISPLAY_STEP_ID_RE = re.compile(r"\A[A-Za-z0-9._:-]{1,64}\Z")
MALFORMED_DISPLAY = "malformed approval display: not available for approval"

EXIT_APPROVED = 0
EXIT_REFUSED = 1
EXIT_USAGE = 2
EXIT_DENIED = 3


class DecideRefused(Exception):
    """No decision was recorded. The message is constant text."""


@dataclass(frozen=True)
class DecisionOutcome:
    challenge_id: str
    decision: str  # "approved" or "denied"
    decision_id: str
    principal: str


# ---------------------------------------------------------------- inputs

def parse_sudo_uid(env: Mapping[str, Any]) -> int:
    """SUDO_UID as set by setuid sudo: ASCII digits only, in UID range."""
    try:
        raw = env.get("SUDO_UID")
    except Exception as exc:  # noqa: BLE001
        raise DecideRefused("SUDO_UID unavailable") from exc
    if type(raw) is not str or not SUDO_UID_RE.match(raw):
        raise DecideRefused("SUDO_UID missing or malformed")
    uid = int(raw)
    if uid > MAX_UID:
        raise DecideRefused("SUDO_UID missing or malformed")
    return uid


def _enrollee_for(enrollment_loader: Callable[[], Enrollment], uid: int) -> Enrollee:
    try:
        enrollment = enrollment_loader()
    except Exception as exc:  # noqa: BLE001
        raise DecideRefused("enrollment unavailable") from exc
    if not isinstance(enrollment, Enrollment):
        raise DecideRefused("enrollment unavailable")
    enrollee = enrollment.for_uid(uid)
    if enrollee is None:
        raise DecideRefused("not an enrolled operator")
    if (type(enrollee.principal) is not str or not PRINCIPAL_RE.match(enrollee.principal)
            or enrollee.principal in RESERVED_PRINCIPALS):
        raise DecideRefused("enrollment unavailable")
    return enrollee


def _read_tty(tty_reader: Callable[[], Any]) -> str:
    try:
        tty = tty_reader()
    except Exception as exc:  # noqa: BLE001
        raise DecideRefused("no controlling terminal") from exc
    if (type(tty) is not str or not tty or len(tty) > MAX_TTY_CHARS
            or any(not 0x20 < ord(ch) < 0x7F for ch in tty)):
        raise DecideRefused("no controlling terminal")
    return tty


def default_tty() -> str:
    """The terminal on stdin (sudo use_pty gives the helper one)."""
    return os.ttyname(sys.stdin.fileno())


# ------------------------------------------------------------- rendering

def escape_display(text: str) -> str:
    """Printable-ASCII rendering of any string: C0/C1 controls, DEL,
    bidi overrides, zero-width and every other non-ASCII character become
    \\uXXXX escapes (approval_protocol B-5 S3-TODO)."""
    return json.dumps(text, ensure_ascii=True)[1:-1].replace("\x7f", "\\u007f")


def display_id(value: str) -> str:
    """An id as a JSON string literal (ASCII only, DEL escaped), so the
    display shows where it starts and ends and a reader can json.loads it."""
    return json.dumps(value, ensure_ascii=True).replace("\x7f", "\\u007f")


def _escaped_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=True, sort_keys=True, indent=2).replace("\x7f", "\\u007f")


def render_challenge(challenge_id: str, row: Mapping[str, Any]) -> str:
    """Operator display of one stored challenge, from the stored body bytes
    (strictly re-parsed). Raises DecideRefused unless the result is pure
    printable ASCII plus newlines."""
    try:
        body = ChallengeBody.from_bytes(bytes(row["body"]))
    except Exception as exc:  # noqa: BLE001
        raise DecideRefused("stored challenge unreadable") from exc
    data = body.to_dict()
    dispatch = data["dispatch"]
    lines = [
        "JARVIS Tier-3 approval challenge (stored by the broker)",
        f"challenge_id: {escape_display(challenge_id)}",
        f"gate: {escape_display(data['gate'])}",
        f"mission_id: {display_id(data['mission_id'])}",
        f"index: {data['index']}",
        f"step_id: {display_id(data['step_id'])}",
        f"effective_risk_tier: {data['effective_risk_tier']}",
        f"reasons ({len(data['reasons'])}, in order):",
    ]
    lines += [f"  {n}. {escape_display(reason)}" for n, reason in enumerate(data["reasons"], 1)]
    lines += [
        "dispatch:",
        f"  executable: {escape_display(dispatch['executable'])}",
        f"  model: {escape_display(dispatch['model']) if dispatch['model'] is not None else 'null'}",
        f"  sandbox_mode: {escape_display(dispatch['sandbox_mode'])}",
        f"  timeout_seconds: {dispatch['timeout_seconds']!r}",
        f"route_digest: {escape_display(data['route_digest'])}",
        f"approval_content_sha256: {escape_display(data['approval_content_sha256'])}",
        "step (exact JSON, non-printable characters escaped):",
        _escaped_json(data["step"]),
        f"pending until CLOCK_BOOTTIME {row['expires_boottime']!r}",
        f"digest: {escape_display(row['full_sha256'])}",
    ]
    if DISPLAY_STEP_ID_RE.match(data["step_id"]) is None:
        raise DecideRefused(MALFORMED_DISPLAY)
    text = "\n".join(lines)
    if sum(1 for line in text.split("\n") if line.startswith("gate:")) != 1:
        raise DecideRefused(MALFORMED_DISPLAY)
    if any(not (ch == "\n" or 0x20 <= ord(ch) < 0x7F) for ch in text):
        raise DecideRefused("challenge could not be rendered safely")
    return text


def confirmation_approves(line: Any, full_sha256: str) -> bool:
    """True only for exactly `APPROVE <first 8 hex>`. One trailing line
    terminator ("\\n" or "\\r\\n") is removed; nothing else is normalized
    (no strip, no case folding)."""
    if type(line) is not str:
        return False
    if line.endswith("\r\n"):
        line = line[:-2]
    elif line.endswith("\n"):
        line = line[:-1]
    expected = f"APPROVE {full_sha256[:APPROVE_PREFIX_HEX]}"
    return hmac.compare_digest(line.encode("utf-8", "surrogatepass"), expected.encode("ascii"))


# ------------------------------------------------------------------ decide

def _pending_row(conn, challenge_id: str, *, now: float, boot: str) -> Mapping[str, Any]:
    """The stored challenge, only if it is decidable right now."""
    row = conn.execute(
        "SELECT * FROM challenges WHERE challenge_id = ?", (challenge_id,)
    ).fetchone()
    if row is None:
        raise DecideRefused("unknown challenge")
    if row["state"] != PENDING:
        raise DecideRefused("challenge is not pending")
    if row["epoch"] != current_epoch(conn):
        raise DecideRefused("challenge is from an earlier broker epoch")
    if row["boot_id"] != boot:
        raise DecideRefused("challenge is from an earlier boot")
    if not now < row["expires_boottime"]:
        raise DecideRefused("challenge expired")
    if not row_integrity_ok(row):
        raise DecideRefused("stored challenge failed integrity check")
    return row


def decide(
    db_path: str,
    challenge_id: Any,
    *,
    env: Mapping[str, Any],
    tty_reader: Callable[[], Any],
    enrollment_loader: Callable[[], Enrollment],
    clock: Callable[[], Any],
    boot_id_reader: Callable[[], Any],
    read_line: Callable[[], Any],
    write: Callable[[str], Any],
) -> DecisionOutcome:
    """Record one operator decision. There is deliberately no principal
    parameter: the principal is the enrollment entry for SUDO_UID.

    Raises DecideRefused (nothing written) when a decision cannot be
    recorded. Otherwise commits `approved` or `denied` and returns it.
    """
    if type(challenge_id) is not str or not CHALLENGE_ID_RE.match(challenge_id):
        raise DecideRefused("malformed challenge id")
    sudo_uid = parse_sudo_uid(env)
    enrollee = _enrollee_for(enrollment_loader, sudo_uid)
    tty = _read_tty(tty_reader)

    try:
        conn = connect(db_path)
    except Exception as exc:  # noqa: BLE001
        raise DecideRefused("broker store unavailable") from exc
    try:
        try:
            now = _read_now(clock)
            boot = _read_boot(boot_id_reader)
        except Exception as exc:  # noqa: BLE001
            raise DecideRefused("clock or boot id unavailable") from exc
        try:
            row = _pending_row(conn, challenge_id, now=now, boot=boot)
        except DecideRefused:
            raise
        except Exception as exc:  # noqa: BLE001
            raise DecideRefused("broker store unavailable") from exc
        if row["peer_uid"] == sudo_uid:
            # Q4: the approver is a separate operator account, never the
            # account that proposed the step.
            raise DecideRefused("the proposing account cannot decide its own challenge")
        shown_digest = row["full_sha256"]
        write(render_challenge(challenge_id, row) + "\n")
        write(f"Type APPROVE {shown_digest[:APPROVE_PREFIX_HEX]} to approve; anything else denies: ")
        try:
            line = read_line()
        except Exception:  # noqa: BLE001 - EOF or an input error is a denial
            line = None
        decision = APPROVED if confirmation_approves(line, shown_digest) else DENIED

        # Re-check everything inside one write transaction, then commit.
        try:
            with immediate(conn):
                now2 = _read_now(clock)
                boot2 = _read_boot(boot_id_reader)
                fresh = _pending_row(conn, challenge_id, now=now2, boot=boot2)
                if fresh["full_sha256"] != shown_digest or boot2 != boot:
                    raise DecideRefused("challenge changed while it was displayed")
                again = _enrollee_for(enrollment_loader, sudo_uid)
                if again != enrollee:
                    raise DecideRefused("enrollment changed while the challenge was displayed")
                decision_id = new_decision_id()  # JV-GOV-1800: apr_ id
                decision_expires: Optional[float] = (
                    now2 + DECISION_TTL_S if decision == APPROVED else None
                )
                updated = conn.execute(
                    "UPDATE challenges SET state = ?, decision_id = ?, principal = ?, "
                    "generation = ?, sudo_uid = ?, tty = ?, decided_boottime = ?, "
                    "decision_expires_boottime = ?, state_reason = ? "
                    "WHERE challenge_id = ? AND state = 'pending'",
                    (decision, decision_id, enrollee.principal, enrollee.generation,
                     sudo_uid, tty, now2, decision_expires, f"decided: {decision}",
                     challenge_id),
                ).rowcount
                if updated != 1:
                    raise DecideRefused("challenge changed while it was displayed")
                conn.execute(
                    "INSERT INTO decision_log (decision_id, challenge_id, decision, principal, "
                    "generation, sudo_uid, tty, boot_id, epoch, decided_boottime, full_sha256) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (decision_id, challenge_id, decision, enrollee.principal,
                     enrollee.generation, sudo_uid, tty, boot2, fresh["epoch"], now2,
                     shown_digest),
                )
        except DecideRefused:
            raise
        except Exception as exc:  # noqa: BLE001 - no commit -> no decision
            raise DecideRefused("decision could not be recorded") from exc
    finally:
        conn.close()
    write(f"\nRecorded: {decision} (decision {decision_id}, principal {enrollee.principal})\n")
    return DecisionOutcome(challenge_id, decision, decision_id, enrollee.principal)


def main(argv: Optional[list] = None) -> int:
    """`jarvis-approve-decide <challenge_id>` (installed in S6, not here)."""
    args = sys.argv[1:] if argv is None else list(argv)
    if len(args) != 1:
        sys.stderr.write("usage: jarvis-approve-decide <challenge_id>\n")
        return EXIT_USAGE
    try:
        outcome = decide(
            DEFAULT_DB_PATH, args[0],
            env=os.environ,
            tty_reader=default_tty,
            enrollment_loader=load_enrollment_file,
            clock=boottime_clock,
            boot_id_reader=read_boot_id,
            read_line=sys.stdin.readline,
            write=sys.stdout.write,
        )
    except DecideRefused as exc:
        sys.stderr.write(f"refused, nothing recorded: {exc}\n")
        return EXIT_REFUSED
    except Exception:  # noqa: BLE001
        sys.stderr.write("refused, nothing recorded: internal error\n")
        return EXIT_REFUSED
    return EXIT_APPROVED if outcome.decision == APPROVED else EXIT_DENIED


if __name__ == "__main__":  # pragma: no cover - exercised only when installed (S6)
    raise SystemExit(main())
