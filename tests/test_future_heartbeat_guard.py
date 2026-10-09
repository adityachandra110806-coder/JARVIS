"""CP-09 B5-5 heartbeat gate checks with temporary SQLite stores."""

from __future__ import annotations

import sqlite3

import pytest

from core.campaign_state import CampaignStateStore
from infrastructure.guards import GuardPolicy, ProbeOutcome
from infrastructure.persistent_guards import (
    SWEEP_FUTURE_TOLERANCE_SECONDS,
    SWEEP_STALENESS_BOUND_SECONDS,
    PersistentRecoveryGuard,
    ReconciliationSweepStale,
    write_heartbeat,
)

NOW = 10000.0
HEARTBEAT_KEY = "recovery_sweep_heartbeat"


@pytest.fixture
def paths(tmp_path):
    return {
        "cs": str(tmp_path / "campaign_state.db"),
        "res": str(tmp_path / "reservation.db"),
    }


def make_guard(paths, clock=lambda: NOW):
    guard = PersistentRecoveryGuard(
        service="svc",
        policy=GuardPolicy(consecutive_unhealthy_required=1, cooldown_seconds=0),
        reservation_db_path=paths["res"],
        campaign_state_db_path=paths["cs"],
        clock=clock,
    )
    guard.observe(ProbeOutcome.UNHEALTHY)
    return guard


def set_heartbeat(paths, payload):
    CampaignStateStore(paths["cs"]).create(HEARTBEAT_KEY, "active", payload)


def assert_no_admission(paths, guard):
    with sqlite3.connect(paths["cs"]) as conn:
        keys = [row[0] for row in conn.execute("SELECT resource_key FROM resource_state")]
    assert set(keys) <= {HEARTBEAT_KEY}  # no Phase 0 claim
    with sqlite3.connect(paths["res"]) as conn:
        reservations = conn.execute("SELECT service, owner_token FROM recovery_reservation").fetchall()
    assert reservations == []
    assert guard._locked is False
    assert guard._reservation_token is None
    assert guard._claim_id is None
    assert guard._claim_resource_key is None


def test_constants_match_ruling():
    assert SWEEP_FUTURE_TOLERANCE_SECONDS == 5.0
    assert SWEEP_STALENESS_BOUND_SECONDS == 900.0


@pytest.mark.parametrize("ts", [NOW + 5.0, NOW, NOW - 0.000001, NOW - 900.0])
def test_in_window_passes_heartbeat_gate(paths, ts):
    set_heartbeat(paths, {"last_swept_at": ts})
    guard = make_guard(paths)
    guard.begin_attempt()
    assert guard._locked is True
    assert guard._claim_id is not None
    guard.end_attempt(recovered=True)


@pytest.mark.parametrize("ts", [NOW + 5.000001, NOW + 86400.0, NOW - 900.000001, NOW - 3600.0])
def test_out_of_window_refuses_without_admission(paths, ts):
    set_heartbeat(paths, {"last_swept_at": ts})
    guard = make_guard(paths)
    with pytest.raises(ReconciliationSweepStale):
        guard.begin_attempt()
    assert_no_admission(paths, guard)


@pytest.mark.parametrize("ts", [
    None, "10000", True, False, float("nan"), float("inf"), float("-inf"),
    {"x": 1}, 10**400, -(10**400),
])
def test_malformed_timestamp_refuses_without_admission(paths, ts):
    set_heartbeat(paths, {"last_swept_at": ts})
    guard = make_guard(paths)
    with pytest.raises(ReconciliationSweepStale):
        guard.begin_attempt()
    assert_no_admission(paths, guard)


@pytest.mark.parametrize("payload", [{}, None, "invalid"])
def test_malformed_payload_refuses_without_admission(paths, payload):
    set_heartbeat(paths, payload)
    guard = make_guard(paths)
    with pytest.raises(ReconciliationSweepStale):
        guard.begin_attempt()
    assert_no_admission(paths, guard)


def test_missing_row_refuses_without_admission(paths):
    guard = make_guard(paths)
    with pytest.raises(ReconciliationSweepStale):
        guard.begin_attempt()
    assert_no_admission(paths, guard)


@pytest.mark.parametrize("now", [
    None, "10000", True, False, float("nan"), float("inf"), float("-inf"), 10**400,
])
def test_malformed_clock_value_refuses_without_admission(paths, now):
    set_heartbeat(paths, {"last_swept_at": NOW})
    guard = make_guard(paths, clock=lambda: now)
    with pytest.raises(ReconciliationSweepStale):
        guard.begin_attempt()
    assert_no_admission(paths, guard)


def test_clock_exception_propagates_same_object_before_store_read(paths, monkeypatch):
    set_heartbeat(paths, {"last_swept_at": NOW})
    sentinel = RuntimeError("clock failed")

    def boom():
        raise sentinel

    guard = make_guard(paths, clock=boom)

    def unexpected_read(_key):
        pytest.fail("heartbeat store read occurred after clock failure")

    monkeypatch.setattr(guard._cs, "read", unexpected_read)
    with pytest.raises(RuntimeError) as caught:
        guard.begin_attempt()
    assert caught.value is sentinel
    assert_no_admission(paths, guard)


def test_store_read_exception_propagates_same_object(paths, monkeypatch):
    set_heartbeat(paths, {"last_swept_at": NOW})
    sentinel = sqlite3.OperationalError("store read failed")
    guard = make_guard(paths)

    def boom(_key):
        raise sentinel

    monkeypatch.setattr(guard._cs, "read", boom)
    with pytest.raises(sqlite3.OperationalError) as caught:
        guard.begin_attempt()
    assert caught.value is sentinel
    assert_no_admission(paths, guard)


def test_write_heartbeat_then_fresh_admits(paths):
    write_heartbeat(CampaignStateStore(paths["cs"]), NOW - 1.0)
    guard = make_guard(paths)
    guard.begin_attempt()
    assert guard._locked is True
    guard.end_attempt(recovered=True)
