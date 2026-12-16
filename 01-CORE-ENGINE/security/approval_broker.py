"""Approval broker store and state machine for F-102 / F-118 (Gate 4).

S3 of the F-102 implementation, scope ruled by COUNCIL-f102-impl-scope-1209-r1
(section 6 row S3; required behaviour R2 and R3) and the r1a design
(sections 3-5). Standard library only. Nothing here imports `core/`.

What lives here (and nothing else):
  * the broker's SQLite store and its state machine (R3):
      pending  -> approved | denied | expired | invalidated
      approved -> spent | expired | invalidated
      spent, denied, expired and invalidated are terminal
    (also enforced by SQLite triggers, so a stray UPDATE cannot leave a
    terminal state or skip a transition);
  * PROPOSE (store a G4 challenge, with the R2 broker fields nonce, boot_id,
    epoch and expires_boottime; caps 8 per peer UID / 64 in total; pending
    TTL 600 s), CONSUME (one BEGIN IMMEDIATE transaction) and STATUS;
  * enrollment parsing (UID -> principal + generation), shared with
    security.approval_decide;
  * small readers for CLOCK_BOOTTIME, the kernel boot id and HALT.

What does NOT live here:
  * decisions. `approved` / `denied` are written only by
    security.approval_decide (R4). This module has no verb that approves,
    denies, raises autonomy, clears HALT or dispatches;
  * sockets, SO_PEERCRED and framing on the wire (S4);
  * BrokerApprover (S4) and approval_propose (S5).

Every dependency on the environment is injected: the clock, the boot-id
reader, the HALT reader and the enrollment loader. Any error, absence or
malformed value from any of them is a denial (fail closed). Each reply is a
plain dict with "status" in {"OK", "DENIED", "ERR"}; reasons are constant
text and never echo caller input.

Platform: the default clock needs CLOCK_BOOTTIME and the default boot-id
reader needs /proc (Linux). Elsewhere (Windows) they raise, so every PROPOSE
and CONSUME fails closed (owner answer Q3: Windows always denies Tier 3).
Hermetic tests inject fakes for both.
"""
from __future__ import annotations

import contextlib
import hashlib
import hmac
import math
import os
import pathlib
import re
import secrets
import sqlite3
import time
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Callable, Mapping, Optional

from security.approval_protocol import (
    GATES,
    MAX_PENDING_PER_PEER,
    MAX_PENDING_TOTAL,
    PENDING_TTL_S,
    SHA256_RE,
    ChallengeBody,
    ProtocolError,
    full_digest,
    parse_strict,
)

# Installed locations (design section 3 / 6). The store is outside
# JARVIS_DATA, owned by the jarvis-approval UID with mode 0700; it is
# registered EXEMPT in security/protected_state_registry.py for that reason.
DEFAULT_DB_PATH = "/var/lib/jarvis-approval/approval.sqlite3"
DEFAULT_ENROLLMENT_PATH = "/etc/jarvis-approval/enrollment.json"
BOOT_ID_PATH = "/proc/sys/kernel/random/boot_id"

PENDING = "pending"
APPROVED = "approved"
DENIED = "denied"
EXPIRED = "expired"
INVALIDATED = "invalidated"
SPENT = "spent"
STATES = frozenset({PENDING, APPROVED, DENIED, EXPIRED, INVALIDATED, SPENT})
TERMINAL_STATES = frozenset({DENIED, EXPIRED, INVALIDATED, SPENT})

# Ids the broker mints itself: secrets.token_hex(16) (128 bits).
CHALLENGE_ID_RE = re.compile(r"\A[0-9a-f]{32}\Z")
# fix1215 C2 (JV-GOV-1800): decision ids are canonical `apr_` approval ids
# (core.identity EntityType.APPROVAL, minted by security/approval_decide.py);
# inside the runner's [A-Za-z0-9_-]{1,64}. The id is an audit reference, not
# a capability: CONSUME is keyed by the 128-bit challenge id plus the body
# digest and the proposing peer.
DECISION_ID_RE = re.compile(r"\Aapr_[0-9ABCDEFGHJKMNPQRSTVWXYZ]{10}\Z")
# core.identity's Crockford alphabet and length, restated here because the
# approval modules import only the standard library.
_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def new_decision_id() -> str:
    """A fresh canonical `apr_` id (same form as core.identity.new_id)."""
    return "apr_" + "".join(secrets.choice(_CROCKFORD) for _ in range(10))
# Same class as core.mission_runner._BROKER_PRINCIPAL_RE (Decision 16).
PRINCIPAL_RE = re.compile(r"\A[A-Za-z0-9_.@-]{1,64}\Z")
# The runner reserves this exact name as its identity-unavailable marker
# (S2 review B F3); enrollment must never hand it out.
RESERVED_PRINCIPALS = frozenset({"UNKNOWN"})
BOOT_ID_RE = re.compile(r"\A[A-Za-z0-9-]{1,64}\Z")
EPOCH_RE = re.compile(r"\A[A-Za-z0-9-]{1,64}\Z")

MAX_UID = 2 ** 32 - 1
MAX_GENERATION = 2 ** 63 - 1
MAX_ENROLLMENT_BYTES = 64 * 1024
MAX_ENROLLED = 256
SQLITE_TIMEOUT_S = 5.0


class BrokerError(Exception):
    """An environment or store fault. Every instance maps to a denial."""


def _ok(**fields: Any) -> dict:
    out = {"status": "OK"}
    out.update(fields)
    return out


def _denied(reason: str) -> dict:
    return {"status": "DENIED", "reason": reason}


def _err(reason: str) -> dict:
    return {"status": "ERR", "reason": reason}


# --------------------------------------------------------------- readers

def boottime_clock() -> float:
    """Seconds of CLOCK_BOOTTIME (does not stop in suspend, cannot be set).

    Raises BrokerError where the clock does not exist (e.g. Windows), so a
    broker there can neither propose nor consume.
    """
    clock_id = getattr(time, "CLOCK_BOOTTIME", None)
    if clock_id is None:
        raise BrokerError("CLOCK_BOOTTIME unavailable on this platform")
    return time.clock_gettime(clock_id)


def read_boot_id(path: str = BOOT_ID_PATH) -> str:
    """The kernel's per-boot UUID. Any read problem raises."""
    with open(path, "r", encoding="ascii") as handle:
        data = handle.read(128)
    if data.endswith("\n"):
        data = data[:-1]
    if not BOOT_ID_RE.match(data):
        raise BrokerError("malformed boot id")
    return data


def halt_file_reader(path: str) -> Callable[[], bool]:
    """HALT-file semantics of core.safety.KillSwitch.status() (F-007):
    FileNotFoundError means absent; the file existing means halted; every
    other error propagates, and the store turns it into a denial."""
    def read() -> bool:
        try:
            os.stat(path)
        except FileNotFoundError:
            return False
        return True
    return read


def killswitch_halt_reader(killswitch: Any) -> Callable[[], bool]:
    """Wrap an object with KillSwitch's status() API. Only an exact
    `halted is False` reads as running; anything else reads as halted."""
    def read() -> bool:
        return killswitch.status().halted is not False
    return read


def _read_now(clock: Callable[[], Any]) -> float:
    value = clock()
    if type(value) not in (int, float):  # bool and subclasses refused
        raise BrokerError("clock returned a non-number")
    value = float(value)
    if not math.isfinite(value) or value < 0:
        raise BrokerError("clock returned a non-finite or negative value")
    return value


def _read_boot(reader: Callable[[], Any]) -> str:
    value = reader()
    if type(value) is not str or not BOOT_ID_RE.match(value):
        raise BrokerError("boot id reader returned a malformed value")
    return value


def halt_state(reader: Optional[Callable[[], Any]]) -> str:
    """"absent", "present" or "unreadable". Only a reader that returns the
    exact object False reads as absent; a missing reader, an exception or
    any other value is not absence."""
    if reader is None:
        return "unreadable"
    try:
        value = reader()
    except Exception:  # noqa: BLE001 - any HALT read error -> deny (R3)
        return "unreadable"
    if value is False:
        return "absent"
    if value is True:
        return "present"
    return "unreadable"


# ------------------------------------------------------------- enrollment

@dataclass(frozen=True)
class Enrollee:
    uid: int
    principal: str
    generation: int


class Enrollment:
    """Read-only UID -> enrollee map, parsed from root-owned enrollment.json."""

    def __init__(self, enrollees: tuple):
        self._by_uid = MappingProxyType({e.uid: e for e in enrollees})
        self._by_principal = MappingProxyType({e.principal: e for e in enrollees})

    def for_uid(self, uid: int) -> Optional[Enrollee]:
        if type(uid) is not int:
            return None
        return self._by_uid.get(uid)

    def for_principal(self, principal: str) -> Optional[Enrollee]:
        if type(principal) is not str:
            return None
        return self._by_principal.get(principal)


def _exact_int(value: Any, low: int, high: int) -> bool:
    return type(value) is int and low <= value <= high


def parse_enrollment(raw: Any) -> Enrollment:
    """Strict: {"v": 1, "principals": [{"uid", "principal", "generation"}]}.

    Duplicate JSON keys, NaN, extra or missing keys, non-exact types, a
    principal outside PRINCIPAL_RE, the reserved name UNKNOWN, generation < 1
    and a UID or principal enrolled twice all raise ProtocolError.
    """
    if not isinstance(raw, (bytes, bytearray, str)):
        raise ProtocolError("enrollment must be JSON text")
    if len(raw) > MAX_ENROLLMENT_BYTES:
        raise ProtocolError("enrollment too large")
    data = parse_strict(raw)
    if type(data) is not dict or set(data) != {"v", "principals"}:
        raise ProtocolError("enrollment keys must be exactly v, principals")
    if not _exact_int(data["v"], 1, 1):
        raise ProtocolError("unsupported enrollment version")
    principals = data["principals"]
    if type(principals) is not list or len(principals) > MAX_ENROLLED:
        raise ProtocolError("enrollment principals must be a bounded list")
    enrollees = []
    uids = set()
    names = set()
    for entry in principals:
        if type(entry) is not dict or set(entry) != {"uid", "principal", "generation"}:
            raise ProtocolError("enrollment entry keys must be exactly uid, principal, generation")
        uid, name, generation = entry["uid"], entry["principal"], entry["generation"]
        if not _exact_int(uid, 0, MAX_UID):
            raise ProtocolError("enrollment uid out of range")
        if type(name) is not str or not PRINCIPAL_RE.match(name) or name in RESERVED_PRINCIPALS:
            raise ProtocolError("enrollment principal malformed or reserved")
        if not _exact_int(generation, 1, MAX_GENERATION):
            raise ProtocolError("enrollment generation out of range")
        if uid in uids or name in names:
            raise ProtocolError("uid or principal enrolled twice")
        uids.add(uid)
        names.add(name)
        enrollees.append(Enrollee(uid, name, generation))
    return Enrollment(tuple(enrollees))


def load_enrollment_file(path: str = DEFAULT_ENROLLMENT_PATH) -> Enrollment:
    """Read and strictly parse the enrollment file. Re-read on every use, so
    a revocation (generation bump or removal) takes effect immediately."""
    with open(path, "rb") as handle:
        raw = handle.read(MAX_ENROLLMENT_BYTES + 1)
    return parse_enrollment(raw)


# ------------------------------------------------------------------ store

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS challenges (
    challenge_id              TEXT PRIMARY KEY,
    state                     TEXT NOT NULL CHECK (state IN
                                  ('pending','approved','denied','expired','invalidated','spent')),
    peer_uid                  INTEGER NOT NULL,
    gate                      TEXT NOT NULL,
    body                      BLOB NOT NULL,
    body_sha256               TEXT NOT NULL,
    nonce                     TEXT NOT NULL,
    boot_id                   TEXT NOT NULL,
    epoch                     TEXT NOT NULL,
    expires_boottime          REAL NOT NULL,
    full_sha256               TEXT NOT NULL,
    created_boottime          REAL NOT NULL,
    decision_id               TEXT,
    principal                 TEXT,
    generation                INTEGER,
    sudo_uid                  INTEGER,
    tty                       TEXT,
    decided_boottime          REAL,
    decision_expires_boottime REAL,
    state_reason              TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS decision_log (
    seq               INTEGER PRIMARY KEY AUTOINCREMENT,
    decision_id       TEXT NOT NULL UNIQUE,
    challenge_id      TEXT NOT NULL,
    decision          TEXT NOT NULL CHECK (decision IN ('approved','denied')),
    principal         TEXT NOT NULL,
    generation        INTEGER NOT NULL,
    sudo_uid          INTEGER NOT NULL,
    tty               TEXT NOT NULL,
    boot_id           TEXT NOT NULL,
    epoch             TEXT NOT NULL,
    decided_boottime  REAL NOT NULL,
    full_sha256       TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS challenges_state_machine
BEFORE UPDATE OF state ON challenges
WHEN NOT (
       (OLD.state = 'pending'  AND NEW.state IN ('approved','denied','expired','invalidated'))
    OR (OLD.state = 'approved' AND NEW.state IN ('spent','expired','invalidated'))
)
BEGIN
    SELECT RAISE(ABORT, 'illegal challenge state transition');
END;
CREATE TRIGGER IF NOT EXISTS challenges_no_delete
BEFORE DELETE ON challenges
BEGIN
    SELECT RAISE(ABORT, 'challenges are never deleted');
END;
CREATE TRIGGER IF NOT EXISTS decision_log_no_update
BEFORE UPDATE ON decision_log
BEGIN
    SELECT RAISE(ABORT, 'decision_log is append-only');
END;
CREATE TRIGGER IF NOT EXISTS decision_log_no_delete
BEFORE DELETE ON decision_log
BEGIN
    SELECT RAISE(ABORT, 'decision_log is append-only');
END;
"""


def connect(db_path: str, *, create: bool = False) -> sqlite3.Connection:
    """Autocommit connection (transactions are explicit). Without `create`
    the database must already exist (the decide helper never creates one)."""
    if type(db_path) is not str or not db_path:
        raise BrokerError("db path must be a non-empty str")
    if create:
        conn = sqlite3.connect(db_path, timeout=SQLITE_TIMEOUT_S, isolation_level=None)
    else:
        uri = pathlib.Path(os.path.abspath(db_path)).as_uri() + "?mode=rw"
        conn = sqlite3.connect(uri, uri=True, timeout=SQLITE_TIMEOUT_S, isolation_level=None)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA synchronous=FULL")
    except BaseException:
        conn.close()
        raise
    return conn


@contextlib.contextmanager
def immediate(conn: sqlite3.Connection):
    """One BEGIN IMMEDIATE transaction: COMMIT on normal exit (including a
    `return` inside the block), ROLLBACK on any exception. A failed COMMIT
    raises, so a caller can never report success for an uncommitted write."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        with contextlib.suppress(Exception):
            conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def current_epoch(conn: sqlite3.Connection) -> Optional[str]:
    row = conn.execute("SELECT value FROM meta WHERE key = 'epoch'").fetchone()
    return None if row is None else row[0]


def row_integrity_ok(row: Mapping[str, Any]) -> bool:
    """The stored body, body digest and R2 full digest agree, and the gate
    column equals the body's gate. False on any malformed column."""
    try:
        body = ChallengeBody.from_bytes(bytes(row["body"]))
        if not hmac.compare_digest(body.digest(), row["body_sha256"]):
            return False
        if hashlib.sha256(bytes(row["body"])).hexdigest() != row["body_sha256"]:
            return False
        if body.gate != row["gate"]:
            return False
        recomputed = full_digest(row["body_sha256"], row["nonce"], row["boot_id"],
                                 row["epoch"], row["expires_boottime"])
        return hmac.compare_digest(recomputed, row["full_sha256"])
    except Exception:  # noqa: BLE001 - any malformed column -> not intact
        return False


def _decision_fields_ok(row: Mapping[str, Any]) -> bool:
    decision_id = row["decision_id"]
    principal = row["principal"]
    expires = row["decision_expires_boottime"]
    return (
        type(decision_id) is str and DECISION_ID_RE.match(decision_id) is not None
        and type(principal) is str and PRINCIPAL_RE.match(principal) is not None
        and principal not in RESERVED_PRINCIPALS
        and type(row["generation"]) is int
        and type(row["sudo_uid"]) is int
        and type(expires) is float and math.isfinite(expires)
    )


def _new_epoch() -> str:
    return secrets.token_hex(16)


class ApprovalStore:
    """The broker's challenge store. Constructing one IS a broker start: a
    fresh epoch is recorded and every earlier-epoch pending or approved
    challenge is expired (R3), so no approval survives a restart.

    Injected providers (all required; tests pass fakes):
      clock()             -> CLOCK_BOOTTIME seconds (see boottime_clock)
      boot_id_reader()    -> kernel boot id (see read_boot_id)
      halt_reader()       -> exactly False when HALT is absent
      enrollment_loader() -> Enrollment (see load_enrollment_file)
      epoch_factory()     -> new epoch string (default: 128-bit random)
    """

    def __init__(
        self,
        db_path: str,
        *,
        clock: Callable[[], Any],
        boot_id_reader: Callable[[], Any],
        halt_reader: Callable[[], Any],
        enrollment_loader: Callable[[], Enrollment],
        epoch_factory: Callable[[], str] = _new_epoch,
    ) -> None:
        for name, provider in (("clock", clock), ("boot_id_reader", boot_id_reader),
                               ("halt_reader", halt_reader),
                               ("enrollment_loader", enrollment_loader),
                               ("epoch_factory", epoch_factory)):
            if not callable(provider):
                raise BrokerError(f"{name} must be callable")
        epoch = epoch_factory()
        if type(epoch) is not str or not EPOCH_RE.match(epoch):
            raise BrokerError("epoch factory returned a malformed epoch")
        self._db_path = db_path
        self._clock = clock
        self._boot_id_reader = boot_id_reader
        self._halt_reader = halt_reader
        self._enrollment_loader = enrollment_loader
        conn = connect(db_path, create=True)
        try:
            conn.executescript(SCHEMA)
            with immediate(conn):
                conn.execute(
                    "INSERT INTO meta (key, value) VALUES ('epoch', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (epoch,),
                )
                conn.execute(
                    "UPDATE challenges SET state = 'expired', "
                    "state_reason = 'broker restarted (earlier epoch)' "
                    "WHERE state IN ('pending', 'approved') AND epoch != ?",
                    (epoch,),
                )
        finally:
            conn.close()
        self._epoch = epoch

    @property
    def epoch(self) -> str:
        return self._epoch

    @property
    def db_path(self) -> str:
        return self._db_path

    # ----------------------------------------------------------- helpers

    def _epoch_current(self, conn: sqlite3.Connection, row_epoch: str) -> bool:
        """The row belongs to this broker's epoch AND this broker is still
        the live one (a newer start replaces meta.epoch)."""
        return row_epoch == self._epoch and current_epoch(conn) == self._epoch

    @staticmethod
    def _terminate(conn: sqlite3.Connection, challenge_id: str, state: str,
                   reason: str) -> dict:
        conn.execute(
            "UPDATE challenges SET state = ?, state_reason = ? WHERE challenge_id = ?",
            (state, reason, challenge_id),
        )
        return _denied(reason)

    # ----------------------------------------------------------- PROPOSE

    def propose(self, peer_uid: Any, body: Any) -> dict:
        """Store a pending G4 challenge for the exact body.

        peer_uid is the kernel-reported SO_PEERCRED UID (S4 supplies it).
        body is the canonical body as bytes/str or as a parsed dict. Returns
        OK with challenge_id, digest (the R2 full digest) and
        expires_boottime; ERR for malformed input or a full cap, storing
        nothing.
        """
        if not _exact_int(peer_uid, 0, MAX_UID):
            return _err("malformed peer uid")
        try:
            if isinstance(body, (bytes, bytearray, str)):
                parsed = ChallengeBody.from_bytes(bytes(body) if isinstance(body, bytearray) else body)
            elif type(body) is dict:
                parsed = ChallengeBody.from_dict(body)
            else:
                return _err("malformed body")
        except ProtocolError:
            return _err("malformed body")
        if parsed.gate != "G4":
            # G5 is reserved: the first slice never proposes or spends a G5
            # challenge (R7; Gate 5 approval is F-132/C1).
            return _err("only G4 challenges can be proposed")
        canonical = parsed.canonical_bytes()
        body_sha = parsed.digest()
        try:
            conn = connect(self._db_path)
            try:
                with immediate(conn):
                    return self._propose_locked(conn, peer_uid, canonical, body_sha)
            finally:
                conn.close()
        except Exception:  # noqa: BLE001 - any store/provider fault -> ERR, nothing stored
            return _err("broker unavailable")

    def _propose_locked(self, conn: sqlite3.Connection, peer_uid: int,
                        canonical: bytes, body_sha: str) -> dict:
        now = _read_now(self._clock)
        boot = _read_boot(self._boot_id_reader)
        if current_epoch(conn) != self._epoch:
            raise BrokerError("broker epoch superseded")
        conn.execute(
            "UPDATE challenges SET state = 'expired', state_reason = 'pending TTL elapsed' "
            "WHERE state = 'pending' AND expires_boottime <= ?",
            (now,),
        )
        conn.execute(
            "UPDATE challenges SET state = 'expired', state_reason = 'boot id changed' "
            "WHERE state IN ('pending', 'approved') AND boot_id != ?",
            (boot,),
        )
        per_peer = conn.execute(
            "SELECT COUNT(*) FROM challenges WHERE state = 'pending' AND peer_uid = ?",
            (peer_uid,),
        ).fetchone()[0]
        total = conn.execute(
            "SELECT COUNT(*) FROM challenges WHERE state = 'pending'"
        ).fetchone()[0]
        if per_peer >= MAX_PENDING_PER_PEER or total >= MAX_PENDING_TOTAL:
            return _err("busy")
        challenge_id = secrets.token_hex(16)
        nonce = secrets.token_hex(16)
        expires = now + PENDING_TTL_S
        full = full_digest(body_sha, nonce, boot, self._epoch, expires)
        conn.execute(
            "INSERT INTO challenges (challenge_id, state, peer_uid, gate, body, body_sha256, "
            "nonce, boot_id, epoch, expires_boottime, full_sha256, created_boottime) "
            "VALUES (?, 'pending', ?, 'G4', ?, ?, ?, ?, ?, ?, ?, ?)",
            (challenge_id, peer_uid, canonical, body_sha, nonce, boot, self._epoch,
             expires, full, now),
        )
        return _ok(challenge_id=challenge_id, digest=full, expires_boottime=expires)

    # ----------------------------------------------------------- CONSUME

    def consume(self, challenge_id: Any, body_digest: Any, gate: Any, *,
                peer_uid: Any) -> dict:
        """Spend an approved challenge for the exact recomputed body digest.

        fix1215 C2 (F-102 peer-credential binding): `peer_uid` is the
        kernel-reported SO_PEERCRED UID of the spender and is required. Only
        the peer that proposed the challenge can spend it; any other peer
        gets "unknown challenge" and the stored state is left untouched.

        One BEGIN IMMEDIATE transaction. OK (decision_id, principal) only if:
        approved, current epoch, current boot id, now < decision expiry,
        stored row intact, gate and body digest equal, enrollment generation
        live, and HALT absent. A digest or gate mismatch, a failed integrity
        check or a revoked generation invalidates the challenge; an elapsed
        TTL, boot change or epoch change expires it. OK is returned only
        after COMMIT succeeded; any fault is a denial.
        """
        if type(challenge_id) is not str or not CHALLENGE_ID_RE.match(challenge_id):
            return _err("malformed challenge id")
        if type(body_digest) is not str or not SHA256_RE.match(body_digest):
            return _err("malformed digest")
        if type(gate) is not str or gate not in GATES:
            return _err("malformed gate")
        if not _exact_int(peer_uid, 0, MAX_UID):
            return _err("malformed peer uid")
        try:
            conn = connect(self._db_path)
            try:
                with immediate(conn):
                    return self._consume_locked(conn, challenge_id, body_digest, gate,
                                                peer_uid)
            finally:
                conn.close()
        except Exception:  # noqa: BLE001 - no committed spend -> no consent
            return _denied("broker store error")

    def _consume_locked(self, conn: sqlite3.Connection, challenge_id: str,
                        body_digest: str, gate: str, peer_uid: int) -> dict:
        row = conn.execute(
            "SELECT * FROM challenges WHERE challenge_id = ?", (challenge_id,)
        ).fetchone()
        if row is None or row["peer_uid"] != peer_uid:
            # Another peer's challenge is indistinguishable from an unknown one
            # and is never touched (no spend, no invalidation).
            return _denied("unknown challenge")
        state = row["state"]
        if state == SPENT:
            return _denied("already spent")
        if state == PENDING:
            return _denied("challenge not approved")
        if state != APPROVED:
            return _denied(f"challenge {state}" if state in STATES else "challenge unusable")
        try:
            now = _read_now(self._clock)
            boot = _read_boot(self._boot_id_reader)
        except Exception:  # noqa: BLE001
            return _denied("broker clock or boot id unavailable")
        if not self._epoch_current(conn, row["epoch"]):
            return self._terminate(conn, challenge_id, EXPIRED, "broker epoch changed")
        if row["boot_id"] != boot:
            return self._terminate(conn, challenge_id, EXPIRED, "boot id changed")
        if not row_integrity_ok(row) or not _decision_fields_ok(row):
            return self._terminate(conn, challenge_id, INVALIDATED,
                                   "stored challenge failed integrity check")
        if not now < row["decision_expires_boottime"]:
            return self._terminate(conn, challenge_id, EXPIRED, "decision expired")
        if gate != row["gate"] or not hmac.compare_digest(body_digest, row["body_sha256"]):
            return self._terminate(conn, challenge_id, INVALIDATED, "digest mismatch")
        try:
            enrollment = self._enrollment_loader()
            if not isinstance(enrollment, Enrollment):
                raise BrokerError("enrollment loader returned a non-Enrollment")
            enrollee = enrollment.for_principal(row["principal"])
        except Exception:  # noqa: BLE001 - transient: deny, keep the state
            return _denied("enrollment unavailable")
        if (enrollee is None or enrollee.generation != row["generation"]
                or enrollee.uid != row["sudo_uid"]):
            return self._terminate(conn, challenge_id, INVALIDATED,
                                   "enrollment generation revoked")
        halt = halt_state(self._halt_reader)
        if halt == "present":
            return _denied("halted")
        if halt != "absent":
            return _denied("halt state unreadable")
        updated = conn.execute(
            "UPDATE challenges SET state = 'spent', state_reason = 'spent' "
            "WHERE challenge_id = ? AND state = 'approved'",
            (challenge_id,),
        ).rowcount
        if updated != 1:
            raise BrokerError("spend did not update exactly one row")
        return _ok(decision_id=row["decision_id"], principal=row["principal"])

    # ------------------------------------------------------------ STATUS

    def status(self, challenge_id: Any) -> dict:
        """Read-only: the stored state of one challenge."""
        if type(challenge_id) is not str or not CHALLENGE_ID_RE.match(challenge_id):
            return _err("malformed challenge id")
        try:
            conn = connect(self._db_path)
            try:
                row = conn.execute(
                    "SELECT state FROM challenges WHERE challenge_id = ?", (challenge_id,)
                ).fetchone()
            finally:
                conn.close()
        except Exception:  # noqa: BLE001
            return _err("broker unavailable")
        if row is None:
            return _denied("unknown challenge")
        return _ok(state=row["state"])

# ------------------------------------------------- kernel approver adapter

def route_challenge_body(*, mission_id: Any, index: Any, step_id: Any, gate: Any,
                         effective_risk_tier: Any, approval_content_sha256: Any,
                         step: Any, reasons: Any, route_digest: Any,
                         dispatch: Any) -> ChallengeBody:
    """The canonical G4 body for one route step (fix1215 C2, F-102 port).

    The proposer and StoreApprover both build the body here, so a
    challenge approved for one step, reason list, gate context, route and
    dispatch configuration has exactly one digest. Raises ProtocolError
    for anything that cannot be represented (fail closed)."""
    if not isinstance(step, Mapping):
        raise ProtocolError("step must be an object")
    if isinstance(reasons, (str, bytes)) or not isinstance(reasons, (list, tuple)):
        raise ProtocolError("reasons must be a list")
    from security.approval_protocol import _thaw, canonical_json
    plain_step = parse_strict(canonical_json(_thaw(step)))
    return ChallengeBody(
        v=1, kind="route-approval", gate=gate, mission_id=mission_id, index=index,
        step_id=step_id, step=plain_step, route_digest=route_digest,
        approval_content_sha256=approval_content_sha256,
        effective_risk_tier=effective_risk_tier, reasons=tuple(reasons),
        dispatch=_thaw(dispatch) if isinstance(dispatch, Mapping) else dispatch,
    )


class StoreApprover:
    """Gate-4 approver backed by the kernel ApprovalStore, the sole approval
    authority (COUNCIL-fix1215-w1 item 12). AWAITING-INDEPENDENT-REVIEW and
    not wired into production (owner Decision 82): nothing constructs it
    outside tests.

    Review B F4: `accepts_context` is a plain class attribute and `context`
    is a required keyword-only argument, so the runner's ApprovalContext can
    never be silently skipped. Returns (True, decision_id, principal) only
    for an OK spend of the exact body; every other path returns
    (False, reason, None): a missing or unusable context, a store fault, an
    unknown, foreign, spent, expired or mismatched challenge, or HALT.
    """

    accepts_context = True

    def __init__(self, store: Any, challenge_id: str, *, peer_uid: int,
                 route_digest: str, dispatch: Mapping[str, Any]) -> None:
        self._store = store
        self._challenge_id = challenge_id
        self._peer_uid = peer_uid
        self._route_digest = route_digest
        self._dispatch = dispatch

    def __call__(self, step: Any, reasons: Any, *, context: Any):
        if context is None:
            return (False, "approval context missing", None)
        try:
            body = route_challenge_body(
                mission_id=context.mission_id, index=context.index,
                step_id=context.step_id, gate=context.gate,
                effective_risk_tier=context.effective_risk_tier,
                approval_content_sha256=context.approval_content_sha256,
                step=step, reasons=reasons, route_digest=self._route_digest,
                dispatch=self._dispatch,
            )
            digest = body.digest()
        except Exception:  # noqa: BLE001 - an unbuildable body is never guessed
            return (False, "approval context could not be bound", None)
        try:
            reply = self._store.consume(self._challenge_id, digest, body.gate,
                                        peer_uid=self._peer_uid)
        except Exception:  # noqa: BLE001 - an unavailable broker is a refusal
            return (False, "approval broker unavailable", None)
        if not isinstance(reply, Mapping):
            return (False, "approval broker reply unusable", None)
        status = reply.get("status")
        if status == "OK":
            decision_id, principal = reply.get("decision_id"), reply.get("principal")
            if (type(decision_id) is str and DECISION_ID_RE.match(decision_id)
                    and type(principal) is str and PRINCIPAL_RE.match(principal)
                    and principal not in RESERVED_PRINCIPALS):
                return (True, decision_id, principal)
            return (False, "approval broker reply unusable", None)
        reason = reply.get("reason")
        if status in ("DENIED", "ERR") and type(reason) is str:
            return (False, f"approval broker: {reason}", None)
        return (False, "approval broker reply unusable", None)
