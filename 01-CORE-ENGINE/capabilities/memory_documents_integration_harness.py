"""DEVELOPMENT / INTEGRATION HARNESS for Capabilities #8 and #10.

This is not a production caller, consumer, planner, or Tier-1 implementation.
It hand-authors one fixed plan and invokes the real, unmodified MissionRunner
with LocalDispatcher to inspect real audit and idempotency evidence.

The fixed steps use ``risk_tier: 1`` with no approver, matching the existing
``capabilities.demo_harness`` construction pattern. That is integration-demo
precedent, not a new risk-tier policy decision.

This module takes the throwaway runtime by injection (JV-ARCH-2261: the builder,
``build_throwaway_runtime()``, is test support in ``tests/_demo_runtime.py``). Per CR-021-DEC-1 (see
``.campaign/decisions/CR-021-DEC-1.md``), ``run_development_integration_harness()``
now closes the throwaway ``Runtime``'s ``AuditLog`` connection deterministically
in its own ``finally`` block before ``main()``'s ``shutil.rmtree`` runs --
the previously-disclosed Windows cleanup limitation from ``demo_harness``
(an unreleased SQLite handle making ``shutil.rmtree(..., ignore_errors=True)``
silently leave throwaway databases in the system temp directory) no longer
applies to this module's own throwaway root.

Run directly (non-deployed wiring injects the throwaway runtime):
    python -m tests._demo_runtime integration
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from typing import Any, Dict, List

from capabilities.demo_harness import (
    DEMO_RUNTIME_NOT_INJECTED, refuse_in_r1, require_throwaway_runtime,
)
from capabilities.local_dispatcher import LocalDispatcher
from core.autonomy import AutonomyLevel
from core.idempotency import IdempotencyLedger, IntentState
from core.identity import EntityType, new_id
from core.mission_runner import MissionRunner, StepStatus, ledger_path, step_payload
from core.plan_safety import PlanBudget, validate_plan_graph


def _fixed_plan() -> List[Dict[str, Any]]:
    """Return the DEVELOPMENT / INTEGRATION HARNESS's hand-authored plan."""
    return [
        {
            "step_id": "memory-write",
            "action": "memory_write",
            "risk_tier": 1,
            "description": "write fixed integration-harness memory",
            "side_effect_free": False,
            "args": {
                "namespace": "integration-harness",
                "key": "status",
                "value": "persistent",
            },
        },
        {
            "step_id": "memory-read",
            "action": "memory_read",
            "risk_tier": 1,
            "description": "read fixed integration-harness memory",
            "side_effect_free": True,
            "args": {"namespace": "integration-harness", "key": "status"},
        },
        {
            "step_id": "generate-document",
            "action": "generate_document",
            "risk_tier": 1,
            "description": "generate fixed integration metadata",
            "side_effect_free": True,
            "args": {
                "title": "JARVIS Integration Harness",
                "lines": ["memory: persistent", "document: metadata only"],
            },
        },
    ]


def run_development_integration_harness(root: str, runtime_factory=None) -> Dict[str, Any]:
    """Run the DEVELOPMENT / INTEGRATION HARNESS in a caller-owned temp root, on the runtime
    built by the injected `runtime_factory(root)` (JV-ARCH-2261; test support only)."""
    refuse_in_r1("integration harness")      # F-093 R1: legacy mode only (W9/W10)
    if runtime_factory is None:
        raise RuntimeError(DEMO_RUNTIME_NOT_INJECTED)
    rt = runtime_factory(root)
    refuse_in_r1("integration harness", rt)
    require_throwaway_runtime(rt, "integration harness")  # JV-GOV-509
    preflight = rt.preflight()
    if rt.autonomy is None or rt.audit is None:
        # Startup left the runtime stores unopened (Runtime.__init__ found a
        # store blocker). Refuse before changing autonomy or dispatching.
        raise RuntimeError(
            "integration harness refused: runtime stores unopened; "
            f"preflight blockers: {preflight['blockers']}"
        )
    rt.autonomy.set_level(
        AutonomyLevel.ACT_AND_REPORT, by="integration-harness-operator", operator=True
    )
    dispatcher = LocalDispatcher(
        workdir=rt.workspace,
        app_root=rt.app,
        db_path=os.path.join(rt.data, "product_memory.db"),
        memory_namespace="integration-harness",
        timeout_seconds=30.0,
    )
    plan = _fixed_plan()
    validate_plan_graph(plan, budget=PlanBudget())
    mission_id = new_id(EntityType.MISSION)
    ledger = IdempotencyLedger(ledger_path(rt))
    try:
        report = MissionRunner(
            rt,
            mission_id,
            dispatcher,
            ledger=ledger,
            actor="memory-documents-development-harness",
        ).run(plan)
        assert all(
            outcome.status is StepStatus.DISPATCHED for outcome in report.outcomes
        ), report.statuses()
        assert report.outcomes[1].result == {"value": "persistent"}
        assert set(report.outcomes[2].result) == {
            "byte_count",
            "object_count",
            "page_count",
            "content_sha256",
        }

        records = []
        audit = []
        for step, outcome in zip(plan, report.outcomes):
            record = ledger.lookup(
                mission_id, step["step_id"], step_payload(step, step["step_id"])
            )
            assert record is not None and record.state is IntentState.COMPLETED
            records.append(
                {
                    "step_id": step["step_id"],
                    "state": record.state.value,
                    "side_effect_free": record.side_effect_free,
                    "has_result_hash": record.result_hash is not None,
                }
            )
            rows = rt.audit.conn.execute(
                "SELECT phase, decision, risk_tier FROM audit_log "
                "WHERE correlation_id = ? ORDER BY seq",
                (outcome.correlation_id,),
            ).fetchall()
            assert rows == [
                ("intent", None, None),
                ("authorization", "allow", 1),
                ("outcome", "ok", None),
            ]
            audit.append({"step_id": step["step_id"], "rows": rows})

        replay = MissionRunner(
            rt,
            mission_id,
            dispatcher,
            ledger=ledger,
            actor="memory-documents-development-harness",
        ).run(plan)
        assert all(outcome.status is StepStatus.SKIPPED for outcome in replay.outcomes)
        chain = rt.audit.verify_chain()
        assert chain["intact"] is True and chain["rows"] == 9
        return {
            "classification": "DEVELOPMENT / INTEGRATION HARNESS",
            "risk_tier_basis": "tier 1 matching existing demo precedent; no new policy",
            "preflight": preflight,
            "statuses": report.statuses(),
            "results": [outcome.result for outcome in report.outcomes],
            "replay_statuses": replay.statuses(),
            "idempotency": records,
            "audit": audit,
            "audit_chain": chain,
            "namespace_ownership_enforced": True,
        }
    finally:
        ledger.close()
        # CR-021-DEC-1: deterministic teardown of the throwaway Runtime's
        # WAL-mode AuditLog connection (see .campaign/decisions/CR-021-DEC-1.md).
        try:
            rt.audit.close()
        except Exception:
            pass


def main(runtime_factory=None) -> int:
    """Run and print DEVELOPMENT / INTEGRATION HARNESS evidence (runtime injected; JV-ARCH-2261)."""
    if runtime_factory is None:
        import sys
        print(DEMO_RUNTIME_NOT_INJECTED, file=sys.stderr)
        return 2
    root = tempfile.mkdtemp(prefix="jarvis_memory_documents_integration_")
    try:
        evidence = run_development_integration_harness(root, runtime_factory)
        print(json.dumps(evidence, indent=2, sort_keys=True, default=str))
        return 0
    finally:
        # Known/disclosed demo-harness defect: on Windows an unreleased SQLite
        # handle may make this ignore a PermissionError and leave temp DBs.
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
