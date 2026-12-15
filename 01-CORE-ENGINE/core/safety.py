"""Fail-closed CP-07/08 admission and a one-way, independently durable trip.

F-146: the protected HALT reads "absent" only when its pinned anchor is an
existing, verified directory and the entry itself is truly absent. A missing
or mistyped anchor directory, an anchor that is not a directory, and a
dangling (or any) HALT symlink all fail closed, and enforcement_report()
never reports ENFORCED for a relative halt path or a missing halt directory.
"""

from __future__ import annotations

import logging
import os
import platform
import sqlite3
import stat
import sys
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from enum import Enum
from threading import RLock
from typing import List
from uuid import uuid4

from core import safety_binding as binding

DEFAULT_HALT_FILE = str(binding.ANCHOR / binding.HALT)

STATE_SCHEMA = """CREATE TABLE safety_state (
    key TEXT PRIMARY KEY NOT NULL,
    value TEXT NOT NULL CHECK (value IN ('ARMED','TRIPPED')),
    updated_at REAL NOT NULL,
    updated_by TEXT NOT NULL
)"""
LEGACY_STATE_SCHEMA = """CREATE TABLE safety_state (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at REAL NOT NULL,
    updated_by TEXT NOT NULL
)"""
ENROLLMENT_SCHEMA = """CREATE TABLE safety_enrollment (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    protocol_version INTEGER NOT NULL CHECK (protocol_version = 1),
    installation_id TEXT NOT NULL CHECK (length(installation_id) = 32
        AND installation_id NOT GLOB '*[^0-9a-f]*'),
    epoch INTEGER NOT NULL CHECK (epoch > 0),
    phase TEXT NOT NULL CHECK (phase IN ('PENDING','ACTIVE'))
)"""

KEY_KILL_SWITCH = "KILL_SWITCH"
ARMED = "ARMED"
TRIPPED = "TRIPPED"
_LOG = logging.getLogger(__name__)
_SQLITE_LOCK = RLock()
_LATCH_LOCK = RLock()
_LATCH_REASON = None


class SystemHalted(RuntimeError):
    """Raised at every gate when the system is halted."""


class HaltSource(str, Enum):
    HALT_FILE = "halt_file"
    DATABASE = "database"
    WITNESS = "witness"
    PROCESS_LATCH = "process_latch"
    FAIL_CLOSED = "fail_closed"


@dataclass(frozen=True)
class SafetyStatus:
    halted: bool
    sources: List[HaltSource]
    detail: str

    @property
    def running(self) -> bool:
        return not self.halted


@dataclass(frozen=True)
class SinkResult:
    outcome: str
    stage: str
    epoch: int | None
    error: str | None = None


@dataclass(frozen=True)
class TripResult:
    code: str
    correlation_id: str
    installation_id: str | None
    witness: SinkResult
    database: SinkResult

    @property
    def restart_refusal_confirmed(self) -> bool:
        return any(sink.outcome == "CONFIRMED" for sink in (self.witness, self.database))


class TripPersistenceError(RuntimeError):
    """The switch latched but one or both durable writes were unconfirmed."""

    def __init__(self, result: TripResult):
        super().__init__(f"{result.code} ({result.correlation_id})")
        self.result = result


def process_latch(reason):
    """Set the process-wide halt latch (set-once, never cleared).

    Shared by KillSwitch and any other in-process safety reader. A missing or
    empty reason still latches, with a fixed reason.
    """
    global _LATCH_REASON
    if type(reason) is not str or not reason:
        reason = "process latch requested without a reason"
    with _LATCH_LOCK:
        if _LATCH_REASON is None:
            _LATCH_REASON = reason


def process_latch_reason():
    """The process latch reason, or None while the latch is unset."""
    with _LATCH_LOCK:
        return _LATCH_REASON


def _snapshot(conn, current):
    schema = conn.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name"
    ).fetchall()
    fixed = [
        ("index", "sqlite_autoindex_safety_state_1", "safety_state", None),
        ("table", "safety_enrollment", "safety_enrollment", ENROLLMENT_SCHEMA),
    ]
    if (len(schema) != 3 or schema[:2] != fixed
            or schema[2][:3] != ("table", "safety_state", "safety_state")
            or schema[2][3] not in (STATE_SCHEMA, LEGACY_STATE_SCHEMA)
            or conn.execute("PRAGMA user_version").fetchall() != [(1,)]):
        raise binding.BindingError("unexpected safety schema or version")
    enrollment = conn.execute(
        "SELECT singleton, protocol_version, installation_id, epoch, phase "
        "FROM safety_enrollment"
    ).fetchall()
    state = conn.execute("SELECT key, value, updated_at, updated_by FROM safety_state").fetchall()
    if len(enrollment) != 1 or len(state) != 1:
        raise binding.BindingError("safety tables must each contain exactly one row")
    singleton, protocol, installation_id, epoch, phase = enrollment[0]
    key, value, updated_at, updated_by = state[0]
    if (type(singleton) is not int or singleton != 1 or type(protocol) is not int
            or protocol != 1 or installation_id != current.installation_id
            or type(epoch) is not int or not 0 < epoch <= binding.MAX_EPOCH
            or phase not in ("PENDING", "ACTIVE") or key != KEY_KILL_SWITCH
            or value not in (ARMED, TRIPPED) or type(updated_at) is not float
            or type(updated_by) is not str):
        raise binding.BindingError("invalid safety enrollment or switch row")
    return epoch, phase, value


def _open_db(current, directory, *, write=False):
    info, sidecars = current.db_inventory(directory)
    if not write and "-wal" in sidecars and "-shm" not in sidecars:
        raise binding.BindingError("WAL snapshot requires its existing SHM")
    # Immutable is safe only for a snapshot with no sidecars and a stable
    # main file. In WAL mode an ordinary read-only open can create sidecars.
    mode = "rw" if write else "ro" if sidecars else "ro&immutable=1"
    descriptors_before = _sqlite_descriptor_identities()
    conn = sqlite3.connect(f"{current.db.as_uri()}?mode={mode}", uri=True,
                           timeout=2, isolation_level=None)
    try:
        _verify_open(current, directory, info, {}, descriptors_before)
        conn.execute("PRAGMA trusted_schema=OFF")
        if write:
            if conn.execute("PRAGMA journal_mode").fetchone() != ("wal",):
                raise binding.BindingError("expected WAL mode for safety writes")
            conn.execute("PRAGMA synchronous=FULL")
        else:
            conn.execute("PRAGMA query_only=ON")
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        return conn, info, sidecars, descriptors_before
    except BaseException:
        conn.close()
        raise


def _verify_open(current, directory, previous, sidecars, descriptors_before):
    directory.verify()
    now = directory.stat(current.db.name)
    if (binding.identity(now) != binding.identity(previous) or now.st_nlink != 1
            or now.st_mode != previous.st_mode or now.st_uid != previous.st_uid
            or now.st_gid != previous.st_gid):
        raise binding.BindingError("safety DB replaced at SQLite open boundary")
    for suffix, expected in sidecars.items():
        observed = directory.stat(current.db.name + suffix)
        if binding.identity(observed) != expected or observed.st_nlink != 1:
            raise binding.BindingError("SQLite sidecar replaced at open boundary")
        verify_sqlite_descriptor(directory, observed, descriptors_before)
    verify_sqlite_descriptor(directory, previous, descriptors_before)


def _sqlite_descriptor_identities():
    descriptors = {}
    for name in os.listdir("/proc/self/fd"):
        try:
            descriptors[int(name)] = binding.identity(os.stat(f"/proc/self/fd/{name}"))
        except FileNotFoundError:
            continue
    return descriptors


def verify_sqlite_descriptor(directory, expected, descriptors_before):
    """Require matching Linux descriptor evidence newly observed after the open."""
    expected_identity = binding.identity(expected)
    for fd, observed in _sqlite_descriptor_identities().items():
        if observed != expected_identity or descriptors_before.get(fd) == observed:
            continue
        try:
            if (binding.mount_id(fd) == directory.mount
                    and binding.identity(os.stat(f"/proc/self/fd/{fd}")) == observed):
                return
        except FileNotFoundError:
            continue
    raise binding.BindingError("no newly observed matching SQLite file descriptor")


def _read_db(current):
    # Linux POSIX record locks are process-wide. This also serializes the
    # inventory descriptors against SQLite connections in other instances.
    with _SQLITE_LOCK:
        return _read_db_locked(current)


def _read_db_locked(current):
    with current.store() as directory:
        conn, previous, sidecars, descriptors_before = _open_db(current, directory)
        try:
            snapshot = _snapshot(conn, current)
            _verify_open(current, directory, previous, sidecars, descriptors_before)
            if not sidecars:
                now = directory.stat(current.db.name)
                if (now.st_size, now.st_mtime_ns) != (previous.st_size, previous.st_mtime_ns):
                    raise binding.BindingError("immutable snapshot changed during read")
        finally:
            conn.close()
        after, observed = current.db_inventory(directory)
        if binding.identity(after) != binding.identity(previous) or sidecars != observed:
            raise binding.BindingError("DB or sidecars changed during read")
        if not sidecars and (after.st_size, after.st_mtime_ns) != (
                previous.st_size, previous.st_mtime_ns):
            raise binding.BindingError("immutable snapshot changed before read-back")
        return snapshot


def _trip_database(current, by):
    with _SQLITE_LOCK:
        return _trip_database_locked(current, by)


def _trip_database_locked(current, by):
    stage, epoch, committing = "open", None, False
    try:
        with current.store() as directory:
            conn, previous, sidecars, descriptors_before = _open_db(current, directory, write=True)
            try:
                stage = "validate"
                epoch, phase, _ = _snapshot(conn, current)
                if phase != "ACTIVE":
                    raise binding.BindingError("safety enrollment is pending")
                # BEGIN IMMEDIATE can create WAL and SHM. Validate them without
                # opening extra descriptors, which could release SQLite locks.
                sidecars = _trip_sidecars(current, directory, sidecars)
                _verify_open(current, directory, previous, sidecars, descriptors_before)
                stage = "update"
                cursor = conn.execute(
                    "UPDATE safety_state SET value=?, updated_at=?, updated_by=? WHERE key=?",
                    (TRIPPED, time.time(), by, KEY_KILL_SWITCH),
                )
                if cursor.rowcount != 1:
                    raise binding.BindingError("trip did not update exactly one row")
                _verify_open(current, directory, previous, sidecars, descriptors_before)
                stage, committing = "commit", True
                conn.execute("COMMIT")
                stage = "close"
            finally:
                conn.close()
            stage = "read_back"
            if _read_db(current) != (epoch, "ACTIVE", TRIPPED):
                raise binding.BindingError("database trip read-back disagrees")
        return SinkResult("CONFIRMED", "read_back", epoch)
    except Exception as exc:
        return SinkResult("UNCERTAIN" if committing else "FAILED", stage, epoch,
                          type(exc).__name__)


def _trip_sidecars(current, directory, previous):
    observed = {}
    for suffix in ("-wal", "-shm"):
        name = current.db.name + suffix
        info = directory.stat(name)
        directory.check_file(info, name, (current.uid, current.gid, 0o660))
        observed[suffix] = binding.identity(info)
        if suffix in previous and observed[suffix] != previous[suffix]:
            raise binding.BindingError("SQLite sidecar replaced during trip")
    try:
        directory.stat(current.db.name + "-journal")
    except FileNotFoundError:
        return observed
    raise binding.BindingError("unexpected rollback journal during WAL trip")


def _trip_witness(current):
    stage, epoch = "read", None
    try:
        with current.store() as directory:
            record = current.read_witness(directory)
            epoch = record["epoch"]

            def before_replace():
                nonlocal stage
                latest = current.read_witness(directory)
                if latest["epoch"] != epoch:
                    raise binding.BindingError("witness epoch changed before trip")
                stage = "replace_sync_read_back"

            stage = "prepare"
            directory.publish(current.witness.name, binding.canonical({**record, "state": TRIPPED}),
                              uid=current.uid, gid=current.gid, mode=0o640,
                              before_replace=before_replace)
        return SinkResult("CONFIRMED", "read_back", epoch)
    except Exception as exc:
        outcome = "UNCERTAIN" if stage == "replace_sync_read_back" else "FAILED"
        return SinkResult(outcome, stage, epoch, type(exc).__name__)


class KillSwitch:
    def __init__(self, db_path=None, halt_file=None, *, _defer_status=False):
        self._db_override = db_path
        self._halt_override = halt_file
        self.db_path = db_path
        self.halt_file = halt_file or DEFAULT_HALT_FILE
        self._lock = _LATCH_LOCK
        self.bound_paths = None
        self._binding_error = None
        try:
            self.bound_paths = binding.load_binding()
            self.db_path = str(self.bound_paths.db)
            self.halt_file = str(self.bound_paths.halt)
            self._check_overrides(self.bound_paths)
        except Exception as exc:
            self._binding_error = str(exc)
            self._latch(f"safety binding unavailable: {exc}")
        if not _defer_status:
            self.status()

    def _check_overrides(self, current):
        for name, supplied, path in (
            ("JARVIS_SAFETY_DB", self._db_override, current.db),
            ("JARVIS_HALT_FILE", self._halt_override, current.halt),
        ):
            if supplied is not None and os.fspath(supplied) != str(path):
                raise binding.BindingError(f"{name} differs from the fixed manifest")

    def _current_binding(self):
        if self._binding_error is not None or self.bound_paths is None:
            raise binding.BindingError(self._binding_error or "fixed anchor unavailable")
        current = binding.load_binding()
        self._check_overrides(current)
        if current != self.bound_paths:
            raise binding.BindingError("fixed manifest changed in this process")
        return current

    def status(self) -> SafetyStatus:
        with self._lock:
            sources: List[HaltSource] = []
            details: List[str] = []

            def add(source, detail):
                if source not in sources:
                    sources.append(source)
                details.append(detail)

            if _LATCH_REASON is not None:
                add(HaltSource.PROCESS_LATCH, _LATCH_REASON)
            db_snapshot = witness = None
            try:
                current = self._current_binding()
                current.require_daemon()
            except Exception as exc:
                add(HaltSource.FAIL_CLOSED, f"safety binding unavailable: {exc}")
            else:
                try:
                    db_snapshot = _read_db(current)
                    if db_snapshot[2] == TRIPPED:
                        add(HaltSource.DATABASE, "safety_state.KILL_SWITCH = TRIPPED")
                    if db_snapshot[1] != "ACTIVE":
                        add(HaltSource.FAIL_CLOSED, "safety enrollment is pending")
                except Exception as exc:
                    add(HaltSource.FAIL_CLOSED, f"safety DB unavailable: {exc}")
                try:
                    with current.store() as directory:
                        witness = current.read_witness(directory)
                    if witness["state"] == TRIPPED:
                        add(HaltSource.WITNESS, "safety witness is TRIPPED")
                except Exception as exc:
                    add(HaltSource.FAIL_CLOSED, f"safety witness unavailable: {exc}")
                if db_snapshot and witness and db_snapshot[0] != witness["epoch"]:
                    add(HaltSource.FAIL_CLOSED, "DB and witness epochs differ")
            # Check HALT independently of the manifest, after the writable
            # stores and immediately before admitting work.
            try:
                with binding.pin_directory(binding.ANCHOR) as directory:
                    if binding.verified_flag(directory, binding.HALT):
                        add(HaltSource.HALT_FILE, f"halt file present: {binding.ANCHOR / binding.HALT}")
                if db_snapshot and witness:
                    self._current_binding()
            except Exception as exc:
                add(HaltSource.FAIL_CLOSED, f"cannot verify protected HALT: {exc}")
            if sources:
                self._latch("; ".join(details))
                return SafetyStatus(True, sources, "; ".join(details))
            return SafetyStatus(False, [], "armed")

    def _latch(self, reason):
        process_latch(reason)

    def assert_running(self, context: str = "") -> None:
        """Call at the top of the initiative loop and before every task dispatch."""
        st = self.status()
        if st.halted:
            where = f" [{context}]" if context else ""
            raise SystemHalted(f"JARVIS is halted{where}: {st.detail}")

    def permits_new_work(self) -> bool:
        return self.status().running

    def trip(self, reason: str, by: str = "operator") -> TripResult:
        """Latch first and attempt both sinks. Only two confirmations return."""
        with self._lock:
            self._latch(reason or "trip requested")
            current = None
            try:
                current = self._current_binding()
                current.require_daemon()
            except Exception as exc:
                witness = database = SinkResult("FAILED", "binding", None, type(exc).__name__)
            else:
                witness = _trip_witness(current)
                database = _trip_database(current, by)
            count = sum(sink.outcome == "CONFIRMED" for sink in (witness, database))
            code = ("NO_DURABLE_HALT_CONFIRMED", "HALT_PERSIST_DEGRADED", "TRIPPED")[count]
            result = TripResult(code, uuid4().hex, current.installation_id if current else None,
                                witness, database)
            if count != 2:
                self._report_trip_failure(current, result)
                raise TripPersistenceError(result)
            return result

    def _report_trip_failure(self, current, result):
        try:
            try:
                halt = current is not None and current.halt_present()
            except Exception:
                halt = False
            caller = sys._getframe(2).f_code
            _LOG.critical(result.code, extra={"safety_trip": {
                **asdict(result), "time": datetime.now(timezone.utc).isoformat(),
                "host": platform.node(), "pid": os.getpid(), "latched": True,
                "call_site": (os.path.basename(caller.co_filename), caller.co_name),
                "manifest_sha256": current.digest if current else None,
                "protected_halt_present": halt,
            }})
        except Exception:
            # Diagnostics cannot replace or suppress the persistence result.
            pass

    def binding_report(self) -> dict:
        try:
            current = self._current_binding()
            current.require_daemon()
            with current.store():
                pass
            with current.anchor() as directory:
                blocked = binding.verified_flag(directory, "RESTART_BLOCK")
        except Exception as exc:
            return {"verified": False, "detail": str(exc), "restart_block": "UNKNOWN",
                    "service_enforcement": "UNVERIFIED"}
        return {"verified": True, "manifest_sha256": current.digest,
                "restart_block": "PRESENT" if blocked else "ABSENT",
                "service_enforcement": "UNVERIFIED"}

    def enforcement_report(self) -> dict:
        enforced = False
        halt_dir_writable = None
        try:
            current = self._current_binding()
            current.require_daemon()
            current.halt_present()
            halt_dir_writable = binding.writable(current.halt.parent)
            enforced = not halt_dir_writable
        except Exception:
            pass
        # F-146: ENFORCED also requires an absolute halt path whose parent is
        # an existing directory. A failed check can only lower the verdict.
        try:
            halt_path_absolute = os.path.isabs(self.halt_file)
            halt_dir = os.path.dirname(self.halt_file) or os.curdir
        except Exception:  # noqa: BLE001 - unusable path -> not enforced
            halt_path_absolute, halt_dir = False, None
        try:
            halt_dir_exists = stat.S_ISDIR(os.stat(halt_dir).st_mode)
        except Exception:  # noqa: BLE001 - cannot establish -> not enforced
            halt_dir_exists = False
        enforced = enforced and halt_path_absolute and halt_dir_exists
        try:
            os.stat(self.db_path)
            db_writable = binding.writable(self.db_path)
        except (OSError, TypeError):
            db_writable = True
        if enforced:
            verdict = "ENFORCED: protected HALT passed local identity and writability checks"
        elif not halt_path_absolute:
            verdict = (
                f"ADVISORY ONLY: halt path not absolute: {self.halt_file}. "
                "The kill switch is not enforced. Configure an absolute halt "
                "path in a root-owned directory before running autonomously."
            )
        elif not halt_dir_exists:
            verdict = (
                "ADVISORY ONLY: halt directory does not exist or is not a "
                f"directory: {halt_dir}. The kill switch is not enforced. "
                "Create the root-owned halt directory before running "
                "autonomously."
            )
        elif halt_dir_writable:
            verdict = (
                "ADVISORY ONLY: this process can modify its own halt file. "
                "The kill switch is not enforced. Move the halt file to a "
                "root-owned directory before running autonomously."
            )
        else:
            verdict = "ADVISORY ONLY: protected HALT enforcement is unverified"
        return {
            "halt_file": self.halt_file,
            "halt_dir_exists": halt_dir_exists,
            "halt_dir_writable_by_this_process": not enforced,
            "safety_db_writable_by_this_process": db_writable,
            "os_enforced": enforced,
            "verdict": verdict,
        }


def abort_or_finish(task_is_side_effect_free: bool, mid_side_effect: bool) -> str:
    """Resolve whether a halted switch should interrupt an in-flight task."""
    if task_is_side_effect_free:
        return "abort"
    if mid_side_effect:
        return "finish_then_halt"
    return "abort"
