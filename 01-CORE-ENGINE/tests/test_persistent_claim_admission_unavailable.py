"""Fix-10 follow-up (COUNCIL-fix10-followup-scope-1208-r1): when the
reservation claim in `PersistentRecoveryGuard.begin_attempt()` raises the
typed `RecoveryAdmissionUnavailable`, this attempt's own claim row is closed
as terminal/refused (only after confirming the lease is not held under its
claim_id) and the same exception propagates.  Raw or unknown errors, a failed
owner read, or a lease held under this claim_id all leave the row `pending`
for the reconciliation sweep.
"""
from __future__ import annotations

import sqlite3

import pytest

import infrastructure.persistent_guards as persistent_guards
from core.campaign_state import CampaignStateStore
from infrastructure.guards import (
    GuardPolicy,
    ProbeOutcome,
    RecoveryAdmissionUnavailable,
)
from infrastructure.persistent_guards import (
    PersistentRecoveryGuard,
    _scan_claim_rows,
    write_heartbeat,
)

FIXED_NOW = 1_800_000_000.0


def fixed_clock() -> float:
    return FIXED_NOW


@pytest.fixture
def guard(tmp_path):
    cs_path = str(tmp_path / "campaign_state.db")
    write_heartbeat(CampaignStateStore(cs_path), FIXED_NOW)
    g = PersistentRecoveryGuard(
        service="svc",
        policy=GuardPolicy(consecutive_unhealthy_required=1, cooldown_seconds=0),
        clock=fixed_clock,
        reservation_db_path=str(tmp_path / "reservation.db"),
        campaign_state_db_path=cs_path,
    )
    g.observe(ProbeOutcome.UNHEALTHY)
    yield g
    g.close()


def _only_claim_row(g):
    rows = _scan_claim_rows(g.campaign_state_db_path, g.service)
    assert len(rows) == 1, rows
    return rows[0]


def _lease_owners(g):
    conn = sqlite3.connect(g.reservation_db_path)
    try:
        return [r[0] for r in conn.execute("SELECT owner_token FROM recovery_reservation")]
    finally:
        conn.close()


def _assert_not_admitted(g):
    assert g._locked is False
    assert g._reservation_token is None
    assert g._claim_id is None
    assert g.last_attempt_at == 0.0
    assert len(g._attempts) == 0


def test_typed_denial_closes_own_claim_as_refused(guard, monkeypatch):
    raised = RecoveryAdmissionUnavailable("store busy (test)")

    def busy_claim(service, owner_token, now, lease_seconds):
        raise raised

    monkeypatch.setattr(guard._reservation_store, "claim", busy_claim)
    with pytest.raises(RecoveryAdmissionUnavailable) as caught:
        guard.begin_attempt()
    assert caught.value is raised
    row = _only_claim_row(guard)
    assert row.state == "terminal"
    assert row.payload["outcome"] == "refused"
    assert row.payload["claim_id"] not in _lease_owners(guard)
    assert _lease_owners(guard) == []
    _assert_not_admitted(guard)


def test_raw_error_leaves_claim_pending(guard, monkeypatch):
    def broken_claim(service, owner_token, now, lease_seconds):
        raise sqlite3.OperationalError("disk I/O error (test)")

    monkeypatch.setattr(guard._reservation_store, "claim", broken_claim)
    with pytest.raises(sqlite3.OperationalError) as caught:
        guard.begin_attempt()
    assert not isinstance(caught.value, RecoveryAdmissionUnavailable)
    row = _only_claim_row(guard)
    assert row.state == "pending"
    assert row.payload["outcome"] is None
    _assert_not_admitted(guard)


def test_lease_held_by_own_claim_id_leaves_claim_pending(guard, monkeypatch):
    real_claim = guard._reservation_store.claim

    def ambiguous_claim(service, owner_token, now, lease_seconds):
        # The lease was written under this claim_id, yet the call reports
        # the typed failure (ambiguous point): the row must not be closed.
        assert real_claim(service, owner_token, now, lease_seconds)
        raise RecoveryAdmissionUnavailable("ambiguous (test)")

    monkeypatch.setattr(guard._reservation_store, "claim", ambiguous_claim)
    with pytest.raises(RecoveryAdmissionUnavailable):
        guard.begin_attempt()
    row = _only_claim_row(guard)
    assert row.state == "pending"
    assert _lease_owners(guard) == [row.payload["claim_id"]]
    _assert_not_admitted(guard)


def test_owner_read_failure_leaves_claim_pending(guard, monkeypatch):
    raised = RecoveryAdmissionUnavailable("store busy (test)")

    def busy_claim(service, owner_token, now, lease_seconds):
        raise raised

    def unreadable_owner(reservation_db_path, service, now):
        raise sqlite3.OperationalError("database is locked (test)")

    monkeypatch.setattr(guard._reservation_store, "claim", busy_claim)
    monkeypatch.setattr(persistent_guards, "_current_owner", unreadable_owner)
    with pytest.raises(RecoveryAdmissionUnavailable) as caught:
        guard.begin_attempt()
    assert caught.value is raised
    assert _only_claim_row(guard).state == "pending"
    _assert_not_admitted(guard)


def test_ordinary_refusal_path_unchanged(guard, monkeypatch):
    monkeypatch.setattr(
        guard._reservation_store, "claim", lambda *a, **k: False
    )
    with pytest.raises(persistent_guards.RecoveryInFlight) as caught:
        guard.begin_attempt()
    assert not isinstance(caught.value, RecoveryAdmissionUnavailable)
    row = _only_claim_row(guard)
    assert row.state == "terminal"
    assert row.payload["outcome"] == "refused"
