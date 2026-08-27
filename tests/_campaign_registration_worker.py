"""
Killable subprocess worker for campaign-registration crash-recovery
verification. Mirrors tests/_a1_cycle_worker.py's pattern exactly: a
subclassed DecisionLedger hard-exits (os._exit, a real process kill --
not a caught exception) immediately after a specific durable operation
succeeds, after printing a synchronization line so the parent test
knows it is safe to proceed.

argv: cs_db_path dl_db_path campaign_id crash_mode [action]

action defaults to "register". If "recover", the worker instead calls
core.campaign_registration.recover() against a pre-existing
(possibly crashed) row, with its own crash injection points.

crash_mode in (action=register):
    normal                  -- run the full register() sequence, no crash
    crash_after_intent      -- hard-exit right after INTENT is durably written
    crash_after_propose     -- hard-exit right after DecisionLedger.propose() lands
    crash_after_commit      -- hard-exit right after DecisionLedger.commit() lands

crash_mode in (action=recover):
    normal                       -- run recover() to completion, no crash
    crash_after_recover_propose  -- hard-exit right after propose() lands during recovery
    crash_after_recover_commit   -- hard-exit right after commit() lands during recovery
"""
from __future__ import annotations

import os
import sys

from core.campaign_state import CampaignStateStore
from core.campaign_registration import (
    REGISTERED, REGISTERING, decision_id_for, recover, resource_key_for,
)
from core.decision_ledger import DecisionLedger, DecisionState


def run_recover_action(cs_db_path: str, dl_db_path: str, campaign_id: str, crash_mode: str) -> int:
    resource_key = resource_key_for(campaign_id)
    decision_id = decision_id_for(campaign_id)
    cs = CampaignStateStore(cs_db_path)
    row = cs.read(resource_key)
    if row is None:
        print("NO_ROW", flush=True)
        return 0
    decision_payload = row.payload.get("decision_payload")

    if crash_mode == "crash_after_recover_propose":
        class HardExitAfterProposeLedger(DecisionLedger):
            def propose(self, decision_id, payload):
                record = super().propose(decision_id, payload)
                print(f"RECOVER_PROPOSED {record.decision_key}", flush=True)
                os._exit(137)
        ledger = HardExitAfterProposeLedger(dl_db_path)
        existing = ledger.lookup(decision_id, decision_payload)
        if existing is None:
            ledger.propose(decision_id, decision_payload)
            raise AssertionError("unreachable -- process should have exited")
        # already proposed by someone else -- nothing to crash on, fall through normally
        if existing.state is not DecisionState.COMMITTED:
            ledger.commit(existing.decision_key)
        ledger.close()
        print("RECOVER_ALREADY_PROPOSED", flush=True)
        return 0

    if crash_mode == "crash_after_recover_commit":
        class HardExitAfterCommitLedger(DecisionLedger):
            def commit(self, decision_key):
                won = super().commit(decision_key)
                if won:
                    print(f"RECOVER_COMMITTED {decision_key}", flush=True)
                    os._exit(137)
                return won
        ledger = HardExitAfterCommitLedger(dl_db_path)
        existing = ledger.lookup(decision_id, decision_payload)
        if existing is None:
            existing = ledger.propose(decision_id, decision_payload)
        ledger.commit(existing.decision_key)
        raise AssertionError("unreachable -- process should have exited (or was already committed)")

    ledger = DecisionLedger(dl_db_path)
    outcome = recover(cs, ledger, campaign_id)
    ledger.close()
    cs.close()
    print(f"RECOVERED {outcome}", flush=True)
    return 0


def main() -> int:
    cs_db_path, dl_db_path, campaign_id, crash_mode = sys.argv[1:5]
    action = sys.argv[5] if len(sys.argv) > 5 else "register"
    if action == "recover":
        return run_recover_action(cs_db_path, dl_db_path, campaign_id, crash_mode)
    decision_payload = {
        "campaign_id": campaign_id, "objective_scope": ["O1"], "authorized_by": "worker",
    }
    resource_key = resource_key_for(campaign_id)
    decision_id = decision_id_for(campaign_id)

    cs = CampaignStateStore(cs_db_path)
    existing = cs.read(resource_key)
    if existing is None:
        cs.create(
            resource_key, REGISTERING,
            {"phase": "intent", "decision_id": decision_id, "decision_payload": decision_payload},
        )
    print("INTENT_WRITTEN", flush=True)
    if crash_mode == "crash_after_intent":
        os._exit(137)

    if crash_mode == "crash_after_propose":
        class HardExitAfterProposeLedger(DecisionLedger):
            def propose(self, decision_id, payload):
                record = super().propose(decision_id, payload)
                print(f"PROPOSED {record.decision_key}", flush=True)
                os._exit(137)
        ledger = HardExitAfterProposeLedger(dl_db_path)
        ledger.propose(decision_id, decision_payload)
        raise AssertionError("unreachable -- process should have exited")

    if crash_mode == "crash_after_commit":
        class HardExitAfterCommitLedger(DecisionLedger):
            def commit(self, decision_key):
                won = super().commit(decision_key)
                if won:
                    print(f"COMMITTED {decision_key}", flush=True)
                    os._exit(137)
                return won
        ledger = HardExitAfterCommitLedger(dl_db_path)
        record = ledger.propose(decision_id, decision_payload)
        ledger.commit(record.decision_key)
        raise AssertionError("unreachable -- process should have exited")

    # normal (or crash_mode not recognized as a crash point): run to completion
    ledger = DecisionLedger(dl_db_path)
    record = ledger.propose(decision_id, decision_payload)
    ledger.commit(record.decision_key)
    ledger.close()
    row = cs.read(resource_key)
    cs.transition(
        resource_key, row.generation, REGISTERING, REGISTERED,
        {"phase": "confirmed", "decision_id": decision_id, "decision_payload": decision_payload},
    )
    print("CONFIRMED", flush=True)
    cs.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
