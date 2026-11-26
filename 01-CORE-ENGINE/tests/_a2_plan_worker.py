"""Killable subprocess worker for A2 restart verification.

Normal mode runs one planning cycle to completion and prints its outcome.
The crash modes simulate a real process death at the two points that matter
for a single propose()+commit() decision: after the durable proposal but
before commit (state must stay PENDING, never mistaken for decided), and
right after a successful commit (state must survive the death durably).

The envelope and observed_state are fixed in this file rather than read
from argv/JSON, matching a single deliberately-chosen fixture scenario
scoped for restart verification only -- see FIXED_ENVELOPE / FIXED_STATE.

argv: db_path planning_id [mode]
  mode in {normal, crash_after_propose, crash_after_commit}
"""
from __future__ import annotations

import os
import sys
import time

from core.decision_ledger import DecisionLedger
from core.planner import AuthorityEnvelope, run_planning_cycle

FIXED_OBJECTIVE_ID = "restart-objective"
FIXED_ENVELOPE = AuthorityEnvelope(
    objective_id=FIXED_OBJECTIVE_ID,
    allowed_means=frozenset({"read_config"}),
    allowed_scope=frozenset({"config_a"}),
    resource_limits=(),
    max_steps=5,
)
FIXED_STATE = {"config_a": True}


def main() -> int:
    db_path, planning_id = sys.argv[1:3]
    mode = sys.argv[3] if len(sys.argv) > 3 else "normal"
    ledger = DecisionLedger(db_path)

    if mode == "crash_after_propose":
        class HardExitAfterPlanProposeLedger(DecisionLedger):
            def propose(self, decision_id: str, payload):
                record = super().propose(decision_id, payload)
                if decision_id.startswith("a2-plan:"):
                    print(f"PROPOSED {record.decision_key}", flush=True)
                    os._exit(137)
                return record

        ledger.close()
        crash_ledger = HardExitAfterPlanProposeLedger(db_path)
        run_planning_cycle(crash_ledger, planning_id, FIXED_OBJECTIVE_ID, FIXED_ENVELOPE, FIXED_STATE)
        raise AssertionError("run_planning_cycle returned without reaching the plan propose call")

    if mode == "crash_after_commit":
        class HardExitAfterCommitLedger(DecisionLedger):
            def commit(self, decision_key: str) -> bool:
                won = super().commit(decision_key)
                if won and decision_key.startswith("a2-plan:"):
                    print(f"COMMITTED {decision_key}", flush=True)
                    os._exit(137)
                return won

            # The planner commits plans via commit_exclusive() since SS208;
            # the crash point ("after the plan commit returned") is unchanged.
            def commit_exclusive(self, decision_key: str) -> bool:
                won = super().commit_exclusive(decision_key)
                if won and decision_key.startswith("a2-plan:"):
                    print(f"COMMITTED {decision_key}", flush=True)
                    os._exit(137)
                return won

        ledger.close()
        crash_ledger = HardExitAfterCommitLedger(db_path)
        run_planning_cycle(crash_ledger, planning_id, FIXED_OBJECTIVE_ID, FIXED_ENVELOPE, FIXED_STATE)
        raise AssertionError("run_planning_cycle returned without a successful plan commit")

    result = run_planning_cycle(ledger, planning_id, FIXED_OBJECTIVE_ID, FIXED_ENVELOPE, FIXED_STATE)
    plan_id = result.plan.plan_id if result.plan else "NONE"
    print(f"DECIDED {result.validation.outcome.value} {plan_id}", flush=True)
    time.sleep(30)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
