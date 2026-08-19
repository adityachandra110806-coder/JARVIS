"""
Execution-intent ledger. Closes the gap Phase 1 left open.

Phase 1 persists the effective payload before dispatch and resumes from the
persisted task graph. That is the right foundation, but it does not answer
the question resume actually faces:

    "This step was in flight when the process died. Did the side effect
     happen or not?"

A crash between 'dispatch' and 'result persisted' is indistinguishable from
a crash before dispatch, unless intent is written first. And for a step that
sends a WhatsApp message, pushes a commit, or restarts a service, guessing
wrong means doing it twice.

Policy implemented here:
  * intent is written BEFORE the tool call, in its own committed transaction
  * a step is keyed by (mission_id, step_id, payload_hash) so a replan
    produces a different key rather than silently reusing an old result
  * on resume, an in-flight side-effectful step is never re-run silently:
    it is verified if a verifier exists, otherwise escalated to the operator
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS execution_intent (
    intent_key      TEXT PRIMARY KEY,
    mission_id      TEXT NOT NULL,
    step_id         TEXT NOT NULL,
    payload_hash    TEXT NOT NULL,
    side_effect_free INTEGER NOT NULL DEFAULT 0,
    state           TEXT NOT NULL,
    attempt         INTEGER NOT NULL DEFAULT 0,
    started_at      REAL,
    finished_at     REAL,
    result_hash     TEXT,
    correlation_id  TEXT
);
CREATE INDEX IF NOT EXISTS idx_intent_mission ON execution_intent(mission_id);
"""


class IntentState(str, Enum):
    IN_FLIGHT = "in_flight"
    COMPLETED = "completed"
    FAILED = "failed"


class ResumeAction(str, Enum):
    RUN = "run"                    # safe to execute
    SKIP = "skip"                  # already completed, reuse persisted result
    VERIFY_FIRST = "verify_first"  # run the verifier, then decide
    ESCALATE = "escalate"          # ask a human; do not guess


def payload_hash(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()[:32]


def intent_key(mission_id: str, step_id: str, p_hash: str) -> str:
    return f"{mission_id}:{step_id}:{p_hash}"


@dataclass
class IntentRecord:
    intent_key: str
    state: IntentState
    attempt: int
    side_effect_free: bool
    result_hash: Optional[str] = None


class IdempotencyLedger:
    def __init__(self, db_path: str = "jarvis_intent.db"):
        self.conn = sqlite3.connect(db_path, isolation_level=None)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)

    # ------------------------------------------------------------------ write

    def begin(
        self,
        mission_id: str,
        step_id: str,
        payload: Any,
        side_effect_free: bool = False,
        correlation_id: str = "",
    ) -> IntentRecord:
        """Write intent and commit it BEFORE the tool call."""
        p_hash = payload_hash(payload)
        key = intent_key(mission_id, step_id, p_hash)
        now = time.time()
        # The single UPSERT is the admission boundary: SQLite serializes writers
        # and derives each attempt from persisted state, so contenders cannot
        # both receive attempt 1.

        cursor = self.conn.execute(
            """INSERT INTO execution_intent
               (intent_key, mission_id, step_id, payload_hash, side_effect_free,
                state, attempt, started_at, correlation_id)
               VALUES (?,?,?,?,?,?,?,?,?)
               ON CONFLICT(intent_key) DO UPDATE SET
                 side_effect_free=excluded.side_effect_free,
                 state=excluded.state, attempt=execution_intent.attempt + 1,
                 started_at=excluded.started_at, finished_at=NULL, result_hash=NULL
               RETURNING attempt""",
            (
                key, mission_id, step_id, p_hash, int(side_effect_free),
                IntentState.IN_FLIGHT.value, 1, now, correlation_id,
            ),
        )
        attempt = cursor.fetchone()[0]
        cursor.close()
        return IntentRecord(key, IntentState.IN_FLIGHT, attempt, side_effect_free)

    def complete(self, key: str, result: Any = None) -> None:
        self.conn.execute(
            "UPDATE execution_intent SET state=?, finished_at=?, result_hash=? WHERE intent_key=?",
            (IntentState.COMPLETED.value, time.time(), payload_hash(result), key),
        )

    def fail(self, key: str) -> None:
        self.conn.execute(
            "UPDATE execution_intent SET state=?, finished_at=? WHERE intent_key=?",
            (IntentState.FAILED.value, time.time(), key),
        )

    # ------------------------------------------------------------------- read

    def lookup(self, mission_id: str, step_id: str, payload: Any) -> Optional[IntentRecord]:
        key = intent_key(mission_id, step_id, payload_hash(payload))
        row = self.conn.execute(
            "SELECT state, attempt, side_effect_free, result_hash "
            "FROM execution_intent WHERE intent_key = ?",
            (key,),
        ).fetchone()
        if not row:
            return None
        return IntentRecord(key, IntentState(row[0]), row[1], bool(row[2]), row[3])

    def resume_action(
        self,
        mission_id: str,
        step_id: str,
        payload: Any,
        side_effect_free: bool = False,
        has_verifier: bool = False,
        max_attempts: int = 3,
    ) -> ResumeAction:
        record = self.lookup(mission_id, step_id, payload)
        if record is None:
            return ResumeAction.RUN
        if record.state is IntentState.COMPLETED:
            return ResumeAction.SKIP
        if record.state is IntentState.FAILED:
            if record.attempt >= max_attempts:
                return ResumeAction.ESCALATE
            # Dispatch raised, but the side effect may still have happened
            # before the error reached us. Apply the same safety evidence as
            # an interrupted dispatch before allowing another attempt.
            if side_effect_free:
                return ResumeAction.RUN
            if has_verifier:
                return ResumeAction.VERIFY_FIRST
            return ResumeAction.ESCALATE
        # IN_FLIGHT: the process died mid-step and we do not know the outcome.
        if side_effect_free:
            return ResumeAction.RUN
        if has_verifier:
            return ResumeAction.VERIFY_FIRST
        return ResumeAction.ESCALATE

    def close(self) -> None:
        self.conn.close()
