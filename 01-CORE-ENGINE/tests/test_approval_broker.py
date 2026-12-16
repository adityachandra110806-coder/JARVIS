"""S3 tests for security/approval_broker.py and security/approval_decide.py
(F-102 / F-118, Gate 4; COUNCIL-f102-impl-scope-1209-r1 section 6 row S3,
section 7 S3 list, required behaviour R2-R4).

FIDO2 hardware is NOT available. Nothing here exercises a FIDO2 touch, sudo
or PAM: the operator's OS authentication is represented by TEST STAND-INS
(an injected SUDO_UID environment, an injected tty and an injected typed
line). These stand-ins prove only what happens after the OS has
authenticated the operator. The installed touch tests (S6) remain NOT
TESTED until Aditya has the key.

The clock, boot id, HALT reader and enrollment are injected fakes. Every
store test uses a real SQLite file under tmp_path, including the concurrent
consume race, so it runs on Windows and Linux alike.
"""
from __future__ import annotations

import ast
import hashlib
import inspect
import os
import shutil
import sqlite3
import sys
import threading

import pytest

from security import approval_broker as ab
from security import approval_decide as ad
from security import approval_protocol as ap
from security.approval_broker import ApprovalStore, parse_enrollment
from security.approval_decide import DecideRefused, decide
from security.approval_protocol import ChallengeBody, ProtocolError

H1 = "a" * 64
H2 = "b" * 64
OPERATOR_UID = 1001
PROPOSER_UID = 2001
T0 = 1000.0


# ------------------------------------------------------------------ fakes

class Clock:
    def __init__(self, t: float = T0):
        self.t = t

    def __call__(self):
        return self.t


class World:
    """Injected environment: clock, boot id, HALT and enrollment."""

    def __init__(self):
        self.clock = Clock()
        self.boot = "boot-a"
        self.halted = False
        self.enrolled = [{"uid": OPERATOR_UID, "principal": "aditya", "generation": 1}]
        self.enrollment_error = None
        self.boot_error = None

    def boot_id_reader(self):
        if self.boot_error is not None:
            raise self.boot_error
        return self.boot

    def halt_reader(self):
        if isinstance(self.halted, BaseException):
            raise self.halted
        return self.halted

    def enrollment_loader(self):
        if self.enrollment_error is not None:
            raise self.enrollment_error
        return parse_enrollment(ap.canonical_json({"v": 1, "principals": self.enrolled}))

    def store(self, path, epoch=None):
        kwargs = {}
        if epoch is not None:
            kwargs["epoch_factory"] = lambda: epoch
        return ApprovalStore(
            str(path), clock=self.clock, boot_id_reader=self.boot_id_reader,
            halt_reader=self.halt_reader, enrollment_loader=self.enrollment_loader,
            **kwargs,
        )


def make_body(**over) -> ChallengeBody:
    fields = dict(
        gate="G4",
        mission_id="mission-1",
        index=2,
        step_id="STEP0000000000000001",
        step={"action": "run_python", "args": {"code": "print(1)"}, "side_effect_free": False},
        route_digest=H1,
        approval_content_sha256=H2,
        effective_risk_tier=3,
        reasons=("tier 3 requires human approval", "content sha256 prefix bbbbbbbbbbbbbbbb"),
        dispatch=ap.build_dispatch("/usr/bin/codex"),
    )
    fields.update(over)
    return ChallengeBody(**fields)


BODY = make_body()


@pytest.fixture
def world():
    return World()


@pytest.fixture
def db(tmp_path):
    return str(tmp_path / "approval.sqlite3")


def rows(db_path, sql="SELECT * FROM challenges", params=()):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def state_of(db_path, cid):
    return rows(db_path, "SELECT state FROM challenges WHERE challenge_id = ?", (cid,))[0]["state"]


def log_rows(db_path):
    return rows(db_path, "SELECT * FROM decision_log ORDER BY seq")


def run_decide(db_path, cid, world, *, line=None, env=None, tty="/dev/pts/3", out=None,
               read_line=None, enrollment_loader=None):
    """Operator stand-in: SUDO_UID env + tty + typed line (no FIDO2, no sudo)."""
    if env is None:
        env = {"SUDO_UID": str(OPERATOR_UID)}
    written = out if out is not None else []
    if read_line is None:
        if line is None:
            digest = rows(db_path, "SELECT full_sha256 FROM challenges WHERE challenge_id = ?",
                          (cid,))[0]["full_sha256"]
            line = f"APPROVE {digest[:8]}\n"
        read_line = lambda: line  # noqa: E731
    return decide(
        db_path, cid, env=env, tty_reader=lambda: tty,
        enrollment_loader=enrollment_loader or world.enrollment_loader,
        clock=world.clock, boot_id_reader=world.boot_id_reader,
        read_line=read_line, write=written.append,
    )


def proposed(store, body=BODY, peer=PROPOSER_UID):
    reply = store.propose(peer, body.canonical_bytes())
    assert reply["status"] == "OK", reply
    return reply


def approved(store, world, body=BODY):
    reply = proposed(store, body)
    outcome = run_decide(store.db_path, reply["challenge_id"], world)
    assert outcome.decision == "approved"
    return reply["challenge_id"], outcome


# ------------------------------------------------------------ happy path

def test_propose_decide_consume_spends_once(world, db):
    store = world.store(db)
    reply = proposed(store)
    cid = reply["challenge_id"]
    assert ab.CHALLENGE_ID_RE.match(cid)
    assert ap.SHA256_RE.match(reply["digest"])
    assert reply["expires_boottime"] == T0 + ap.PENDING_TTL_S
    row = rows(db)[0]
    assert row["state"] == "pending" and row["peer_uid"] == PROPOSER_UID
    assert row["body"] == BODY.canonical_bytes() and row["body_sha256"] == BODY.digest()
    assert ap.NONCE_RE.match(row["nonce"]) and row["boot_id"] == "boot-a"
    assert row["epoch"] == store.epoch
    assert row["full_sha256"] == ap.full_digest(BODY.digest(), row["nonce"], "boot-a",
                                                 store.epoch, T0 + ap.PENDING_TTL_S)
    assert reply["digest"] == row["full_sha256"]

    outcome = run_decide(db, cid, world)
    assert outcome.decision == "approved" and outcome.principal == "aditya"
    assert store.status(cid) == {"status": "OK", "state": "approved"}

    result = store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID)
    assert result == {"status": "OK", "decision_id": outcome.decision_id, "principal": "aditya"}
    assert state_of(db, cid) == "spent"


def test_nonces_and_ids_are_fresh_per_proposal(world, db):
    store = world.store(db)
    first, second = proposed(store), proposed(store)
    assert first["challenge_id"] != second["challenge_id"]
    assert first["digest"] != second["digest"]  # same body, fresh nonce
    nonces = {r["nonce"] for r in rows(db)}
    assert len(nonces) == 2


# ---------------------------------------------------------------- expiry

def test_consume_denied_at_decision_ttl_equality(world, db):
    store = world.store(db)
    cid, _ = approved(store, world)
    world.clock.t = T0 + ap.DECISION_TTL_S  # now == expires
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID) == {"status": "DENIED",
                                                         "reason": "decision expired"}
    assert state_of(db, cid) == "expired"
    world.clock.t = T0  # a clock that goes back cannot revive it
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID)["status"] == "DENIED"


def test_consume_allowed_just_before_decision_ttl(world, db):
    store = world.store(db)
    cid, _ = approved(store, world)
    world.clock.t = T0 + ap.DECISION_TTL_S - 0.001
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID)["status"] == "OK"


def test_decision_ttl_runs_from_decision_time(world, db):
    store = world.store(db)
    cid = proposed(store)["challenge_id"]
    world.clock.t = T0 + 500  # decided 500 s after the proposal
    run_decide(db, cid, world)
    row = rows(db)[0]
    assert row["decided_boottime"] == T0 + 500
    assert row["decision_expires_boottime"] == T0 + 500 + ap.DECISION_TTL_S
    world.clock.t = T0 + 500 + ap.DECISION_TTL_S
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID)["reason"] == "decision expired"


def test_decide_refused_at_pending_ttl_equality(world, db):
    store = world.store(db)
    cid = proposed(store)["challenge_id"]
    world.clock.t = T0 + ap.PENDING_TTL_S  # now == pending expiry
    with pytest.raises(DecideRefused, match="expired"):
        run_decide(db, cid, world)
    assert state_of(db, cid) == "pending" and log_rows(db) == []


def test_decide_allowed_just_before_pending_ttl(world, db):
    store = world.store(db)
    cid = proposed(store)["challenge_id"]
    world.clock.t = T0 + ap.PENDING_TTL_S - 0.001
    assert run_decide(db, cid, world).decision == "approved"


# ------------------------------------------------------- boot id / epoch

def test_boot_id_change_denies_and_expires(world, db):
    store = world.store(db)
    cid, _ = approved(store, world)
    world.boot = "boot-b"
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID) == {"status": "DENIED",
                                                         "reason": "boot id changed"}
    assert state_of(db, cid) == "expired"
    world.boot = "boot-a"
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID)["status"] == "DENIED"


def test_epoch_change_on_restart_expires_pending_and_approved(world, db):
    store = world.store(db, epoch="epoch-1")
    cid_approved, _ = approved(store, world)
    cid_pending = proposed(store)["challenge_id"]
    restarted = world.store(db, epoch="epoch-2")  # broker restart
    assert restarted.epoch == "epoch-2"
    assert state_of(db, cid_approved) == "expired"
    assert state_of(db, cid_pending) == "expired"
    assert restarted.consume(cid_approved, BODY.digest(), "G4", peer_uid=PROPOSER_UID)["status"] == "DENIED"
    with pytest.raises(DecideRefused):
        run_decide(db, cid_pending, world)


def test_superseded_broker_instance_cannot_spend(world, db):
    old = world.store(db, epoch="epoch-1")
    new = world.store(db, epoch="epoch-2")
    cid, _ = approved(new, world)
    # the old instance still runs with epoch-1: it must not spend an epoch-2 decision
    assert old.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID) == {"status": "DENIED",
                                                       "reason": "broker epoch changed"}
    assert old.propose(PROPOSER_UID, BODY.canonical_bytes())["status"] == "ERR"


def test_db_snapshot_restored_after_start_does_not_revive(world, tmp_path):
    db = str(tmp_path / "approval.sqlite3")
    snapshot = str(tmp_path / "snapshot.sqlite3")
    store = world.store(db, epoch="epoch-1")
    cid, _ = approved(store, world)
    shutil.copyfile(db, snapshot)  # snapshot holds an approved epoch-1 decision
    restarted = world.store(db, epoch="epoch-2")
    shutil.copyfile(snapshot, db)  # restored AFTER the restart's epoch sweep
    assert state_of(db, cid) == "approved"
    assert restarted.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID) == {"status": "DENIED",
                                                             "reason": "broker epoch changed"}


# ------------------------------------------------------------ generation

def test_revoked_generation_denies_and_invalidates(world, db):
    store = world.store(db)
    cid, _ = approved(store, world)
    world.enrolled = [{"uid": OPERATOR_UID, "principal": "aditya", "generation": 2}]
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID) == {
        "status": "DENIED", "reason": "enrollment generation revoked"}
    assert state_of(db, cid) == "invalidated"
    world.enrolled = [{"uid": OPERATOR_UID, "principal": "aditya", "generation": 1}]
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID)["status"] == "DENIED"


@pytest.mark.parametrize("enrolled", [
    [],
    [{"uid": OPERATOR_UID, "principal": "someone-else", "generation": 1}],
    [{"uid": 4242, "principal": "aditya", "generation": 1}],  # principal moved to another uid
])
def test_removed_or_remapped_principal_denies(world, db, enrolled):
    store = world.store(db)
    cid, _ = approved(store, world)
    world.enrolled = enrolled
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID)["reason"] == "enrollment generation revoked"
    assert state_of(db, cid) == "invalidated"


@pytest.mark.parametrize("fault", [OSError("gone"), ProtocolError("bad json"), RuntimeError("x")])
def test_enrollment_unavailable_at_consume_denies_without_state_change(world, db, fault):
    store = world.store(db)
    cid, _ = approved(store, world)
    world.enrollment_error = fault
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID) == {"status": "DENIED",
                                                         "reason": "enrollment unavailable"}
    assert state_of(db, cid) == "approved"


def test_enrollment_loader_returning_wrong_type_denies(world, db):
    store = world.store(db)
    cid, _ = approved(store, world)
    store._enrollment_loader = lambda: {"aditya": 1}
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID)["reason"] == "enrollment unavailable"


# ------------------------------------------------------------------ caps

def test_ninth_pending_per_peer_is_busy_and_stores_nothing(world, db):
    store = world.store(db)
    for _ in range(ap.MAX_PENDING_PER_PEER):
        proposed(store, peer=PROPOSER_UID)
    before = rows(db)
    assert store.propose(PROPOSER_UID, BODY.canonical_bytes()) == {"status": "ERR",
                                                                    "reason": "busy"}
    assert rows(db) == before
    # another peer is unaffected
    assert store.propose(PROPOSER_UID + 1, BODY.canonical_bytes())["status"] == "OK"


def test_sixty_fifth_pending_in_total_is_busy(world, db):
    store = world.store(db)
    peers = ap.MAX_PENDING_TOTAL // ap.MAX_PENDING_PER_PEER
    for peer in range(peers):
        for _ in range(ap.MAX_PENDING_PER_PEER):
            proposed(store, peer=5000 + peer)
    assert len(rows(db)) == ap.MAX_PENDING_TOTAL
    reply = store.propose(9999, BODY.canonical_bytes())  # a fresh peer with zero pending
    assert reply == {"status": "ERR", "reason": "busy"}
    assert len(rows(db)) == ap.MAX_PENDING_TOTAL


def test_decided_challenges_do_not_count_against_the_cap(world, db):
    store = world.store(db)
    for _ in range(ap.MAX_PENDING_PER_PEER):
        approved(store, world)
    assert store.propose(PROPOSER_UID, BODY.canonical_bytes())["status"] == "OK"


def test_expired_pending_frees_the_cap(world, db):
    store = world.store(db)
    for _ in range(ap.MAX_PENDING_PER_PEER):
        proposed(store)
    world.clock.t = T0 + ap.PENDING_TTL_S  # all pending expire at equality
    assert store.propose(PROPOSER_UID, BODY.canonical_bytes())["status"] == "OK"
    states = sorted(r["state"] for r in rows(db))
    assert states.count("expired") == ap.MAX_PENDING_PER_PEER and states.count("pending") == 1


# ----------------------------------------------------- replay and racing

def test_replay_is_already_spent(world, db):
    store = world.store(db)
    cid, _ = approved(store, world)
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID)["status"] == "OK"
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID) == {"status": "DENIED",
                                                         "reason": "already spent"}
    assert state_of(db, cid) == "spent"


def test_concurrent_consume_exactly_one_wins(world, db):
    """Thread race against a real SQLite file: 8 workers, 10 challenges."""
    store = world.store(db)
    workers = 8
    for _ in range(10):
        cid, outcome = approved(store, world)
        barrier = threading.Barrier(workers)
        results = []
        lock = threading.Lock()

        def worker():
            barrier.wait()
            reply = store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID)
            with lock:
                results.append(reply)

        threads = [threading.Thread(target=worker) for _ in range(workers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)
        assert len(results) == workers
        oks = [r for r in results if r["status"] == "OK"]
        assert len(oks) == 1, results
        assert oks[0]["decision_id"] == outcome.decision_id
        assert all(r["status"] == "DENIED" for r in results if r is not oks[0])
        assert state_of(db, cid) == "spent"


def test_consume_is_one_begin_immediate_with_a_guarded_spend(world, db, monkeypatch):
    """R3 says CONSUME runs in one BEGIN IMMEDIATE. SQLite's own locking
    already stops a double spend in the race test above, so the race alone
    cannot tell IMMEDIATE from a deferred BEGIN, or a state-guarded spend
    from an unguarded one; this statement trace pins both."""
    store = world.store(db)
    cid, _ = approved(store, world)
    statements = []
    real_connect = ab.connect

    def traced_connect(*args, **kwargs):
        conn = real_connect(*args, **kwargs)
        conn.set_trace_callback(statements.append)
        return conn

    monkeypatch.setattr(ab, "connect", traced_connect)
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID)["status"] == "OK"
    normalized = [" ".join(s.split()) for s in statements]
    begins = [s for s in normalized if s.upper().startswith("BEGIN")]
    assert begins == ["BEGIN IMMEDIATE"]
    # the trace callback may report one statement more than once; compare distinct texts
    spends = sorted({s for s in normalized
                     if s.startswith("UPDATE challenges SET state = 'spent'")})
    assert len(spends) == 1 and spends[0].endswith("AND state = 'approved'")
    assert normalized.index(begins[0]) < normalized.index(spends[0]) < normalized.index("COMMIT")


# ------------------------------------------------------- digest mismatch

def test_digest_mismatch_invalidates(world, db):
    store = world.store(db)
    cid, _ = approved(store, world)
    other = make_body(step={"action": "run_python", "args": {"code": "print(2)"},
                            "side_effect_free": False})
    assert store.consume(cid, other.digest(), "G4", peer_uid=PROPOSER_UID) == {"status": "DENIED",
                                                          "reason": "digest mismatch"}
    assert state_of(db, cid) == "invalidated"
    # burned: even the right digest can never spend it now
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID) == {"status": "DENIED",
                                                         "reason": "challenge invalidated"}


@pytest.mark.parametrize("field,value", [
    ("reasons", ("tier 3 requires human approval",)),  # a reason dropped
    ("reasons", ("content sha256 prefix bbbbbbbbbbbbbbbb", "tier 3 requires human approval")),
    ("effective_risk_tier", 2),
    ("index", 3),
    ("mission_id", "mission-2"),
    ("dispatch", ap.build_dispatch("/usr/bin/codex", model="other")),
    ("approval_content_sha256", "c" * 64),
])
def test_any_body_change_is_a_mismatch(world, db, field, value):
    store = world.store(db)
    cid, _ = approved(store, world)
    assert store.consume(cid, make_body(**{field: value}).digest(), "G4", peer_uid=PROPOSER_UID)["reason"] == \
        "digest mismatch"
    assert state_of(db, cid) == "invalidated"


def test_g4_challenge_consumed_as_g5_with_the_g4_digest_invalidates(world, db):
    store = world.store(db)
    cid, _ = approved(store, world)
    assert store.consume(cid, BODY.digest(), "G5", peer_uid=PROPOSER_UID) == {"status": "DENIED",
                                                         "reason": "digest mismatch"}
    assert state_of(db, cid) == "invalidated"


def test_g4_challenge_consumed_as_g5_with_a_g5_body_invalidates(world, db):
    store = world.store(db)
    cid, _ = approved(store, world)
    assert store.consume(cid, make_body(gate="G5").digest(), "G5", peer_uid=PROPOSER_UID)["reason"] == "digest mismatch"
    assert state_of(db, cid) == "invalidated"


def test_g5_challenges_cannot_be_proposed(world, db):
    store = world.store(db)
    assert store.propose(PROPOSER_UID, make_body(gate="G5").canonical_bytes()) == {
        "status": "ERR", "reason": "only G4 challenges can be proposed"}
    assert rows(db) == []


# ------------------------------------------------------------------ HALT

def test_halt_present_denies_without_spending(world, db):
    store = world.store(db)
    cid, _ = approved(store, world)
    world.halted = True
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID) == {"status": "DENIED", "reason": "halted"}
    assert state_of(db, cid) == "approved"  # no state promoted


@pytest.mark.parametrize("value", [
    PermissionError("cannot stat"), OSError("io"), ValueError("embedded nul"),
    None, 0, 1, "", "False", [], object(),
])
def test_halt_unreadable_denies(world, db, value):
    store = world.store(db)
    cid, _ = approved(store, world)
    world.halted = value
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID) == {"status": "DENIED",
                                                         "reason": "halt state unreadable"}
    assert state_of(db, cid) == "approved"


def test_halt_file_reader_has_killswitch_semantics(tmp_path):
    path = tmp_path / "HALT"
    reader = ab.halt_file_reader(str(path))
    assert reader() is False
    path.write_text("")
    assert reader() is True
    assert ab.halt_state(reader) == "present"
    path.unlink()
    assert ab.halt_state(reader) == "absent"
    assert ab.halt_state(ab.halt_file_reader("bad\x00path")) == "unreadable"
    assert ab.halt_state(None) == "unreadable"


def test_killswitch_halt_reader_reads_through_killswitch(tmp_path, monkeypatch):
    from core.safety import KillSwitch
    from tests._cp0708_service_worker import enroll_runtime
    (tmp_path / "data").mkdir()
    (tmp_path / "halt").mkdir()
    db, halt = tmp_path / "data" / "jarvis_safety.db", tmp_path / "halt" / "HALT"
    # HEAD KillSwitch reports HALT until its safety DB is enrolled (F-093 B6).
    enroll_runtime(db, halt, monkeypatch)
    ks = KillSwitch(db_path=str(db), halt_file=str(halt))
    reader = ab.killswitch_halt_reader(ks)
    assert ab.halt_state(reader) == "absent"
    halt.write_text("")
    assert ab.halt_state(reader) == "present"


def test_killswitch_halt_reader_denies_on_odd_status():
    class Odd:
        def __init__(self, halted):
            self._halted = halted

        def status(self):
            return type("S", (), {"halted": self._halted})()

    assert ab.halt_state(ab.killswitch_halt_reader(Odd(False))) == "absent"
    for value in (None, 0, "", True):
        assert ab.halt_state(ab.killswitch_halt_reader(Odd(value))) == "present"

    class Broken:
        def status(self):
            raise RuntimeError("db gone")

    assert ab.halt_state(ab.killswitch_halt_reader(Broken())) == "unreadable"


# --------------------------------------------------- other consume denials

def test_unknown_pending_and_denied_challenges_are_denied(world, db):
    store = world.store(db)
    assert store.consume("0" * 32, BODY.digest(), "G4", peer_uid=PROPOSER_UID) == {"status": "DENIED",
                                                              "reason": "unknown challenge"}
    cid = proposed(store)["challenge_id"]
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID) == {"status": "DENIED",
                                                         "reason": "challenge not approved"}
    assert state_of(db, cid) == "pending"
    run_decide(db, cid, world, line="DENY\n")
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID) == {"status": "DENIED",
                                                         "reason": "challenge denied"}


@pytest.mark.parametrize("cid,digest,gate", [
    (None, H1, "G4"), ("", H1, "G4"), ("A" * 32, H1, "G4"), ("0" * 31, H1, "G4"),
    ("0" * 32 + "\n", H1, "G4"), (b"0" * 32, H1, "G4"),
    ("0" * 32, H1[:16], "G4"), ("0" * 32, H1.upper(), "G4"), ("0" * 32, None, "G4"),
    ("0" * 32, H1, "G3"), ("0" * 32, H1, "g4"), ("0" * 32, H1, None),
])
def test_malformed_consume_is_err_with_no_state_change(world, db, cid, digest, gate):
    store = world.store(db)
    real, _ = approved(store, world)
    before = rows(db)
    assert store.consume(cid, digest, gate, peer_uid=PROPOSER_UID)["status"] == "ERR"
    assert rows(db) == before
    assert state_of(db, real) == "approved"


@pytest.mark.parametrize("peer,body", [
    (None, BODY.canonical_bytes()), (-1, BODY.canonical_bytes()), (True, BODY.canonical_bytes()),
    (2 ** 32, BODY.canonical_bytes()), ("2001", BODY.canonical_bytes()),
    (PROPOSER_UID, b""), (PROPOSER_UID, b"not json"), (PROPOSER_UID, b"[]"),
    (PROPOSER_UID, b'{"v":1,"v":1}'),
    (PROPOSER_UID, BODY.canonical_bytes().replace(b'"v":1}', b'"v":1,"extra":1}')),
    (PROPOSER_UID, BODY.canonical_bytes().replace(b'"index":2', b'"index":NaN')),
    (PROPOSER_UID, BODY.canonical_bytes().replace(H2.encode(), H2[:16].encode())),
    (PROPOSER_UID, 12345), (PROPOSER_UID, None), (PROPOSER_UID, BODY),
])
def test_malformed_propose_is_err_and_stores_nothing(world, db, peer, body):
    store = world.store(db)
    assert store.propose(peer, body)["status"] == "ERR"
    assert rows(db) == []


def test_propose_accepts_the_parsed_dict_form(world, db):
    store = world.store(db)
    reply = store.propose(PROPOSER_UID, BODY.to_dict())
    assert reply["status"] == "OK"
    assert rows(db)[0]["body"] == BODY.canonical_bytes()


@pytest.mark.parametrize("bad", [
    RuntimeError("clock gone"), float("nan"), float("inf"), -1.0, True, "1000", None,
])
def test_clock_faults_fail_closed(world, db, bad):
    store = world.store(db)
    cid, _ = approved(store, world)

    def clock():
        if isinstance(bad, BaseException):
            raise bad
        return bad

    store._clock = clock
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID) == {
        "status": "DENIED", "reason": "broker clock or boot id unavailable"}
    assert state_of(db, cid) == "approved"
    assert store.propose(PROPOSER_UID, BODY.canonical_bytes()) == {
        "status": "ERR", "reason": "broker unavailable"}
    assert len(rows(db)) == 1


@pytest.mark.parametrize("bad", [OSError("no /proc"), "", "boot id", "x" * 65, None, 7, "a\n"])
def test_boot_id_faults_fail_closed(world, db, bad):
    store = world.store(db)
    cid, _ = approved(store, world)
    if isinstance(bad, BaseException):
        world.boot_error = bad
    else:
        world.boot = bad
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID)["reason"] == \
        "broker clock or boot id unavailable"
    assert state_of(db, cid) == "approved"
    assert store.propose(PROPOSER_UID, BODY.canonical_bytes())["status"] == "ERR"


def test_corrupt_store_denies(world, db):
    store = world.store(db)
    cid, _ = approved(store, world)
    with open(db, "wb") as handle:
        handle.write(b"this is not a sqlite database" * 100)
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID) == {"status": "DENIED",
                                                         "reason": "broker store error"}
    assert store.propose(PROPOSER_UID, BODY.canonical_bytes())["status"] == "ERR"
    assert store.status(cid)["status"] == "ERR"


def test_missing_store_denies(world, db):
    store = world.store(db)
    cid, _ = approved(store, world)
    os.remove(db)
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID)["reason"] == "broker store error"
    assert not os.path.exists(db)  # consume never re-creates the store


@pytest.mark.parametrize("column,value", [
    ("body", b"{}"),
    ("body_sha256", "c" * 64),
    ("nonce", "f" * 32),
    ("expires_boottime", T0 + 1e6),
    ("full_sha256", "d" * 64),
    ("decision_id", "not-hex"),
    ("principal", "UNKNOWN"),
    ("principal", "a;b"),
    ("decision_expires_boottime", None),
])
def test_tampered_row_fails_integrity_and_invalidates(world, db, column, value):
    store = world.store(db)
    cid, _ = approved(store, world)
    conn = sqlite3.connect(db)
    try:
        conn.execute(f"UPDATE challenges SET {column} = ? WHERE challenge_id = ?", (value, cid))
        conn.commit()
    finally:
        conn.close()
    reply = store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID)
    assert reply == {"status": "DENIED", "reason": "stored challenge failed integrity check"}
    assert state_of(db, cid) == "invalidated"


# --------------------------------------------- state machine at the DB level

@pytest.mark.parametrize("start,target", [
    ("spent", "approved"), ("spent", "pending"), ("denied", "approved"),
    ("expired", "approved"), ("invalidated", "approved"), ("approved", "pending"),
    ("approved", "denied"), ("pending", "spent"),
])
def test_database_refuses_illegal_transitions(world, db, start, target):
    store = world.store(db)
    cid = proposed(store)["challenge_id"]
    conn = sqlite3.connect(db)
    try:
        path = {"pending": [], "approved": ["approved"], "denied": ["denied"],
                "expired": ["expired"], "invalidated": ["invalidated"],
                "spent": ["approved", "spent"]}[start]
        for step in path:
            conn.execute("UPDATE challenges SET state = ? WHERE challenge_id = ?", (step, cid))
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError, match="illegal challenge state transition"):
            conn.execute("UPDATE challenges SET state = ? WHERE challenge_id = ?", (target, cid))
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM challenges")
    finally:
        conn.close()


def test_decision_log_is_append_only(world, db):
    store = world.store(db)
    approved(store, world)
    conn = sqlite3.connect(db)
    try:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute("UPDATE decision_log SET principal = 'mallory'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute("DELETE FROM decision_log")
    finally:
        conn.close()


def test_store_rejects_bad_providers_and_epochs(world, db):
    with pytest.raises(ab.BrokerError):
        ApprovalStore(db, clock=None, boot_id_reader=world.boot_id_reader,
                      halt_reader=world.halt_reader, enrollment_loader=world.enrollment_loader)
    for epoch in ("", "has space", "x" * 65, 5, None):
        with pytest.raises(ab.BrokerError):
            world.store(db, epoch=epoch) if epoch is not None else ApprovalStore(
                db, clock=world.clock, boot_id_reader=world.boot_id_reader,
                halt_reader=world.halt_reader, enrollment_loader=world.enrollment_loader,
                epoch_factory=lambda: None)


def test_status_verb(world, db):
    store = world.store(db)
    assert store.status("zz")["status"] == "ERR"
    assert store.status("0" * 32) == {"status": "DENIED", "reason": "unknown challenge"}
    cid = proposed(store)["challenge_id"]
    assert store.status(cid) == {"status": "OK", "state": "pending"}


# ------------------------------------------------------- default readers

def test_boottime_clock_absent_raises(monkeypatch):
    monkeypatch.delattr(ab.time, "CLOCK_BOOTTIME", raising=False)
    with pytest.raises(ab.BrokerError, match="CLOCK_BOOTTIME"):
        ab.boottime_clock()


@pytest.mark.skipif(not hasattr(ab.time, "CLOCK_BOOTTIME"), reason="Linux CLOCK_BOOTTIME only")
def test_boottime_clock_on_linux_is_a_number():
    assert isinstance(ab.boottime_clock(), float)


def test_read_boot_id(tmp_path):
    path = tmp_path / "boot_id"
    path.write_text("0f4c2a6e-1b2c-4d5e-8f90-123456789abc\n", encoding="ascii")
    assert ab.read_boot_id(str(path)) == "0f4c2a6e-1b2c-4d5e-8f90-123456789abc"
    for bad in ("", "\n", "has space\n", "x" * 65 + "\n", "a\n\n"):
        path.write_text(bad, encoding="ascii")
        with pytest.raises(ab.BrokerError):
            ab.read_boot_id(str(path))
    with pytest.raises(OSError):
        ab.read_boot_id(str(tmp_path / "missing"))


def test_default_store_without_bootime_clock_fails_closed(world, db, monkeypatch):
    """Windows (no CLOCK_BOOTTIME): the default clock makes every verb deny."""
    monkeypatch.delattr(ab.time, "CLOCK_BOOTTIME", raising=False)
    store = ApprovalStore(db, clock=ab.boottime_clock, boot_id_reader=world.boot_id_reader,
                          halt_reader=world.halt_reader,
                          enrollment_loader=world.enrollment_loader)
    assert store.propose(PROPOSER_UID, BODY.canonical_bytes())["status"] == "ERR"
    assert rows(db) == []


# ------------------------------------------------------------ enrollment

def test_parse_enrollment_accepts_the_example_shape():
    enrollment = parse_enrollment(
        b'{"v":1,"principals":[{"uid":1001,"principal":"aditya","generation":1}]}')
    assert enrollment.for_uid(1001) == ab.Enrollee(1001, "aditya", 1)
    assert enrollment.for_principal("aditya").uid == 1001
    assert enrollment.for_uid(1002) is None and enrollment.for_uid("1001") is None
    assert enrollment.for_uid(True) is None


@pytest.mark.parametrize("raw", [
    b"", b"[]", b'{"v":1}', b'{"v":2,"principals":[]}', b'{"v":true,"principals":[]}',
    b'{"v":1,"principals":[],"x":1}', b'{"v":1,"v":1,"principals":[]}',
    b'{"v":1,"principals":{}}',
    b'{"v":1,"principals":[{"uid":1,"principal":"a"}]}',
    b'{"v":1,"principals":[{"uid":1,"principal":"a","generation":1,"admin":true}]}',
    b'{"v":1,"principals":[{"uid":"1","principal":"a","generation":1}]}',
    b'{"v":1,"principals":[{"uid":-1,"principal":"a","generation":1}]}',
    b'{"v":1,"principals":[{"uid":4294967296,"principal":"a","generation":1}]}',
    b'{"v":1,"principals":[{"uid":1.0,"principal":"a","generation":1}]}',
    b'{"v":1,"principals":[{"uid":1,"principal":"UNKNOWN","generation":1}]}',
    b'{"v":1,"principals":[{"uid":1,"principal":"","generation":1}]}',
    b'{"v":1,"principals":[{"uid":1,"principal":"a b","generation":1}]}',
    b'{"v":1,"principals":[{"uid":1,"principal":"a;b","generation":1}]}',
    b'{"v":1,"principals":[{"uid":1,"principal":"\\u0430","generation":1}]}',
    b'{"v":1,"principals":[{"uid":1,"principal":"a","generation":0}]}',
    b'{"v":1,"principals":[{"uid":1,"principal":"a","generation":NaN}]}',
    b'{"v":1,"principals":[{"uid":1,"principal":"a","generation":1},'
    b'{"uid":1,"principal":"b","generation":1}]}',
    b'{"v":1,"principals":[{"uid":1,"principal":"a","generation":1},'
    b'{"uid":2,"principal":"a","generation":1}]}',
    None, 7,
])
def test_parse_enrollment_rejects_malformed(raw):
    with pytest.raises(ProtocolError):
        parse_enrollment(raw)


def test_parse_enrollment_rejects_oversized():
    with pytest.raises(ProtocolError, match="too large"):
        parse_enrollment(b" " * (ab.MAX_ENROLLMENT_BYTES + 1))


def test_load_enrollment_file(tmp_path):
    path = tmp_path / "enrollment.json"
    path.write_bytes(b'{"v":1,"principals":[{"uid":7,"principal":"op","generation":3}]}')
    assert ab.load_enrollment_file(str(path)).for_uid(7).generation == 3
    with pytest.raises(OSError):
        ab.load_enrollment_file(str(tmp_path / "missing.json"))


# ================================================================ decide (R4)

def test_decide_records_every_field_and_logs(world, db):
    store = world.store(db)
    cid = proposed(store)["challenge_id"]
    world.clock.t = T0 + 12.5
    outcome = run_decide(db, cid, world, tty="/dev/pts/7")
    row = rows(db)[0]
    assert row["state"] == "approved"
    assert row["decision_id"] == outcome.decision_id and ab.DECISION_ID_RE.match(row["decision_id"])
    assert row["principal"] == "aditya" and row["generation"] == 1
    assert row["sudo_uid"] == OPERATOR_UID and row["tty"] == "/dev/pts/7"
    assert row["decided_boottime"] == T0 + 12.5
    log = log_rows(db)
    assert len(log) == 1
    assert {k: log[0][k] for k in ("decision_id", "challenge_id", "decision", "principal",
                                   "generation", "sudo_uid", "tty", "boot_id", "epoch",
                                   "decided_boottime", "full_sha256")} == {
        "decision_id": outcome.decision_id, "challenge_id": cid, "decision": "approved",
        "principal": "aditya", "generation": 1, "sudo_uid": OPERATOR_UID, "tty": "/dev/pts/7",
        "boot_id": "boot-a", "epoch": store.epoch, "decided_boottime": T0 + 12.5,
        "full_sha256": row["full_sha256"]}


def test_decide_principal_only_from_enrollment(world, db):
    store = world.store(db)
    cid = proposed(store)["challenge_id"]
    env = {"SUDO_UID": str(OPERATOR_UID), "SUDO_USER": "mallory", "USER": "mallory",
           "LOGNAME": "mallory", "PRINCIPAL": "mallory", "JARVIS_PRINCIPAL": "mallory"}
    digest = rows(db)[0]["full_sha256"]
    outcome = run_decide(db, cid, world, env=env, line=f"APPROVE {digest[:8]}\n")
    assert outcome.principal == "aditya"
    assert rows(db)[0]["principal"] == "aditya" and log_rows(db)[0]["principal"] == "aditya"
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID)["principal"] == "aditya"


def test_decide_unenrolled_uid_with_an_enrolled_name_elsewhere_is_refused(world, db):
    store = world.store(db)
    cid = proposed(store)["challenge_id"]
    env = {"SUDO_UID": "4242", "SUDO_USER": "aditya", "USER": "aditya"}
    with pytest.raises(DecideRefused, match="not an enrolled operator"):
        run_decide(db, cid, world, env=env)
    assert state_of(db, cid) == "pending" and log_rows(db) == []


def test_decide_has_no_principal_parameter():
    params = inspect.signature(decide).parameters
    assert not any("principal" in name or "user" in name for name in params)
    assert set(params) == {"db_path", "challenge_id", "env", "tty_reader",
                           "enrollment_loader", "clock", "boot_id_reader", "read_line",
                           "write"}


@pytest.mark.parametrize("env", [
    {}, {"SUDO_UID": ""}, {"SUDO_UID": " 1001"}, {"SUDO_UID": "1001 "},
    {"SUDO_UID": "1001\n"}, {"SUDO_UID": "-1"}, {"SUDO_UID": "+1001"}, {"SUDO_UID": "1e3"},
    {"SUDO_UID": "0x3e9"}, {"SUDO_UID": "\u0661\u0660\u0660\u0661"},  # Arabic-Indic digits
    {"SUDO_UID": "99999999999"}, {"SUDO_UID": "4294967296"}, {"SUDO_UID": 1001},
    {"SUDO_UID": None}, {"SUDO_USER": "aditya"},
])
def test_decide_refuses_missing_or_malformed_sudo_uid(world, db, env):
    store = world.store(db)
    cid = proposed(store)["challenge_id"]
    with pytest.raises(DecideRefused):
        run_decide(db, cid, world, env=env)
    assert state_of(db, cid) == "pending" and log_rows(db) == []


def test_decide_refuses_when_env_lookup_raises(world, db):
    class BadEnv(dict):
        def get(self, *_a, **_k):
            raise RuntimeError("env gone")

    store = world.store(db)
    cid = proposed(store)["challenge_id"]
    with pytest.raises(DecideRefused, match="SUDO_UID unavailable"):
        run_decide(db, cid, world, env=BadEnv())


def _expected_line(db_path):
    return f"APPROVE {rows(db_path)[0]['full_sha256'][:8]}"


@pytest.mark.parametrize("make_line", [
    lambda ok: ok.replace("APPROVE", "approve"),
    lambda ok: ok.replace("APPROVE", "Approve"),
    lambda ok: "APPROVE " + ok.split(" ")[1].upper()
    if ok.split(" ")[1] != ok.split(" ")[1].upper() else "APPROVE " + "Z" * 8,
    lambda ok: ok + " ",
    lambda ok: " " + ok,
    lambda ok: ok + "\t",
    lambda ok: ok.replace(" ", "  "),
    lambda ok: ok.replace(" ", "\t"),
    lambda ok: ok[:-1],                       # 7 hex
    lambda ok: ok + "0",                      # 9 hex
    lambda ok: "APPROVE " + ("0" * 8 if not ok.endswith("0" * 8) else "1" * 8),  # wrong hex
    lambda ok: "APPROVE",
    lambda ok: "APPROVE\n",
    lambda ok: "y", lambda ok: "yes", lambda ok: "", lambda ok: "DENY",
    lambda ok: ok + "\n\n",
    lambda ok: ok + "\r",
    lambda ok: ok.replace("APPROVE", "APPROVE\u200b"),
    lambda ok: ok.replace("A", "\uff21", 1),  # fullwidth A
    lambda ok: None, lambda ok: b"APPROVE", lambda ok: 1,
])
def test_decide_wrong_confirmation_denies(world, db, make_line):
    store = world.store(db)
    cid = proposed(store)["challenge_id"]
    line = make_line(_expected_line(db))
    outcome = run_decide(db, cid, world, read_line=lambda: line)
    assert outcome.decision == "denied"
    row = rows(db)[0]
    assert row["state"] == "denied" and row["decision_expires_boottime"] is None
    assert row["principal"] == "aditya"
    assert [r["decision"] for r in log_rows(db)] == ["denied"]
    assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID) == {"status": "DENIED",
                                                         "reason": "challenge denied"}


@pytest.mark.parametrize("error", [EOFError(), OSError("stdin closed"), UnicodeDecodeError(
    "utf-8", b"\xff", 0, 1, "bad")])
def test_decide_input_error_denies(world, db, error):
    store = world.store(db)
    cid = proposed(store)["challenge_id"]

    def read_line():
        raise error

    assert run_decide(db, cid, world, read_line=read_line).decision == "denied"
    assert state_of(db, cid) == "denied"


@pytest.mark.parametrize("suffix", ["", "\n", "\r\n"])
def test_decide_exact_confirmation_approves(world, db, suffix):
    store = world.store(db)
    cid = proposed(store)["challenge_id"]
    outcome = run_decide(db, cid, world, line=_expected_line(db) + suffix)
    assert outcome.decision == "approved"


def test_confirmation_function_directly():
    digest = "0123abcd" + "e" * 56
    assert ad.confirmation_approves("APPROVE 0123abcd", digest)
    assert ad.confirmation_approves("APPROVE 0123abcd\n", digest)
    assert not ad.confirmation_approves("APPROVE 0123ABCD", digest)
    assert not ad.confirmation_approves("APPROVE 0123abcde", digest)
    assert not ad.confirmation_approves("APPROVE 0123abcd\n\n", digest)
    assert not ad.confirmation_approves("APPROVE 0123abc\ud800", digest)


@pytest.mark.parametrize("prepare", ["approved", "denied", "spent", "expired", "invalidated"])
def test_decide_refuses_a_challenge_that_is_not_pending(world, db, prepare):
    store = world.store(db)
    cid = proposed(store)["challenge_id"]
    if prepare in ("approved", "spent", "invalidated"):
        run_decide(db, cid, world)
        if prepare == "spent":
            assert store.consume(cid, BODY.digest(), "G4", peer_uid=PROPOSER_UID)["status"] == "OK"
        if prepare == "invalidated":
            store.consume(cid, "c" * 64, "G4", peer_uid=PROPOSER_UID)
    elif prepare == "denied":
        run_decide(db, cid, world, line="no\n")
    else:
        world.store(db)  # restart expires it
    before = log_rows(db)
    with pytest.raises(DecideRefused):
        run_decide(db, cid, world)
    assert log_rows(db) == before
    assert state_of(db, cid) == prepare


def test_decide_refuses_unknown_and_malformed_ids(world, db):
    world.store(db)
    for cid in ("0" * 32, "zz", None, "0" * 32 + "\n"):
        with pytest.raises(DecideRefused):
            run_decide(db, cid, world, line="APPROVE 00000000")
    assert log_rows(db) == []


def test_decide_refuses_after_boot_change(world, db):
    store = world.store(db)
    cid = proposed(store)["challenge_id"]
    world.boot = "boot-b"
    with pytest.raises(DecideRefused, match="earlier boot"):
        run_decide(db, cid, world)
    assert state_of(db, cid) == "pending"


def test_decide_refuses_a_restored_earlier_epoch_row(world, tmp_path):
    db = str(tmp_path / "approval.sqlite3")
    snapshot = str(tmp_path / "snap.sqlite3")
    store = world.store(db, epoch="epoch-1")
    cid = proposed(store)["challenge_id"]
    shutil.copyfile(db, snapshot)
    world.store(db, epoch="epoch-2")
    # put the old pending row back but keep the new meta epoch
    conn = sqlite3.connect(db, isolation_level=None)
    try:
        conn.execute("ATTACH DATABASE ? AS snap", (snapshot,))
        conn.execute("DROP TRIGGER challenges_no_delete")
        conn.execute("DROP TRIGGER challenges_state_machine")
        conn.execute("DELETE FROM challenges")
        conn.execute("INSERT INTO challenges SELECT * FROM snap.challenges")
        conn.execute("DETACH DATABASE snap")
    finally:
        conn.close()
    with pytest.raises(DecideRefused, match="earlier broker epoch"):
        run_decide(db, cid, world)


@pytest.mark.parametrize("tty", [None, "", "a b", "/dev/pts/1\n", "\x1b[2J", "x" * 257, 3,
                                 "/dev/pts/\u0661"])
def test_decide_refuses_without_a_valid_tty(world, db, tty):
    store = world.store(db)
    cid = proposed(store)["challenge_id"]
    with pytest.raises(DecideRefused, match="terminal"):
        run_decide(db, cid, world, tty=tty)
    assert state_of(db, cid) == "pending"


def test_decide_refuses_when_tty_reader_raises(world, db):
    store = world.store(db)
    cid = proposed(store)["challenge_id"]

    def no_tty():
        raise OSError("not a tty")

    with pytest.raises(DecideRefused, match="terminal"):
        decide(db, cid, env={"SUDO_UID": str(OPERATOR_UID)}, tty_reader=no_tty,
               enrollment_loader=world.enrollment_loader, clock=world.clock,
               boot_id_reader=world.boot_id_reader, read_line=lambda: "",
               write=lambda _t: None)


@pytest.mark.parametrize("fault", ["clock", "boot", "enrollment", "enrollment_type"])
def test_decide_refuses_when_a_provider_fails(world, db, fault):
    store = world.store(db)
    cid = proposed(store)["challenge_id"]
    loader = None
    if fault == "clock":
        world.clock.t = float("nan")
    elif fault == "boot":
        world.boot_error = OSError("no /proc")
    elif fault == "enrollment":
        world.enrollment_error = OSError("unreadable")
    else:
        loader = lambda: {"1001": "aditya"}  # noqa: E731
    with pytest.raises(DecideRefused):
        run_decide(db, cid, world, line="APPROVE 00000000", enrollment_loader=loader)
    assert state_of(db, cid) == "pending" and log_rows(db) == []


def test_decide_refuses_a_missing_store_and_never_creates_one(world, tmp_path):
    db = str(tmp_path / "absent.sqlite3")
    with pytest.raises(DecideRefused, match="store unavailable"):
        run_decide(db, "0" * 32, world, line="APPROVE 00000000")
    assert not os.path.exists(db)


def test_decide_refuses_self_approval_by_the_proposing_account(world, db):
    store = world.store(db)
    cid = store.propose(OPERATOR_UID, BODY.canonical_bytes())["challenge_id"]
    with pytest.raises(DecideRefused, match="proposing account"):
        run_decide(db, cid, world)
    assert state_of(db, cid) == "pending"


def test_decide_refuses_a_tampered_stored_row(world, db):
    store = world.store(db)
    cid = proposed(store)["challenge_id"]
    conn = sqlite3.connect(db)
    try:
        conn.execute("UPDATE challenges SET body = ? WHERE challenge_id = ?",
                     (make_body(index=9).canonical_bytes(), cid))
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(DecideRefused, match="integrity"):
        run_decide(db, cid, world)


def test_decide_rechecks_enrollment_before_commit(world, db):
    store = world.store(db)
    cid = proposed(store)["challenge_id"]
    calls = []

    def loader():
        calls.append(1)
        generation = 1 if len(calls) == 1 else 2  # revoked while displayed
        return parse_enrollment(ap.canonical_json({"v": 1, "principals": [
            {"uid": OPERATOR_UID, "principal": "aditya", "generation": generation}]}))

    with pytest.raises(DecideRefused, match="enrollment changed"):
        run_decide(db, cid, world, enrollment_loader=loader)
    assert state_of(db, cid) == "pending" and log_rows(db) == []


@pytest.mark.parametrize("change", ["expire_by_time", "restart", "boot", "state"])
def test_decide_rechecks_the_challenge_before_commit(world, db, change):
    store = world.store(db)
    cid = proposed(store)["challenge_id"]
    expected = _expected_line(db)

    def read_line():
        if change == "expire_by_time":
            world.clock.t = T0 + ap.PENDING_TTL_S
        elif change == "restart":
            world.store(db)
        elif change == "boot":
            world.boot = "boot-b"
        else:
            conn = sqlite3.connect(db)
            try:
                conn.execute("UPDATE challenges SET state = 'invalidated' WHERE challenge_id = ?",
                             (cid,))
                conn.commit()
            finally:
                conn.close()
        return expected

    with pytest.raises(DecideRefused):
        run_decide(db, cid, world, read_line=read_line)
    assert log_rows(db) == []
    assert state_of(db, cid) != "approved"


def test_decide_renders_the_stored_challenge_with_every_field(world, db):
    store = world.store(db)
    cid = proposed(store)["challenge_id"]
    out = []
    run_decide(db, cid, world, out=out, line="no")
    text = "".join(out)
    row = rows(db)[0]
    for needle in (cid, "gate: G4", 'mission_id: "mission-1"', "index: 2",
                   'step_id: "STEP0000000000000001"', "effective_risk_tier: 3",
                   "1. tier 3 requires human approval",
                   "2. content sha256 prefix bbbbbbbbbbbbbbbb",
                   "executable: /usr/bin/codex", "model: null",
                   "sandbox_mode: workspace-write", "timeout_seconds: 600.0",
                   f"route_digest: {H1}", f"approval_content_sha256: {H2}",
                   '"code": "print(1)"', f"digest: {row['full_sha256']}",
                   f"Type APPROVE {row['full_sha256'][:8]}"):
        assert needle in text, needle


def test_decide_render_escapes_every_non_printable_character(world, db):
    hostile = ("\x1b[2J\x1b]0;owned\x07", "\u202e", "\u200b", "\u0085", "\u009b", "\x7f",
               "\u2028", "\u2066", "\ufeff", "\u00e9")
    body = make_body(
        mission_id="m\u202eission",
        step={"action": "run_python", "args": {"code": "".join(hostile)},
              "write_paths": ["a\u200bb"], "side_effect_free": False},
        reasons=("tier 3 \u202e requires approval", "zero\u200bwidth \u0085 c1"),
    )
    store = world.store(db)
    cid = proposed(store, body=body)["challenge_id"]
    out = []
    run_decide(db, cid, world, out=out, line="no")
    text = "".join(out)
    assert all(ch == "\n" or 0x20 <= ord(ch) < 0x7F for ch in text)
    for escaped in ("\\u001b", "\\u202e", "\\u200b", "\\u0085", "\\u009b", "\\u007f",
                    "\\u2028", "\\u2066", "\\ufeff", "\\u0007", "\\u00e9"):
        assert escaped in text, escaped


def test_escape_display_directly():
    assert ad.escape_display("plain") == "plain"
    assert ad.escape_display("a\x7fb") == "a\\u007fb"
    assert ad.escape_display("\u202e") == "\\u202e"
    assert ad.escape_display('q"\\') == 'q\\"\\\\'


def test_render_refuses_an_unparseable_body():
    with pytest.raises(DecideRefused, match="unreadable"):
        ad.render_challenge("0" * 32, {"body": b"{}", "expires_boottime": 1.0,
                                       "full_sha256": H1})


def test_decide_main_usage_and_refusal(monkeypatch, capsys):
    assert ad.main([]) == ad.EXIT_USAGE
    assert ad.main(["a", "b"]) == ad.EXIT_USAGE
    monkeypatch.setattr(ad, "DEFAULT_DB_PATH", os.path.join(os.sep, "nonexistent-dir",
                                                            "approval.sqlite3"))
    monkeypatch.delenv("SUDO_UID", raising=False)
    assert ad.main(["0" * 32]) == ad.EXIT_REFUSED
    assert "nothing recorded" in capsys.readouterr().err


# ------------------------------------------- R4 single writer, stdlib, registration

def _sql_literals(module):
    tree = ast.parse(inspect.getsource(module))
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def test_only_the_decide_helper_writes_decisions():
    for literal in _sql_literals(ab):
        upper = " ".join(literal.upper().split())
        if "UPDATE CHALLENGES" in upper or "INSERT INTO CHALLENGES" in upper:
            assert "'APPROVED'" not in upper.split("WHERE")[0], literal
            assert "'DENIED'" not in upper, literal
            assert "DECISION_ID" not in upper.split("WHERE")[0] or "INSERT" in upper, literal
            assert "PRINCIPAL" not in upper, literal
        assert "INSERT INTO DECISION_LOG" not in upper, literal
    public = {name for name in dir(ApprovalStore) if not name.startswith("_")}
    assert public == {"propose", "consume", "status", "epoch", "db_path"}


def test_approval_modules_import_only_the_standard_library():
    allowed_local = {"security"}
    for module in (ab, ad):
        tree = ast.parse(inspect.getsource(module))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            for name in names:
                top = name.split(".")[0]
                assert top in sys.stdlib_module_names or top in allowed_local or \
                    top == "__future__", (module.__name__, name)
                if top == "security":
                    assert name in ("security.approval_protocol", "security.approval_broker"), name


def test_s3_files_are_registered_protected_and_the_store_exempt():
    from security.protected_state_registry import (
        Classification, KNOWN_FILENAMES, RUNTIME_ARTIFACTS, source_protected_relative_paths)
    from security.scope_guard import FORBIDDEN_RELATIVE
    for path in ("security/approval_broker.py", "security/approval_decide.py"):
        assert path in FORBIDDEN_RELATIVE
        assert path in source_protected_relative_paths()
    store = [a for a in RUNTIME_ARTIFACTS if a.artifact_id == "approval_broker_store"]
    assert len(store) == 1
    assert store[0].classification is Classification.EXEMPT
    assert store[0].resolve is None
    assert store[0].rationale == ("outside JARVIS_DATA; /var/lib/jarvis-approval owned by the "
                                  "jarvis-approval UID 0700; OS-enforced; jarvis cannot write it")
    assert os.path.basename(ab.DEFAULT_DB_PATH) in KNOWN_FILENAMES


def test_ttls_and_caps_are_module_constants():
    assert (ap.DECISION_TTL_S, ap.PENDING_TTL_S, ap.MAX_PENDING_PER_PEER,
            ap.MAX_PENDING_TOTAL) == (900, 600, 8, 64)
    for module in (ab, ad):
        source = inspect.getsource(module)
        assert "os.environ.get" not in source and "getenv" not in source
    assert "DECISION_TTL_S" not in inspect.signature(decide).parameters
    assert set(inspect.signature(ApprovalStore).parameters) == {
        "db_path", "clock", "boot_id_reader", "halt_reader", "enrollment_loader",
        "epoch_factory"}


def test_stored_body_hash_matches_the_bytes(world, db):
    store = world.store(db)
    proposed(store)
    row = rows(db)[0]
    assert hashlib.sha256(row["body"]).hexdigest() == row["body_sha256"]
