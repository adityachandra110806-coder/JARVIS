"""Real MissionRunner integration evidence for Capabilities #8 and #10.

These are integration tests, not a production consumer or planner. Plans are
fixed and hand-authored so the tests can exercise the existing, unmodified H0
gate sequence with the real LocalDispatcher, audit log, and idempotency ledger.
"""

from __future__ import annotations

import json
import os

import pytest

from capabilities.demo_harness import build_throwaway_runtime
from capabilities.documents import generate_pdf
from capabilities.local_dispatcher import LocalDispatcher
from core.audit_log import ActionStatus
from core.autonomy import AutonomyLevel
from core.idempotency import IdempotencyLedger, IntentState
from core.identity import EntityType, new_id
from core.mission_runner import MissionRunner, StepStatus, ledger_path, step_payload
from core.plan_safety import PlanBudget, validate_plan_graph


def _step(step_id, action, args, *, side_effect_free):
    return {
        "step_id": step_id,
        "action": action,
        "risk_tier": 1,
        "description": f"integration exercise for {action}",
        "side_effect_free": side_effect_free,
        "args": args,
    }


@pytest.fixture
def integrated_runtime(tmp_path, monkeypatch):
    # build_throwaway_runtime no longer mutates JARVIS_* variables: it builds
    # the Runtime from a private environment view (capabilities/demo_harness.py).
    # The fixture owns its pytest temp tree.
    rt = build_throwaway_runtime(str(tmp_path))
    rt.autonomy.set_level(
        AutonomyLevel.ACT_AND_REPORT, by="integration-test-operator", operator=True
    )
    dispatcher = LocalDispatcher(
        workdir=rt.workspace,
        app_root=rt.app,
        db_path=os.path.join(rt.data, "product_memory.db"),
        memory_namespace="integration-mission",
        timeout_seconds=10.0,
    )
    ledger = IdempotencyLedger(ledger_path(rt))
    yield rt, dispatcher, ledger
    ledger.close()
    # CR-021-DEC-1: deterministic teardown of the throwaway Runtime's
    # WAL-mode AuditLog connection (see .campaign/decisions/CR-021-DEC-1.md).
    try:
        rt.audit.close()
    except Exception:
        pass


def _audit_rows(rt, correlation_id):
    return rt.audit.conn.execute(
        "SELECT phase, tool, payload_json, decision, risk_tier "
        "FROM audit_log WHERE correlation_id = ? ORDER BY seq",
        (correlation_id,),
    ).fetchall()


def _crafted_xref_leak_title(marker):
    """Embed a fake xref whose bad entry points directly at ``marker``.

    Before the repair, validate_pdf's xref-mismatch exception included the
    20 document bytes at that offset, sending this marker into the audit
    outcome through MissionRunner's generic dispatcher-exception handling.
    """

    def build(marker_offset, xref_offset):
        return (
            f"{marker}\n"
            "xref\n0 2\n"
            "0000000000 65535 f \n"
            f"{marker_offset:010d} 00000 n \n"
            "startxref\n"
            f"{xref_offset:010d}\n"
            "%%EOF"
        )

    seed = generate_pdf(build(0, 0), [])
    marker_offset = seed.index(marker.encode("ascii"))
    xref_offset = seed.index(b"xref\n0 2\n")
    crafted = build(marker_offset, xref_offset)
    final_pdf = generate_pdf(crafted, [])
    assert final_pdf.index(marker.encode("ascii")) == marker_offset
    assert final_pdf.index(b"xref\n0 2\n") == xref_offset
    return crafted


def test_real_mission_memory_document_flow_audit_and_idempotency(integrated_runtime):
    rt, dispatcher, ledger = integrated_runtime
    mission_id = new_id(EntityType.MISSION)
    plan = [
        _step(
            "memory-write",
            "memory_write",
            {
                "namespace": "integration-mission",
                "key": "preferred-drink",
                "value": "tea",
            },
            side_effect_free=False,
        ),
        _step(
            "memory-read",
            "memory_read",
            {
                "namespace": "integration-mission",
                "key": "preferred-drink",
            },
            side_effect_free=True,
        ),
        _step(
            "document",
            "generate_document",
            {
                "title": "Capability Integration Evidence",
                "lines": ["persistent memory: tea", "governance: traversed"],
            },
            side_effect_free=True,
        ),
    ]
    validate_plan_graph(plan, budget=PlanBudget())
    runner = MissionRunner(
        rt, mission_id, dispatcher, ledger=ledger, actor="capability-integration-test"
    )

    report = runner.run(plan)

    assert [outcome.status for outcome in report.outcomes] == [
        StepStatus.DISPATCHED,
        StepStatus.DISPATCHED,
        StepStatus.DISPATCHED,
    ]
    assert report.outcomes[0].result == {"written": True}
    assert report.outcomes[1].result == {"value": "tea"}
    document_result = report.outcomes[2].result
    assert set(document_result) == {
        "byte_count",
        "object_count",
        "page_count",
        "content_sha256",
    }
    assert document_result["page_count"] == 1
    assert len(document_result["content_sha256"]) == 64
    assert all(not isinstance(value, bytes) for value in document_result.values())

    expected_side_effects = [False, True, True]
    for step, outcome, expected_side_effect_free in zip(
        plan, report.outcomes, expected_side_effects
    ):
        record = ledger.lookup(mission_id, step["step_id"], step_payload(step, step["step_id"]))
        assert record is not None
        assert record.state is IntentState.COMPLETED
        assert record.side_effect_free is expected_side_effect_free

        rows = _audit_rows(rt, outcome.correlation_id)
        assert [row[0] for row in rows] == ["intent", "authorization", "outcome"]
        assert rows[0][1] == step["action"]
        assert rows[1][3:] == ("allow", 1)
        audited_result = json.loads(rows[2][2])["result"]
        assert audited_result == outcome.result
        assert rt.audit.reconstruct(outcome.correlation_id).status is ActionStatus.SUCCEEDED

    assert rt.audit.verify_chain() == {
        "intact": True,
        "rows": 9,
        "tip": rt.audit.verify_chain()["tip"],
    }

    # Same mission + step payloads are not dispatched twice. MissionRunner's
    # ledger retains hashes rather than the original results, so skips return None.
    replay = MissionRunner(
        rt, mission_id, dispatcher, ledger=ledger, actor="capability-integration-test"
    ).run(plan)
    assert [outcome.status for outcome in replay.outcomes] == [
        StepStatus.SKIPPED,
        StepStatus.SKIPPED,
        StepStatus.SKIPPED,
    ]
    assert all(outcome.result is None for outcome in replay.outcomes)
    assert rt.audit.verify_chain()["rows"] == 9


def test_real_missions_enforce_construction_bound_memory_namespaces(
    integrated_runtime,
):
    rt, _, ledger = integrated_runtime
    db_path = os.path.join(rt.data, "product_memory.db")
    dispatcher_a = LocalDispatcher(
        workdir=rt.workspace,
        app_root=rt.app,
        db_path=db_path,
        memory_namespace="mission-a",
        timeout_seconds=10.0,
    )
    dispatcher_b = LocalDispatcher(
        workdir=rt.workspace,
        app_root=rt.app,
        db_path=db_path,
        memory_namespace="mission-b",
        timeout_seconds=10.0,
    )
    mission_a = new_id(EntityType.MISSION)
    mission_b = new_id(EntityType.MISSION)

    a_write = MissionRunner(rt, mission_a, dispatcher_a, ledger=ledger).run(
        [
            _step(
                "a-write",
                "memory_write",
                {"namespace": "mission-a", "key": "shared", "value": "A-only"},
                side_effect_free=False,
            )
        ]
    ).outcomes[0]
    b_initial_read = MissionRunner(rt, mission_b, dispatcher_b, ledger=ledger).run(
        [
            _step(
                "b-initial-read",
                "memory_read",
                {"namespace": "mission-b", "key": "shared"},
                side_effect_free=True,
            )
        ]
    ).outcomes[0]
    b_override = MissionRunner(rt, mission_b, dispatcher_b, ledger=ledger).run(
        [
            _step(
                "b-override-read",
                "memory_read",
                {"namespace": "mission-a", "key": "shared"},
                side_effect_free=True,
            )
        ]
    ).outcomes[0]
    b_write_read = MissionRunner(rt, mission_b, dispatcher_b, ledger=ledger).run(
        [
            _step(
                "b-write",
                "memory_write",
                {"namespace": "mission-b", "key": "shared", "value": "B-only"},
                side_effect_free=False,
            ),
            _step(
                "b-read",
                "memory_read",
                {"namespace": "mission-b", "key": "shared"},
                side_effect_free=True,
            ),
        ]
    ).outcomes
    a_final_read = MissionRunner(rt, mission_a, dispatcher_a, ledger=ledger).run(
        [
            _step(
                "a-final-read",
                "memory_read",
                {"namespace": "mission-a", "key": "shared"},
                side_effect_free=True,
            )
        ]
    ).outcomes[0]

    assert a_write.status is StepStatus.DISPATCHED
    assert b_initial_read.status is StepStatus.DISPATCHED
    assert b_initial_read.result == {"value": None}
    assert b_override.status is StepStatus.FAILED
    assert "construction-bound scope" in b_override.error
    assert [outcome.status for outcome in b_write_read] == [
        StepStatus.DISPATCHED,
        StepStatus.DISPATCHED,
    ]
    assert b_write_read[1].result == {"value": "B-only"}
    assert a_final_read.status is StepStatus.DISPATCHED
    assert a_final_read.result == {"value": "A-only"}


def test_document_xref_failure_does_not_leak_content_into_audit_outcome(
    integrated_runtime,
):
    rt, dispatcher, ledger = integrated_runtime
    marker = "LEAK7F4A9C2D"
    title = _crafted_xref_leak_title(marker)
    step = _step(
        "crafted-document",
        "generate_document",
        {"title": title, "lines": []},
        side_effect_free=True,
    )
    mission_id = new_id(EntityType.MISSION)

    outcome = MissionRunner(rt, mission_id, dispatcher, ledger=ledger).run(
        [step]
    ).outcomes[0]

    assert outcome.status is StepStatus.FAILED
    assert outcome.result is None
    assert "PdfValidationError" in outcome.error
    assert "xref entry 1" in outcome.error
    assert "offset" in outcome.error
    assert "expected object 1" in outcome.error
    assert marker not in outcome.error

    audit_outcome = rt.audit.conn.execute(
        "SELECT payload_json, reason, decision FROM audit_log "
        "WHERE correlation_id = ? AND phase = 'outcome'",
        (outcome.correlation_id,),
    ).fetchone()
    assert audit_outcome is not None
    payload_json, reason, decision = audit_outcome
    assert decision == "error"
    assert json.loads(payload_json) == {"result": None}
    assert marker not in payload_json
    assert marker not in reason
    assert reason == outcome.error
    assert rt.audit.reconstruct(outcome.correlation_id).status is ActionStatus.FAILED
    assert rt.audit.verify_chain()["intact"] is True


@pytest.mark.parametrize(
    "step",
    [
        _step(
            "bad-memory",
            "memory_write",
            {"namespace": "n", "value": "missing key"},
            side_effect_free=False,
        ),
        _step(
            "bad-document",
            "generate_document",
            {"title": "bad", "lines": [1]},
            side_effect_free=True,
        ),
    ],
)
def test_real_mission_records_dispatch_validation_failures(integrated_runtime, step):
    rt, dispatcher, ledger = integrated_runtime
    mission_id = new_id(EntityType.MISSION)
    runner = MissionRunner(
        rt, mission_id, dispatcher, ledger=ledger, actor="capability-integration-test"
    )

    outcome = runner.run([step]).outcomes[0]

    assert outcome.status is StepStatus.FAILED
    assert outcome.result is None
    assert "LocalDispatchError" in outcome.error
    record = ledger.lookup(
        mission_id, step["step_id"], step_payload(step, step["step_id"])
    )
    assert record is not None
    assert record.state is IntentState.FAILED
    assert record.side_effect_free is step["side_effect_free"]
    rows = _audit_rows(rt, outcome.correlation_id)
    assert [row[0] for row in rows] == ["intent", "authorization", "outcome"]
    assert rows[-1][3] == "error"
    assert rt.audit.reconstruct(outcome.correlation_id).status is ActionStatus.FAILED
    assert rt.audit.verify_chain()["intact"] is True


# B6 follow-up (COUNCIL-b6-harness-scope-1205-r1, ruling b): the development
# integration harness refuses cleanly, reporting preflight blockers, when
# startup leaves the runtime stores unopened -- before changing autonomy or
# dispatching -- instead of crashing with AttributeError.


def test_development_harness_refuses_cleanly_when_runtime_stores_unopened(
    tmp_path, monkeypatch
):
    from capabilities import memory_documents_integration_harness as harness

    def unopened_runtime(root):
        # The state Runtime.__init__ leaves on a startup store blocker.
        rt = build_throwaway_runtime(root)
        rt.audit.close()
        rt._store_blocker = "simulated startup store blocker"
        rt.kill_switch._latch(rt._store_blocker)
        rt.autonomy = None
        rt.audit = None
        return rt

    calls = []
    monkeypatch.setattr(harness, "build_throwaway_runtime", unopened_runtime)
    monkeypatch.setattr(
        harness, "LocalDispatcher", lambda *a, **k: calls.append("dispatcher")
    )
    monkeypatch.setattr(
        harness, "MissionRunner", lambda *a, **k: calls.append("MissionRunner")
    )
    monkeypatch.setattr(
        LocalDispatcher, "__call__", lambda self, step, /: calls.append(step)
    )

    with pytest.raises(RuntimeError, match="runtime stores unopened") as info:
        harness.run_development_integration_harness(str(tmp_path))

    assert "simulated startup store blocker" in str(info.value)
    assert calls == []


def test_development_harness_still_runs_with_open_stores(tmp_path):
    from capabilities.memory_documents_integration_harness import (
        run_development_integration_harness,
    )

    evidence = run_development_integration_harness(str(tmp_path))

    assert evidence["preflight"]["go"] is False
    assert evidence["statuses"] and evidence["audit_chain"]["intact"] is True
