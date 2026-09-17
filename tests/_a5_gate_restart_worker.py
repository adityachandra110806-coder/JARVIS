"""
Killable subprocess worker for core.a5_gate restart verification (F-044).
Mirrors tests/_eligibility_streak_worker.py's pattern exactly: performs a
real A1 claim and records a sequence of evaluate_cycle() results against
real db files, then hard-exits (os._exit, a real process kill) immediately
after a specific call completes -- never a caught exception, never a
graceful shutdown.

argv: decisions_db_path cs_db_path objectives_path objective_id
      n_missing_path_cycles crash_after_index

Performs one real A1 claim via core.objective_selector.run_cycle() against
the given objectives_path, then calls evaluate_cycle() against a
guaranteed-missing objectives path n_missing_path_cycles times (producing
n_missing_path_cycles consecutive UNKNOWN results, matching the existing
same-process test's own setup). Hard-exits via os._exit(137) immediately
after the call at crash_after_index (0-based) completes, before recording
any further results.
"""
from __future__ import annotations

import os
import sys

from core.a5_gate import evaluate_cycle
from core.campaign_state import CampaignStateStore
from core.decision_ledger import DecisionLedger
from core.objective_selector import run_cycle


def main() -> int:
    decisions_db, cs_db, objectives_path, objective_id, n_cycles_s, crash_after_s = sys.argv[1:7]
    n_cycles = int(n_cycles_s)
    crash_after_index = int(crash_after_s)

    ledger = DecisionLedger(decisions_db)
    cs = CampaignStateStore(cs_db)
    run_cycle(ledger, objectives_path, "setup-cycle")

    missing_path = objectives_path + ".does-not-exist"
    for index in range(n_cycles):
        result = evaluate_cycle(ledger, cs, objective_id, missing_path)
        print(f"CYCLE {index} {result.verdict} {result.streak}", flush=True)
        if index == crash_after_index:
            os._exit(137)

    ledger.close()
    cs.close()
    print("DONE", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
