"""Killable subprocess worker for A1 restart verification.

Normal mode completes a bounded cycle before exposing a synchronization line.
The crash-before-commit mode stops after the durable proposal so the parent can
prove that real process death cannot promote pending state into a decision.

argv: db_path objectives_path cycle_id [crash_before_commit]
"""
from __future__ import annotations

from dataclasses import asdict
import os
import sys
import time

from core.decision_ledger import DecisionLedger
from core.objective_selector import (
    SelectionOutcome,
    _encode_component,
    load_objectives,
    run_cycle,
    select_candidate,
)


def _cycle_decision_id(cycle_id: str, outcome: SelectionOutcome, objective_id: str | None) -> str:
    marker = f"a1-cycle2:{_encode_component(cycle_id)}:"
    if outcome is SelectionOutcome.SELECT:
        return f"{marker}select:{objective_id}"
    if outcome is SelectionOutcome.PARK:
        return f"{marker}park"
    return f"{marker}no_decision"


def main() -> int:
    db_path, objectives_path, cycle_id = sys.argv[1:4]
    mode = sys.argv[4] if len(sys.argv) > 4 else "normal"
    ledger = DecisionLedger(db_path)

    if mode == "crash_after_first_commit":
        class HardExitAfterFirstCommitLedger(DecisionLedger):
            def commit_and_own(self, decision_key: str, owner_decision_id: str) -> bool:
                won = super().commit_and_own(decision_key, owner_decision_id)
                if won:
                    print(f"COMMITTED {decision_key}", flush=True)
                    os._exit(137)
                return won

        ledger.close()
        crash_ledger = HardExitAfterFirstCommitLedger(db_path)
        run_cycle(crash_ledger, objectives_path, cycle_id)
        raise AssertionError("run_cycle returned without a successful commit")

    if mode == "crash_before_commit":
        objectives = load_objectives(objectives_path)
        claim_prefix = "a1-claim:"
        already_claimed = {
            record.decision_id[len(claim_prefix):]
            for record in ledger.reconstruct()
            if record.state.value == "committed"
            and record.decision_id.startswith(claim_prefix)
        }
        selection = select_candidate(objectives, already_claimed)
        cycle_decision_id = _cycle_decision_id(
            cycle_id, selection.outcome, selection.objective_id
        )
        payload = {
            "cycle_id": cycle_id,
            "outcome": selection.outcome.value,
            "objective_id": selection.objective_id,
            "objectives_snapshot": sorted(
                (asdict(objective) for objective in objectives),
                key=lambda objective: objective["objective_id"],
            ),
        }
        ledger.propose(cycle_decision_id, payload)
        print(f"PROPOSED {cycle_decision_id}", flush=True)
        time.sleep(30)
        return 0

    selection, _ = run_cycle(ledger, objectives_path, cycle_id)
    cycle_decision_id = _cycle_decision_id(
        cycle_id, selection.outcome, selection.objective_id
    )
    objective_id = selection.objective_id or "NONE"
    print(
        f"DECIDED {selection.outcome.value} {objective_id} {cycle_decision_id}",
        flush=True,
    )
    time.sleep(30)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
