"""SQLite decision store: states, TTLs, caps, single-use consumption.

States: pending -> approved | denied | expired | invalidated
        approved -> spent | expired | invalidated
Terminal: spent, denied, expired, invalidated.

Clock, boot_id and epoch providers are injected so tests are hermetic. In
production the clock is CLOCK_BOOTTIME seconds.
"""
from __future__ import annotations

import secrets
import sqlite3
import time
from typing import Callable

from .errors import BusyError, StoreError
from .protocol import (
    DECISION_TTL_S, MAX_PENDING_PER_PEER, MAX_PENDING_TOTAL, PENDING_TTL_S,
    ChallengeBody, canonical_json, full_digest, parse_strict,
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS challenge (
  challenge_id TEXT PRIMARY KEY,
  state TEXT NOT NULL,
  body_json TEXT NOT NULL,
  gate TEXT NOT NULL,
  body_digest TEXT NOT NULL,
  full_digest TEXT NOT NULL,
  nonce TEXT NOT NULL,
  boot_id TEXT NOT NULL,
  epoch TEXT NOT NULL,
  peer_uid INTEGER NOT NULL,
  created REAL NOT NULL,
  expires REAL NOT NULL,
  principal TEXT, generation INTEGER, sudo_uid INTEGER, tty TEXT,
  decision_id TEXT, decided_at REAL,
  note TEXT
);
"""

TERMINAL = ("spent", "denied", "expired", "invalidated")


def boottime_clock() -> float:
    return time.clock_gettime(time.CLOCK_BOOTTIME) if hasattr(time, "CLOCK_BOOTTIME") \
        else time.monotonic()


def _default_boot_id() -> str:
    try:
        with open("/proc/sys/kernel/random/boot_id", encoding="ascii") as f:
            return f.read().strip()
    except OSError:
        return "unknown-boot"


class DecisionStore:
    def __init__(self, path: str, *, clock: Callable[[], float] = boottime_clock,
                 boot_id: Callable[[], str] = _default_boot_id,
                 epoch: Callable[[], str] | None = None):
        self._path = path
        self._clock = clock
        self._boot_id = boot_id
        self._epoch_provider = epoch or (lambda: secrets.token_hex(16))
        with self._conn() as c:
            c.executescript(_SCHEMA)
        self.epoch = self._epoch_provider()
        self._expire_earlier_epochs()

    # -- plumbing ---------------------------------------------------------
    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self._path, timeout=30, isolation_level=None)
        c.row_factory = sqlite3.Row
        return _Ctx(c)

    def _expire_earlier_epochs(self) -> None:
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            c.execute(
                "UPDATE challenge SET state='expired', note='earlier epoch' "
                "WHERE state IN ('pending','approved') AND epoch != ?", (self.epoch,))
            c.execute("COMMIT")

    # -- operations -------------------------------------------------------
    def propose(self, body: dict, peer_uid: int) -> tuple[str, str]:
        parsed = ChallengeBody.from_dict(body)
        now = self._clock()
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            try:
                c.execute("UPDATE challenge SET state='expired', note='pending ttl' "
                          "WHERE state='pending' AND expires <= ?", (now,))
                total = c.execute("SELECT COUNT(*) FROM challenge WHERE state='pending'"
                                  ).fetchone()[0]
                mine = c.execute("SELECT COUNT(*) FROM challenge WHERE state='pending' "
                                 "AND peer_uid=?", (peer_uid,)).fetchone()[0]
                if mine >= MAX_PENDING_PER_PEER or total >= MAX_PENDING_TOTAL:
                    c.execute("COMMIT")
                    raise BusyError("busy")
                cid = "chal_" + secrets.token_hex(16)
                nonce = secrets.token_hex(16)
                boot = self._boot_id()
                expires = now + PENDING_TTL_S
                bd = parsed.digest()
                fd = full_digest(bd, nonce, boot, self.epoch, expires)
                c.execute(
                    "INSERT INTO challenge (challenge_id,state,body_json,gate,body_digest,"
                    "full_digest,nonce,boot_id,epoch,peer_uid,created,expires) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (cid, "pending", canonical_json(parsed.to_dict()).decode("utf-8"),
                     parsed.gate, bd, fd, nonce, boot, self.epoch, peer_uid, now, expires))
                c.execute("COMMIT")
                return cid, fd
            except BusyError:
                raise
            except BaseException:
                c.execute("ROLLBACK") if c.in_transaction else None
                raise

    def get(self, challenge_id: str) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM challenge WHERE challenge_id=?",
                            (challenge_id,)).fetchone()
        return dict(row) if row else None

    def status(self, challenge_id: str, *, peer_uid: int | None = None) -> str:
        """State of one challenge. When `peer_uid` is given (the broker always gives the
        socket peer), only the peer that proposed the challenge may read it; anyone else
        gets the same answer as for a challenge that does not exist."""
        row = self.get(challenge_id)
        if row is None or (peer_uid is not None and not _same_peer(row, peer_uid)):
            raise StoreError("unknown challenge")
        self._refresh_expiry(challenge_id)
        return self.get(challenge_id)["state"]

    def list_pending(self) -> list[dict]:
        now = self._clock()
        with self._conn() as c:
            rows = c.execute(
                "SELECT challenge_id, gate, full_digest, expires FROM challenge "
                "WHERE state='pending' AND expires > ? AND epoch=? ORDER BY created",
                (now, self.epoch)).fetchall()
        return [dict(r) for r in rows]

    def _refresh_expiry(self, challenge_id: str) -> None:
        now = self._clock()
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("UPDATE challenge SET state='expired', note='ttl' WHERE challenge_id=? "
                      "AND state IN ('pending','approved') AND expires <= ?",
                      (challenge_id, now))
            c.execute("COMMIT")

    def decide(self, challenge_id: str, approved: bool, *, principal: str,
               generation: int, sudo_uid: int, tty: str) -> str:
        """Record a human decision. Called only by decide.py. Returns decision_id."""
        now = self._clock()
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT * FROM challenge WHERE challenge_id=?",
                            (challenge_id,)).fetchone()
            if row is None:
                c.execute("ROLLBACK")
                raise StoreError("unknown challenge")
            if row["state"] != "pending":
                c.execute("ROLLBACK")
                raise StoreError(f"not pending: {row['state']}")
            if row["epoch"] != self.epoch or row["boot_id"] != self._boot_id() \
                    or now >= row["expires"]:
                c.execute("UPDATE challenge SET state='expired', note='stale at decide' "
                          "WHERE challenge_id=?", (challenge_id,))
                c.execute("COMMIT")
                raise StoreError("expired")
            if _same_peer(row, sudo_uid):
                # The account that asked for approval can never be the one that grants it.
                c.execute("ROLLBACK")
                raise StoreError("requester cannot decide its own challenge")
            decision_id = "dec_" + secrets.token_hex(16)
            new_state = "approved" if approved else "denied"
            c.execute(
                "UPDATE challenge SET state=?, principal=?, generation=?, sudo_uid=?, "
                "tty=?, decision_id=?, decided_at=?, expires=? WHERE challenge_id=?",
                (new_state, principal, generation, sudo_uid, tty, decision_id, now,
                 now + DECISION_TTL_S if approved else row["expires"], challenge_id))
            c.execute("COMMIT")
            return decision_id

    def consume(self, challenge_id: str, body_digest: str, gate: str, *,
                peer_uid: int,
                generation_live: Callable[[str, int], bool],
                halt_present: Callable[[], bool]) -> tuple[bool, str, str | None]:
        """Single-use spend. Returns (ok, decision_id_or_reason, principal).

        `peer_uid` is required: a challenge can be spent only by the peer that proposed it.
        Any other caller is answered exactly as for a challenge that does not exist, and the
        challenge is left untouched (so a stranger can neither spend nor invalidate it)."""
        now = self._clock()
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            try:
                row = c.execute("SELECT * FROM challenge WHERE challenge_id=?",
                                (challenge_id,)).fetchone()
                if row is None or not _same_peer(row, peer_uid):
                    c.execute("ROLLBACK")
                    return False, "unknown challenge", None
                st = row["state"]
                if st == "spent":
                    c.execute("ROLLBACK")
                    return False, "already spent", None
                if st in TERMINAL:
                    c.execute("ROLLBACK")
                    return False, f"challenge is {st}", None
                if st != "approved":
                    c.execute("ROLLBACK")
                    return False, "not approved", None

                def kill(new_state: str, reason: str):
                    c.execute("UPDATE challenge SET state=?, note=? WHERE challenge_id=?",
                              (new_state, reason, challenge_id))
                    c.execute("COMMIT")
                    return False, reason, None

                if row["epoch"] != self.epoch:
                    return kill("expired", "epoch changed")
                if row["boot_id"] != self._boot_id():
                    return kill("expired", "boot id changed")
                if not now < row["expires"]:
                    return kill("expired", "expired")
                if gate != row["gate"] or body_digest != row["body_digest"]:
                    return kill("invalidated", "digest mismatch")
                try:
                    live = bool(generation_live(row["principal"], row["generation"]))
                except Exception:
                    live = False
                if not live:
                    return kill("invalidated", "enrollment revoked")
                try:
                    halted = bool(halt_present())
                except Exception:
                    halted = True  # unreadable HALT -> deny
                if halted:
                    c.execute("ROLLBACK")
                    return False, "halt present", None
                c.execute("UPDATE challenge SET state='spent' WHERE challenge_id=?",
                          (challenge_id,))
                c.execute("COMMIT")
                return True, row["decision_id"], row["principal"]
            except BaseException:
                if c.in_transaction:
                    c.execute("ROLLBACK")
                raise


def _same_peer(row, uid) -> bool:
    """True only for a real integer uid equal to the proposer's recorded uid."""
    return isinstance(uid, int) and not isinstance(uid, bool) and row["peer_uid"] == uid


class _Ctx:
    """Connection wrapper that always closes (sqlite3's own CM does not)."""
    def __init__(self, conn):
        self._c = conn

    def __enter__(self):
        return self._c

    def __exit__(self, *exc):
        self._c.close()
        return False

    def __getattr__(self, name):
        return getattr(self._c, name)
