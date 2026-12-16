"""fix1215 C2 (COUNCIL-fix1215-w1 item 12, w10 item 1): kernel approval broker.

The kernel store (security/approval_broker.py) is the sole approval
authority. These tests pin: peer-credential binding on CONSUME, `apr_`
decision ids (JV-GOV-1800), the JV-SEC-1050 display protections at the
decision point (security/approval_decide.py), and the StoreApprover adapter
(Review B F4 shape, single use, content binding, fail closed).
Hermetic: injected clock, boot id, HALT and enrollment; no sockets.
"""

import inspect
import json

import pytest

from core.identity import is_canonical
from security import approval_broker as ab
from security import approval_protocol as ap
from security.approval_decide import DecideRefused, render_challenge
from tests.test_approval_broker import (
    BODY,
    PROPOSER_UID,
    World,
    make_body,
    proposed,
    rows,
    run_decide,
    state_of,
)

OTHER_UID = PROPOSER_UID + 7


@pytest.fixture
def world():
    return World()


@pytest.fixture
def db(tmp_path):
    return str(tmp_path / "approval.sqlite3")


def approve(store, world, body=BODY):
    cid = proposed(store, body)["challenge_id"]
    outcome = run_decide(store.db_path, cid, world)
    assert outcome.decision == "approved"
    return cid, outcome


# ------------------------------------------------- peer-credential binding

def test_consume_by_another_peer_is_unknown_and_leaves_the_challenge_alone(world, db):
    store = world.store(db)
    cid, outcome = approve(store, world)
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=OTHER_UID) == {
        "status": "DENIED", "reason": "unknown challenge"}
    # a foreign peer with a wrong digest cannot invalidate it either
    assert store.consume(cid, "c" * 64, "G4", peer_uid=OTHER_UID)["reason"] == "unknown challenge"
    assert state_of(db, cid) == "approved"
    ok = store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID)
    assert ok == {"status": "OK", "decision_id": outcome.decision_id, "principal": "aditya"}


@pytest.mark.parametrize("bad", [None, -1, True, "2001", 2.0, 2 ** 32])
def test_consume_without_a_valid_peer_uid_is_an_error(world, db, bad):
    store = world.store(db)
    cid, _ = approve(store, world)
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=bad) == {
        "status": "ERR", "reason": "malformed peer uid"}
    assert state_of(db, cid) == "approved"


def test_consume_requires_the_peer_uid_keyword():
    params = inspect.signature(ab.ApprovalStore.consume).parameters
    assert params["peer_uid"].kind is inspect.Parameter.KEYWORD_ONLY
    assert params["peer_uid"].default is inspect.Parameter.empty


# --------------------------------------------------- apr_ decision ids

def test_decision_ids_are_canonical_apr_ids_and_consume_returns_the_stored_id(world, db):
    store = world.store(db)
    cid, outcome = approve(store, world)
    assert outcome.decision_id.startswith("apr_") and is_canonical(outcome.decision_id)
    stored = rows(db, "SELECT decision_id FROM challenges WHERE challenge_id = ?", (cid,))
    assert stored[0]["decision_id"] == outcome.decision_id
    spent = store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID)
    assert spent["decision_id"] == outcome.decision_id


# ------------------------------------- JV-SEC-1050 at the decision point

def test_display_ids_are_json_string_literals_that_round_trip(world, db):
    store = world.store(db)
    body = make_body(mission_id='m "x"‮', step_id="s.1:a-b_c")
    cid = proposed(store, body)["challenge_id"]
    row = rows(db, "SELECT * FROM challenges WHERE challenge_id = ?", (cid,))[0]
    text = render_challenge(cid, row)
    mission = [l for l in text.split("\n") if l.startswith("mission_id: ")]
    step = [l for l in text.split("\n") if l.startswith("step_id: ")]
    assert len(mission) == 1 and len(step) == 1
    assert json.loads(mission[0][len("mission_id: "):]) == 'm "x"‮'
    assert json.loads(step[0][len("step_id: "):]) == "s.1:a-b_c"


@pytest.mark.parametrize("step_id", ["bad id", "x\ngate: G4  tier: 0", "a" * 65, "s/1", ""])
def test_malformed_step_id_display_is_refused_before_any_decision(world, db, step_id):
    store = world.store(db)
    try:
        body = make_body(step_id=step_id)
    except ap.ProtocolError:
        pytest.skip("not representable in a body at all")
    cid = proposed(store, body)["challenge_id"]
    out = []
    with pytest.raises(DecideRefused, match="malformed approval display"):
        run_decide(db, cid, world, out=out)
    assert out == [] and state_of(db, cid) == "pending"


def test_legitimate_step_ids_still_render_and_decide(world, db):
    store = world.store(db)
    for sid in ("STEP0000000000000001", "send-0", "rev.2:step_3"):
        cid = proposed(store, make_body(step_id=sid))["challenge_id"]
        assert run_decide(db, cid, world).decision == "approved"


# ------------------------------------------------------- StoreApprover

class Ctx:
    def __init__(self, body=BODY, **over):
        self.mission_id = body.mission_id
        self.index = body.index
        self.step_id = body.step_id
        self.correlation_id = "cor_0000000000"
        self.gate = body.gate
        self.effective_risk_tier = body.effective_risk_tier
        self.approval_content_sha256 = body.approval_content_sha256
        self.__dict__.update(over)


def approver(store, cid, peer=PROPOSER_UID):
    return ab.StoreApprover(store, cid, peer_uid=peer, route_digest=BODY.route_digest,
                            dispatch=dict(BODY.dispatch))


def call(ap_, body=BODY, ctx=None):
    return ap_(dict(BODY.step), list(BODY.reasons) if body is BODY else list(body.reasons),
               context=ctx if ctx is not None else Ctx(body))


def test_store_approver_shape_is_review_b_f4():
    assert ab.StoreApprover.__dict__["accepts_context"] is True
    ctx = inspect.signature(ab.StoreApprover.__call__).parameters["context"]
    assert ctx.kind is inspect.Parameter.KEYWORD_ONLY
    assert ctx.default is inspect.Parameter.empty


def test_route_challenge_body_matches_the_proposed_body():
    built = ab.route_challenge_body(
        mission_id=BODY.mission_id, index=BODY.index, step_id=BODY.step_id, gate="G4",
        effective_risk_tier=BODY.effective_risk_tier,
        approval_content_sha256=BODY.approval_content_sha256, step=dict(BODY.step),
        reasons=list(BODY.reasons), route_digest=BODY.route_digest,
        dispatch=dict(BODY.dispatch))
    assert built.digest() == BODY.digest()


def test_store_approver_approves_once_with_the_stored_decision_id(world, db):
    store = world.store(db)
    cid, outcome = approve(store, world)
    a = approver(store, cid)
    assert call(a) == (True, outcome.decision_id, "aditya")
    assert call(a) == (False, "approval broker: already spent", None)


def test_store_approver_content_binding_mismatch_denies_and_invalidates(world, db):
    store = world.store(db)
    cid, _ = approve(store, world)
    a = approver(store, cid)
    assert call(a, ctx=Ctx(effective_risk_tier=2)) == (
        False, "approval broker: digest mismatch", None)
    assert state_of(db, cid) == "invalidated"


def test_store_approver_other_peer_denies_without_touching_state(world, db):
    store = world.store(db)
    cid, _ = approve(store, world)
    assert call(approver(store, cid, peer=OTHER_UID)) == (
        False, "approval broker: unknown challenge", None)
    assert state_of(db, cid) == "approved"


def test_store_approver_fails_closed_without_context_or_broker(world, db):
    store = world.store(db)
    cid, _ = approve(store, world)
    a = approver(store, cid)
    with pytest.raises(TypeError):
        a(dict(BODY.step), list(BODY.reasons))  # context is required
    assert a(dict(BODY.step), list(BODY.reasons), context=None)[0] is False
    assert a(dict(BODY.step), list(BODY.reasons), context=object())[0] is False

    class Down:
        def consume(self, *a, **k):
            raise OSError("broker gone")
    assert approver(Down(), cid)(dict(BODY.step), list(BODY.reasons), context=Ctx()) == (
        False, "approval broker unavailable", None)
    world.halted = True
    assert call(a) == (False, "approval broker: halted", None)
    assert state_of(db, cid) == "approved"
