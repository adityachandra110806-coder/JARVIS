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
import random
import secrets
import sqlite3
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any, Optional

#: Blocker 1 fix (claim()/lease mechanism) default lease window. Diagnostic
#: only for side-effecting steps (see claim()'s docstring) -- never used to
#: auto-unlock a re-run of a side-effecting IN_FLIGHT/FAILED step by time
#: alone, only as bookkeeping for how stale an unresolved claim looks.
DEFAULT_LEASE_SECONDS = 300.0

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


class LeaseOutcome(str, Enum):
    """Return type for complete()/fail(): whether this caller's write was
    actually applied, or silently ignored because it no longer owns the
    claim (Blocker 1 fix -- see IdempotencyLedger.claim())."""
    APPLIED = "applied"
    STALE_LEASE_IGNORED = "stale_lease_ignored"


class LeaseOwnedByClaimError(Exception):
    """Raised by begin() when the target intent_key already carries a
    non-NULL lease_token from a prior claim() call (F-053, HANDOVER.md
    SS193 item 6, option (b)) -- see begin()'s own docstring for why this
    fails closed rather than silently proceeding or clearing the lease."""


def new_lease_token() -> str:
    return secrets.token_hex(16)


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
    lease_token: Optional[str] = None  # Blocker 1 fix; None for rows begin() created


@dataclass
class ClaimResult:
    """Return type for claim(): the admission decision plus whichever
    IntentRecord is relevant to it. `intent` (with a real `.lease_token`) is
    set only when `action is ResumeAction.RUN` -- that is the only case a
    caller may go on to call complete()/fail(). `record` carries the
    existing/prior row for SKIP/ESCALATE/VERIFY_FIRST, for building a
    caller's own message. `note` is diagnostic text only (e.g. lease
    staleness) -- never read as a guard by any caller."""
    action: ResumeAction
    intent: Optional[IntentRecord] = None
    record: Optional[IntentRecord] = None
    note: str = ""


#: Cold-open hardening (A5 §6 implementation, see
#: campaigns/A5-continuous-cycle/G1-review-execution-ownership.md and
#: IMPLEMENTATION-RECORD.md). Bounded, not infinite -- a persistent failure
#: after this many attempts is a real environment problem (e.g. the file's
#: directory does not exist or is not writable) and must surface, not spin
#: forever pretending to fail closed while never actually raising.
_COLD_OPEN_MAX_ATTEMPTS = 6


class IdempotencyLedger:
    def __init__(self, db_path: str = "jarvis_intent.db"):
        self.conn = self._open_with_retry(db_path)

    @staticmethod
    def _open_with_retry(db_path: str) -> sqlite3.Connection:
        """Open a connection, switch it to WAL, create the schema, and run
        the additive lease-column migration -- retrying the WHOLE
        sequence, not just the connect, on a lock collision.

        `timeout=30.0` (matching the extended SQLite busy-timeout every
        sibling durable-state module already uses --
        `core/campaign_state.py`, `core/decision_ledger.py`,
        `infrastructure/guards.py`) is necessary but, empirically, NOT
        sufficient here: an independent G1 adversarial review
        (campaigns/A5-continuous-cycle/G1-review-execution-ownership.md)
        found that two callers racing to cold-open a not-yet-existing db
        file still raised `sqlite3.OperationalError: database is locked`
        even with `timeout=30.0` alone (11/15 trials, re-verified directly
        during this implementation) -- worse than the 5.0s Python default's
        own 4/10-7/10 rate, not better. `PRAGMA journal_mode=WAL`'s
        exclusive mode-switch lock does not appear to fully participate in
        sqlite3's ordinary busy-handler retry on this platform. A bounded
        retry of the entire open-and-initialize sequence is the actual fix
        -- not a timeout value alone.

        `_migrate_lease_columns()` is deliberately run INSIDE this same
        retried block, not as a separate unprotected step after this
        method returns. It was originally separate; a full hermetic test
        run under real system load (many other tests' processes/threads
        competing for CPU) found that letting more racing threads survive
        the earlier lock collision let them reach
        `_migrate_lease_columns()`'s own pre-existing, independently racy
        check-then-act (`PRAGMA table_info` then `ALTER TABLE ADD COLUMN`,
        no `IF NOT EXISTS` in SQLite) concurrently, producing `duplicate
        column name: lease_token`. This was not reachable before this fix,
        because the earlier, unprotected connect+WAL+schema race almost
        always failed FIRST -- fixing that race was what exposed this
        second, previously-latent one underneath it. Never reproduced
        against an already-existing ("warm") ledger file, and has no
        bearing on `claim()`'s own already-verified atomicity, which only
        ever runs against a connection that already survived this method.
        """
        last_exc: Optional[sqlite3.OperationalError] = None
        conn: Optional[sqlite3.Connection] = None
        for attempt in range(_COLD_OPEN_MAX_ATTEMPTS):
            try:
                conn = sqlite3.connect(db_path, isolation_level=None, timeout=30.0)
                conn.execute("PRAGMA journal_mode=WAL")
                conn.executescript(SCHEMA)
                IdempotencyLedger._migrate_lease_columns(conn)
                return conn
            except sqlite3.OperationalError as exc:
                last_exc = exc
                if conn is not None:
                    conn.close()
                    conn = None
                # Bounded exponential backoff with jitter -- short enough
                # that a genuine cold-open collision (a one-time,
                # first-ever-open event) resolves in well under a second
                # total across all attempts, per the same trial data.
                time.sleep(0.05 * (2 ** attempt) + random.uniform(0, 0.02))
        assert last_exc is not None  # loop always raises or returns
        raise last_exc

    @staticmethod
    def _migrate_lease_columns(conn: sqlite3.Connection) -> None:
        """Additive schema migration for the Blocker 1 claim()/lease fix.
        SQLite's ALTER TABLE ADD COLUMN has no IF NOT EXISTS, so existing
        columns are inspected first -- idempotent whether this runs against
        a brand-new db, an already-migrated one, or a pre-fix one. A
        pre-fix row (created by begin(), or by a pre-migration claim) has
        lease_token=NULL, which complete()/fail()'s `lease_token IS ?`
        comparison treats correctly as "no token to check" rather than
        "never matches" (plain `=` would never match a NULL column).

        Static (takes `conn` explicitly, not `self.conn`) so
        `_open_with_retry()` can call it on its own local connection,
        inside the same retried block, before that connection is ever
        assigned to `self.conn` -- see that method's docstring for why
        this must not run as a separate, unprotected step."""
        existing_cols = {row[1] for row in conn.execute("PRAGMA table_info(execution_intent)")}
        if "lease_token" not in existing_cols:
            conn.execute("ALTER TABLE execution_intent ADD COLUMN lease_token TEXT")
        if "lease_expires_at" not in existing_cols:
            conn.execute("ALTER TABLE execution_intent ADD COLUMN lease_expires_at REAL")

    # ------------------------------------------------------------------ write

    def begin(
        self,
        mission_id: str,
        step_id: str,
        payload: Any,
        side_effect_free: bool = False,
        correlation_id: str = "",
    ) -> IntentRecord:
        """Write intent and commit it BEFORE the tool call.

        F-053 guard (Council ruling, HANDOVER.md SS193 item 6, option (b) --
        enforce and test namespace separation, not reset-on-conflict):
        refuses, rather than silently proceeding, if the row for this exact
        intent_key currently carries a non-NULL lease_token -- i.e. it is
        (or was) owned by a claim()-based caller. `claim()` and `begin()`
        derive the identical `intent_key(mission_id, step_id, payload_hash)`
        (core/idempotency.py's own single shared key space), so nothing
        structurally prevents both APIs from being pointed at the same key
        by different callers over time. Before this guard, a `begin()` call
        on such a row would silently leave `lease_token` unchanged while
        resetting state/attempt/started_at -- a later legacy
        `complete(key, result)` call (which always passes `lease_token=None`)
        would then silently return `STALE_LEASE_IGNORED` forever, with no
        exception and no visible symptom. The rejected alternative --
        unconditionally clearing `lease_token` on conflict -- would be
        worse: it could revoke an existing legitimate claimant's still-active
        lease ownership if `begin()` is ever called on a key currently owned
        mid-attempt via `claim()`. Failing closed here is the only choice
        that neither silently corrupts state nor silently revokes a real
        claim; `claim()`'s own behavior and every existing `begin()`-only
        caller (never touching a `claim()`-owned key) are both unaffected.
        """
        p_hash = payload_hash(payload)
        key = intent_key(mission_id, step_id, p_hash)
        now = time.time()
        # The single UPSERT is the admission boundary: SQLite serializes writers
        # and derives each attempt from persisted state, so contenders cannot
        # both receive attempt 1. The lease_token guard read below shares
        # that same transaction, via BEGIN IMMEDIATE, so a concurrent claim()
        # racing this exact begin() call cannot slip a lease_token in between
        # the guard's read and the UPSERT's write.
        conn = self.conn
        conn.execute("BEGIN IMMEDIATE")
        try:
            existing = conn.execute(
                "SELECT lease_token FROM execution_intent WHERE intent_key = ?",
                (key,),
            ).fetchone()
            if existing is not None and existing[0] is not None:
                raise LeaseOwnedByClaimError(
                    f"begin() refused: intent_key={key!r} already carries a "
                    f"non-NULL lease_token from a prior claim() call -- "
                    f"re-deriving it via begin() would silently strand that "
                    f"lease. This key must continue to be handled via "
                    f"claim()/complete()/fail(), not begin()."
                )
            cursor = conn.execute(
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
            conn.execute("COMMIT")
            return IntentRecord(key, IntentState.IN_FLIGHT, attempt, side_effect_free)
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.OperationalError:
                pass
            raise

    def complete(
        self, key: str, result: Any = None, lease_token: Optional[str] = None,
    ) -> LeaseOutcome:
        """Blocker 1 fix: a single atomic UPDATE, ownership check in the
        WHERE clause (Council-mandated shape), not SELECT-then-UPDATE.

        `lease_token` is keyword-compatible-by-position-last deliberately:
        every pre-existing caller of `complete(key, result)` (begin()-seeded
        rows, whose lease_token is always NULL) continues to work completely
        unchanged, with `lease_token=None` correctly matching a NULL column
        via `IS` (plain `=` never matches NULL, which would have made every
        begin()-seeded row's completion silently no-op as STALE_LEASE_IGNORED).
        `side_effect_free = 1` bypasses the token check entirely: that class
        of step has no single owner by design (see claim()'s docstring) --
        gating it on a token would reject legitimate concurrent completions
        purely because a sibling claim overwrote the row's one lease_token
        column, which is not a defect, just the multi-owner reality this
        column can't represent for that class of step."""
        cur = self.conn.execute(
            """UPDATE execution_intent SET state=?, finished_at=?, result_hash=?
               WHERE intent_key=? AND (side_effect_free = 1 OR lease_token IS ?)""",
            (IntentState.COMPLETED.value, time.time(), payload_hash(result), key, lease_token),
        )
        return LeaseOutcome.APPLIED if cur.rowcount == 1 else LeaseOutcome.STALE_LEASE_IGNORED

    def fail(self, key: str, lease_token: Optional[str] = None) -> LeaseOutcome:
        """See complete()'s docstring -- identical ownership semantics."""
        cur = self.conn.execute(
            """UPDATE execution_intent SET state=?, finished_at=?
               WHERE intent_key=? AND (side_effect_free = 1 OR lease_token IS ?)""",
            (IntentState.FAILED.value, time.time(), key, lease_token),
        )
        return LeaseOutcome.APPLIED if cur.rowcount == 1 else LeaseOutcome.STALE_LEASE_IGNORED

    def claim(
        self,
        mission_id: str,
        step_id: str,
        payload: Any,
        side_effect_free: bool = False,
        has_verifier: bool = False,
        correlation_id: str = "",
        lease_seconds: float = DEFAULT_LEASE_SECONDS,
        max_attempts: int = 3,
    ) -> ClaimResult:
        """Blocker 1 fix: the single, atomic admission decision + claim that
        replaces the racy `resume_action()` (a read) followed by a separate
        `begin()` (a write) two-call sequence `core/mission_runner.py`'s
        Gate 6/7 used to perform.

        The fresh-row path below uses `INSERT ... ON CONFLICT DO NOTHING`
        specifically so that two callers racing an ABSENT key can never both
        succeed and never raise IntegrityError: exactly one INSERT lands;
        the loser falls through to `_claim_against_existing_row()` against
        the winner's now-current row, and is evaluated by the exact same
        rules a genuinely pre-existing row would be.

        `side_effect_free=True` steps are the one case with no single owner
        by design: every concurrent claimant legitimately gets RUN (harmless
        to duplicate by declaration), so nothing here gates that path on
        prior state -- see `_claim_against_existing_row()`.

        `side_effect_free=False` steps NEVER auto-reclaim an IN_FLIGHT or
        FAILED row by lease expiry alone -- that always requires
        VERIFY_FIRST/ESCALATE, exactly matching `resume_action()`'s original
        table. `lease_expires_at` is diagnostic only for this class (see
        `_claim_against_existing_row()`'s `stale_note`), never a guard.
        """
        p_hash = payload_hash(payload)
        key = intent_key(mission_id, step_id, p_hash)
        now = time.time()
        token = new_lease_token()

        won_fresh = self.conn.execute(
            """INSERT INTO execution_intent
               (intent_key, mission_id, step_id, payload_hash, side_effect_free,
                state, attempt, started_at, correlation_id, lease_token, lease_expires_at)
               VALUES (?,?,?,?,?, ?, 1, ?, ?, ?, ?)
               ON CONFLICT(intent_key) DO NOTHING
               RETURNING attempt, lease_token""",
            (
                key, mission_id, step_id, p_hash, int(side_effect_free),
                IntentState.IN_FLIGHT.value, now, correlation_id, token, now + lease_seconds,
            ),
        ).fetchone()

        if won_fresh is not None:
            attempt, lease_token = won_fresh
            return ClaimResult(
                ResumeAction.RUN,
                intent=IntentRecord(key, IntentState.IN_FLIGHT, attempt, side_effect_free,
                                     lease_token=lease_token),
            )

        # Conflict: a row exists -- either it predated this call, or a
        # concurrent racer's fresh INSERT won a moment ago. Both cases are
        # indistinguishable and identical to handle from here: re-read the
        # row (guaranteed non-None -- DO NOTHING only no-ops on an actual
        # conflict, and nothing in this ledger ever deletes a row) and route
        # through the one existing-row decision routine.
        existing_row = self.conn.execute(
            "SELECT state, attempt, side_effect_free, result_hash, lease_token, lease_expires_at "
            "FROM execution_intent WHERE intent_key = ?", (key,),
        ).fetchone()
        existing = IntentRecord(
            key, IntentState(existing_row[0]), existing_row[1], bool(existing_row[2]),
            existing_row[3], lease_token=existing_row[4],
        )
        return self._claim_against_existing_row(
            key, existing, existing_row[5], has_verifier, correlation_id,
            lease_seconds, max_attempts, now,
        )

    def _claim_against_existing_row(
        self,
        key: str,
        existing: IntentRecord,
        lease_expires_at: Optional[float],
        has_verifier: bool,
        correlation_id: str,
        lease_seconds: float,
        max_attempts: int,
        now: float,
    ) -> ClaimResult:
        # Persisted side_effect_free governs, not any freshly-declared value
        # -- same rule core/mission_runner.py's Gate 6 already applied
        # before this fix (a replan cannot retroactively make an
        # already-side-effecting attempt "safe").
        side_effect_free = existing.side_effect_free

        if existing.state is IntentState.COMPLETED:
            return ClaimResult(ResumeAction.SKIP, record=existing)

        if existing.state is IntentState.FAILED and existing.attempt >= max_attempts:
            return ClaimResult(ResumeAction.ESCALATE, record=existing)

        if side_effect_free:
            # Unconditionally safe to re-run by declaration -- no ownership
            # check needed; duplication here is harmless. Still one atomic
            # statement, still mints a fresh token for bookkeeping symmetry,
            # but nothing gates this UPDATE on prior state or prior token.
            token = new_lease_token()
            row = self.conn.execute(
                """UPDATE execution_intent
                   SET state=?, attempt=attempt+1, lease_token=?, lease_expires_at=?,
                       started_at=?, finished_at=NULL, result_hash=NULL, correlation_id=?
                   WHERE intent_key=?
                   RETURNING attempt""",
                (IntentState.IN_FLIGHT.value, token, now + lease_seconds, now,
                 correlation_id, key),
            ).fetchone()
            return ClaimResult(
                ResumeAction.RUN,
                intent=IntentRecord(key, IntentState.IN_FLIGHT, row[0], True, lease_token=token),
            )

        # side_effect_free is False from here on. No auto-reclaim by lease
        # expiry for either IN_FLIGHT or FAILED -- side-effecting always
        # means VERIFY_FIRST/ESCALATE, exactly as resume_action()'s original
        # table specified. lease_expires_at is surfaced as diagnostic text
        # only, for a human/verifier's benefit, never as a guard.
        stale_note = ""
        if (existing.state is IntentState.IN_FLIGHT and lease_expires_at is not None
                and lease_expires_at <= now):
            stale_note = (
                f" (lease expired {now - lease_expires_at:.0f}s ago -- likely an "
                f"abandoned/crashed claim, but verification is still required before retry)"
            )

        if has_verifier:
            return ClaimResult(ResumeAction.VERIFY_FIRST, record=existing, note=stale_note)
        return ClaimResult(ResumeAction.ESCALATE, record=existing, note=stale_note)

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
        """Read-only decision preview. NOT atomic with a subsequent begin()/
        claim() call, and MUST NOT be used to gate an admission decision:
        two callers can both observe the same decision here and then both
        legitimately call claim(), at which point exactly one wins (see
        claim()'s own contract) and the other's decision computed by THIS
        method is stale. This is exactly the shape of Blocker 1's original
        bug -- a check (this method) separated from a claim (begin()) by a
        gap nothing serializes. Use IdempotencyLedger.claim() for any real
        admission path; this method exists only for introspection/testing."""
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
