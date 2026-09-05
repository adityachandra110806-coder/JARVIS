"""Genuine cross-process evidence for persistent RecoveryGuard admission."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

import pytest

from core.campaign_state import CampaignStateStore
from infrastructure.guards import GuardPolicy, ProbeOutcome, RecoveryInFlight, RecoveryReservationStore
from infrastructure.persistent_guards import (
    PersistentRecoveryGuard,
    _scan_claim_rows,
    reconcile_service,
    write_heartbeat,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
WORKER = REPO_ROOT / "tests" / "_recovery_guard_worker.py"
SERVICE = "cross-process-service"


@pytest.fixture
def shared_paths(tmp_path: Path) -> dict[str, Path]:
    campaign_state_db = tmp_path / "campaign_state.db"
    reservation_db = tmp_path / "reservation.db"
    write_heartbeat(CampaignStateStore(str(campaign_state_db)), time.time())
    RecoveryReservationStore(str(reservation_db))
    return {"cs": campaign_state_db, "res": reservation_db}


def _spawn(paths: dict[str, Path], mode: str, start_gate: Path | None = None) -> subprocess.Popen:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    command = [
        sys.executable,
        str(WORKER),
        str(paths["cs"]),
        str(paths["res"]),
        SERVICE,
        mode,
    ]
    if start_gate is not None:
        command.append(str(start_gate))
    return subprocess.Popen(
        command,
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def _read_event(process: subprocess.Popen) -> dict[str, object]:
    line = process.stdout.readline()
    assert line, f"worker {process.pid} exited before reporting an event"
    return json.loads(line)


def _fresh_guard(paths: dict[str, Path]) -> PersistentRecoveryGuard:
    guard = PersistentRecoveryGuard(
        service=SERVICE,
        policy=GuardPolicy(consecutive_unhealthy_required=1, cooldown_seconds=0),
        reservation_db_path=str(paths["res"]),
        campaign_state_db_path=str(paths["cs"]),
    )
    guard.observe(ProbeOutcome.UNHEALTHY)
    return guard


def _assert_sqlite_integrity(*db_paths: Path) -> None:
    for db_path in db_paths:
        with sqlite3.connect(str(db_path)) as connection:
            assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def _reservation_owner(reservation_db: Path) -> str | None:
    with sqlite3.connect(str(reservation_db)) as connection:
        row = connection.execute(
            "SELECT owner_token FROM recovery_reservation WHERE service = ?",
            (SERVICE,),
        ).fetchone()
    return None if row is None else row[0]


def test_two_processes_racing_for_same_recovery_claim_admit_exactly_one(shared_paths, tmp_path):
    start_gate = tmp_path / "start-race"
    processes = [_spawn(shared_paths, "race", start_gate) for _ in range(2)]
    ready = [_read_event(process) for process in processes]

    assert [event["event"] for event in ready] == ["ready", "ready"]
    reported_pids = {event["pid"] for event in ready}
    assert len(reported_pids) == 2
    assert os.getpid() not in reported_pids

    start_gate.touch()
    results = [_read_event(process) for process in processes]
    transcripts = []
    for process in processes:
        stdout, stderr = process.communicate(timeout=20)
        transcripts.append((process.pid, stdout, stderr, process.returncode))

    assert all(process.returncode == 0 for process in processes), transcripts
    assert {result["pid"] for result in results} == reported_pids
    assert sorted(result["status"] for result in results) == ["admitted", "refused"]
    refused = next(result for result in results if result["status"] == "refused")
    assert refused["exception"] == "RecoveryInFlight"

    admitted = next(result for result in results if result["status"] == "admitted")
    rows = _scan_claim_rows(str(shared_paths["cs"]), SERVICE)
    assert len(rows) == 2
    assert len({row.payload["claim_id"] for row in rows}) == 2
    winner_rows = [row for row in rows if row.payload["claim_id"] == admitted["claim_id"]]
    assert len(winner_rows) == 1
    assert winner_rows[0].state == "admitted"
    assert winner_rows[0].payload["outcome"] is None
    loser_rows = [row for row in rows if row.payload["claim_id"] != admitted["claim_id"]]
    assert len(loser_rows) == 1
    assert loser_rows[0].state == "terminal"
    assert loser_rows[0].payload["outcome"] == "refused"
    assert RecoveryReservationStore(str(shared_paths["res"])).active(SERVICE, time.time())
    assert _reservation_owner(shared_paths["res"]) == admitted["claim_id"]
    _assert_sqlite_integrity(shared_paths["cs"], shared_paths["res"])


def test_process_crash_after_admission_is_refused_then_reconciled(shared_paths):
    process = _spawn(shared_paths, "crash_after_admission")
    admitted = _read_event(process)
    stdout, stderr = process.communicate(timeout=20)

    assert process.returncode == 137, (stdout, stderr)
    assert admitted["status"] == "admitted"
    assert admitted["pid"] != os.getpid()

    fresh = _fresh_guard(shared_paths)
    with pytest.raises(RecoveryInFlight):
        fresh.begin_attempt()

    rows = _scan_claim_rows(str(shared_paths["cs"]), SERVICE)
    crashed = next(row for row in rows if row.payload["claim_id"] == admitted["claim_id"])
    assert crashed.state == "admitted"
    assert crashed.payload["outcome"] is None
    assert RecoveryReservationStore(str(shared_paths["res"])).active(SERVICE, time.time())
    assert _reservation_owner(shared_paths["res"]) == admitted["claim_id"]

    cs = CampaignStateStore(str(shared_paths["cs"]))
    cs.transition(
        crashed.resource_key,
        crashed.generation,
        crashed.state,
        crashed.state,
        {**crashed.payload, "claimed_at": time.time() - 1000},
    )
    reservation_store = RecoveryReservationStore(str(shared_paths["res"]))
    reconcile_service(
        cs,
        reservation_store,
        str(shared_paths["cs"]),
        str(shared_paths["res"]),
        SERVICE,
        time.time(),
        grace_seconds=1.0,
    )

    reconciled = cs.read(crashed.resource_key)
    assert reconciled.state == "terminal"
    assert reconciled.payload["outcome"] == "reconciled_crashed"
    assert not reservation_store.active(SERVICE, time.time())

    after_reconciliation = _fresh_guard(shared_paths)
    after_reconciliation.begin_attempt()
    after_reconciliation.end_attempt(recovered=True)
    _assert_sqlite_integrity(shared_paths["cs"], shared_paths["res"])
