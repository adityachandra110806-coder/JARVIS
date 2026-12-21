import os
import sys

import pytest

from _approval_helpers import ENROLL, approve, make_body, make_store
from jarvis_platform.approval.client import BrokerApprover, UnixTransport, propose
from jarvis_platform.approval.decide import Enrollment
from jarvis_platform.approval.errors import MalformedApproval, UnavailableError
from jarvis_platform.approval.protocol import ChallengeBody
from jarvis_platform.approval.server import NOT_AN_AUTHORITY, BrokerServer

linux_only = pytest.mark.skipif(sys.platform != "linux", reason="needs AF_UNIX + SO_PEERCRED")
UID = 1234


def server(tmp_path, halt=lambda: False, verbs=None):
    st, clock = make_store(tmp_path)
    kw = {} if verbs is None else {"verbs": verbs}
    if sys.platform != "linux":  # loopback tests: admit the fake peer explicitly
        kw["allowed_peer_uids"] = {UID}
    else:
        kw["allowed_peer_uids"] = {UID, os.getuid()}
    return BrokerServer(st, str(tmp_path / "s.sock"), enrollment=ENROLL, halt_present=halt,
                        supported=True, **kw), st


def other_enrollment(uid):
    from jarvis_platform.approval.decide import Enrollment
    return Enrollment({uid: ("alice", 1)}, {"alice": 1})


def loop_transport(srv, uid=UID):
    return lambda req: (srv.handle(req, uid), uid)


def test_windows_always_denies():
    ap = BrokerApprover("chal_" + "0" * 32, lambda r: (_ for _ in ()).throw(AssertionError),
                        expected_uid=1, supported=False)
    assert ap(context=make_body()) == (False, "approval broker unavailable on this platform", None)


def test_server_refuses_when_unsupported(tmp_path):
    st, _ = make_store(tmp_path)
    with pytest.raises(UnavailableError):
        BrokerServer(st, "x", enrollment=ENROLL, halt_present=lambda: False, supported=False)


# fix1215 C2 (REVIEW-C2-w3f2 A-1): platform CONSUME is no approval authority
# (w1 item 12), so the deny checks below stay active and only the old platform
# store outcomes (approval, its own refusal reasons) are strict xfails.
PLATFORM_STORE_XFAIL = pytest.mark.xfail(strict=True, reason=(
    "JV-F102-C2: pins the platform DecisionStore as an approval authority (approving, or "
    "reaching its own refusal reason); COUNCIL-fix1215-w1 item 12 makes the kernel "
    "security/approval_broker.py store the sole authority (platform CONSUME never approves)"))

# Council w19 item 5 (R1-w6c F-1): file-local enrollment whose principal matches
# the positive expectation in test_end_to_end_old_platform_store_approves, so
# that strict xfail XPASSes (and fails the run) if the platform store approves.
NEUTRAL_ENROLL = Enrollment({1001: ("alice", 1)}, {"alice": 1})


def approved_challenge(tmp_path, halt=lambda: False):
    srv, st = server(tmp_path, halt=halt)
    t = loop_transport(srv)
    cid, _ = propose(t, make_body(), UID)
    approve(st, cid, enrollment=NEUTRAL_ENROLL)
    return st, cid, BrokerApprover(cid, t, expected_uid=UID, supported=True)


def test_end_to_end_via_loopback_transport(tmp_path):
    st, cid, ap = approved_challenge(tmp_path)
    assert ap(context=make_body())[0] is False  # platform store never approves
    assert ap(context=make_body())[0] is False  # replay


@PLATFORM_STORE_XFAIL
def test_end_to_end_old_platform_store_approves(tmp_path):
    st, cid, ap = approved_challenge(tmp_path)
    ok, did, principal = ap(context=make_body())
    assert ok and principal == "alice" and did.startswith("dec_")


def test_mutated_context_denied_and_invalidated(tmp_path):
    st, cid, ap = approved_challenge(tmp_path)
    assert ap(context=make_body(step={"action": "x"}))[0] is False


@PLATFORM_STORE_XFAIL
def test_mutated_context_old_digest_mismatch_invalidates(tmp_path):
    st, cid, ap = approved_challenge(tmp_path)
    assert (ap(context=make_body(step={"action": "x"})) == (False, "digest mismatch", None)
            and st.status(cid) == "invalidated")


def test_wrong_peer_uid_denied(tmp_path):
    srv, st = server(tmp_path)
    cid, _ = propose(loop_transport(srv), make_body(), UID)
    approve(st, cid)
    ap = BrokerApprover(cid, loop_transport(srv, uid=999), expected_uid=UID, supported=True)
    assert ap(context=make_body())[0] is False
    # JV-MNT-1206: exact result. The wrong peer is refused, so the approval is NOT consumed.
    assert st.status(cid) == "approved"


@pytest.mark.parametrize("exc", [OSError("x"), TimeoutError(), ConnectionRefusedError()])
def test_transport_faults_deny(exc):
    def bad(_r):
        raise exc
    ap = BrokerApprover("chal_" + "0" * 32, bad, expected_uid=1, supported=True)
    ok, reason, p = ap(context=make_body())
    assert ok is False and p is None


@pytest.mark.parametrize("reply", [None, [], {}, {"ok": "yes"}, {"ok": True},
                                   {"ok": True, "approved": True},
                                   {"ok": True, "approved": True, "decision_id": "d",
                                    "principal": "p", "extra": 1},
                                   {"ok": True, "approved": False},
                                   {"ok": False}])
def test_malformed_reply_blocks(reply):
    ap = BrokerApprover("chal_" + "0" * 32, lambda r: (reply, 1), expected_uid=1, supported=True)
    with pytest.raises(MalformedApproval):
        ap(context=make_body())


def test_no_dispatch_on_denial_paths_return_false():
    ap = BrokerApprover("nope", lambda r: ({}, 1), expected_uid=1, supported=True)
    assert ap(context=make_body())[0] is False
    ap = BrokerApprover("chal_" + "0" * 32, lambda r: ({}, 1), expected_uid=1, supported=True)
    assert ap(context={"bad": 1})[0] is False


def test_server_handle_rejects_garbage_and_foreign_verbs(tmp_path):
    srv, st = server(tmp_path)
    for raw in (None, [], {"verb": "RAISE"}, {"verb": "LIST"}, {"verb": "PROPOSE", "body": {}}):
        r = srv.handle(raw, UID)
        assert r["ok"] is False
    assert st.list_pending() == []


def test_operator_server_show_list(tmp_path):
    srv, st = server(tmp_path)
    cid, _ = propose(loop_transport(srv), make_body(), UID)
    op = BrokerServer(st, "unused", enrollment=ENROLL, halt_present=lambda: False,
                      verbs={"SHOW", "LIST"}, supported=True, allowed_peer_uids={1})
    assert op.handle({"verb": "LIST"}, 1)["pending"][0]["challenge_id"] == cid
    assert "needs approval" in op.handle({"verb": "SHOW", "challenge_id": cid}, 1)["rendered"]
    assert op.handle({"verb": "CONSUME", "challenge_id": cid, "gate": "G4",
                      "body_digest": "0" * 64}, 1)["ok"] is False


def test_propose_busy(tmp_path):
    srv, st = server(tmp_path)
    t = loop_transport(srv)
    for i in range(8):
        propose(t, make_body(index=i), UID)
    assert srv.handle({"verb": "PROPOSE", "body": make_body(index=50)}, UID) == \
        {"ok": False, "err": "busy"}


def test_halt_denies_via_server(tmp_path):
    st, cid, ap = approved_challenge(tmp_path, halt=lambda: True)
    assert ap(context=make_body())[0] is False


@PLATFORM_STORE_XFAIL
def test_halt_old_platform_reason_halt_present(tmp_path):
    st, cid, ap = approved_challenge(tmp_path, halt=lambda: True)
    assert ap(context=make_body()) == (False, "halt present", None)


@linux_only
def test_real_socket_end_to_end(tmp_path):
    srv, st = server(tmp_path)
    srv.start()
    try:
        me = os.getuid()
        t = UnixTransport(str(tmp_path / "s.sock"))
        cid, _ = propose(t, make_body(), me)
        approve(st, cid, uid=me + 1, enrollment=other_enrollment(me + 1))
        assert st.status(cid) == "approved"
        ap = BrokerApprover(cid, t, expected_uid=me)
        assert ap(context=make_body()) == (False, NOT_AN_AUTHORITY, None)
        assert st.status(cid) == "approved"
        assert ap(context=make_body()) == (False, NOT_AN_AUTHORITY, None)
        assert st.status(cid) == "approved"
    finally:
        srv.stop()


@linux_only
def test_real_socket_wrong_peer_uid_and_missing_socket(tmp_path):
    srv, st = server(tmp_path)
    srv.start()
    try:
        t = UnixTransport(str(tmp_path / "s.sock"))
        cid, _ = propose(t, make_body(), os.getuid())
        approve(st, cid, uid=os.getuid() + 1, enrollment=other_enrollment(os.getuid() + 1))
        ap = BrokerApprover(cid, t, expected_uid=os.getuid() + 1)
        assert ap(context=make_body())[0] is False
    finally:
        srv.stop()
    ap = BrokerApprover("chal_" + "0" * 32, UnixTransport(str(tmp_path / "none.sock")),
                        expected_uid=os.getuid())
    assert ap(context=make_body())[0] is False


@linux_only
def test_real_socket_garbage_and_oversize(tmp_path):
    import socket
    srv, st = server(tmp_path)
    srv.start()
    try:
        for payload in (b"\x00\x00\x00\x05abc", b"\xff\xff\xff\xff", b"\x00\x00\x00\x03{x}"):
            s = socket.socket(socket.AF_UNIX)
            s.connect(str(tmp_path / "s.sock"))
            s.sendall(payload)
            s.shutdown(socket.SHUT_WR)
            s.settimeout(5)
            data = s.recv(4096)
            s.close()
            assert b'"ok":false' in data
        assert st.list_pending() == []
    finally:
        srv.stop()
