"""F-108 proposed route-parent protocol. No process is spawned in this module.

The separately supervised launcher consumes the durable ``requested`` rows.
Until that service is installed, requests expire UNCERTAIN and cannot retry.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any

from core import f108_clock
from core.f108_clock import ClockUnavailable, DeadlineTuple, InvalidDeadline
from core.f108_errors import UncertainDispatch
from core.idempotency import intent_key, payload_hash
from core.mission_runner import step_id_for, step_payload

DB_NAME = "f108_attempts.sqlite3"
DOMAIN = b"JARVIS-F108-RESULT-v1\x00"
MAX_RESULT_BYTES = 1024 * 1024
POLL_SECONDS = 0.02
CLEANUP_GRACE_SECONDS = 5.0
ROUTE_OVERHEAD_SECONDS = 30.0
STORE_VERSION = 2
LEGACY_COLUMNS = ("intent_key", "attempt_id", "request_digest", "request_json", "state",
                  "created_wall", "deadline_wall", "result_json", "containment")
# Static statements only: the seven F-115 columns, nullable on a migrated store.
_V2_ADD_COLUMNS = (
    "ALTER TABLE attempts ADD COLUMN clock_id TEXT",
    "ALTER TABLE attempts ADD COLUMN boot_id TEXT",
    "ALTER TABLE attempts ADD COLUMN time_ns TEXT",
    "ALTER TABLE attempts ADD COLUMN start_tick INTEGER",
    "ALTER TABLE attempts ADD COLUMN duration_ticks INTEGER",
    "ALTER TABLE attempts ADD COLUMN deadline_tick INTEGER",
    "ALTER TABLE attempts ADD COLUMN wall_cap REAL",
)


class StoreVersionError(Exception):
    """The attempt store is not the F-115 v2 schema; admission refuses."""


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def _lp(value: bytes) -> bytes:
    if len(value) >= 2**64:
        raise ValueError("MAC field too large")
    return len(value).to_bytes(8, "big") + value


def result_mac(key: bytes, attempt_id: str, status: str, result: Any) -> str:
    if status not in ("terminal", "uncertain"):
        raise ValueError("invalid worker status")
    message = (DOMAIN + _lp(attempt_id.encode("utf-8"))
               + _lp(status.encode("utf-8")) + _lp(canonical(result)))
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def verify_result(key: bytes, raw: bytes, attempt_id: str,
                  request_digest: str) -> dict[str, Any]:
    if len(raw) > MAX_RESULT_BYTES:
        raise ValueError("oversized result")

    def no_duplicates(pairs):
        result = {}
        for name, value in pairs:
            if name in result:
                raise ValueError("duplicate JSON key")
            result[name] = value
        return result

    record = json.loads(raw.decode("utf-8"), object_pairs_hook=no_duplicates,
                        parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite")))
    if not isinstance(record, dict) or set(record) != {
        "attempt_id", "status", "result", "mac"
    }:
        raise ValueError("invalid result fields")
    if record["attempt_id"] != attempt_id or record["status"] not in ("terminal", "uncertain"):
        raise ValueError("result identity or status mismatch")
    result = record["result"]
    if not isinstance(result, dict) or result.get("request_digest") != request_digest:
        raise ValueError("request digest mismatch")
    if record["status"] == "terminal" and not isinstance(result.get("route"), dict):
        raise ValueError("terminal result missing route")
    if record["status"] == "uncertain" and not isinstance(result.get("reason"), str):
        raise ValueError("uncertain result missing reason")
    expected = result_mac(key, attempt_id, record["status"], result)
    if not isinstance(record["mac"], str) or not hmac.compare_digest(expected, record["mac"]):
        raise ValueError("result MAC mismatch")
    return record


def _connect(data_dir: str) -> sqlite3.Connection:
    path = Path(data_dir) / DB_NAME
    # mode=rw cannot create a store as an accidental route-side migration.
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True,
                                 timeout=0.25, isolation_level=None)
    connection.execute("PRAGMA busy_timeout=250")
    connection.execute("PRAGMA synchronous=FULL")
    return connection


def initialize_store(data_dir: str) -> None:
    """Separate, operator-gated migration operation; never called by route."""
    path = Path(data_dir) / DB_NAME
    if path.exists():
        raise FileExistsError(path)
    connection = sqlite3.connect(path, isolation_level=None)
    connection.execute("PRAGMA synchronous=FULL")
    connection.execute("""CREATE TABLE IF NOT EXISTS attempts (
        intent_key TEXT PRIMARY KEY, attempt_id TEXT UNIQUE NOT NULL,
        request_digest TEXT NOT NULL, request_json BLOB NOT NULL,
        state TEXT NOT NULL, created_wall REAL NOT NULL, deadline_wall REAL NOT NULL,
        result_json BLOB, containment TEXT NOT NULL DEFAULT 'unverified',
        clock_id TEXT NOT NULL, boot_id TEXT NOT NULL, time_ns TEXT NOT NULL,
        start_tick INTEGER NOT NULL CHECK(typeof(start_tick)='integer'),
        duration_ticks INTEGER NOT NULL CHECK(typeof(duration_ticks)='integer'),
        deadline_tick INTEGER NOT NULL CHECK(typeof(deadline_tick)='integer'),
        wall_cap REAL NOT NULL)""")
    connection.execute("PRAGMA user_version=2")
    connection.close()


def migrate_store_v2(data_dir: str) -> None:
    """Separate, operator-gated F-115 migration; never called by route or launcher.

    Precondition (runbook, not detectable here): the launcher service is
    stopped and no route parent is running. One BEGIN EXCLUSIVE transaction:
    refuse unless version 0 with exactly the legacy columns; add the seven
    nullable clock columns; end every active row ``uncertain``; set
    ``user_version=2``. Legacy rows never receive clock fields.
    """
    connection = _connect(data_dir)
    try:
        connection.execute("BEGIN EXCLUSIVE")
        try:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            columns = tuple(row[1] for row in
                            connection.execute("PRAGMA table_info(attempts)").fetchall())
            if version != 0 or columns != LEGACY_COLUMNS:
                raise StoreVersionError("attempt store is not the legacy v0 schema")
            for statement in _V2_ADD_COLUMNS:
                connection.execute(statement)
            connection.execute("UPDATE attempts SET state='uncertain' "
                               "WHERE state IN ('requested','launching','go')")
            connection.execute("PRAGMA user_version=2")
            connection.execute("COMMIT")
        except BaseException:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
    finally:
        connection.close()


def _key_path(data_dir: str, attempt_id: str) -> Path:
    return Path(data_dir) / "f108_secrets" / (attempt_id + ".key")


def admit(connection: sqlite3.Connection, data_dir: str, payload: dict,
          deadline: DeadlineTuple) -> tuple[str, str, bool]:
    # Typed refusals before any secret is created.
    f108_clock.validate_deadline(deadline)
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version != STORE_VERSION:
        raise StoreVersionError(f"attempt store version {version!r} is not {STORE_VERSION}")
    try:
        index = int(payload.get("index", 0))
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("invalid step index") from exc   # JV-BUG-2282
    step_id = step_id_for(payload["step"], index)
    key = intent_key(payload["mission_id"], step_id,
                     payload_hash(step_payload(payload["step"], step_id)))
    request = canonical(payload)
    digest = hashlib.sha256(request).hexdigest()
    attempt_id = secrets.token_hex(16)
    secret = secrets.token_bytes(32)
    secret_dir = Path(data_dir) / "f108_secrets"
    secret_dir.mkdir(mode=0o700, exist_ok=True)
    secret_path = _key_path(data_dir, attempt_id)
    fd = os.open(secret_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(secret)
            stream.flush()
            os.fsync(stream.fileno())
        connection.execute("BEGIN IMMEDIATE")
        existing = connection.execute(
            "SELECT attempt_id FROM attempts WHERE intent_key=?", (key,)
        ).fetchone()
        if existing:
            connection.execute("ROLLBACK")
            secret_path.unlink()
            return existing[0], digest, False
        # deadline_wall is the 0.0 sentinel: every pre-F-115 reader refuses it.
        connection.execute("""INSERT INTO attempts
            (intent_key,attempt_id,request_digest,request_json,state,created_wall,deadline_wall,
             clock_id,boot_id,time_ns,start_tick,duration_ticks,deadline_tick,wall_cap)
            VALUES (?,?,?,?,'requested',?,0.0,?,?,?,?,?,?,?)""",
            (key, attempt_id, digest, request, time.time(), *deadline.as_row()))
        connection.execute("COMMIT")
        return attempt_id, digest, True
    except BaseException:
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        # Keep the secret if publication is ambiguous; an orphan secret is
        # safer than assuming an attempt did not publish.
        raise


def uncertain(attempt_id: str, reason: str, deadline_s: float,
              started: float, containment: str = "unverified") -> dict:
    return {"status": "uncertain", "attempt_id": attempt_id,
            "dispatched": "unknown", "reason": reason,
            "deadline_s": deadline_s, "elapsed_s": time.monotonic() - started,
            "containment": containment}


def assert_release() -> None:
    """Worker fence checked again at the dispatch boundary."""
    attempt_id = os.environ.get("JARVIS_F108_ATTEMPT")
    if not attempt_id:
        # JV-MNT-856: an F-108 worker with no (or an empty) attempt ID has no
        # release fence to check, so it must not be released.
        if os.environ.get("JARVIS_F108_WORKER") == "1":
            raise UncertainDispatch("F-108 release fence closed: worker has no attempt ID")
        return
    data_dir = os.environ["JARVIS_F108_DATA"]
    with _connect(data_dir) as connection:
        row = connection.execute(
            "SELECT state,request_digest,clock_id,boot_id,time_ns,start_tick,"
            "duration_ticks,deadline_tick,wall_cap FROM attempts WHERE attempt_id=?",
            (attempt_id,)).fetchone()
    if (row is None or row[0] != "go" or row[1] != os.environ.get("JARVIS_F108_DIGEST")
            or not f108_clock.open_now(row[2:])):
        raise UncertainDispatch("F-108 release fence closed")


def supervise(payload: dict, rt: Any = None) -> dict:
    """Wait only on bounded local DB operations and the parent monotonic clock.

    The installed launcher is independently supervised. No launcher RPC or
    process creation is performed here. An unresponsive local store or parent
    scheduler voids the in-host response bound.
    """
    try:
        # F-115: boot-bound start sample, before started and before Runtime().
        start_sample = f108_clock.sample()
    except ClockUnavailable:
        return {"status": "refused", "dispatched": False,
                "reason": "deadline clock unavailable"}
    started = time.monotonic()
    config = payload.get("dispatcher") or {}
    try:
        dispatcher_s = float(config.get("timeout_seconds", 600.0))
        if not 0 < dispatcher_s < 86400:
            raise ValueError("invalid dispatcher timeout")
    except (TypeError, ValueError, OverflowError):
        # JV-BUG-2282: float() of a huge integer raises OverflowError.
        return {"status": "refused", "dispatched": False,
                "reason": "invalid dispatcher timeout"}
    try:
        # JV-BUG-2282: the same structured refusal, before admission, for
        # the index conversions done later by admit() and the route worker
        # (null -> TypeError, NaN -> ValueError, Infinity -> OverflowError).
        index = int(payload.get("index", 0))
        int(payload.get("total_steps", index + 1))
    except (TypeError, ValueError, OverflowError):
        return {"status": "refused", "dispatched": False,
                "reason": "invalid step index"}
    deadline_s = ROUTE_OVERHEAD_SECONDS + dispatcher_s + CLEANUP_GRACE_SECONDS
    deadline = started + deadline_s
    if rt is None:
        from core.bootstrap import AuditConfigurationError, Runtime
        try:
            rt = Runtime()
        except AuditConfigurationError as exc:
            # F-109: refused before any Runtime resource, preflight,
            # validation or attempt-store access.
            return {"preflight": {"go": False, "code": exc.code,
                                  "blockers": [exc.message]},
                    "dispatched": False}
    preflight = rt.preflight()
    if not preflight["go"]:
        return {"preflight": preflight, "dispatched": False}
    from core.route_entrypoint import (
        PayloadExecutableConfigError, _is_service_step, _validate_executable_payload,
        codex_disabled,
    )
    try:
        _validate_executable_payload(payload)
    except PayloadExecutableConfigError as exc:
        return {"status": "refused", "dispatched": False, "cli_exit": 3,
                "error": {"code": exc.code, "fields": exc.fields}}
    # F-093 R1 (CONTRACT-B6-R1 5.2, WP-C): F-108 stores are not reachable
    # through the state writer, so R1 refuses before any F-108 store opens
    # (Decision 42 freeze). Order: R1 first, then Codex-disabled.
    from core.route_entrypoint import r1_mode
    if r1_mode(rt):
        return {"status": "refused", "dispatched": False,
                "code": "F108_NOT_AVAILABLE_IN_R1", "refused": "F108_NOT_AVAILABLE_IN_R1",
                "reason": "F-108 supervision is not available in R1 mode",
                "preflight": preflight}
    # Owner Decision 49: Codex-disabled mode refuses a non-service step here,
    # after the F-105 check and before any F-108 store is opened.
    if codex_disabled(rt) and not _is_service_step(payload.get("step")):
        return {"status": "refused", "dispatched": False,
                "code": "F108_CODEX_DISABLED", "refused": "CODEX_DISABLED",
                "reason": "Codex dispatch is disabled on this host (Decision 49)",
                "preflight": preflight}
    attempt_id = "unallocated"
    try:
        with _connect(rt.data) as connection:
            deadline_tuple = f108_clock.make_deadline(
                start_sample, deadline_s,
                time.time() + max(0.0, deadline - time.monotonic()))
            admitted = admit(connection, rt.data, payload, deadline_tuple)
            attempt_id, digest, fresh = admitted
            if not fresh:
                return {"status": "escalated", "dispatched": False,
                        "attempt_id": attempt_id,
                        "reason": "prior F-108 attempt requires independent reconciliation"}
            while (time.monotonic() < deadline
                   and f108_clock.parent_boot_open(deadline_tuple)):
                row = connection.execute(
                    "SELECT state,result_json,containment FROM attempts WHERE attempt_id=?",
                    (attempt_id,)).fetchone()
                if row is None:
                    raise ValueError("attempt row disappeared")
                state, raw, containment = row
                if state == "uncertain":
                    return uncertain(attempt_id, "worker or launcher reported uncertainty",
                                     deadline_s, started, containment)
                if state == "terminal" and raw is not None and containment == "verified":
                    record = verify_result(_key_path(rt.data, attempt_id).read_bytes(),
                                           raw, attempt_id, digest)
                    if record["status"] == "terminal":
                        result = record["result"]["route"]
                        result["attempt_id"] = attempt_id
                        return result
                if state == "not_dispatched":
                    return {"status": "refused", "dispatched": False,
                            "attempt_id": attempt_id, "reason": "release was fenced"}
                time.sleep(min(POLL_SECONDS, max(0.0, deadline - time.monotonic())))
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("""UPDATE attempts SET state='uncertain'
                WHERE attempt_id=? AND state NOT IN ('terminal','not_dispatched')""",
                (attempt_id,))
            connection.execute("COMMIT")
            return uncertain(attempt_id, "route deadline elapsed", deadline_s, started)
    except (InvalidDeadline, StoreVersionError) as exc:
        # Raised before any secret or row is created.
        return {"status": "refused", "dispatched": False,
                "reason": f"F-115 admission refused: {type(exc).__name__}"}
    except (OSError, sqlite3.Error, ValueError, KeyError) as exc:
        return uncertain(attempt_id, f"attempt evidence unavailable: {type(exc).__name__}",
                         deadline_s, started)
