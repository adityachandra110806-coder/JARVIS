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

The SQLite chain is independently witnessed by a second, append-only checkpoint
file.  In production that file must be owned and protected by the host so the
unprivileged JARVIS service account can append but cannot rewrite or truncate
it.  This detects application-level deletion, replacement, or rollback of the
SQLite history by a compromised, buggy, or malicious daemon.  It does not
protect against an attacker with sufficient host/root privilege to defeat that
OS enforcement (for example by changing ownership or removing an append-only
attribute).
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional, Sequence, Tuple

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


@dataclass(frozen=True)
class StepReconstruction:
    """Blocker 1 fix: one Reconstruction per attempt, never collapsed.
    `intended` on each attempt's Reconstruction comes from step_payload(),
    which does NOT carry side_effect_free (core/mission_runner.py:506-522)
    -- a caller needing to know whether >1 attempt here is expected
    (side_effect_free=True, benign) or a real violation (side_effect_free=
    False) must separately consult the ledger's own persisted
    side_effect_free for this (mission_id, step_id), e.g. via
    IdempotencyLedger.lookup(); it cannot be read off this dataclass alone."""
    mission_id: str
    step_id: str
    attempts: List[Reconstruction]
    concurrent_attempts_detected: bool


def _time_ranges_overlap(ranges: List[Tuple[float, float]]) -> bool:
    """True iff any two [start, end] wall-clock intervals overlap.
    O(n log n): sort by start, sweep with a running max end; if the next
    interval's start precedes everything swept so far, it overlaps."""
    if len(ranges) < 2:
        return False
    ordered = sorted(ranges, key=lambda r: r[0])
    running_max_end = ordered[0][1]
    for start, end in ordered[1:]:
        if start < running_max_end:
            return True
        running_max_end = max(running_max_end, end)
    return False


class AuditLog:
    def __init__(
        self, db_path: str = "jarvis_audit.db",
        checkpoint_path: Optional[str] = None,
    ):
        self.db_path = db_path
        self.checkpoint_path = checkpoint_path or f"{db_path}.checkpoint"
        self._checkpoint_lock_path = f"{self.checkpoint_path}.lock"
        self._append_lock = threading.Lock()
        # A single shared connection raises ProgrammingError the moment the
        # daemon and a mission thread both log, and the writes are lost. One
        # connection per thread instead.
        self._local = threading.local()
        c = self._connect_with_retry()
        self._retry_on_lock(lambda: c.executescript(SCHEMA))

    @staticmethod
    def _retry_on_lock(fn):
        """Retry `fn` through `sqlite3.OperationalError: database is locked`.

        Two `AuditLog(...)` instances racing to initialize the same,
        never-before-created db_path can each hit this — both on
        `_connect()`'s own `PRAGMA journal_mode=WAL` (WAL-mode setup
        contention on a fresh file) and on `executescript(SCHEMA)` right
        after. Same class of error `_append()` already retries for
        `BEGIN IMMEDIATE`; `CREATE TABLE IF NOT EXISTS` is idempotent, so
        retrying the schema script is safe even if a concurrent instance's
        script partially landed first.
        """
        for attempt in range(6):
            try:
                return fn()
            except sqlite3.OperationalError:
                if attempt == 5:
                    raise
                time.sleep(0.05 * (attempt + 1))

    def _connect(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.db_path, isolation_level=None, timeout=30.0)
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=FULL")  # durability, not speed
        self._local.conn = c
        return c

    def _connect_with_retry(self) -> sqlite3.Connection:
        return self._retry_on_lock(self._connect)

    def _conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "conn", None)
        return c if c is not None else self._connect_with_retry()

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

    @staticmethod
    def _checkpoint_fields(seq: int, row_hash: str, recorded_at: float) -> Dict[str, Any]:
        return {
            "seq": seq,
            "row_hash": row_hash,
            "recorded_at": recorded_at,
        }

    def _read_checkpoints(self) -> list[Dict[str, Any]]:
        entries = []
        prev = GENESIS
        with open(self.checkpoint_path, "r", encoding="utf-8") as checkpoint:
            for line_number, line in enumerate(checkpoint, 1):
                try:
                    entry = json.loads(line)
                    if set(entry) != {
                        "seq", "row_hash", "checkpoint_prev_hash",
                        "checkpoint_hash", "recorded_at",
                    }:
                        raise ValueError("unexpected fields")
                    seq = entry["seq"]
                    row_hash = entry["row_hash"]
                    recorded_at = entry["recorded_at"]
                    if type(seq) is not int or seq != line_number:
                        raise ValueError("non-contiguous sequence")
                    if not isinstance(row_hash, str) or len(row_hash) != 64:
                        raise ValueError("invalid row hash")
                    if not isinstance(recorded_at, (int, float)):
                        raise ValueError("invalid recorded_at")
                    if entry["checkpoint_prev_hash"] != prev:
                        raise RuntimeError(
                            f"checkpoint tampered at seq {seq}: previous hash mismatch"
                        )
                    fields = self._checkpoint_fields(seq, row_hash, recorded_at)
                    expected = self._hash(prev, fields)
                    if entry["checkpoint_hash"] != expected:
                        raise RuntimeError(
                            f"checkpoint tampered at seq {seq}: contents/hash mismatch"
                        )
                except RuntimeError:
                    raise
                except (TypeError, ValueError, json.JSONDecodeError) as exc:
                    raise ValueError(
                        f"malformed checkpoint record at line {line_number}: {exc}"
                    ) from exc
                entries.append(entry)
                prev = entry["checkpoint_hash"]
        return entries

    def _append_checkpoint(
        self, seq: int, row_hash: str, recorded_at: float,
        entries: Optional[list[Dict[str, Any]]] = None,
    ) -> None:
        # JV-PERF-302: `_append` passes the entries it has already read and
        # validated under the same append lock; only other callers re-read.
        if entries is None:
            try:
                entries = self._read_checkpoints()
            except FileNotFoundError:
                entries = []
        expected_seq = len(entries) + 1
        if seq != expected_seq:
            raise RuntimeError(
                f"checkpoint append refused: database seq {seq} does not follow "
                f"checkpoint seq {expected_seq - 1}"
            )
        prev = entries[-1]["checkpoint_hash"] if entries else GENESIS
        fields = self._checkpoint_fields(seq, row_hash, recorded_at)
        entry = {
            **fields,
            "checkpoint_prev_hash": prev,
            "checkpoint_hash": self._hash(prev, fields),
        }
        encoded = json.dumps(entry, sort_keys=True, separators=(",", ":")) + "\n"
        with open(self.checkpoint_path, "a", encoding="utf-8", newline="\n") as checkpoint:
            checkpoint.write(encoded)
            checkpoint.flush()
            os.fsync(checkpoint.fileno())

    @staticmethod
    def _checkpoint_orphans(
        db_rows: list[tuple[int, str]], checkpoints: list[Dict[str, Any]],
    ) -> list[int]:
        """Return pending checkpoint orphans, rejecting inconsistencies.

        Checkpoints are written before their DB rows.  One missing DB sequence
        can therefore be an interrupted append; once a later row commits, that
        sequence remains as a resolved interior orphan.  Only missing sequences
        at or beyond the current DB tail are pending and count toward the
        single-orphan recovery limit.  Every committed row must still match the
        checkpoint written for that exact sequence.
        """
        checkpoint_count = len(checkpoints)
        db_by_seq = {seq: row_hash for seq, row_hash in db_rows}
        last_db_seq = db_rows[-1][0] if db_rows else 0

        if last_db_seq > checkpoint_count:
            raise RuntimeError(
                f"checkpoint truncation detected: database ends at seq "
                f"{last_db_seq} but checkpoint ends at seq {checkpoint_count}"
            )

        for seq, row_hash in db_rows:
            checkpoint_hash = checkpoints[seq - 1]["row_hash"]
            if checkpoint_hash != row_hash:
                raise RuntimeError(
                    f"audit replacement detected: row hash at seq {seq} "
                    "does not match checkpoint"
                )

        pending_orphans = [
            checkpoint["seq"]
            for checkpoint in checkpoints
            if (
                checkpoint["seq"] not in db_by_seq
                and checkpoint["seq"] >= last_db_seq
            )
        ]
        if len(pending_orphans) > 1:
            raise RuntimeError(
                f"audit rollback detected: checkpoints witness "
                f"{len(pending_orphans)} "
                "sequences with no database rows"
            )
        return pending_orphans

    @contextmanager
    def _checkpoint_lock(self, timeout: float = 30.0):
        """Serialize DB admission plus checkpoint append across processes.

        Kernel byte-range/file locks are released automatically when a process
        exits, so a crashed holder cannot leave a stale lock that wedges later
        writers. Acquisition is nevertheless bounded so a live stuck holder
        fails closed instead of blocking the daemon indefinitely.
        """
        deadline = time.monotonic() + timeout
        lock_file = open(self._checkpoint_lock_path, "a+b")
        locked = False
        try:
            while not locked:
                try:
                    lock_file.seek(0)
                    if os.name == "nt":
                        import msvcrt
                        msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                except OSError as exc:
                    if time.monotonic() >= deadline:
                        raise sqlite3.OperationalError(
                            "checkpoint lock busy; refusing to proceed unlogged"
                        ) from exc
                    time.sleep(0.01)
            yield
        finally:
            if locked:
                lock_file.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
            lock_file.close()

    def _append(self, **f: Any) -> str:
        """Durably checkpoint a row before committing it to SQLite.

        The cross-process checkpoint lock serializes the tip read, checkpoint,
        and DB commit.  If execution stops after fsync but before COMMIT, the
        checkpoint is an orphan.  The next append skips that sequence and can
        restore a verified state without ever rewriting checkpoint history.
        """
        with self._append_lock, self._checkpoint_lock():
            conn = self._conn()
            f.setdefault("recorded_at", time.time())
            canon = self._canonical(f)

            try:
                checkpoints = self._read_checkpoints()
            except FileNotFoundError:
                checkpoints = []
            db_rows = conn.execute(
                "SELECT seq, row_hash FROM audit_log ORDER BY seq"
            ).fetchall()
            # JV-SEC-301: compare the watermark with the committed rows before
            # writing a checkpoint. A genuine pre-COMMIT interruption leaves
            # chain_head unchanged and matching, so it still recovers below; a
            # deleted committed tail row would otherwise look like that orphan
            # and be re-chained over.
            head = conn.execute(
                "SELECT rows, tip FROM chain_head WHERE id = 1"
            ).fetchone()
            db_tip = db_rows[-1][1] if db_rows else GENESIS
            if head is None:
                if db_rows:
                    raise RuntimeError(
                        "audit append refused: watermark missing but records exist"
                    )
            elif head[0] != len(db_rows) or head[1] != db_tip:
                raise RuntimeError(
                    f"audit tail removed: watermark records {head[0]} row(s), "
                    f"database holds {len(db_rows)}; append refused"
                )
            pending_orphans = self._checkpoint_orphans(db_rows, checkpoints)
            last_db_seq = db_rows[-1][0] if db_rows else 0
            checkpoint_count = len(checkpoints)
            if checkpoint_count > last_db_seq and not (
                checkpoint_count == last_db_seq + 1
                and pending_orphans == [checkpoint_count]
            ):
                raise RuntimeError(
                    f"checkpoint append refused: checkpoint seq {checkpoint_count} "
                    f"does not follow database seq {last_db_seq}"
                )

            prev = db_rows[-1][1] if db_rows else GENESIS
            row_hash = self._hash(prev, canon)
            seq = checkpoint_count + 1
            self._append_checkpoint(seq, row_hash, f["recorded_at"], checkpoints)

            for attempt in range(6):
                try:
                    conn.execute("BEGIN IMMEDIATE")
                except sqlite3.OperationalError:
                    time.sleep(0.05 * (attempt + 1))
                    continue
                try:
                    conn.execute(
                        "INSERT INTO audit_log (seq, correlation_id, phase, actor, tool, "
                        "payload_json, decision, reason, risk_tier, recorded_at, "
                        "prev_hash, row_hash) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            seq, f["correlation_id"], f["phase"], f["actor"], f.get("tool"),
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
                except Exception:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                    raise
                return row_hash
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
        self, correlation_id: str, decision: str, reason: str, actor: str = "operator",
        *, approval_binding: Optional[str] = None, approval_id: Optional[str] = None,
    ) -> str:
        """JV-GOV-1800 (fix1215 C2): when the runner supplies them, the row's
        payload is the structured {"approval_binding", "approval_id"} object
        (approval_id: the broker decision id the runner consumed, or null on
        any refusal). Without either, the payload stays "{}" as before."""
        if approval_binding is None and approval_id is None:
            payload_json = "{}"
        else:
            payload_json = json.dumps(
                {"approval_binding": approval_binding, "approval_id": approval_id},
                sort_keys=True,
            )
        return self._append(
            correlation_id=correlation_id, phase=Phase.APPROVAL.value, actor=actor,
            payload_json=payload_json, decision=decision, reason=reason,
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

    # ------------------------------------------------- attempt-aware reconstruction

    def reconstruct_step(
        self, mission_id: str, step_id: str, execution_correlation_ids: Sequence[str],
    ) -> "StepReconstruction":
        """Blocker 1 fix: attempt-aware reconstruction. `reconstruct()`
        above silently keeps only the LAST row per phase when several rows
        share one correlation_id (`phases = {r[0]: r for r in rows}` at
        line 478 overwrites earlier same-phase rows) -- correct when a
        correlation_id genuinely identifies one execution, but a false
        positive ("looks like one clean SUCCEEDED run") if several
        concurrent/sequential attempts ever shared one id, which is exactly
        what Blocker 1's evidence showed happening. This method groups by
        correlation_id FIRST, so no attempt is silently discarded.

        Takes the caller-supplied list of execution correlation_ids for
        this step (one per attempt) rather than deriving them itself,
        deliberately: this module has no concept of "attempt" and avoids a
        backwards dependency on core.mission_runner's id-derivation scheme
        (which folds `attempt` into `derive_correlation_id`'s step_id
        argument -- see that function's callers in Gate 7)."""
        attempts: List[Reconstruction] = []
        ranges: List[Tuple[float, float]] = []
        for cid in execution_correlation_ids:
            rows = self._conn().execute(
                "SELECT recorded_at FROM audit_log WHERE correlation_id = ? ORDER BY seq",
                (cid,),
            ).fetchall()
            if not rows:
                continue
            attempts.append(self.reconstruct(cid))
            ranges.append((rows[0][0], rows[-1][0]))
        return StepReconstruction(
            mission_id, step_id, attempts,
            concurrent_attempts_detected=_time_ranges_overlap(ranges),
        )

    # -------------------------------------------------------- tamper check

    def verify_chain(self) -> Dict[str, Any]:
        # Share the writer's cross-process lock so SQLite and its checkpoint
        # witness belong to one completed append, including during preflight.
        try:
            with self._append_lock, self._checkpoint_lock():
                return self._verify_chain_locked()
        except (OSError, sqlite3.Error) as exc:
            return {"intact": False, "broken_at_seq": None,
                    "reason": f"audit verification unavailable: {exc}"}

    def _verify_chain_locked(self) -> Dict[str, Any]:
        """Verify the SQLite and independently OS-protected checkpoint chains.

        The checkpoint must be protected outside Python so the service account
        can append but cannot rewrite/truncate it. This detects a compromised
        daemon rolling back or replacing SQLite history; host/root compromise
        that can defeat the OS append-only policy is outside this boundary.
        Timestamps are hashed forensic data only and are never compared or used
        as a pass/fail clock signal.
        """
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

        try:
            checkpoints = self._read_checkpoints()
        except FileNotFoundError:
            if rows:
                return {"intact": False, "broken_at_seq": None,
                        "reason": "checkpoint unavailable: checkpoint file is missing"}
            checkpoints = []
        except OSError as exc:
            return {"intact": False, "broken_at_seq": None,
                    "reason": f"checkpoint unavailable: {exc}"}
        except ValueError as exc:
            return {"intact": False, "broken_at_seq": None,
                    "reason": f"checkpoint corrupt: {exc}"}
        except RuntimeError as exc:
            return {"intact": False, "broken_at_seq": None, "reason": str(exc)}

        if not checkpoints:
            if rows:
                return {"intact": False, "broken_at_seq": None,
                        "reason": "checkpoint unavailable: no checkpoints for existing records"}
            return {"intact": True, "rows": 0, "tip": GENESIS}

        last_checkpoint = checkpoints[-1]
        last_db_seq = rows[-1][0] if rows else 0
        db_checkpoint_rows = [(row[0], row[11]) for row in rows]
        try:
            pending_orphans = self._checkpoint_orphans(
                db_checkpoint_rows, checkpoints
            )
        except RuntimeError as exc:
            return {
                "intact": False, "broken_at_seq": None, "reason": str(exc),
            }

        if last_checkpoint["seq"] > last_db_seq:
            return {
                "intact": False, "broken_at_seq": last_checkpoint["seq"],
                "reason": f"uncommitted checkpoint at seq {last_checkpoint['seq']}: "
                          f"database ends at seq {last_db_seq}",
            }
        if pending_orphans and pending_orphans[0] >= last_db_seq:
            return {
                "intact": False, "broken_at_seq": pending_orphans[0],
                "reason": f"unresolved checkpoint orphan at seq {pending_orphans[0]}",
            }
        return {"intact": True, "rows": len(rows), "tip": prev}

    def close(self) -> None:
        c = getattr(self._local, "conn", None)
        if c is not None:
            c.close()
            self._local.conn = None
