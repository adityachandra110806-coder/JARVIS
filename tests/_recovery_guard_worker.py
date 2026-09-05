"""Fixed-purpose subprocess worker for RecoveryGuard process tests.

argv: campaign_state_db reservation_db service mode [start_gate]
  mode in {race, crash_after_admission}
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time

from infrastructure.guards import GuardPolicy, ProbeOutcome, RecoveryInFlight
from infrastructure.persistent_guards import PersistentRecoveryGuard


def _emit(**payload: object) -> None:
    print(json.dumps({"pid": os.getpid(), **payload}, sort_keys=True), flush=True)


def _guard(campaign_state_db: str, reservation_db: str, service: str) -> PersistentRecoveryGuard:
    guard = PersistentRecoveryGuard(
        service=service,
        policy=GuardPolicy(consecutive_unhealthy_required=1, cooldown_seconds=0),
        reservation_db_path=reservation_db,
        campaign_state_db_path=campaign_state_db,
    )
    guard.observe(ProbeOutcome.UNHEALTHY)
    return guard


def main() -> int:
    campaign_state_db, reservation_db, service, mode = sys.argv[1:5]
    if mode not in {"race", "crash_after_admission"}:
        raise ValueError(f"unsupported mode: {mode}")

    guard = _guard(campaign_state_db, reservation_db, service)
    if mode == "race":
        start_gate = Path(sys.argv[5])
        _emit(event="ready")
        deadline = time.monotonic() + 15
        while not start_gate.exists():
            if time.monotonic() >= deadline:
                _emit(event="error", error="start gate timeout")
                return 2
            time.sleep(0.005)

    try:
        guard.begin_attempt()
    except RecoveryInFlight as exc:
        _emit(event="result", status="refused", exception=type(exc).__name__)
        return 0

    _emit(event="result", status="admitted", claim_id=guard._claim_id)
    # Deliberately do not call end_attempt(): process exit must not erase the
    # persisted evidence or release the SQLite-backed admission lease.
    if mode == "crash_after_admission":
        os._exit(137)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
