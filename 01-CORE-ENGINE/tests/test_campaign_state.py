"""
core/campaign_state.py -- the generic durable atomic-mutable-state
primitive. Real threads, real separate SQLite connections against a
shared file, per this repository's existing concurrency-test
methodology (tests/test_a1_objective_selection.py).
"""
from __future__ import annotations

import sqlite3
import threading

import pytest

from core.campaign_state import CampaignStateStore, UnrecoverableCampaignState


def test_create_is_idempotent(tmp_path):
    store = CampaignStateStore(str(tmp_path / "cs.db"))
    try:
        first = store.create("k1", "registering", {"a": 1})
        second = store.create("k1", "registering", {"a": 999})  # different payload, still a no-op
        assert first == 0
        assert second is None  # conflict -> no-op, first write's content wins
        row = store.read("k1")
        assert row.payload == {"a": 1}
        assert row.generation == 0
    finally:
        store.close()


def test_same_generation_concurrent_race_exactly_one_winner(tmp_path):
    db_path = str(tmp_path / "race.db")
    setup = CampaignStateStore(db_path)
    setup.create("race", "registering", {})
    setup.close()

    n = 8
    outcomes = []
    lock = threading.Lock()
    barrier = threading.Barrier(n)

    def worker(i):
        store = CampaignStateStore(db_path)
        barrier.wait(timeout=10)
        result = store.transition("race", 0, "registering", "registering", {"writer": i})
        with lock:
            outcomes.append(result)
        store.close()

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)

    winners = [o for o in outcomes if o is not None]
    losers = [o for o in outcomes if o is None]
    assert len(winners) == 1, f"expected exactly 1 winner, got {len(winners)}: {outcomes}"
    assert len(losers) == n - 1

    verifier = CampaignStateStore(db_path)
    final = verifier.read("race")
    assert final.generation == 1
    verifier.close()


def test_stale_generation_replay_rejected(tmp_path):
    db_path = str(tmp_path / "stale.db")
    store = CampaignStateStore(db_path)
    store.create("stale", "registering", {})

    winner_result = store.transition("stale", 0, "registering", "registering", {"who": "B"})
    assert winner_result == 1

    stale_result = store.transition("stale", 0, "registering", "registering", {"who": "A-STALE"})
    assert stale_result is None, "a stale (already-superseded) generation must never win"

    final = store.read("stale")
    assert final.payload == {"who": "B"}
    assert final.generation == 1
    store.close()


def test_terminal_is_unconditionally_a_dead_end(tmp_path):
    db_path = str(tmp_path / "terminal.db")
    store = CampaignStateStore(db_path)
    store.create("term", "registering", {})

    to_registered = store.transition("term", 0, "registering", "registered", {})
    assert to_registered == 1
    to_active = store.transition("term", 1, "registered", "active", {})
    assert to_active == 2
    to_terminal = store.transition("term", 2, "active", "terminal", {})
    assert to_terminal == 3

    # Correct generation, correct claimed predecessor ("terminal") --
    # must STILL be rejected. This is the exact regression the design
    # review caught and corrected: the terminal guard must be
    # unconditional, never subsumed by the predecessor check.
    resurrection = store.transition("term", 3, "terminal", "active", {})
    assert resurrection is None, "terminal must be an unconditional dead end"

    final = store.read("term")
    assert final.state == "terminal"
    assert final.generation == 3
    store.close()


def test_illegal_predecessor_jump_rejected(tmp_path):
    db_path = str(tmp_path / "fsm.db")
    store = CampaignStateStore(db_path)
    store.create("fsm", "registering", {})

    # Claiming "registered" as the predecessor when the row is actually
    # still "registering" must be rejected atomically -- not via a
    # separate pre-check.
    illegal = store.transition("fsm", 0, "registered", "active", {})
    assert illegal is None

    legal = store.transition("fsm", 0, "registering", "registered", {})
    assert legal == 1
    store.close()


def test_delete_is_rejected_at_the_database_level(tmp_path):
    db_path = str(tmp_path / "nodelete.db")
    store = CampaignStateStore(db_path)
    store.create("nodel", "registering", {"incarnation": "X"})

    with pytest.raises(sqlite3.IntegrityError):
        store.conn.execute("DELETE FROM resource_state WHERE resource_key=?", ("nodel",))

    row = store.read("nodel")
    assert row is not None
    assert row.payload["incarnation"] == "X"
    store.close()


def test_aba_hazard_closed_end_to_end(tmp_path):
    """Reproduces the exact cross-incarnation contamination trace from
    campaigns/A5-campaign-identity/G1-review.md and confirms it can no
    longer be constructed now that DELETE is rejected."""
    db_path = str(tmp_path / "aba.db")
    store = CampaignStateStore(db_path)
    store.create("aba", "registering", {"incarnation": "X"})
    stale_generation_captured_by_a_worker = store.read("aba").generation

    with pytest.raises(sqlite3.IntegrityError):
        store.conn.execute("DELETE FROM resource_state WHERE resource_key=?", ("aba",))
    # Since delete failed, there is no "fresh incarnation Y at generation 0"
    # for the stale worker to collide with -- confirm the row is still X.
    assert store.read("aba").payload["incarnation"] == "X"

    # The stale worker's own resume of X (not a contamination of some
    # other incarnation) still legitimately succeeds.
    legit_resume = store.transition(
        "aba", stale_generation_captured_by_a_worker, "registering", "registered",
        {"incarnation": "X", "phase": "confirmed"},
    )
    assert legit_resume is not None
    store.close()


def test_malformed_payload_fails_closed(tmp_path):
    db_path = str(tmp_path / "malformed.db")
    store = CampaignStateStore(db_path)
    store.conn.execute(
        "INSERT INTO resource_state (resource_key, state, state_payload, generation, updated_at) "
        "VALUES ('mal','registering','NOT-VALID-JSON{{{',0,0)"
    )
    with pytest.raises(UnrecoverableCampaignState):
        store.read("mal")

    # No write may have occurred as a side effect of the failed read.
    row = store.conn.execute(
        "SELECT generation FROM resource_state WHERE resource_key='mal'"
    ).fetchone()
    assert row[0] == 0
    store.close()


def test_read_is_a_plain_snapshot_not_a_lock(tmp_path):
    """read() must never itself mutate state or generation."""
    db_path = str(tmp_path / "readonly.db")
    store = CampaignStateStore(db_path)
    store.create("ro", "registering", {})
    before = store.read("ro")
    for _ in range(5):
        store.read("ro")
    after = store.read("ro")
    assert before.generation == after.generation == 0
    store.close()


@pytest.mark.parametrize("stage", ["connect", "wal", "schema"])
@pytest.mark.parametrize("code", [sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED])
def test_cold_open_retries_whole_sequence_with_fresh_connections(tmp_path, monkeypatch, stage, code):
    import core.campaign_state as campaign_state

    real_connect = sqlite3.connect
    connections = []
    attempts = []
    sleeps = []
    error = sqlite3.OperationalError("simulated cold-open contention")
    error.sqlite_errorcode = code

    class Connection(sqlite3.Connection):
        def execute(self, sql, *args):
            if len(attempts) <= 2:
                if stage == "wal" and sql == "PRAGMA journal_mode=WAL":
                    raise error
                if stage == "schema" and sql.lstrip().startswith("CREATE TRIGGER"):
                    raise error
            return super().execute(sql, *args)

    def connect(path, **kwargs):
        assert kwargs == {"isolation_level": None, "timeout": 30.0}
        for previous in connections:
            with pytest.raises(sqlite3.ProgrammingError, match="closed"):
                sqlite3.Connection.execute(previous, "SELECT 1")
        attempts.append(path)
        if stage == "connect" and len(attempts) <= 2:
            raise error
        conn = real_connect(path, factory=Connection, **kwargs)
        connections.append(conn)
        return conn

    monkeypatch.setattr(campaign_state.sqlite3, "connect", connect)
    monkeypatch.setattr(campaign_state.time, "sleep", sleeps.append)
    store = CampaignStateStore(str(tmp_path / "retry.db"))
    try:
        assert len(attempts) == 3
        assert len(connections) == (1 if stage == "connect" else 3)
        assert len({id(conn) for conn in connections}) == len(connections)
        assert store.conn is connections[-1]
        assert 0.05 <= sleeps[0] <= 0.07
        assert 0.10 <= sleeps[1] <= 0.12
        assert store.create("retry", "registering", {"ok": True}) == 0
        assert store.read("retry").payload == {"ok": True}
    finally:
        store.close()


@pytest.mark.parametrize("failure,code,attempt_count", [
    (sqlite3.OperationalError, sqlite3.SQLITE_BUSY, 6),
    (sqlite3.OperationalError, sqlite3.SQLITE_LOCKED, 6),
    (sqlite3.OperationalError, sqlite3.SQLITE_ERROR, 1),
    (KeyboardInterrupt, None, 1),
])
def test_cold_open_failure_closes_every_connection(tmp_path, monkeypatch, failure, code, attempt_count):
    import core.campaign_state as campaign_state

    real_connect = sqlite3.connect
    connections = []
    sleeps = []
    error = failure("initialization failed")
    if code is not None:
        error.sqlite_errorcode = code

    class Connection(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql == "COMMIT":
                raise error
            return super().execute(sql, *args)

    def connect(path, **kwargs):
        conn = real_connect(path, factory=Connection, **kwargs)
        connections.append(conn)
        return conn

    monkeypatch.setattr(campaign_state.sqlite3, "connect", connect)
    monkeypatch.setattr(campaign_state.time, "sleep", sleeps.append)
    with pytest.raises(failure) as caught:
        CampaignStateStore(str(tmp_path / "failure.db"))
    assert caught.value is error
    assert len(connections) == attempt_count
    assert len(sleeps) == attempt_count - 1
    for conn in connections:
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            conn.execute("SELECT 1")
