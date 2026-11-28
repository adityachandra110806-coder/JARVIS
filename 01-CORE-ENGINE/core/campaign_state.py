"""
Campaign-state — durable, atomic mutable state with compare-and-set
(CAS) semantics. G2 implementation of the primitive specified in
`campaigns/A5-campaign-identity/G0-design.md`.

Why this exists
----------------
`core/decision_ledger.py`'s `DecisionLedger` is deliberately a
two-state (PENDING/COMMITTED), append-only-in-effect, write-once
primitive -- exactly right for recording an authorized decision, wrong
for a resource whose state legitimately changes over time (a campaign
moving through registration into an active/terminal lifecycle, or a
recovery guard's own cumulative counters). `core/idempotency.py`'s
`IdempotencyLedger` is a lease keyed on `(mission_id, step_id,
payload_hash)`, diagnostic-only for side-effecting steps, never a true
renewable mutex -- the wrong shape for a long-lived, multi-cycle
resource. `infrastructure/guards.py`'s `RecoveryReservationStore`
already proves the right *pattern* -- a single mutable row per
resource key, atomically transitioned via a conditional UPSERT gated
by a WHERE clause, `RETURNING` deciding the winner -- but is narrowly
scoped to one opaque lease token, not a general state value. This
module generalizes that proven pattern, adding nothing new to its
underlying concurrency mechanism: same SQLite WAL/autocommit
configuration every durable-write module in this repository already
relies on.

Identity and ABA prevention
----------------------------
`resource_key` is caller-supplied and opaque to this module (same
convention as `DecisionLedger`'s `decision_id`: "picking that
derivation is [the caller's] concern, not this module's"). A row, once
created, exists forever -- no `delete()` method is exposed, and the
schema itself carries a `BEFORE DELETE` trigger that unconditionally
rejects any delete attempt at the database level, not merely by
Python-level convention. This is the mechanical fix for a real,
previously-demonstrated hazard: without it, a deleted-and-recreated row
resets `generation` to 0, letting a stale worker's captured generation
number from an earlier incarnation collide with an unrelated later
incarnation's fresh row. A logically new resource after an old one goes
`terminal` must use a different `resource_key`.

CAS model
---------
`generation` is a monotonically increasing version counter, starting
at 0, incremented by exactly 1 on every successful transition, never
reset for the lifetime of a `resource_key`. `transition()`'s single
atomic `UPDATE ... WHERE ... RETURNING` statement folds THREE
independent guards into one statement -- no separate check-then-act,
no TOCTOU gap:

    1. generation=?        -- optimistic version CAS, rejects stale writers
    2. state != 'terminal' -- UNCONDITIONAL, independent of whatever
                               predecessor a caller claims (this must
                               never be replaced by, only combined with,
                               guard 3 -- an earlier draft of this
                               design dropped it when adding guard 3 and
                               reintroduced terminal-state resurrection;
                               see G1-review.md)
    3. state = ? / IN (...) -- required-predecessor enforcement, so an
                               illegal state jump is rejected atomically

`read()` is never authoritative for a subsequent decision by itself --
only `create()`/`transition()`'s own return value (a row via
`RETURNING`, or nothing) licenses a caller's next action. This mirrors
`core/idempotency.py`'s own documented lesson about `resume_action()`
verbatim.
"""

from __future__ import annotations

import json
import random
import sqlite3
import time
from dataclasses import dataclass
from typing import Any, Optional, Sequence, Union

SCHEMA = (
    """
CREATE TABLE IF NOT EXISTS resource_state (
    resource_key   TEXT PRIMARY KEY,
    state          TEXT NOT NULL,
    state_payload  TEXT,
    generation     INTEGER NOT NULL,
    updated_at     REAL NOT NULL
);
""",
    """
CREATE TRIGGER IF NOT EXISTS forbid_resource_state_delete
BEFORE DELETE ON resource_state
BEGIN
    SELECT RAISE(ABORT, 'resource_state rows are never deleted (ABA prevention)');
END;
""",
)


class UnrecoverableCampaignState(Exception):
    """A `resource_state` row's `state_payload` could not be parsed as
    JSON. Never silently defaulted or discarded -- this requires manual
    operator disposition. No write may follow this exception."""


@dataclass(frozen=True)
class ResourceRecord:
    resource_key: str
    state: str
    payload: Any
    generation: int
    updated_at: float


class CampaignStateStore:
    """Durable, crash-safe, atomically-transitionable mutable state,
    keyed by a caller-owned resource identity. See module docstring."""

    def __init__(self, db_path: str = "jarvis_campaign_state.db"):
        self.db_path = db_path
        # Retry the whole cold-open sequence with a fresh connection each time.
        for attempt in range(6):
            conn = None
            try:
                conn = sqlite3.connect(db_path, isolation_level=None, timeout=30.0)
                conn.execute("PRAGMA journal_mode=WAL")
                # F-016 (Council G-3 ruling, 2026-11-28): commit both schema objects together.
                conn.execute("BEGIN IMMEDIATE")
                for statement in SCHEMA:
                    conn.execute(statement)
                conn.execute("COMMIT")
            except BaseException as exc:
                if conn is not None:
                    conn.close()
                if (not isinstance(exc, sqlite3.OperationalError)
                        or getattr(exc, "sqlite_errorcode", None) not in
                        (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
                        or attempt == 5):
                    raise
                time.sleep(0.05 * (2 ** attempt) + random.uniform(0, 0.02))
            else:
                self.conn = conn
                return

    # ------------------------------------------------------------ create

    def create(self, resource_key: str, initial_state: str, payload: Any) -> Optional[int]:
        """Idempotent: a duplicate call for an existing key is a
        harmless no-op (returns None; the caller falls back to
        `read()` for the existing row). Returns the new row's
        generation (always 0) iff this call created it."""
        now = time.time()
        cur = self.conn.execute(
            """INSERT INTO resource_state (resource_key, state, state_payload, generation, updated_at)
               VALUES (?,?,?,0,?)
               ON CONFLICT(resource_key) DO NOTHING
               RETURNING generation""",
            (resource_key, initial_state, json.dumps(payload), now),
        )
        row = cur.fetchone()
        cur.close()
        return row[0] if row else None

    # -------------------------------------------------------- transition

    def transition(
        self,
        resource_key: str,
        expected_generation: int,
        required_current_state: Union[str, Sequence[str]],
        new_state: str,
        new_payload: Any,
    ) -> Optional[int]:
        """Atomic CAS transition. Returns the new generation iff this
        call's WHERE clause matched (generation AND not-terminal AND
        legal-predecessor all held simultaneously); returns None on any
        rejection -- stale generation, terminal resource, or illegal
        predecessor are indistinguishable by design (a rejected caller
        must `read()` to diagnose, never assume which guard fired)."""
        now = time.time()
        if isinstance(required_current_state, str):
            state_clause = "state = ?"
            state_args: list = [required_current_state]
        else:
            placeholders = ",".join("?" for _ in required_current_state)
            state_clause = f"state IN ({placeholders})"
            state_args = list(required_current_state)
        cur = self.conn.execute(
            f"""UPDATE resource_state
                SET state=?, state_payload=?, generation=generation+1, updated_at=?
              WHERE resource_key=?
                AND generation=?
                AND state != 'terminal'
                AND {state_clause}
            RETURNING generation""",
            [new_state, json.dumps(new_payload), now, resource_key, expected_generation] + state_args,
        )
        row = cur.fetchone()
        cur.close()
        return row[0] if row else None

    # -------------------------------------------------------------- read

    def read(self, resource_key: str) -> Optional[ResourceRecord]:
        """Never authoritative for a subsequent CAS decision by itself
        -- see module docstring. Raises `UnrecoverableCampaignState` if
        the stored payload cannot be parsed; never silently defaults."""
        row = self.conn.execute(
            "SELECT state, state_payload, generation, updated_at "
            "FROM resource_state WHERE resource_key = ?",
            (resource_key,),
        ).fetchone()
        if row is None:
            return None
        state, payload_raw, generation, updated_at = row
        try:
            payload = json.loads(payload_raw) if payload_raw else {}
        except json.JSONDecodeError as exc:
            raise UnrecoverableCampaignState(
                f"resource_key={resource_key!r} has unparseable state_payload; "
                f"requires manual disposition; original error: {exc}"
            ) from exc
        return ResourceRecord(resource_key, state, payload, generation, updated_at)

    def close(self) -> None:
        self.conn.close()

    @classmethod
    def open_readonly(cls, db_path: str) -> "CampaignStateStore":
        """Open an existing store for read() without schema or journal writes."""
        from pathlib import Path

        store = cls.__new__(cls)
        store.db_path = db_path
        store.conn = sqlite3.connect(
            Path(db_path).resolve().as_uri() + "?mode=ro", uri=True,
            isolation_level=None, timeout=30.0,
        )
        store.conn.execute("PRAGMA query_only=ON")
        return store
