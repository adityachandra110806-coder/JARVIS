import threading

import pytest

from _approval_helpers import ENROLL, Clock, approve, consume, make_body, make_store
from jarvis_platform.approval.decide import Enrollment, FakeAuthenticator, decide
from jarvis_platform.approval.errors import AuthenticationError, BusyError, StoreError
from jarvis_platform.approval.store import DecisionStore


def proposed(st, uid=500, **over):
    body = make_body(**over)
    cid, _ = st.propose(body, uid)
    return cid, body


def test_happy_path_single_use(tmp_path):
    st, _ = make_store(tmp_path)
    cid, body = proposed(st)
    assert st.status(cid) == "pending"
    dec = approve(st, cid)
    assert dec.decision == "approved" and dec.principal == "aditya"
    ok, did, principal = consume(st, cid, body)
    assert ok and did == dec.decision_id and principal == "aditya"
    assert consume(st, cid, body) == (False, "already spent", None)


def test_not_approved_pending_denied(tmp_path):
    st, _ = make_store(tmp_path)
    cid, body = proposed(st)
    assert consume(st, cid, body)[1] == "not approved"
    approve(st, cid, typed="no")
    assert st.status(cid) == "denied"
    assert consume(st, cid, body)[1] == "challenge is denied"


def test_wrong_confirmation_denies_and_exact_phrase_needed(tmp_path):
    st, _ = make_store(tmp_path)
    cid, _ = proposed(st)
    dec = approve(st, cid, typed="APPROVE 00000000")
    assert dec.decision == "denied"


def test_expiry_at_ttl_equality(tmp_path):
    st, clock = make_store(tmp_path)
    cid, body = proposed(st)
    approve(st, cid)
    clock.t += 900  # now == expires -> deny
    assert consume(st, cid, body) == (False, "expired", None)
    assert st.status(cid) == "expired"


def test_valid_just_before_expiry(tmp_path):
    st, clock = make_store(tmp_path)
    cid, body = proposed(st)
    approve(st, cid)
    clock.t += 899.9
    assert consume(st, cid, body)[0] is True


def test_pending_expires_at_600(tmp_path):
    st, clock = make_store(tmp_path)
    cid, _ = proposed(st)
    clock.t += 600
    with pytest.raises(StoreError):
        approve(st, cid)
    assert st.status(cid) == "expired"


def test_boot_id_change(tmp_path):
    boot = ["b1"]
    clock = Clock()
    st = DecisionStore(str(tmp_path / "x.db"), clock=clock, boot_id=lambda: boot[0],
                       epoch=lambda: "e")
    cid, body = proposed(st)
    approve(st, cid)
    boot[0] = "b2"
    assert consume(st, cid, body) == (False, "boot id changed", None)


def test_epoch_change_on_restart(tmp_path):
    st, clock = make_store(tmp_path, epoch="e1")
    cid, body = proposed(st)
    cid2, _ = proposed(st, mission_id="m2")
    approve(st, cid2)
    st2, _ = make_store(tmp_path, clock=clock, epoch="e2")
    assert st2.get(cid)["state"] == "expired"
    assert st2.get(cid2)["state"] == "expired"
    assert consume(st2, cid2, body)[0] is False


def test_revoked_generation(tmp_path):
    st, _ = make_store(tmp_path)
    cid, body = proposed(st)
    approve(st, cid)
    ok, reason, _ = consume(st, cid, body, live=lambda p, g: False)
    assert (ok, reason) == (False, "enrollment revoked")
    assert st.status(cid) == "invalidated"


def test_generation_checker_raising_denies(tmp_path):
    st, _ = make_store(tmp_path)
    cid, body = proposed(st)
    approve(st, cid)

    def boom(p, g):
        raise RuntimeError
    assert consume(st, cid, body, live=boom)[0] is False


def test_caps_per_peer_and_total(tmp_path):
    st, _ = make_store(tmp_path)
    for i in range(8):
        st.propose(make_body(index=i), 500)
    with pytest.raises(BusyError):
        st.propose(make_body(index=99), 500)
    for uid in range(600, 607):
        for i in range(8):
            st.propose(make_body(index=i), uid)
    assert len(st.list_pending()) == 64
    with pytest.raises(BusyError):
        st.propose(make_body(), 9999)


def test_cap_frees_after_expiry(tmp_path):
    st, clock = make_store(tmp_path)
    for i in range(8):
        st.propose(make_body(index=i), 500)
    clock.t += 600
    st.propose(make_body(), 500)


def test_digest_mismatch_invalidates(tmp_path):
    st, _ = make_store(tmp_path)
    cid, body = proposed(st)
    approve(st, cid)
    other = make_body(step={"action": "evil"})
    assert consume(st, cid, other) == (False, "digest mismatch", None)
    assert st.status(cid) == "invalidated"
    assert consume(st, cid, body)[0] is False


def test_g4_cannot_be_spent_as_g5(tmp_path):
    st, _ = make_store(tmp_path)
    cid, body = proposed(st)
    approve(st, cid)
    assert consume(st, cid, body, gate="G5")[1] == "digest mismatch"


def test_halt_present_denies_without_spending(tmp_path):
    st, _ = make_store(tmp_path)
    cid, body = proposed(st)
    approve(st, cid)
    assert consume(st, cid, body, halt=lambda: True)[1] == "halt present"
    assert st.status(cid) == "approved"


def test_halt_unreadable_denies(tmp_path):
    st, _ = make_store(tmp_path)
    cid, body = proposed(st)
    approve(st, cid)

    def boom():
        raise OSError
    assert consume(st, cid, body, halt=boom)[0] is False


def test_concurrent_consume_exactly_one_wins(tmp_path):
    st, _ = make_store(tmp_path)
    cid, body = proposed(st)
    approve(st, cid)
    results = []
    barrier = threading.Barrier(8)

    def worker():
        barrier.wait()
        results.append(consume(st, cid, body))
    ts = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sum(1 for r in results if r[0]) == 1
    assert sum(1 for r in results if r == (False, "already spent", None)) == 7


def test_decide_cannot_redecide(tmp_path):
    st, _ = make_store(tmp_path)
    cid, _ = proposed(st)
    approve(st, cid)
    with pytest.raises(StoreError):
        approve(st, cid)


# ---- decide helper ------------------------------------------------------

def test_decide_principal_only_from_enrollment(tmp_path):
    st, _ = make_store(tmp_path)
    cid, _ = proposed(st)
    with pytest.raises(AuthenticationError):
        approve(st, cid, uid=4242)
    with pytest.raises(AuthenticationError):
        approve(st, cid, uid=None)
    assert st.status(cid) == "pending"
    other = Enrollment({7: ("operator2", 3)}, {"operator2": 3})
    assert approve(st, cid, uid=7, enrollment=other).principal == "operator2"


def test_decide_auth_failure_writes_nothing(tmp_path):
    st, _ = make_store(tmp_path)
    cid, _ = proposed(st)
    with pytest.raises(AuthenticationError):
        approve(st, cid, auth=FakeAuthenticator(ok=False))
    assert st.status(cid) == "pending"


def test_decide_revoked_enrollment(tmp_path):
    st, _ = make_store(tmp_path)
    cid, _ = proposed(st)
    stale = Enrollment({1001: ("aditya", 1)}, {"aditya": 2})
    with pytest.raises(AuthenticationError):
        approve(st, cid, enrollment=stale)


def test_decide_windows_always_denies(tmp_path):
    st, _ = make_store(tmp_path)
    cid, _ = proposed(st)
    with pytest.raises(AuthenticationError):
        decide(st, cid, sudo_uid=1001, enrollment=ENROLL, authenticator=FakeAuthenticator(),
               tty="t", boot_id="b", read_line=lambda: "APPROVE x", platform_ok=False)
    assert st.status(cid) == "pending"


def test_decide_logs_and_renders(tmp_path):
    import io
    st, _ = make_store(tmp_path)
    cid, _ = proposed(st)
    out, logged = io.StringIO(), []
    row = st.get(cid)
    dec = decide(st, cid, sudo_uid=1001, enrollment=ENROLL, authenticator=FakeAuthenticator(),
                 tty="pts/9", boot_id="boot1", out=out, log=logged.append, platform_ok=True,
                 read_line=lambda: "APPROVE " + row["full_digest"][:8])
    assert logged == [dec] and dec.tty == "pts/9"
    text = out.getvalue()
    assert row["full_digest"] in text and "needs approval" in text and "APPROVE" in text


def test_enrollment_from_json():
    e = Enrollment.from_json('{"principals":[{"uid":5,"principal":"a","generation":2}]}')
    assert e.lookup(5) == ("a", 2) and e.generation_live("a", 2) and not e.generation_live("a", 1)
