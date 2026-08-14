"""
Audit log with durability ordering.  v1.5-H0 item 1.5 (corrected + extended).

The plan's ordering is right and is adopted as-is:

    intent -> authorization -> [approval] -> execute -> outcome

Two things the plan leaves out, both of which the canonical document requires.

1. "Append-only, no update/delete API" is stated but not enforced. Omitting a
   method does not prevent a `UPDATE audit SET ...` from anywhere else in the
   process, and the audit trail is the evidence base for every other safety
   claim in the system. This module hash-chains each row to its predecessor,
   so tampering is *detectable* even when it is not preventable, and
   `verify_chain()` makes detection a test you can run in CI.

2. The plan's own crash test — "verify intent + auth exist, outcome does not
   (not falsely present)" — checks that the log is not lying. It does not say
   what the system should then *believe*. `reconstruct()` answers that
   explicitly: an intent with no outcome resolves to UNKNOWN, never to
   "failed". Treating a missing outcome as failure is how a system re-sends a
   message that already went out.

Canonical Part 2's "Important seam" makes this schema Fixed from day one. It
is written here so it can be ratified as Volume I Ch.4 rather than discovered
later from whatever the code happened to do.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_log (
    seq             INTEGER PRIMARY KEY AUTOINCREMENT,
    correlation_id  TEXT NOT NULL,
    phase           TEXT NOT NULL,
    actor           TEXT NOT NULL,
    tool            TEXT,
    payload_json    TEXT NOT NULL,
    decision        TEXT,
    reason          TEXT,
    risk_tier       INTEGER,
    recorded_at     REAL NOT NULL,
    prev_hash       TEXT NOT NULL,
    row_hash        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_corr ON audit_log(correlation_id);

-- Watermark. Without it, an emptied audit_log passes verify_chain() trivially:
-- a zero-row chain is internally consistent. Deleting every row is the most
-- likely way an audit trail actually gets destroyed, so it must be the case
-- verification detects first.
CREATE TABLE IF NOT EXISTS chain_head (
    id    INTEGER PRIMARY KEY CHECK (id = 1),
    rows  INTEGER NOT NULL,
    tip   TEXT NOT NULL
);
"""

GENESIS = "0" * 64


class Phase(str, Enum):
    INTENT = "intent"
    AUTHORIZATION = "authorization"
    APPROVAL = "approval"
    OUTCOME = "outcome"


class ActionStatus(str, Enum):
    NOT_ATTEMPTED = "not_attempted"
    UNKNOWN = "unknown"          # intent recorded, no outcome: DID IT HAPPEN?
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    DENIED = "denied"


@dataclass(frozen=True)
class Reconstruction:
    correlation_id: str
    status: ActionStatus
    intended: Optional[Dict[str, Any]]
    decision: Optional[str]
    detail: str


class AuditLog:
    def __init__(self, db_path: str = "jarvis_audit.db"):
        self.db_path = db_path
        # A single shared connection raises ProgrammingError the moment the
        # daemon and a mission thread both log, and the writes are lost. One
        # connection per thread instead.
        self._local = threading.local()
        c = self._connect()
        c.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.db_path, isolation_level=None, timeout=30.0)
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=FULL")  # durability, not speed
        self._local.conn = c
        return c

    def _conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "conn", None)
        return c if c is not None else self._connect()

    @property
    def conn(self) -> sqlite3.Connection:
        return self._conn()

    # ------------------------------------------------------------- internals

    def _tip(self, conn: sqlite3.Connection) -> str:
        row = conn.execute(
            "SELECT row_hash FROM audit_log ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        return row[0] if row else GENESIS

    @staticmethod
    def _hash(prev: str, fields: Dict[str, Any]) -> str:
        blob = prev + json.dumps(fields, sort_keys=True, default=str)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    @staticmethod
    def _canonical(f: Dict[str, Any]) -> Dict[str, Any]:
        """Exact field set that is hashed. Write and verify MUST agree here.

        Previously each writer passed a different subset of kwargs, so the
        hash covered a different shape than verify_chain() reconstructed and
        every chain looked tampered-with. Pinning the shape is the fix.
        """
        return {
            "correlation_id": f["correlation_id"],
            "phase": f["phase"],
            "actor": f["actor"],
            "tool": f.get("tool"),
            "payload_json": f["payload_json"],
            "decision": f.get("decision"),
            "reason": f.get("reason"),
            "risk_tier": f.get("risk_tier"),
            "recorded_at": f["recorded_at"],
        }

    def _append(self, **f: Any) -> str:
        """Read the tip, link to it, and advance the watermark atomically.

        Reading the tip outside a transaction lets two concurrent writers link
        to the same predecessor, forking the chain and making verify_chain()
        report tampering that never happened. BEGIN IMMEDIATE serializes them.
        """
        conn = self._conn()
        f.setdefault("recorded_at", time.time())
        canon = self._canonical(f)
        for attempt in range(6):
            try:
                conn.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError:
                time.sleep(0.05 * (attempt + 1))
                continue
            try:
                prev = self._tip(conn)
                row_hash = self._hash(prev, canon)
                conn.execute(
                    "INSERT INTO audit_log (correlation_id, phase, actor, tool, "
                    "payload_json, decision, reason, risk_tier, recorded_at, "
                    "prev_hash, row_hash) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        f["correlation_id"], f["phase"], f["actor"], f.get("tool"),
                        f["payload_json"], f.get("decision"), f.get("reason"),
                        f.get("risk_tier"), f["recorded_at"], prev, row_hash,
                    ),
                )
                n = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
                conn.execute(
                    "INSERT INTO chain_head (id, rows, tip) VALUES (1,?,?) "
                    "ON CONFLICT(id) DO UPDATE SET rows=excluded.rows, tip=excluded.tip",
                    (n, row_hash),
                )
                conn.execute("COMMIT")
                return row_hash
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
        raise sqlite3.OperationalError("audit log busy; refusing to proceed unlogged")

    # ---------------------------------------------------- the three writes

    def record_intent(
        self, correlation_id: str, actor: str, tool: str, payload: Any
    ) -> str:
        """MUST be committed before the tool is invoked. Not after. Not concurrently."""
        return self._append(
            correlation_id=correlation_id, phase=Phase.INTENT.value, actor=actor,
            tool=tool, payload_json=json.dumps(payload, sort_keys=True, default=str),
        )

    def record_authorization(
        self, correlation_id: str, decision: str, reason: str,
        risk_tier: Optional[int] = None, actor: str = "trust_engine",
    ) -> str:
        return self._append(
            correlation_id=correlation_id, phase=Phase.AUTHORIZATION.value,
            actor=actor, payload_json="{}", decision=decision, reason=reason,
            risk_tier=risk_tier,
        )

    def record_approval(
        self, correlation_id: str, decision: str, reason: str, actor: str = "operator"
    ) -> str:
        return self._append(
            correlation_id=correlation_id, phase=Phase.APPROVAL.value, actor=actor,
            payload_json="{}", decision=decision, reason=reason,
        )

    def record_outcome(
        self, correlation_id: str, result: Any = None, error: Optional[str] = None,
        actor: str = "executor",
    ) -> str:
        return self._append(
            correlation_id=correlation_id, phase=Phase.OUTCOME.value, actor=actor,
            payload_json=json.dumps({"result": result}, sort_keys=True, default=str),
            decision="error" if error else "ok", reason=error or "",
        )

    # There is intentionally no update() and no delete(). Adding one makes
    # every other safety guarantee in this system unverifiable.

    # ------------------------------------------------------- reconstruction

    def reconstruct(self, correlation_id: str) -> Reconstruction:
        rows = self._conn().execute(
            "SELECT phase, payload_json, decision, reason FROM audit_log "
            "WHERE correlation_id = ? ORDER BY seq",
            (correlation_id,),
        ).fetchall()
        if not rows:
            return Reconstruction(correlation_id, ActionStatus.NOT_ATTEMPTED, None, None,
                                  "no audit records for this correlation id")
        phases = {r[0]: r for r in rows}
        intended = json.loads(phases[Phase.INTENT.value][1]) if Phase.INTENT.value in phases else None
        auth = phases.get(Phase.AUTHORIZATION.value)
        decision = auth[2] if auth else None

        if auth and auth[2] == "deny":
            return Reconstruction(correlation_id, ActionStatus.DENIED, intended, decision,
                                  f"denied by trust engine: {auth[3]}")
        if Phase.OUTCOME.value in phases:
            out = phases[Phase.OUTCOME.value]
            status = ActionStatus.FAILED if out[2] == "error" else ActionStatus.SUCCEEDED
            return Reconstruction(correlation_id, status, intended, decision, out[3] or "completed")
        if Phase.INTENT.value in phases:
            return Reconstruction(
                correlation_id, ActionStatus.UNKNOWN, intended, decision,
                "intent recorded, no outcome: the action MAY have executed. "
                "Do not retry a side-effecting tool without verifying first.",
            )
        return Reconstruction(correlation_id, ActionStatus.NOT_ATTEMPTED, intended, decision,
                              "no intent record")

    # -------------------------------------------------------- tamper check

    def verify_chain(self) -> Dict[str, Any]:
        """Detect any insertion, deletion, or edit. Run this in CI."""
        conn = self._conn()
        head = conn.execute("SELECT rows, tip FROM chain_head WHERE id = 1").fetchone()
        rows = conn.execute(
            "SELECT seq, correlation_id, phase, actor, tool, payload_json, decision, "
            "reason, risk_tier, recorded_at, prev_hash, row_hash FROM audit_log ORDER BY seq"
        ).fetchall()

        # Truncation check FIRST. An empty chain is internally consistent, so a
        # hash walk alone declares a wiped log intact.
        if head is not None:
            if len(rows) != head[0]:
                return {
                    "intact": False, "broken_at_seq": None,
                    "reason": f"row count {len(rows)} does not match watermark {head[0]}: "
                              f"{head[0] - len(rows)} record(s) removed",
                }
        elif rows:
            return {"intact": False, "broken_at_seq": None,
                    "reason": "watermark missing but records exist: chain_head was deleted"}

        prev = GENESIS
        for r in rows:
            fields = self._canonical({
                "correlation_id": r[1], "phase": r[2], "actor": r[3], "tool": r[4],
                "payload_json": r[5], "decision": r[6], "reason": r[7],
                "risk_tier": r[8], "recorded_at": r[9],
            })
            if r[10] != prev:
                return {"intact": False, "broken_at_seq": r[0], "reason": "prev_hash mismatch"}
            if self._hash(prev, fields) != r[11]:
                return {"intact": False, "broken_at_seq": r[0], "reason": "row contents altered"}
            prev = r[11]
        if head is not None and prev != head[1]:
            return {"intact": False, "broken_at_seq": None,
                    "reason": "tip does not match watermark"}
        return {"intact": True, "rows": len(rows), "tip": prev}

    def close(self) -> None:
        c = getattr(self._local, "conn", None)
        if c is not None:
            c.close()
            self._local.conn = None
