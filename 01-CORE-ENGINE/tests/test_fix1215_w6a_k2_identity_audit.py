"""fix1215 W6a K2 item 36 (JV-MNT-1005): audit_ids() is really read-only,
validates and quotes identifiers, always closes, and counts non-string IDs
as invalid."""

import os
import sqlite3
import stat

import pytest

from core import identity
from core.identity import EntityType, audit_ids, new_id


def _db(path, rows, decl="TEXT"):
    conn = sqlite3.connect(str(path))
    conn.execute(f"CREATE TABLE missions (mission_id {decl})")
    conn.executemany("INSERT INTO missions VALUES (?)", [(r,) for r in rows])
    conn.commit()
    conn.close()


def test_mnt1005_integer_id_counts_invalid(tmp_path):
    db = tmp_path / "a.db"
    _db(db, [123, new_id(EntityType.MISSION), None], decl="")
    report = audit_ids(str(db), [("missions", "mission_id")])
    assert report["missions.mission_id"] == {"canonical": 1, "legacy": 0, "invalid": 1, "null": 1}


def test_mnt1005_read_only_database_works_and_is_not_written(tmp_path, monkeypatch):
    db = tmp_path / "ro.db"
    _db(db, ["mis_legacy_one"])
    os.chmod(db, stat.S_IREAD)
    try:
        seen = []
        real = sqlite3.connect

        def spy(target, *a, **k):
            seen.append((target, k.get("uri")))
            return real(target, *a, **k)

        monkeypatch.setattr(identity.sqlite3, "connect", spy)
        report = audit_ids(str(db), [("missions", "mission_id")])
        assert report["missions.mission_id"]["legacy"] == 1
        assert seen and str(seen[0][0]).endswith("?mode=ro") and seen[0][1] is True
    finally:
        os.chmod(db, stat.S_IREAD | stat.S_IWRITE)


def test_mnt1005_missing_path_creates_no_file(tmp_path):
    db = tmp_path / "missing.db"
    assert audit_ids(str(db), [("missions", "mission_id")]) == {}
    assert not db.exists()


@pytest.mark.parametrize("pair", [("x; DROP TABLE missions", "mission_id"),
                                  ("missions", "mission_id FROM missions; --"),
                                  ("missions", '"q"'), ("", "c")])
def test_mnt1005_invalid_identifier_refused(tmp_path, pair):
    db = tmp_path / "b.db"
    _db(db, ["mis_legacy_one"])
    with pytest.raises(ValueError):
        audit_ids(str(db), [pair])


def test_mnt1005_connection_closed_on_error_path(tmp_path, monkeypatch):
    db = tmp_path / "c.db"
    _db(db, ["mis_legacy_one"])
    closed = []
    real = sqlite3.connect

    class Wrapped:
        def __init__(self, conn):
            self.conn = conn

        def execute(self, *a):
            raise RuntimeError("boom")

        def close(self):
            closed.append(True)
            self.conn.close()

    monkeypatch.setattr(identity.sqlite3, "connect", lambda *a, **k: Wrapped(real(*a, **k)))
    with pytest.raises(RuntimeError):
        audit_ids(str(db), [("missions", "mission_id")])
    assert closed == [True]
