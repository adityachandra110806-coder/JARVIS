"""fix1215 C2: JV-GOV-1800 (COUNCIL-fix1215-w10 item 1, w3 item 3).

The approval audit row's structured payload carries the approval binding and
the `apr_` id the runner actually consumed from the kernel broker, through
the structured R1 audit path (StateClient -> AUDIT_RECORD APPROVAL ->
StateWriter -> AuditLog). Also: end-to-end through the real MissionRunner
with the kernel StoreApprover, the peer binding, single use, content binding
and refusal audit integrity (F-102 item 12 test list).
"""

import json
import sqlite3

import pytest

from core import state_client as sc
from core.autonomy import AutonomyLevel
from core.mission_runner import (
    MissionRunner,
    StepStatus,
    _approval_content_sha256,
    gate4_reasons,
    step_id_for,
)
from security import approval_broker as ab
from security import approval_protocol as ap
from tests._r1_support import Writer
from tests.test_approval_broker import PROPOSER_UID, World, run_decide
from tests.test_mission_runner_approval_context import (  # noqa: F401 (fixtures)
    CountingDispatcher,
    env,
    ledger,
    make_runner,
    mission_id,
    operator_sets,
    rt,
    tier3_step,
)

ROUTE = "d" * 64
DISPATCH = ap.build_dispatch("/usr/bin/codex")


class Spy:
    """Wraps the store so the test sees the exact id CONSUME returned."""

    def __init__(self, store):
        self.store, self.replies = store, []

    def consume(self, *a, **k):
        reply = self.store.consume(*a, **k)
        self.replies.append(reply)
        return reply


def propose_for(store, mission, step, index=0, peer=PROPOSER_UID, **over):
    sid = step_id_for(step, index)
    fields = dict(mission_id=mission, index=index, step_id=sid, gate="G4",
                  effective_risk_tier=3, approval_content_sha256=_approval_content_sha256(step, 3),
                  step=step, reasons=gate4_reasons(step, 3, None), route_digest=ROUTE,
                  dispatch=DISPATCH)
    fields.update(over)
    body = ab.route_challenge_body(**fields)
    reply = store.propose(peer, body.canonical_bytes())
    assert reply["status"] == "OK", reply
    return reply["challenge_id"]


def approver_for(store, cid, peer=PROPOSER_UID):
    return ab.StoreApprover(store, cid, peer_uid=peer, route_digest=ROUTE, dispatch=DISPATCH)


def approval_payloads(db_path, correlation_id):
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(
            "SELECT decision, actor, reason, payload_json FROM audit_log "
            "WHERE correlation_id = ? AND phase = 'approval' ORDER BY seq",
            (correlation_id,)).fetchall()
    finally:
        conn.close()


@pytest.fixture
def broker(tmp_path):
    world = World()
    return world, world.store(str(tmp_path / "approval.sqlite3"))


def run_once(rt, ledger, mission_id, approver, step):
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    dispatcher = CountingDispatcher()
    runner = make_runner(rt, mission_id, ledger, dispatcher, approver)
    return runner, runner.run_step(dict(step), 0), dispatcher


def test_gov1800_r1_path_stores_the_consumed_apr_id(rt, ledger, mission_id, broker, tmp_path):
    world, store = broker
    # Own MonkeyPatch, undone before the env fixture's safety_patch context
    # exits. The function-scoped monkeypatch is torn down after that context,
    # so patching core.safety_binding through it would put the fixture's
    # disposable pin_directory back into the module for every later test.
    with pytest.MonkeyPatch.context() as monkeypatch:
        _r1_path_case(world, store, ledger, mission_id, tmp_path, monkeypatch)


def _r1_path_case(world, store, ledger, mission_id, tmp_path, monkeypatch):
    w = Writer(tmp_path / "r1", monkeypatch)
    try:
        # The writer's enrollment replaces the safety binding: point a fresh
        # Runtime at the enrolled safety DB and HALT, then route its audit
        # through the R1 client (StateClient -> StateWriter).
        monkeypatch.setenv("JARVIS_SAFETY_DB", str(w.db))
        monkeypatch.setenv("JARVIS_HALT_FILE", str(w.halt))
        from core.bootstrap import Runtime
        rt = Runtime()
        rt.audit = sc.RemoteAuditLog(w.client, w.paths.audit)  # the R1 audit path
        step = tier3_step()
        cid = propose_for(store, mission_id, step)
        decided = run_decide(store.db_path, cid, world)
        spy = Spy(store)
        _, outcome, dispatcher = run_once(rt, ledger, mission_id, approver_for(spy, cid), step)
        assert outcome.status is StepStatus.DISPATCHED, outcome.reason
        assert len(dispatcher.calls) == 1
        (consumed,) = [r["decision_id"] for r in spy.replies if r["status"] == "OK"]
        (decision, actor, reason, payload_json), = approval_payloads(w.paths.audit,
                                                                     outcome.correlation_id)
        payload = json.loads(payload_json)
        assert set(payload) == {"approval_binding", "approval_id"}
        assert payload["approval_id"] == consumed == decided.decision_id
        assert payload["approval_id"].startswith("apr_")
        assert f"approval-binding sha256={payload['approval_binding']}" in reason
        assert decision == "approve"
    finally:
        w.close()


def test_gov1800_local_path_and_refusal_records_null_id(rt, ledger, mission_id, broker):
    world, store = broker
    step = tier3_step()
    cid = propose_for(store, mission_id, step)
    _, outcome, dispatcher = run_once(rt, ledger, mission_id, approver_for(store, cid), step)
    # not decided yet: the broker refuses, nothing dispatches
    assert outcome.status is StepStatus.DENIED and dispatcher.calls == []
    (decision, actor, reason, payload_json), = rt.audit.conn.execute(
        "SELECT decision, actor, reason, payload_json FROM audit_log "
        "WHERE correlation_id = ? AND phase = 'approval'", (outcome.correlation_id,)).fetchall()
    payload = json.loads(payload_json)
    assert payload["approval_id"] is None and decision == "deny" and actor == "UNKNOWN"
    assert "approval-decision-id=" not in reason


def test_f102_single_use_content_and_peer_binding_through_the_runner(
        rt, ledger, mission_id, broker):
    world, store = broker
    step = tier3_step()
    cid = propose_for(store, mission_id, step)
    run_decide(store.db_path, cid, world)
    # another peer cannot spend it
    _, out, d = run_once(rt, ledger, mission_id, approver_for(store, cid, peer=PROPOSER_UID + 1),
                         step)
    assert out.status is StepStatus.DENIED and d.calls == []
    # a different step (content) cannot spend it, and it is invalidated
    other = tier3_step(args={"target": "elsewhere"})
    _, out, d = run_once(rt, ledger, mission_id, approver_for(store, cid), other)
    assert out.status is StepStatus.DENIED and d.calls == []
    assert store.status(cid) == {"status": "OK", "state": "invalidated"}


def test_f102_spent_challenge_is_single_use_through_the_runner(rt, ledger, mission_id, broker):
    world, store = broker
    step = tier3_step()
    cid = propose_for(store, mission_id, step)
    run_decide(store.db_path, cid, world)
    approver = approver_for(store, cid)
    _, first, d1 = run_once(rt, ledger, mission_id, approver, step)
    assert first.status is StepStatus.DISPATCHED and len(d1.calls) == 1
    assert approver(dict(step), gate4_reasons(step, 3, None),
                    context=type("C", (), dict(mission_id=mission_id, index=0,
                                               step_id=step_id_for(step, 0), gate="G4",
                                               effective_risk_tier=3,
                                               approval_content_sha256=_approval_content_sha256(
                                                   step, 3)))()) == (
        False, "approval broker: already spent", None)


def test_f102_unavailable_broker_denies_with_zero_dispatch(rt, ledger, mission_id, broker):
    class Down:
        def consume(self, *a, **k):
            raise OSError("broker socket gone")

    step = tier3_step()
    _, out, d = run_once(rt, ledger, mission_id, approver_for(Down(), "0" * 32), step)
    assert out.status is StepStatus.DENIED and d.calls == []


@pytest.mark.parametrize("field,value", [("approval_id", "apr_X\n"), ("approval_id", "a" * 65),
                                         ("approval_id", 7), ("approval_binding", "A" * 64),
                                         ("approval_binding", "a" * 63)])
def test_gov1800_r1_schema_checks_the_structured_fields(field, value):
    from core import state_protocol as sp
    args = {"phase": "APPROVAL", "correlation_id": "c", "decision": "approve", "reason": "r",
            "actor": "a", "approval_binding": "a" * 64, "approval_id": "apr_0123456789"}
    sp.validate_args("AUDIT_RECORD", dict(args))
    args[field] = value
    with pytest.raises(sp.ProtocolError):
        sp.validate_args("AUDIT_RECORD", args)