"""Subprocess worker for the A0 destructive restart test
(tests/test_a0_persistent_state.py). Not a test module itself -- it is
spawned as a real, separate OS process and killed by the parent test at a
controlled point, so the test exercises actual process death rather than a
simulated one.

argv: db_path decision_id payload_json mode

mode:
  propose_only         -- propose(), print PROPOSED, flush, then sleep.
                           The parent kills this process after reading that
                           line, BEFORE any commit is ever attempted.
  propose_and_commit   -- propose(), commit(), print COMMITTED, flush, then
                           sleep. The parent kills this process after
                           reading that line -- the commit is already
                           durable by then.
"""
from __future__ import annotations

import json
import sys
import time

from core.decision_ledger import DecisionLedger


def main() -> int:
    db_path, decision_id, payload_json, mode = sys.argv[1:5]
    payload = json.loads(payload_json)

    ledger = DecisionLedger(db_path)
    record = ledger.propose(decision_id, payload)
    print(f"PROPOSED {record.decision_key}", flush=True)

    if mode == "propose_and_commit":
        ledger.commit(record.decision_key)
        print(f"COMMITTED {record.decision_key}", flush=True)

    # Give the parent time to send a hard kill before this process would
    # otherwise exit cleanly -- the whole point is to observe state left
    # behind by a process that never got to shut down.
    time.sleep(30)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
