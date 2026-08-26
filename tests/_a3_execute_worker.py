"""Killable, fixed-purpose subprocess worker for A3 process-death tests.

argv: db_path sandbox_root execution_id mode
  mode in {normal, crash_mid_write, crash_before_write}
"""
from __future__ import annotations

import os
import sys

from core.executor import SANDBOX_WRITE_MEANS, execute_plan
from core.idempotency import IdempotencyLedger
from core.planner import AuthorityEnvelope, Plan, PlanStep


FIXED_OBJECTIVE_ID = "a3-sandbox-write-objective"
FIXED_ENVELOPE = AuthorityEnvelope(
    objective_id=FIXED_OBJECTIVE_ID,
    allowed_means=frozenset({SANDBOX_WRITE_MEANS}),
    allowed_scope=frozenset({"sandbox_slot_a"}),
    max_steps=1,
)
FIXED_STATE = {"sandbox_slot_a": True}
FIXED_PLAN = Plan(
    plan_id="fixed-a3-plan",
    objective_id=FIXED_OBJECTIVE_ID,
    steps=(
        PlanStep(
            step_id="step-0",
            means=SANDBOX_WRITE_MEANS,
            scope_target="sandbox_slot_a",
        ),
    ),
)


def main() -> int:
    db_path, sandbox_root, execution_id, mode = sys.argv[1:5]
    if mode not in {"normal", "crash_mid_write", "crash_before_write"}:
        raise ValueError(f"unsupported mode: {mode}")

    ledger = IdempotencyLedger(db_path)
    if mode == "crash_before_write":
        ledger.claim(
            mission_id=execution_id,
            step_id=FIXED_PLAN.steps[0].step_id,
            payload={"plan_id": FIXED_PLAN.plan_id, "target": "sandbox_slot_a"},
            side_effect_free=False,
            has_verifier=True,
        )
        print("CLAIMED", flush=True)
        os._exit(137)

    if mode == "crash_mid_write":
        def after_chunk(index: int) -> None:
            print(f"CHUNK {index} WRITTEN", flush=True)
            if index == 3:
                os._exit(137)

        execute_plan(
            ledger,
            execution_id,
            FIXED_OBJECTIVE_ID,
            FIXED_ENVELOPE,
            FIXED_STATE,
            FIXED_PLAN,
            sandbox_root,
            after_chunk=after_chunk,
        )
        raise AssertionError("execute_plan returned without the hard exit")

    result = execute_plan(
        ledger,
        execution_id,
        FIXED_OBJECTIVE_ID,
        FIXED_ENVELOPE,
        FIXED_STATE,
        FIXED_PLAN,
        sandbox_root,
    )
    print(f"RESULT {result.outcome.value} {result.reason}", flush=True)
    ledger.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
