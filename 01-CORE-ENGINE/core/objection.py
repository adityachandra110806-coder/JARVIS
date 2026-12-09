"""C-4: the "disagree loudly" mechanism, Safety Principle 3's first clause.

Scope -- what this module is and is not
---------------------------------------
An objection records dissent; it is not a gate. It must never block, delay,
or modify an attached action. Raising one grants no permission and changes
no dispatch, authorization, approval, or execution outcome. Existing machinery
alone determines those outcomes. There are no action callbacks or integrations.
Evidence is operator-only data, never prompt content or a decision input.
No taxonomy content is invented: the seven definitions below are verbatim
from HUMAN-PRINCIPAL-DEC-1.md, Artifact 3 (line wrapping normalized).

Artifacts 5-6 require a deliberately independent database and locks: sharing
AuditLog's database or locks would risk exactly the action delay forbidden
by G0-design.md section 5. The caller supplies a dedicated storage directory;
its fixed filenames must be reserved exclusively for this module. The current
pointer uses CampaignStateStore's existing CAS primitive in another dedicated
file, so it also shares no mutable-state writer lock with an action.

Durability is synchronous on the recording caller, including fsync. This is
a standalone recording API for a caller independent of action dispatch, not
an inline pre-dispatch hook. It provides no hard real-time or shared-hardware
latency guarantee. Ordinary recording errors become diagnostic results, never
action exceptions. Process termination cannot be made exception-safe/durable.

As with the reference durability pattern, the host must protect the checkpoint
against rewriting/truncation while allowing append. Hashes alone cannot detect
coordinated replacement of both files. One trailing checkpoint without a DB row
is indistinguishable from an interrupted commit; it is reported until the next
append skips that sequence. Multiple trailing orphans indicate rollback.
The DB commit and CAS pointer are not one transaction: a crash between them
leaves durable history and a stale pointer. Reads report that discrepancy;
the next successful recording advances the pointer without rewriting history.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from core.campaign_state import CampaignStateStore, UnrecoverableCampaignState
from core.identity import EntityType, IdMode, entity_of, validate


logger = logging.getLogger(__name__)
# Pending-record staging uses its own fsync reference so that the checkpoint
# fsync stays the only os.fsync call observable on the checkpoint path.
_fsync = os.fsync


class ObjectionCategory(str, Enum):
    SAFETY_RISK = (
        "The proposed action or decision creates, increases, or fails to "
        "adequately control a material risk of harm, unsafe behavior, or "
        "violation of an established safety constraint."
    )
    AUTHORITY_VIOLATION = (
        "The proposed action or decision exceeds, bypasses, or conflicts with "
        "the authority granted to the actor, mission, autonomy level, approval "
        "state, or governing mechanism."
    )
    SCOPE_VIOLATION = (
        "The proposed action or decision operates outside the explicitly "
        "authorized mission, objective, resource, capability, target, or "
        "operational boundary."
    )
    POLICY_CONFLICT = (
        "The proposed action or decision conflicts with an established project "
        "rule, policy, invariant, protocol, or previously accepted governing "
        "requirement."
    )
    EVIDENCE_CONFLICT = (
        "The proposed action or decision is inconsistent with available "
        "evidence, verified system state, test results, recorded provenance, or "
        "other authoritative factual information."
    )
    UNRESOLVED_UNCERTAINTY = (
        "A material uncertainty, ambiguity, contradiction, or missing "
        "information prevents the actor from establishing that the proposed "
        "action or decision is safe, authorized, or sufficiently justified."
    )
    REQUIREMENT_CONFLICT = (
        "The proposed action or decision satisfies one stated requirement only "
        "by violating, undermining, or making impossible another applicable "
        "requirement."
    )


# 4096 UTF-8 bytes allow a short evidence paragraph with references while
# bounding stored/operator-facing content. Excess is rejected, never truncated.
MAX_EVIDENCE_BYTES = 4096
GENESIS = "0" * 64
SCHEMA = """
CREATE TABLE IF NOT EXISTS objections (
    seq INTEGER PRIMARY KEY,
    mission_id TEXT NOT NULL,
    correlation_id TEXT NOT NULL,
    primary_category TEXT NOT NULL,
    evidence TEXT NOT NULL,
    raised_at REAL NOT NULL,
    prev_hash TEXT NOT NULL,
    row_hash TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS objections_mission ON objections(mission_id, seq);
CREATE INDEX IF NOT EXISTS objections_correlation ON objections(correlation_id, seq);
CREATE TABLE IF NOT EXISTS objection_head (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    rows INTEGER NOT NULL,
    tip TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class Objection:
    """One primary reason, tied to existing mission and correlation identities.

    IDs already exist elsewhere, so LEGACY validation preserves their identity
    during migration. This module allocates no IDs. Timestamp is forensic data,
    never the ordering authority for the current pointer.
    """

    mission_id: str
    correlation_id: str
    primary_category: ObjectionCategory
    evidence: str
    raised_at: float = field(default_factory=time.time)

    def __post_init__(self):
        for name, expected in (("mission_id", EntityType.MISSION),
                               ("correlation_id", EntityType.CORRELATION)):
            value = getattr(self, name)
            if type(value) is not str or value != value.strip():
                raise ValueError(f"invalid {name}")
            validate(value, IdMode.LEGACY, name)
            if entity_of(value) is not expected:
                raise ValueError(f"wrong entity type for {name}")
        if type(self.primary_category) is not ObjectionCategory:
            raise TypeError("exactly one ObjectionCategory is required")
        if type(self.evidence) is not str:
            raise TypeError("evidence must be text")
        if len(self.evidence.encode("utf-8")) > MAX_EVIDENCE_BYTES:
            raise ValueError("evidence exceeds 4096 UTF-8 bytes")
        if type(self.raised_at) not in (int, float) or not math.isfinite(self.raised_at):
            raise ValueError("raised_at must be a finite timestamp")
        object.__setattr__(self, "raised_at", float(self.raised_at))


@dataclass(frozen=True)
class RecordingResult:
    """Operator diagnostics only; no action verdict or permission semantics."""

    sequence: int | None = None  # non-None only after the DB commit
    pointer_current: bool = False  # this sequence or a newer one is published
    error: str | None = None  # exception class only, never evidence text


def _hash(previous, fields):
    encoded = previous + json.dumps(fields, sort_keys=True, allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class ObjectionLog:
    """Independent append-only API; no update/delete or execution operation."""

    def __init__(self, storage_dir: str | Path):
        root = Path(storage_dir).resolve()
        root.mkdir(parents=True, exist_ok=True)
        self.db_path = root / "objections.sqlite3"
        self.state_path = root / "objection_state.sqlite3"
        self.checkpoint_path = root / "objections.checkpoint"
        self._lock_path = root / "objections.checkpoint.lock"
        self.pending_path = root / "objections.pending"
        self._pending_tmp_path = root / "objections.pending.tmp"
        self._append_lock = threading.Lock()
        repair = []
        with self._append_lock, self._checkpoint_lock():
            with closing(self._connect()) as conn:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.executescript(SCHEMA)
                try:
                    repair = self._reconcile(conn)
                except Exception as exc:
                    # Integrity refusals surface through verify_chain / append.
                    logger.error("objection pending reconcile refused: %s", type(exc).__name__)
            with closing(CampaignStateStore(str(self.state_path))):
                pass
        self._repair_pointers(repair)

    def _connect(self, readonly=False):
        if readonly:
            conn = sqlite3.connect(self.db_path.as_uri() + "?mode=ro", uri=True,
                                   isolation_level=None, timeout=30)
            conn.execute("PRAGMA query_only=ON")
        else:
            conn = sqlite3.connect(str(self.db_path), isolation_level=None, timeout=30)
            conn.execute("PRAGMA synchronous=FULL")
        return conn

    @contextmanager
    def _checkpoint_lock(self, timeout=30.0):
        """Own kernel lock; a terminated process cannot leave a stale holder."""
        deadline = time.monotonic() + timeout
        with open(self._lock_path, "a+b") as handle:
            locked = False
            try:
                while not locked:
                    try:
                        handle.seek(0)
                        if os.name == "nt":
                            import msvcrt
                            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                        else:
                            import fcntl
                            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        locked = True
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise TimeoutError("objection checkpoint lock busy")
                        time.sleep(0.01)
                yield
            finally:
                if locked:
                    handle.seek(0)
                    if os.name == "nt":
                        import msvcrt
                        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def _read_checkpoints(self):
        entries, previous = [], GENESIS
        try:
            handle = open(self.checkpoint_path, encoding="utf-8")
        except FileNotFoundError:
            return entries
        with handle:
            for sequence, line in enumerate(handle, 1):
                entry = json.loads(line)
                if (not isinstance(entry, dict) or set(entry) != {
                        "seq", "row_hash", "previous", "hash"}
                        or type(entry["seq"]) is not int or entry["seq"] != sequence):
                    raise ValueError("malformed checkpoint")
                fields = {"seq": sequence, "row_hash": entry["row_hash"]}
                if entry["previous"] != previous or entry["hash"] != _hash(previous, fields):
                    raise ValueError("checkpoint tampered")
                entries.append(entry)
                previous = entry["hash"]
        return entries

    def _append_checkpoint(self, sequence, row_hash, entries):
        previous = entries[-1]["hash"] if entries else GENESIS
        fields = {"seq": sequence, "row_hash": row_hash}
        entry = {**fields, "previous": previous, "hash": _hash(previous, fields)}
        with open(self.checkpoint_path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(entry, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())  # MUST precede the SQLite commit

    @staticmethod
    def _checkpoint_orphans(rows, checkpoints, ignore_seq=None):
        last_seq = rows[-1]["seq"] if rows else 0
        if last_seq > len(checkpoints):
            raise ValueError("checkpoint truncation detected")
        sequences = {row["seq"] for row in rows}
        for row in rows:
            if row["seq"] < 1 or checkpoints[row["seq"] - 1]["row_hash"] != row["row_hash"]:
                raise ValueError("objection replacement detected")
        pending = [entry["seq"] for entry in checkpoints
                   if entry["seq"] not in sequences and entry["seq"] >= last_seq
                   and entry["seq"] != ignore_seq]
        if len(pending) > 1:
            raise ValueError("objection rollback detected: multiple uncommitted checkpoints")
        return pending

    # ---- durable pending payload (F-015 sub-claim 2 / F-111) -----------------
    #
    # Before the checkpoint is witnessed, the full record is staged durably in
    # `objections.pending`. A crash after the checkpoint fsync but before COMMIT
    # therefore loses nothing: the next open or append replays the SAME sequence
    # exactly once. Pending is cleared only after COMMIT (or after a *caught*
    # failure, which the caller was told about).

    def _fsync_dir(self):
        if os.name == "nt":
            return  # directories cannot be opened/fsynced on Windows
        fd = os.open(str(self.pending_path.parent), os.O_RDONLY)
        try:
            _fsync(fd)
        finally:
            os.close(fd)

    def _stage_pending(self, seq, previous, row_hash, objection):
        record = {"seq": seq, "previous": previous, "row_hash": row_hash,
                  "fields": self._fields(objection)}
        with open(self._pending_tmp_path, "wb") as handle:
            handle.write(json.dumps(record, sort_keys=True, allow_nan=False).encode("utf-8"))
            handle.flush()
            _fsync(handle.fileno())
        os.replace(self._pending_tmp_path, self.pending_path)
        self._fsync_dir()

    def _clear_pending(self):
        try:
            os.unlink(self.pending_path)
        except FileNotFoundError:
            return
        self._fsync_dir()

    @staticmethod
    def _fields(objection):
        return {**vars(objection), "primary_category": objection.primary_category.name}

    def _read_pending(self):
        """Return the validated pending record, None if absent; ValueError if not trustworthy."""
        try:
            raw = self.pending_path.read_bytes()
        except FileNotFoundError:
            return None
        try:
            data = json.loads(raw.decode("utf-8"))
            if (not isinstance(data, dict)
                    or set(data) != {"seq", "previous", "row_hash", "fields"}
                    or type(data["seq"]) is not int or data["seq"] < 1
                    or type(data["previous"]) is not str or type(data["row_hash"]) is not str
                    or not isinstance(data["fields"], dict)
                    or set(data["fields"]) != {"mission_id", "correlation_id",
                                               "primary_category", "evidence", "raised_at"}):
                raise ValueError
            fields = data["fields"]
            item = Objection(fields["mission_id"], fields["correlation_id"],
                             ObjectionCategory[fields["primary_category"]],
                             fields["evidence"], fields["raised_at"])
        except (ValueError, TypeError, KeyError):
            raise ValueError("pending record malformed") from None
        if data["row_hash"] != _hash(data["previous"], {"seq": data["seq"], **self._fields(item)}):
            raise ValueError("pending record hash mismatch")
        return {"seq": data["seq"], "previous": data["previous"],
                "row_hash": data["row_hash"], "objection": item}

    @staticmethod
    def _classify_pending(pending, rows, checkpoints):
        """Return 'committed' or 'replay'; ValueError for any conflict (never auto-resolved)."""
        seq = pending["seq"]
        by_seq = {row["seq"]: row for row in rows}
        if seq in by_seq:
            if by_seq[seq]["row_hash"] != pending["row_hash"]:
                raise ValueError("pending record conflicts with committed row")
            return "committed"
        tip = rows[-1]["row_hash"] if rows else GENESIS
        last_seq = rows[-1]["seq"] if rows else 0
        if pending["previous"] != tip or seq <= last_seq:
            raise ValueError("pending record does not extend the committed chain")
        if seq == len(checkpoints) + 1:
            return "replay"
        if seq == len(checkpoints) and checkpoints[seq - 1]["row_hash"] == pending["row_hash"]:
            return "replay"
        raise ValueError("pending record conflicts with checkpoint witness")

    def _verified_rows(self, conn, allow_orphan=False):
        rows, checkpoints, _, _ = self._verify_all(conn, allow_orphan, False)
        return rows, checkpoints

    def _verify_all(self, conn, allow_orphan, allow_pending):
        conn.row_factory = sqlite3.Row
        rows = [dict(row) for row in conn.execute("SELECT * FROM objections ORDER BY seq")]
        head = conn.execute("SELECT rows, tip FROM objection_head WHERE id=1").fetchone()
        previous = GENESIS
        for row in rows:
            fields = {key: value for key, value in row.items()
                      if key not in ("prev_hash", "row_hash")}
            if row["prev_hash"] != previous or row["row_hash"] != _hash(previous, fields):
                raise ValueError("row contents altered")
            previous = row["row_hash"]
        if (head is None and rows) or (head is not None and tuple(head) != (len(rows), previous)):
            raise ValueError("watermark mismatch")
        checkpoints = self._read_checkpoints()
        pending = self._read_pending()
        kind = (self._classify_pending(pending, rows, checkpoints)
                if pending is not None else None)
        ignore = pending["seq"] if kind == "replay" else None
        orphans = self._checkpoint_orphans(rows, checkpoints, ignore)
        if orphans and not allow_orphan:
            raise ValueError("uncommitted checkpoint")
        if kind == "replay" and not allow_pending:
            raise ValueError("pending objection awaiting replay")
        return rows, checkpoints, pending, kind

    def _commit_row(self, conn, seq, objection, previous, row_hash, row_count):
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(
                "INSERT INTO objections VALUES (?,?,?,?,?,?,?,?)",
                (seq, objection.mission_id, objection.correlation_id,
                 objection.primary_category.name, objection.evidence,
                 objection.raised_at, previous, row_hash),
            )
            conn.execute(
                "INSERT INTO objection_head VALUES (1,?,?) ON CONFLICT(id) "
                "DO UPDATE SET rows=excluded.rows, tip=excluded.tip",
                (row_count + 1, row_hash),
            )
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise

    def _reconcile(self, conn):
        """Under both locks: finish or clear any pending record exactly once.

        Returns pointer-repair items (mission_id, seq, row_hash): the replayed
        row, if any, then the newest committed row. Integrity conflicts raise
        ValueError and leave every file untouched.
        """
        rows, checkpoints, pending, kind = self._verify_all(conn, True, True)
        replayed = None
        if kind == "committed":
            self._clear_pending()
        elif kind == "replay":
            item = pending["objection"]
            if pending["seq"] == len(checkpoints) + 1:
                self._append_checkpoint(pending["seq"], pending["row_hash"], checkpoints)
            self._commit_row(conn, pending["seq"], item, pending["previous"],
                             pending["row_hash"], len(rows))
            self._clear_pending()  # only after COMMIT
            replayed = (item.mission_id, pending["seq"], pending["row_hash"])
            rows = rows + [{"seq": pending["seq"], "mission_id": item.mission_id,
                            "row_hash": pending["row_hash"]}]
        repair = [replayed] if replayed else []
        if rows and (not replayed or rows[-1]["seq"] != replayed[1]):
            repair.append((rows[-1]["mission_id"], rows[-1]["seq"], rows[-1]["row_hash"]))
        return repair

    def _repair_pointers(self, repair):
        """Best-effort, monotonic CAS repair; never raises, never rewrites history."""
        for mission_id, seq, row_hash in repair:
            try:
                self._publish_current(mission_id, seq, row_hash)
            except Exception:
                logger.debug("objection pointer repair deferred for sequence %d", seq)

    def _append_with_repair(self, objection):
        # Revalidate even a record forged via object.__setattr__ before hashing.
        if type(objection) is not Objection:
            raise TypeError("an Objection record is required")
        objection = Objection(**vars(objection))
        with self._append_lock, self._checkpoint_lock(), closing(self._connect()) as conn:
            repair = self._reconcile(conn)
            rows, checkpoints = self._verified_rows(conn, allow_orphan=True)
            seq = len(checkpoints) + 1
            fields = {"seq": seq, **self._fields(objection)}
            previous = rows[-1]["row_hash"] if rows else GENESIS
            row_hash = _hash(previous, fields)
            had_tip_orphan = len(checkpoints) > (rows[-1]["seq"] if rows else 0)
            try:
                self._stage_pending(seq, previous, row_hash, objection)
                self._append_checkpoint(seq, row_hash, checkpoints)
                self._commit_row(conn, seq, objection, previous, row_hash, len(rows))
            except BaseException:
                # A first caught failure is reported as not recorded: pending is
                # cleared and one legacy orphan is skipped. If a tip orphan already
                # existed, clearing would leave a second one and wedge the log
                # (F-111), so pending is kept and replayed exactly once by the next
                # open or append. Accepted meaning: a call reported as sequence=None
                # may still be recorded later by replay (never duplicated by this
                # module; a caller retry may add a second row with the same
                # correlation_id).
                if not had_tip_orphan:
                    try:
                        self._clear_pending()
                    except OSError:
                        pass
                raise
            try:
                self._clear_pending()  # only after COMMIT
            except OSError:
                # Committed; reconcile treats a committed pending as done.
                logger.debug("objection pending clear deferred for sequence %d", seq)
            return seq, row_hash, repair

    def _append(self, objection):
        seq, row_hash, _ = self._append_with_repair(objection)
        return seq, row_hash

    def _publish_current(self, mission_id, seq, row_hash):
        """Publish monotonically; raise ValueError for an invalid pointer state or sequence."""
        with closing(CampaignStateStore(str(self.state_path))) as store:
            payload = {"seq": seq, "row_hash": row_hash}
            if store.create(mission_id, "objection", payload) is not None:
                return
            for _ in range(32):
                current = store.read(mission_id)
                if current is None or current.state != "objection":
                    raise ValueError("unexpected pointer state")
                current_seq = current.payload.get("seq") if isinstance(current.payload, dict) else None
                if type(current_seq) is not int:
                    raise ValueError("invalid pointer sequence")
                if current_seq >= seq:
                    if current_seq == seq and current.payload != payload:
                        raise ValueError("pointer hash mismatch")
                    return
                if store.transition(mission_id, current.generation, "objection",
                                    "objection", payload) is not None:
                    return
            try:
                logger.error("Objection pointer CAS retries exhausted for sequence %d; "
                             "durable history retained", seq)
            except Exception:
                pass  # A failing log handler must not mask the CAS diagnostic below.
            raise RuntimeError("pointer CAS contention; durable history retained")

    def raise_objection(self, objection: Objection) -> RecordingResult:
        """Commit history, then publish its pointer; contain ordinary failures.

        No caller in an action path is installed by this module. A result is
        only a persistence diagnostic for an independent recording caller.
        """
        seq = None
        try:
            seq, row_hash, repair = self._append_with_repair(objection)
            self._repair_pointers(repair)
            self._publish_current(objection.mission_id, seq, row_hash)
            return RecordingResult(seq, True)
        except Exception as exc:
            return RecordingResult(seq, False, type(exc).__name__)

    @staticmethod
    def _record(row):
        try:
            category = ObjectionCategory[row["primary_category"]]
        except KeyError as exc:
            # A hash-consistent row with an unknown category (coordinated
            # forgery, which hashing alone cannot catch) is reported with the
            # module's documented ValueError, not a raw KeyError.
            raise ValueError("invalid objection category in verified history") from exc
        return Objection(row["mission_id"], row["correlation_id"], category,
                         row["evidence"], row["raised_at"])

    def history(self, *, mission_id=None, correlation_id=None) -> tuple[Objection, ...]:
        """Verified, read-only history; supplied filters intersect. No execution."""
        with self._append_lock, self._checkpoint_lock(), closing(self._connect(True)) as conn:
            rows, _ = self._verified_rows(conn)
            return tuple(self._record(row) for row in rows
                         if (mission_id is None or row["mission_id"] == mission_id)
                         and (correlation_id is None or row["correlation_id"] == correlation_id))

    def current(self, mission_id: str) -> Objection | None:
        """Read through the CAS pointer; raise ValueError for a missing, stale or invalid pointer."""
        with self._append_lock, self._checkpoint_lock(), closing(self._connect(True)) as conn:
            rows, _ = self._verified_rows(conn)
            with closing(CampaignStateStore.open_readonly(str(self.state_path))) as store:
                try:
                    pointer = store.read(mission_id)
                except UnrecoverableCampaignState as exc:
                    raise ValueError("invalid current objection pointer payload") from exc
            matching = [row for row in rows if row["mission_id"] == mission_id]
            if not matching and pointer is None:
                return None
            latest = matching[-1] if matching else None
            # type() check: 1.0 or True would compare equal to seq 1 in the dict
            # comparison; publication accepts only int, so reading does too.
            if (latest is None or pointer is None or pointer.state != "objection"
                    or not isinstance(pointer.payload, dict)
                    or type(pointer.payload.get("seq")) is not int
                    or pointer.payload != {"seq": latest["seq"], "row_hash": latest["row_hash"]}):
                raise ValueError("current objection pointer stale or invalid; inspect history")
            return self._record(latest)

    def verify_chain(self):
        """Operator verification, including the independent checkpoint witness."""
        try:
            with self._append_lock, self._checkpoint_lock(), closing(self._connect(True)) as conn:
                rows, _ = self._verified_rows(conn)
                return {"intact": True, "rows": len(rows),
                        "tip": rows[-1]["row_hash"] if rows else GENESIS}
        except (OSError, ValueError, sqlite3.Error) as exc:
            return {"intact": False, "reason": str(exc)}
