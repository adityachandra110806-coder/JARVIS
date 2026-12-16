"""Proposed independently managed F-108 launcher service.

Run only under a separately configured service manager. This module never
starts itself from the route parent. Windows launch deliberately refuses until
the suspended-CreateProcess/Job adapter has passed its separate gate.
"""
from __future__ import annotations

import os
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

from core import f108_clock
from core.audit_log import ActionStatus, AuditLog
from core.idempotency import IdempotencyLedger, IntentState
from core.mission_runner import step_id_for, step_payload
from core.f108_supervision import _connect, _key_path, verify_result

# TEST-ONLY F-115 fake-clock seam (an f108_clock.FakeClock). Production never
# sets it; with it unset, launch_one reads the real boot-bound clock.
CLOCK = None


def _transition(connection: sqlite3.Connection, attempt_id: str,
                expected: str, replacement: str) -> bool:
    connection.execute("BEGIN IMMEDIATE")
    cursor = connection.execute(
        "UPDATE attempts SET state=? WHERE attempt_id=? AND state=?",
        (replacement, attempt_id, expected))
    connection.execute("COMMIT")
    return cursor.rowcount == 1


def _group_empty(pid: int) -> bool:
    try:
        os.killpg(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    return False


def cancel_unreleased(connection: sqlite3.Connection, attempt_id: str) -> bool:
    """Durably fence a request that has never reached the go marker."""
    connection.execute("BEGIN IMMEDIATE")
    changed = connection.execute(
        "UPDATE attempts SET state='not_dispatched' "
        "WHERE attempt_id=? AND state IN ('requested','launching')",
        (attempt_id,)).rowcount
    connection.execute("COMMIT")
    return changed == 1


def reconcile_restart(connection: sqlite3.Connection) -> None:
    """A restart cannot treat interrupted release as terminal evidence."""
    connection.execute(
        "UPDATE attempts SET state='uncertain' "
        "WHERE state IN ('launching','go')")


def reconcile_terminal(connection: sqlite3.Connection, data_dir: str,
                       attempt_id: str, proc: subprocess.Popen,
                       containment_verifier) -> bool:
    """Promote only after authenticated result, durable gates and containment."""
    row = connection.execute(
        "SELECT state,request_json,request_digest,result_json FROM attempts "
        "WHERE attempt_id=?", (attempt_id,)).fetchone()
    if row is None or row[0] != "go" or row[3] is None:
        return False
    state, request, digest, raw = row
    try:
        record = verify_result(_key_path(data_dir, attempt_id).read_bytes(),
                               raw, attempt_id, digest)
        if record["status"] != "terminal":
            return False
        route = record["result"]["route"]
        payload = json.loads(request)
        step_id = step_id_for(payload["step"], int(payload.get("index", 0)))
        legacy = route.get("status") == "legacy_exception"
        if legacy:
            if route.get("cli_exit") not in (4, 5, 6, 7, 8) or not isinstance(route.get("error"), str):
                return False
        elif (route.get("status") != "dispatched" or route.get("step_id") != step_id
              or not isinstance(route.get("correlation_id"), str)):
            return False
        if proc.poll() != 0 or not _group_empty(proc.pid):
            return False
        if not containment_verifier(proc):
            return False
        if not legacy:
            ledger = IdempotencyLedger(str(Path(data_dir) / "jarvis_intent.db"))
            try:
                intent = ledger.lookup(payload["mission_id"], step_id,
                                       step_payload(payload["step"], step_id))
                if intent is None or intent.state is not IntentState.COMPLETED:
                    return False
            finally:
                ledger.close()
            audit = AuditLog(db_path=str(Path(data_dir) / "jarvis_audit.db"))
            try:
                if not audit.verify_chain()["intact"]:
                    return False
                reconstruction = audit.reconstruct(route["correlation_id"])
                if (reconstruction.status is not ActionStatus.SUCCEEDED
                        or reconstruction.intended != step_payload(payload["step"], step_id)):
                    return False
            finally:
                audit.close()
    except (OSError, ValueError, KeyError, sqlite3.Error, TypeError, OverflowError):
        # JV-BUG-2282: int() of a non-finite index raises OverflowError; the
        # attempt is simply not verified (never promoted).
        return False
    connection.execute("BEGIN IMMEDIATE")
    changed = connection.execute(
        "UPDATE attempts SET state='terminal', containment='verified' "
        "WHERE attempt_id=? AND state='go' AND result_json=?",
        (attempt_id, raw)).rowcount
    connection.execute("COMMIT")
    return changed == 1


def launch_one(connection: sqlite3.Connection, data_dir: str,
               attempt_id: str) -> None:
    with f108_clock.seam(CLOCK):
        _launch_one(connection, data_dir, attempt_id)


def _launch_one(connection: sqlite3.Connection, data_dir: str,
                attempt_id: str) -> None:
    if not _transition(connection, attempt_id, "requested", "launching"):
        return
    row = connection.execute(
        "SELECT request_digest,clock_id,boot_id,time_ns,start_tick,duration_ticks,"
        "deadline_tick,wall_cap FROM attempts WHERE attempt_id=?",
        (attempt_id,)).fetchone()
    if row is None:
        return
    digest, deadline = row[0], tuple(row[1:])
    # F-115: boot-bound check before the nt branch, so a Windows row (unbound
    # boot sentinel) ends uncertain and never reaches not_dispatched or Popen.
    if not f108_clock.open_now(deadline):
        _transition(connection, attempt_id, "launching", "uncertain")
        return
    if os.name == "nt":
        # Popen(CREATE_SUSPENDED) does not expose the retained primary-thread
        # handle needed for a reviewed AssignProcessToJobObject/ResumeThread
        # sequence. No worker is created on this unsupported path.
        _transition(connection, attempt_id, "launching", "not_dispatched")
        return
    try:
        proc = subprocess.Popen(
            [sys.executable, "-m", "core.f108_worker", data_dir, attempt_id],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
    except OSError:
        _transition(connection, attempt_id, "launching", "uncertain")
        return
    # Spawn can block here. The route parent is in another process and can
    # expire independently. A late child remains gated until this transaction.
    connection.execute("BEGIN IMMEDIATE")
    row = connection.execute(
        "SELECT state,clock_id,boot_id,time_ns,start_tick,duration_ticks,"
        "deadline_tick,wall_cap FROM attempts WHERE attempt_id=?",
        (attempt_id,)).fetchone()
    if row != ("launching", *deadline) or not f108_clock.open_now(deadline):
        connection.execute("ROLLBACK")
        os.killpg(proc.pid, 9)
        _transition(connection, attempt_id, "launching", "uncertain")
        return
    connection.execute(
        "UPDATE attempts SET state='go' WHERE attempt_id=? AND state='launching'",
        (attempt_id,))
    connection.execute("COMMIT")
    # min(civil, boot) seconds, floored at 0; a clock error gives 0 (kill path).
    remaining = f108_clock.wait_seconds(deadline)
    try:
        proc.wait(timeout=remaining)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, 9)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
    if not _group_empty(proc.pid):
        try:
            os.killpg(proc.pid, 9)
        except ProcessLookupError:
            pass
    # The direct process ending does not prove that the group is empty.
    stop = time.monotonic() + 5
    while time.monotonic() < stop and not _group_empty(proc.pid):
        time.sleep(0.02)
    group_empty = _group_empty(proc.pid)
    # A target cgroup verifier is required before terminal promotion. The
    # proposed adapter is intentionally absent pending platform evidence.
    contained = lambda _: False
    row = connection.execute(
        "SELECT state,result_json FROM attempts WHERE attempt_id=?",
        (attempt_id,)).fetchone()
    if row is None:
        return
    state, raw = row
    if not group_empty or raw is None or state != "go":
        _transition(connection, attempt_id, state, "uncertain")
        return
    if not reconcile_terminal(connection, data_dir, attempt_id, proc, contained):
        _transition(connection, attempt_id, state, "uncertain")


def serve(data_dir: str) -> None:
    with _connect(data_dir) as connection:
        # A service restart cannot assume a previously released worker has
        # stopped. Preserve evidence and block same-key admission.
        reconcile_restart(connection)
        while True:
            rows = connection.execute(
                "SELECT attempt_id FROM attempts WHERE state='requested' ORDER BY created_wall"
            ).fetchall()
            for (attempt_id,) in rows:
                launch_one(connection, data_dir, attempt_id)
            time.sleep(0.02)


if __name__ == "__main__":
    serve(sys.argv[1])
