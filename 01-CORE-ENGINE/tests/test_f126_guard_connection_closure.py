"""F-126 (guard-store part): every RecoveryReservationStore connection is closed.

Council COUNCIL-batchI-low-unclassified-r1 (F-126, EDIT) approved wrapping each
guard-store connection lifetime in ``contextlib.closing`` while keeping the
existing transaction context and SQL.  The sqlite3 connection context manager
ends the transaction but does not close the connection, so these tests count
open connections on both the success and the error paths.
"""
from __future__ import annotations

import sqlite3

import pytest

import infrastructure.guards as guards
from infrastructure.guards import RecoveryReservationStore


class _TrackedConnection(sqlite3.Connection):
    opened: list["_TrackedConnection"] = []

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.closed_by_caller = False
        _TrackedConnection.opened.append(self)

    def close(self) -> None:
        self.closed_by_caller = True
        super().close()


@pytest.fixture
def tracked(monkeypatch):
    _TrackedConnection.opened = []
    real_connect = sqlite3.connect

    def connect(*args, **kwargs):
        kwargs["factory"] = _TrackedConnection
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(guards.sqlite3, "connect", connect)
    return _TrackedConnection.opened


def _assert_all_closed(opened):
    assert opened, "no connection was opened"
    assert all(c.closed_by_caller for c in opened), [c.closed_by_caller for c in opened]


def test_success_paths_close_every_connection(tracked, tmp_path):
    store = RecoveryReservationStore(str(tmp_path / "res.db"))
    assert store.claim("svc", "tok-a", now=100.0, lease_seconds=50.0) is True
    assert store.active("svc", now=120.0) is True
    assert store.claim("svc", "tok-b", now=120.0, lease_seconds=50.0) is False
    store.release("svc", "tok-a", now=130.0)
    assert store.active("svc", now=131.0) is False
    assert store.claim("svc", "tok-b", now=131.0, lease_seconds=50.0) is True
    assert len(tracked) == 7  # __init__ + 6 operations, one connection each
    _assert_all_closed(tracked)


@pytest.mark.parametrize("operation", ["claim", "active", "release"])
def test_error_paths_close_the_connection(tracked, tmp_path, operation):
    db = tmp_path / "res.db"
    store = RecoveryReservationStore(str(db))
    raw = sqlite3.connect(str(db))
    raw.execute("DROP TABLE recovery_reservation")
    raw.commit()
    raw.close()
    tracked.clear()
    calls = {
        "claim": lambda: store.claim("svc", "tok", now=1.0, lease_seconds=1.0),
        "active": lambda: store.active("svc", now=1.0),
        "release": lambda: store.release("svc", "tok", now=1.0),
    }
    with pytest.raises(sqlite3.OperationalError):
        calls[operation]()
    assert len(tracked) == 1
    _assert_all_closed(tracked)
