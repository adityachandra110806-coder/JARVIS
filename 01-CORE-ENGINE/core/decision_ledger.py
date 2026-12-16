"""DORMANT A0-A5 (JV-MNT-611): reviewed, merged, not activated; not reachable from any live entry point.

A0 — persistent authorized-decision state.

What this proves
-----------------
That an authorized decision, once durably committed, survives real process
death and is correctly reconstructed by a fresh process -- and that a
decision NOT yet durably committed is never mistaken for one that was.

This is deliberately narrower than `core/idempotency.py`'s
`IdempotencyLedger`. That module already solves this exact class of problem
for mission-step *execution* (intent-before-dispatch, lease-guarded claims,
resume semantics) and is reused as-is by anything that walks a plan. A0's
job is upstream of that: before a step is ever dispatched, something has to
durably record which *objective/decision* was selected, so a restarted
process doesn't re-decide (and thus potentially re-authorize) something it
already decided. `IdempotencyLedger` is keyed on
`(mission_id, step_id, payload_hash)` and its states/verbs
(claim/complete/fail, lease tokens, side-effect-free re-runs) are shaped
around dispatching a tool call -- reusing it here would mean either
overloading `mission_id`/`step_id` to mean something they don't, or bolting
decision semantics onto an execution-intent schema. A single-purpose,
much smaller ledger is the smaller change.

Design, reusing this repository's existing durable-write precedent
--------------------------------------------------------------------
Same pattern `IdempotencyLedger` and `infrastructure/guards.py`'s
`RecoveryGuard` already use: SQLite WAL, `isolation_level=None` (every
statement its own transaction, no explicit BEGIN/COMMIT to forget), and
atomic single-statement admission (`INSERT ... ON CONFLICT DO NOTHING` /
`UPDATE ... WHERE` with a `rowcount` check) rather than
read-then-write, so two racing callers -- or one caller and a restarted
successor -- can never both believe they made the same decision.

State machine
-------------
    PENDING     -- decision proposed; durably written BEFORE any action is
                   taken on it. A crash here means "not yet decided" --
                   never "probably decided".
    COMMITTED   -- the decision is final and durable. A restarted process
                   reading this must treat the decision as already made,
                   not re-decide it.

There is no third "the process crashed mid-commit" state to guess at:
`commit()` is one atomic UPDATE. Either it lands (COMMITTED, durable) or it
doesn't (still PENDING, as if the commit attempt never happened). SQLite's
WAL guarantees a statement that returns success is durable on disk before
the connection is used again; a statement that never completes leaves the
prior state untouched. Nothing here needs to distinguish "committed but the
ack was lost" from "never committed" the way side-effecting tool dispatch
does, because a decision commit has no external side effect of its own --
it is the row.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import sqlite3
import threading
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any, List, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS decision (
    decision_key   TEXT PRIMARY KEY,
    decision_id    TEXT NOT NULL,
    payload_hash   TEXT NOT NULL,
    payload_json   TEXT NOT NULL,
    state          TEXT NOT NULL,
    proposed_at    REAL NOT NULL,
    committed_at   REAL
);
"""


class DecisionState(str, Enum):
    PENDING = "pending"
    COMMITTED = "committed"


@dataclass(frozen=True)
class DecisionRecord:
    decision_key: str
    decision_id: str
    payload_hash: str
    state: DecisionState
    proposed_at: float
    committed_at: Optional[float] = None


def payload_hash(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()[:32]


def decision_key(decision_id: str, p_hash: str) -> str:
    return f"{decision_id}:{p_hash}"


class DecisionLedger:
    """Durable, crash-safe record of authorized decisions.

    `decision_id` is the caller's stable name for the decision (e.g. a
    deterministic derivation from "which objective, in which cycle" --
    picking that derivation is an A1 concern, not this module's). Combined
    with a hash of the payload, a decision recomputed identically resolves
    to the same row; a genuinely different decision does not collide with
    it.
    """

    def __init__(self, db_path: str = "jarvis_decisions.db"):
        self.db_path = db_path if db_path == ":memory:" else os.path.abspath(db_path)
        self._owner_thread = threading.current_thread()
        self._local = threading.local()
        self._conn()  # Preserve eager initialization in the constructing thread.

    def _connect_with_retry(self) -> sqlite3.Connection:
        """Retry the whole idempotent open/WAL/schema sequence on contention.

        SQLite's WAL mode-switch race can escape its busy timeout. These
        six attempts add five backoff sleeps, not an overall time budget.
        Publish only fully initialized connections to the calling thread.
        """
        for attempt in range(6):
            conn = None
            try:
                conn = sqlite3.connect(self.db_path, isolation_level=None, timeout=30.0)
                conn.execute("PRAGMA journal_mode=WAL")
                conn.executescript(SCHEMA)
            except BaseException as exc:
                if conn is not None:
                    conn.close()
                if (not isinstance(exc, sqlite3.OperationalError)
                        or not any(word in str(exc).lower() for word in ("locked", "busy"))
                        or attempt == 5):
                    raise
                time.sleep(0.05 * (2 ** attempt) + random.random() * 0.02)
            else:
                self._local.conn = conn
                return conn

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            # Thread objects, unlike thread identifiers, are not recycled.
            if self.db_path == ":memory:" and threading.current_thread() is not self._owner_thread:
                raise RuntimeError("DecisionLedger(':memory:') can only be used by its constructing thread")
            conn = self._connect_with_retry()
        return conn

    @property
    def conn(self) -> sqlite3.Connection:
        """Calling thread's connection; :memory: is constructing-thread only."""
        return self._conn()

    # ------------------------------------------------------------ propose

    def propose(self, decision_id: str, payload: Any) -> DecisionRecord:
        """Durably record that a decision is being made, BEFORE anything
        acts on it. Idempotent: proposing the same (decision_id, payload)
        twice returns the existing row rather than creating a second one or
        resetting an already-COMMITTED decision back to PENDING -- this is
        the atomic guard against Case 3 (a restarted process re-proposing
        work it has already forgotten it finished).

        The admission is one statement (`INSERT ... ON CONFLICT DO
        NOTHING`) so a caller and a racing/restarted successor proposing
        the identical decision can never both believe they created it.
        """
        p_hash = payload_hash(payload)
        key = decision_key(decision_id, p_hash)
        now = time.time()

        won = self.conn.execute(
            """INSERT INTO decision
               (decision_key, decision_id, payload_hash, payload_json, state, proposed_at)
               VALUES (?,?,?,?,?,?)
               ON CONFLICT(decision_key) DO NOTHING
               RETURNING proposed_at""",
            (key, decision_id, p_hash, json.dumps(payload, sort_keys=True, default=str),
             DecisionState.PENDING.value, now),
        ).fetchone()

        if won is not None:
            return DecisionRecord(key, decision_id, p_hash, DecisionState.PENDING, won[0])

        existing = self.lookup(decision_id, payload)
        assert existing is not None  # DO NOTHING only no-ops on a real conflict
        return existing

    # ------------------------------------------------------------- commit

    def commit(self, decision_key_: str) -> bool:
        """Atomically finalize a PENDING decision. Returns True iff this
        call is the one that made it COMMITTED; False if it was already
        COMMITTED (no-op, not an error -- a restarted process re-running
        its own commit call must not fail) or the key does not exist.

        One UPDATE, gated in its own WHERE clause on `state='pending'`, so
        two callers racing to commit the same row can never both believe
        they were the one that finalized it.
        """
        cur = self.conn.execute(
            """UPDATE decision SET state=?, committed_at=?
               WHERE decision_key=? AND state=?""",
            (DecisionState.COMMITTED.value, time.time(), decision_key_, DecisionState.PENDING.value),
        )
        return cur.rowcount == 1

    def commit_exclusive(self, decision_key_: str) -> bool:
        """Like `commit()`, but finalize only if no OTHER row under the same
        `decision_id` is already COMMITTED. Returns True iff this call made
        the row COMMITTED; False if it was already COMMITTED, does not exist,
        or a different decision under its `decision_id` already won.

        One UPDATE with the exclusivity test in its own WHERE clause, so the
        check and the commit are a single atomic, durable statement: SQLite
        serializes writers, so two callers racing different payloads under
        one `decision_id` can never both succeed. A check followed by a
        separate `commit()` could not guarantee that (HANDOVER.md SS208).
        Added for A2's one-authoritative-plan-per-planning_id rule; `commit()`
        itself is unchanged.
        """
        cur = self.conn.execute(
            """UPDATE decision SET state=?, committed_at=?
               WHERE decision_key=? AND state=?
                 AND NOT EXISTS (
                     SELECT 1 FROM decision AS other
                     WHERE other.decision_id = decision.decision_id
                       AND other.state = ?
                       AND other.decision_key != decision.decision_key
                 )""",
            (DecisionState.COMMITTED.value, time.time(), decision_key_,
             DecisionState.PENDING.value, DecisionState.COMMITTED.value),
        )
        return cur.rowcount == 1

    # ------------------------------------------------ commit + attribution

    def commit_and_own(self, decision_key_: str, owner_decision_id: str) -> bool:
        """Atomically finalize a PENDING decision AND durably record a
        caller-attribution row, as one real SQL transaction -- so a crash
        between "the decision became COMMITTED" and "ownership was
        recorded" is impossible. Either both land durably, or neither does
        and the decision is exactly as it was before the call (a retry
        starts clean), the same guarantee `commit()` alone gives a single
        row, extended here to cover attribution too.

        `owner_decision_id` must be a name only the winning caller would
        ever construct (e.g. embedding both the contested resource and the
        caller's own identity) and that this method is the only writer of.
        A losing caller never reaches the write below, so there is no race
        on `owner_decision_id`'s own creation to guard against -- exactly
        one transaction can ever flip the underlying row from PENDING to
        COMMITTED (the same guarantee `commit()` already provides), and
        only that transaction ever inserts the attribution row.

        Returns True iff this call itself is the one that won (mirrors
        `commit()`'s own return contract); False if the underlying decision
        was already COMMITTED -- whether by a previous call from this same
        caller (recover ownership by querying for `owner_decision_id`
        separately) or by a different caller entirely.
        """
        conn = self.conn
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT state FROM decision WHERE decision_key = ?",
                (decision_key_,),
            ).fetchone()
            if row is None or row[0] != DecisionState.PENDING.value:
                conn.execute("ROLLBACK")
                return False
            now = time.time()
            conn.execute(
                """UPDATE decision SET state=?, committed_at=?
                   WHERE decision_key=? AND state=?""",
                (DecisionState.COMMITTED.value, now, decision_key_,
                 DecisionState.PENDING.value),
            )
            owner_payload = {}
            owner_key = decision_key(owner_decision_id, payload_hash(owner_payload))
            conn.execute(
                """INSERT INTO decision
                   (decision_key, decision_id, payload_hash, payload_json, state,
                    proposed_at, committed_at)
                   VALUES (?,?,?,?,?,?,?)""",
                (owner_key, owner_decision_id, payload_hash(owner_payload),
                 json.dumps(owner_payload, sort_keys=True),
                 DecisionState.COMMITTED.value, now, now),
            )
            conn.execute("COMMIT")
            return True
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.OperationalError:
                pass
            raise

    # --------------------------------------------------------------- read

    def lookup(self, decision_id: str, payload: Any) -> Optional[DecisionRecord]:
        key = decision_key(decision_id, payload_hash(payload))
        return self.lookup_by_key(key)

    def lookup_by_key(self, key: str) -> Optional[DecisionRecord]:
        row = self.conn.execute(
            "SELECT decision_key, decision_id, payload_hash, state, proposed_at, committed_at "
            "FROM decision WHERE decision_key = ?",
            (key,),
        ).fetchone()
        if not row:
            return None
        return DecisionRecord(row[0], row[1], row[2], DecisionState(row[3]), row[4], row[5])

    def reconstruct(self) -> List[DecisionRecord]:
        """Independent-observation-friendly full read: every row, as
        actually persisted, regardless of which process wrote it. This is
        the read path a restarted process (or an external verifier) uses to
        rebuild its understanding of what was already decided -- not a
        cache, not in-memory state, a fresh query every call.
        """
        rows = self.conn.execute(
            "SELECT decision_key, decision_id, payload_hash, state, proposed_at, committed_at "
            "FROM decision ORDER BY proposed_at"
        ).fetchall()
        return [
            DecisionRecord(r[0], r[1], r[2], DecisionState(r[3]), r[4], r[5])
            for r in rows
        ]

    def close(self) -> None:
        """Close only this thread's connection; each worker owns its cleanup.

        Other threads remain usable. A later access by this thread reopens
        a connection (for :memory:, this starts a new empty database).
        Closing an unused thread's connection is a no-op, never a lazy open.
        """
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            try:
                conn.close()
            finally:
                self._local.conn = None
