"""
Killable subprocess worker for core.safety.KillSwitch restart verification
(F-047). Mirrors tests/_a5_gate_restart_worker.py's and
tests/_recovery_guard_worker.py's established pattern exactly: performs one
real, production action against real db/halt files on disk, then hard-exits
(os._exit, a real process kill -- never a caught exception, never a graceful
shutdown, never sys.exit()) immediately after that action completes.

argv: db_path halt_file reason

Constructs a real KillSwitch(db_path, halt_file), calls trip(reason) exactly
once, confirms the in-process status() reports halted (proving the trip
call itself completed before the crash, not merely that trip() was called),
then hard-exits via os._exit(137) -- the exact crash boundary this worker
proves: "a trip() call that has already returned survives a real process
death", not "a trip() call in progress" or "a graceful shutdown afterward".
No explicit sqlite commit/close is performed before the crash: KillSwitch's
own sqlite3 connections use isolation_level=None (autocommit), so the
INSERT ... ON CONFLICT DO UPDATE trip() issues is already durable on disk
the instant that statement returns, before this worker's own next line
runs -- this worker deliberately never gives KillSwitch a chance to do any
additional cleanup on the way out.
"""
from __future__ import annotations

import os
import sys

from core.safety import KillSwitch


def main() -> int:
    db_path, halt_file, reason = sys.argv[1:4]

    ks = KillSwitch(db_path, halt_file)
    ks.trip(reason)
    status = ks.status()
    print(f"TRIPPED halted={status.halted} sources={[s.value for s in status.sources]}", flush=True)

    os._exit(137)


if __name__ == "__main__":
    raise SystemExit(main())
