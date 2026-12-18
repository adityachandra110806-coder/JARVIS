"""Per-attempt F-108 worker. Release is fenced by the durable go state."""
from __future__ import annotations

import json
import hashlib
import os
import sqlite3
import sys
import time
from core import f108_clock
from core.f108_supervision import _connect, _key_path, canonical, result_mac
from core.f108_errors import UncertainDispatch
from core.identity import InvalidId
from core.safety import SystemHalted
from infrastructure.persistent_guards import ClaimReconciled
from core.persistent_recovery_authorizer import (
    RecordRecoveryRetryExhausted, RecoveryAuthorizerUnavailable,
)


def legacy_cli_exception(exc: BaseException) -> dict | None:
    """Keep the existing entrypoint meanings through the result handoff."""
    if isinstance(exc, SystemHalted):
        return {"status": "legacy_exception", "cli_exit": 4,
                "error": f"SystemHalted: {exc}", "halted": True}
    if isinstance(exc, InvalidId):
        return {"status": "legacy_exception", "cli_exit": 5,
                "error": f"invalid mission_id: {exc}"}
    if isinstance(exc, ClaimReconciled):
        return {"status": "legacy_exception", "cli_exit": 6,
                "error": f"recovery admission reconciled during dispatch: {exc}",
                "reconciled": True}
    if isinstance(exc, RecordRecoveryRetryExhausted):
        return {"status": "legacy_exception", "cli_exit": 7,
                "error": f"blast-radius accounting retry exhausted: {exc}",
                "blast_radius_uncertain": True}
    if isinstance(exc, RecoveryAuthorizerUnavailable):
        return {"status": "legacy_exception", "cli_exit": 8,
                "error": str(exc), "recovery_authorizer_unavailable": True}
    return None


def _work(data_dir: str, attempt_id: str) -> int:
    with _connect(data_dir) as connection:
        row = connection.execute(
            "SELECT request_json,request_digest,clock_id,boot_id,time_ns,start_tick,"
            "duration_ticks,deadline_tick,wall_cap FROM attempts WHERE attempt_id=?",
            (attempt_id,)).fetchone()
        if row is None:
            return 2
        request, digest, deadline = row[0], row[1], row[2:]
        if hashlib.sha256(request).hexdigest() != digest:
            return 9
        while True:
            # F-115: not open, or any clock error, refuses release.
            if not f108_clock.open_now(deadline):
                return 2
            state = connection.execute(
                "SELECT state FROM attempts WHERE attempt_id=?",
                (attempt_id,)).fetchone()
            if state == ("go",):
                break
            if state != ("launching",):
                return 2
            time.sleep(0.02)
        if connection.execute(
            "SELECT state FROM attempts WHERE attempt_id=?", (attempt_id,)
        ).fetchone() != ("go",):
            return 2
        from core.route_entrypoint import run_one_step
        os.environ["JARVIS_F108_WORKER"] = "1"
        os.environ["JARVIS_F108_ATTEMPT"] = attempt_id
        os.environ["JARVIS_F108_DATA"] = data_dir
        os.environ["JARVIS_F108_DIGEST"] = digest
        try:
            from core.f108_supervision import assert_release
            assert_release()
            route = run_one_step(json.loads(request.decode("utf-8")))
            status = "terminal"
            result = {"request_digest": digest, "route": route}
        except UncertainDispatch as exc:
            status = "uncertain"
            result = {"request_digest": digest, "reason": str(exc)}
        except BaseException as exc:
            legacy = legacy_cli_exception(exc)
            if legacy is None:
                status = "uncertain"
                result = {"request_digest": digest,
                          "reason": f"worker exception: {type(exc).__name__}"}
            else:
                status = "terminal"
                result = {"request_digest": digest, "route": legacy}
        secret = _key_path(data_dir, attempt_id).read_bytes()
        record = {"attempt_id": attempt_id, "status": status, "result": result,
                  "mac": result_mac(secret, attempt_id, status, result)}
        encoded = canonical(record)
        connection.execute("BEGIN IMMEDIATE")
        updated = connection.execute(
            "UPDATE attempts SET result_json=? WHERE attempt_id=? AND state='go'",
            (encoded, attempt_id)).rowcount
        connection.execute("COMMIT")
        return 0 if updated else 9


def work(data_dir: str, attempt_id: str,
         *, clock: f108_clock.FakeClock | None = None) -> int:
    """Also safe for in-process harness calls: worker markers never leak.

    ``clock`` is a TEST-ONLY in-process seam; the launched worker never sets it.
    """
    names = ("JARVIS_F108_WORKER", "JARVIS_F108_ATTEMPT",
             "JARVIS_F108_DATA", "JARVIS_F108_DIGEST")
    previous = {name: os.environ.get(name) for name in names}
    try:
        with f108_clock.seam(clock):
            return _work(data_dir, attempt_id)
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


if __name__ == "__main__":
    raise SystemExit(work(sys.argv[1], sys.argv[2]))
