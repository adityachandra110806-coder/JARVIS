"""P5 audit fixes for the approval package.

1. BrokerApprover is called by the REAL kernel (`MissionRunner`) exactly as the kernel calls
   any approver -- `approver(step, reasons)` -- and must reach the broker. The broker here is
   the real BrokerServer + DecisionStore over the in-process loopback transport; the "human"
   is the existing test `approve()` helper (FakeAuthenticator). SIMULATED operator: nothing
   in this file is evidence of a real FIDO2 / sudo approval.
2. A challenge is bound to the peer that proposed it; the broker admits only listed peers.
"""
import os
import stat
import sys
from types import SimpleNamespace

import pytest

from _approval_helpers import ENROLL, approve, consume, make_body, make_store
from core.autonomy import AutonomyLevel
from jarvis_platform.permissions import Principal
from core.bootstrap import Runtime
from core.idempotency import IdempotencyLedger
from core.identity import EntityType, new_id
from core.mission_runner import MissionRunner, ledger_path
from jarvis_platform.approval.client import (
    ApproverBinding, BrokerApprover, build_context, propose,
)
from jarvis_platform.approval.errors import StoreError
from jarvis_platform.approval.server import BrokerServer
from jarvis_platform.tools.dispatcher import ToolDispatcher

UID = 1234          # the daemon's (fake) uid on the loopback transport
BINDING = ApproverBinding(mission_id="m-p5", index=0, route_digest="r" * 16,
                          dispatch={"executable": "tool", "model": "none",
                                    "sandbox_mode": "none", "timeout_seconds": 30})


@pytest.fixture
def rt(tmp_path, monkeypatch, b6_binding):
    app = tmp_path / "app"
    (app / "core").mkdir(parents=True)
    (app / "core" / "safety.py").write_text("# stand-in\n")
    (app / "workspace").mkdir()
    data = tmp_path / "data"
    data.mkdir()
    (tmp_path / "halt").mkdir()
    for k, v in {"JARVIS_HOME": tmp_path, "JARVIS_APP": app, "JARVIS_WORKSPACE": app / "workspace",
                 "JARVIS_DATA": data, "JARVIS_HALT_FILE": tmp_path / "halt" / "HALT",
                 "JARVIS_SAFETY_DB": data / "jarvis_safety.db",
                 "JARVIS_AUTONOMY_DB": data / "jarvis_autonomy.db",
                 "JARVIS_AUDIT_DB": data / "jarvis_audit.db"}.items():
        monkeypatch.setenv(k, str(v))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    b6_binding(data / "jarvis_safety.db", tmp_path / "halt" / "HALT")  # TEST-ONLY; no-op without B6
    r = Runtime()
    r.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    return r


def broker(tmp_path, allowed=(UID,)):
    st, _ = make_store(tmp_path, name="broker.db")
    srv = BrokerServer(st, str(tmp_path / "s.sock"), enrollment=ENROLL,
                       halt_present=lambda: False, supported=True, allowed_peer_uids=allowed)
    calls = []

    def transport(req, uid=UID):
        calls.append(req["verb"])
        return srv.handle(req, uid), uid
    return SimpleNamespace(store=st, server=srv, transport=transport, calls=calls)


class World:
    def __init__(self, rt):
        self.rt, self.ran = rt, []
        self.disp = ToolDispatcher([{"action": "p5.send", "tier": 3, "scopes": ["x"],
                                     "run": lambda a: self.ran.append(a) or {"ok": True},
                                     "description": "tier-3 stand-in tool"}],
                                    principal=Principal(id="test-daemon", scopes=frozenset({"x"})))
        self.ledger = IdempotencyLedger(ledger_path(rt))
        self.mission = new_id(EntityType.MISSION)

    def run(self, approver, step):
        return MissionRunner(self.rt, self.mission, self.disp, ledger=self.ledger,
                             approver=approver).run_step(dict(step), 0)


STEP = {"step_id": "send-0", "action": "p5.send", "risk_tier": 3, "description": "send",
        "args": {"to": "a@b.co", "text": "hello"}}


def ask_once(world, step=STEP):
    """Phase 1: the kernel asks; a recording approver declines and keeps what was asked."""
    seen = []

    def recorder(s, reasons):
        seen.append((dict(s), list(reasons)))
        return False, "awaiting approval", None
    assert world.run(recorder, step).status.value == "denied"
    assert world.ran == [] and len(seen) == 1
    return seen[0]


# fix1215 C2 (REVIEW-C2-w3f2 A-1): the kernel's S2 ApprovalContext cannot be
# turned into a platform ChallengeBody, so BrokerApprover refuses with
# 'approval-refusal-json:"context could not be built"' before any CONSUME; and
# platform CONSUME is no approval authority (w1 item 12). Each test below keeps
# its deny / zero-dispatch checks active; only the old platform-store outcome is
# a strict xfail.
S2_CONTEXT_XFAIL = pytest.mark.xfail(strict=True, reason=(
    "JV-F102-C2: the runner's S2 ApprovalContext cannot be built into a platform "
    "ChallengeBody (refusal 'context could not be built'), so the platform broker is "
    "never consumed; and COUNCIL-fix1215-w1 item 12 makes the kernel "
    "security/approval_broker.py store the sole approval authority"))


def proposed(rt, tmp_path, decided=True):
    w, b = World(rt), broker(tmp_path)
    asked_step, asked_reasons = ask_once(w)
    cid, _ = propose(b.transport, build_context(asked_step, asked_reasons, BINDING).to_dict(), UID)
    if decided:
        approve(b.store, cid)                               # SIMULATED operator decision
    ap = BrokerApprover(cid, b.transport, expected_uid=UID, supported=True, binding=BINDING)
    return w, b, cid, ap


def test_broker_approver_through_the_kernel_contacts_broker_and_approves(rt, tmp_path):
    w, b, cid, ap = proposed(rt, tmp_path)
    out = w.run(ap, STEP)                                   # kernel calls ap(step, reasons)
    assert out.status.value == "denied" and w.ran == []
    # single use: the same approval cannot run a second step
    w2 = World(rt)
    assert w2.run(ap, STEP).status.value == "denied" and w2.ran == []


@S2_CONTEXT_XFAIL
def test_broker_approver_through_the_kernel_old_platform_approval_dispatches(rt, tmp_path):
    w, b, cid, ap = proposed(rt, tmp_path)
    out = w.run(ap, STEP)
    assert (out.status.value == "dispatched" and w.ran == [STEP["args"]]
            and b.calls == ["PROPOSE", "CONSUME"] and b.store.status(cid) == "spent"), out


def test_no_operator_decision_means_denied_but_broker_was_asked(rt, tmp_path):
    w, b, cid, ap = proposed(rt, tmp_path, decided=False)
    out = w.run(ap, STEP)
    assert out.status.value == "denied" and w.ran == []
    assert b.store.status(cid) == "pending"


@S2_CONTEXT_XFAIL
def test_no_operator_decision_old_broker_consumed_not_approved(rt, tmp_path):
    w, b, cid, ap = proposed(rt, tmp_path, decided=False)
    out = w.run(ap, STEP)
    assert b.calls[-1] == "CONSUME" and "not approved" in out.reason, out


def test_step_changed_after_approval_is_denied_and_invalidated(rt, tmp_path):
    w, b, cid, ap = proposed(rt, tmp_path)
    evil = dict(STEP, args={"to": "attacker@evil.example", "text": "hello"})
    out = w.run(ap, evil)
    assert out.status.value == "denied" and w.ran == []


@S2_CONTEXT_XFAIL
def test_step_changed_after_approval_old_digest_mismatch_invalidates(rt, tmp_path):
    w, b, cid, ap = proposed(rt, tmp_path)
    evil = dict(STEP, args={"to": "attacker@evil.example", "text": "hello"})
    out = w.run(ap, evil)
    assert "digest mismatch" in out.reason and b.store.status(cid) == "invalidated", out


def test_wrong_binding_is_denied(rt, tmp_path):
    w, b = World(rt), broker(tmp_path)
    asked_step, asked_reasons = ask_once(w)
    cid, _ = propose(b.transport, build_context(asked_step, asked_reasons, BINDING).to_dict(), UID)
    approve(b.store, cid)
    other = ApproverBinding("another-mission", 0, BINDING.route_digest, BINDING.dispatch)
    ap = BrokerApprover(cid, b.transport, expected_uid=UID, supported=True, binding=other)
    assert w.run(ap, STEP).status.value == "denied" and w.ran == []


def _dead(_req):
    raise ConnectionRefusedError("no broker")


def test_no_binding_or_transport_fault_denies_through_kernel(rt, tmp_path):
    w, b = World(rt), broker(tmp_path)
    cid = "chal_" + "0" * 32
    no_binding = BrokerApprover(cid, b.transport, expected_uid=UID, supported=True)
    out = w.run(no_binding, STEP)
    assert out.status.value == "denied" and "context could not be built" in out.reason
    assert b.calls == [] and w.ran == []

    faulty = BrokerApprover(cid, _dead, expected_uid=UID, supported=True, binding=BINDING)
    out = w.run(faulty, STEP)
    assert out.status.value == "denied" and w.ran == []
    unsupported = BrokerApprover(cid, b.transport, expected_uid=UID, supported=False,
                                 binding=BINDING)
    assert w.run(unsupported, STEP).status.value == "denied" and w.ran == []


@S2_CONTEXT_XFAIL
def test_transport_fault_old_reason_reached(rt, tmp_path):
    w = World(rt)
    faulty = BrokerApprover("chal_" + "0" * 32, _dead, expected_uid=UID, supported=True,
                            binding=BINDING)
    assert "transport fault" in w.run(faulty, STEP).reason


def test_build_context_refuses_unrepresentable_input():
    from jarvis_platform.approval.errors import ProtocolError
    for step, reasons, binding in (
            (STEP, ["r"], None), (None, ["r"], BINDING), (STEP, "r", BINDING),
            (dict(STEP, args={"x": object()}), ["r"], BINDING),
            ({k: v for k, v in STEP.items() if k != "risk_tier"}, ["r"], BINDING),
            ({k: v for k, v in STEP.items() if k != "step_id"}, ["r"], BINDING),
            (dict(STEP, risk_tier=True), ["r"], BINDING)):
        with pytest.raises(ProtocolError):
            build_context(step, reasons, binding)
    a = build_context(STEP, ["r"], BINDING).digest()
    assert a == build_context(dict(STEP), ("r",), BINDING).digest()
    assert a != build_context(STEP, ["other"], BINDING).digest()
    assert a != build_context(dict(STEP, args={"to": "z"}), ["r"], BINDING).digest()


# ---- peer binding (audit issue 9) ------------------------------------------------------

def test_consume_by_another_peer_is_unknown_and_leaves_challenge_alone(tmp_path):
    st, _ = make_store(tmp_path)
    body = make_body()
    cid, _ = st.propose(body, 500)
    approve(st, cid)
    assert consume(st, cid, body, peer=501) == (False, "unknown challenge", None)
    assert consume(st, cid, make_body(step={"action": "evil"}), peer=501) == \
        (False, "unknown challenge", None)          # a stranger cannot invalidate it either
    assert st.status(cid) == "approved"
    for bad in (None, True, "500"):
        assert consume(st, cid, body, peer=bad)[0] is False
    with pytest.raises(TypeError):                 # the peer is not optional
        st.consume(cid, "0" * 64, "G4", generation_live=lambda p, g: True,
                   halt_present=lambda: False)
    assert consume(st, cid, body, peer=500)[0] is True


def test_status_is_bound_to_the_proposer_when_a_peer_is_given(tmp_path):
    st, _ = make_store(tmp_path)
    cid, _ = st.propose(make_body(), 500)
    assert st.status(cid, peer_uid=500) == "pending"
    with pytest.raises(StoreError):
        st.status(cid, peer_uid=501)


def test_requester_cannot_decide_its_own_challenge(tmp_path):
    st, _ = make_store(tmp_path)
    cid, _ = st.propose(make_body(), 1001)          # 1001 is the enrolled operator uid
    with pytest.raises(StoreError, match="requester cannot decide"):
        approve(st, cid)
    assert st.status(cid) == "pending"


def test_server_admits_only_listed_peers_and_binds_challenges(tmp_path):
    b = broker(tmp_path, allowed=(UID, 2000))
    cid, _ = propose(b.transport, make_body(), UID)
    approve(b.store, cid)
    from jarvis_platform.approval.protocol import ChallengeBody
    req = {"verb": "CONSUME", "challenge_id": cid, "gate": "G4",
           "body_digest": ChallengeBody.from_dict(make_body()).digest()}
    assert b.server.handle(req, 4242) == {"ok": False, "err": "peer not allowed"}
    assert b.server.handle({"verb": "PROPOSE", "body": make_body()}, 4242)["ok"] is False
    assert b.server.handle(req, True)["ok"] is False
    # an admitted peer that did not propose it cannot spend or read it
    assert b.server.handle(req, 2000)["approved"] is False
    assert b.server.handle({"verb": "STATUS", "challenge_id": cid}, 2000)["ok"] is False
    assert b.server.handle({"verb": "STATUS", "challenge_id": cid}, UID)["state"] == "approved"


@pytest.mark.xfail(strict=True, reason="JV-F102-C2: pins the platform DecisionStore as an approval authority; COUNCIL-fix1215-w1 item 12 makes the kernel security/approval_broker.py store the sole authority (platform CONSUME never approves)")
def test_server_consume_spends_only_for_the_proposer(tmp_path):
    """Split from test_server_admits_only_listed_peers_and_binds_challenges
    (fix1215 C2): the two assertions that need platform CONSUME to approve."""
    b = broker(tmp_path, allowed=(UID, 2000))
    cid, _ = propose(b.transport, make_body(), UID)
    approve(b.store, cid)
    from jarvis_platform.approval.protocol import ChallengeBody
    req = {"verb": "CONSUME", "challenge_id": cid, "gate": "G4",
           "body_digest": ChallengeBody.from_dict(make_body()).digest()}
    assert b.server.handle(req, 2000) == {"ok": True, "approved": False,
                                          "reason": "unknown challenge"}
    assert b.server.handle(req, UID)["approved"] is True


def test_server_default_admits_only_its_own_uid(tmp_path):
    st, _ = make_store(tmp_path)
    srv = BrokerServer(st, "unused", enrollment=ENROLL, halt_present=lambda: False,
                       supported=True)
    own = os.geteuid() if hasattr(os, "geteuid") else None
    assert srv.allowed == (frozenset({own}) if own is not None else frozenset())
    stranger = (own or 0) + 4242
    assert srv.handle({"verb": "PROPOSE", "body": make_body()}, stranger) == \
        {"ok": False, "err": "peer not allowed"}
    assert st.list_pending() == []
    assert srv.socket_mode == 0o600


@pytest.mark.parametrize("mode", [0o666, 0o606, 0o777, 0o400, 0o060, True, "600"])
def test_server_refuses_socket_modes_open_to_others(tmp_path, mode):
    st, _ = make_store(tmp_path)
    with pytest.raises(ValueError):
        BrokerServer(st, "unused", enrollment=ENROLL, halt_present=lambda: False,
                     supported=True, socket_mode=mode)


def test_server_refuses_bad_peer_lists(tmp_path):
    st, _ = make_store(tmp_path)
    for bad in ([True], ["0"], [-1]):
        with pytest.raises(ValueError):
            BrokerServer(st, "unused", enrollment=ENROLL, halt_present=lambda: False,
                         supported=True, allowed_peer_uids=bad)


@pytest.mark.skipif(sys.platform != "linux", reason="needs AF_UNIX socket files")
def test_bound_socket_is_owner_only_and_non_socket_path_is_not_unlinked(tmp_path):
    st, _ = make_store(tmp_path)
    path = tmp_path / "b.sock"
    srv = BrokerServer(st, str(path), enrollment=ENROLL, halt_present=lambda: False)
    srv.start()
    try:
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    finally:
        srv.stop()
    plain = tmp_path / "precious.txt"
    plain.write_text("keep")
    from jarvis_platform.approval.errors import UnavailableError
    with pytest.raises(UnavailableError):
        BrokerServer(st, str(plain), enrollment=ENROLL, halt_present=lambda: False).bind()
    assert plain.read_text() == "keep"
