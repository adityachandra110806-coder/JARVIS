"""
Killable subprocess worker for eligibility-streak crash/restart
verification. Mirrors tests/_campaign_registration_worker.py's pattern:
records a sequence of eligibility results against a real db file, hard-
exiting (os._exit, a real process kill) immediately after a specific
durable transition commits -- never a caught exception, never a
graceful shutdown -- to prove restart reconstruction depends on nothing
but durable state.

argv: cs_db_path objective_id result[,result...] [crash_after_index]

Records each comma-separated result in order via
core.eligibility_streak.record_eligibility_result(). If
crash_after_index is given (0-based), the worker hard-exits via
os._exit(137) immediately after that index's transition commits,
without recording any further results and without any other cleanup.
If omitted, the worker records every result and exits normally (0).
"""
from __future__ import annotations

import os
import sys

from core.campaign_state import CampaignStateStore
from core.eligibility_streak import record_eligibility_result


def main() -> int:
    cs_db_path, objective_id, results_csv = sys.argv[1:4]
    crash_after_index = int(sys.argv[4]) if len(sys.argv) > 4 else None
    results = results_csv.split(",")

    cs = CampaignStateStore(cs_db_path)
    for index, result in enumerate(results):
        streak = record_eligibility_result(cs, objective_id, result)
        print(f"RECORDED {index} {result} {streak}", flush=True)
        if crash_after_index is not None and index == crash_after_index:
            os._exit(137)

    cs.close()
    print("DONE", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
