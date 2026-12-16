"""JV-GOV-803 (COUNCIL-fix1215-w3 item 6): the Morning Report labels objection lines (and an
empty recorded history) RECORDED, never VERIFIED, and reads the objection log through a
read-only view of committed rows that cannot replay a pending record, checkpoint the database,
or create or modify SQLite sidecars. When a safe read is unavailable the section is NOT RECORDED."""
import hashlib
import os
import sqlite3
from contextlib import closing

import pytest

from core.objection import Objection, ObjectionCategory, ObjectionLog, _hash
from jarvis_platform.mission import MissionState, ObjectionHook
from jarvis_platform.report import morning as M
from jarvis_platform.report import render, verify

from tests.platform.report.conftest import step


def _objection(mission, i, category=ObjectionCategory.SAFETY_RISK):
    return Objection(mission, f"cor_obj_{mission}_{i}", category, f"evidence {mission} {i}", float(i))


def _odir(env):
    return env.data / "objections"


def _read(env, mission_id):
    src = M.Sources()
    return M._objections(src, src.resolved(), mission_id)


def _snapshot(directory):
    out = {}
    for name in sorted(os.listdir(directory)):
        p = os.path.join(directory, name)
        st = os.stat(p)
        with open(p, "rb") as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
        out[name] = (st.st_size, st.st_mtime_ns, digest)
    return out


def test_objection_lines_and_empty_history_are_recorded_not_verified(make_engine, env):
    eng = make_engine([step("a", "t_status", ["git", "status"], tier=0), step("b", "t_admin", tier=3)])
    eng.objections = ObjectionHook(ObjectionLog(str(_odir(env))))
    mid = eng.create("deploy it")
    assert eng.run(mid).state is MissionState.FAILED
    lines = render(mid).splitlines()
    hits = [ln for ln in lines if "objection [`AUTHORITY_VIOLATION`]" in ln]
    assert hits and all(ln.startswith(f"- {M.RECORDED} ") and not M.is_verified_line(ln) for ln in hits)
    assert verify(mid) == []

    other = make_engine([step("a", "t_status", ["git", "status"], tier=0)])
    mid2 = other.create("look")
    other.run(mid2)
    lines2 = render(mid2).splitlines()
    assert f"- {M.RECORDED} the objection log holds no objection for this mission" in lines2
    assert not any(M.is_verified_line(ln) and "objection" in ln for ln in lines2)


def test_report_view_filters_by_mission(env):
    log = ObjectionLog(str(_odir(env)))
    for i in range(2):
        assert log.raise_objection(_objection("mis_AAAAAAAAAA", i)).error is None
    assert log.raise_objection(_objection("mis_BBBBBBBBBB", 9)).error is None
    got = _read(env, "mis_AAAAAAAAAA")
    assert got["known"] is True
    assert [it["correlation_id"] for it in got["items"]] == [
        "cor_obj_mis_AAAAAAAAAA_0", "cor_obj_mis_AAAAAAAAAA_1"]
    assert _read(env, "mis_CCCCCCCCCC") == {"known": True, "items": []}


def test_unreadable_objection_storage_is_not_recorded(env):
    _odir(env).mkdir()
    (_odir(env) / "objections.sqlite3").write_bytes(b"this is not a database" * 64)
    (_odir(env) / "objections.checkpoint.lock").write_bytes(b"")
    got = _read(env, "mis_AAAAAAAAAA")
    assert got["known"] is False and "unreadable" in got["why"]


def test_busy_objection_log_is_not_recorded(env, monkeypatch):
    log = ObjectionLog(str(_odir(env)))
    assert log.raise_objection(_objection("mis_AAAAAAAAAA", 0)).error is None
    monkeypatch.setattr(M, "_OBJECTION_LOCK_TIMEOUT", 0.05)
    with log._checkpoint_lock():
        got = _read(env, "mis_AAAAAAAAAA")
    assert got["known"] is False and "busy" in got["why"]


def test_pending_record_is_neither_shown_nor_replayed(env):
    log = ObjectionLog(str(_odir(env)))
    assert log.raise_objection(_objection("mis_AAAAAAAAAA", 0)).error is None
    pending = _objection("mis_AAAAAAAAAA", 1)
    checkpoints = log._read_checkpoints()
    with closing(sqlite3.connect(str(log.db_path))) as conn:
        tip = conn.execute("SELECT row_hash FROM objections ORDER BY seq DESC LIMIT 1").fetchone()[0]
    seq = len(checkpoints) + 1
    row_hash = _hash(tip, {"seq": seq, **log._fields(pending)})
    log._stage_pending(seq, tip, row_hash, pending)
    before = _snapshot(_odir(env))

    got = _read(env, "mis_AAAAAAAAAA")

    assert got["known"] is True
    assert [it["correlation_id"] for it in got["items"]] == ["cor_obj_mis_AAAAAAAAAA_0"]
    assert _snapshot(_odir(env)) == before
    with closing(sqlite3.connect(f"{log.db_path.as_uri()}?mode=ro", uri=True)) as conn:
        assert conn.execute("SELECT count(*) FROM objections").fetchone()[0] == 1


def test_report_read_leaves_objection_dir_unchanged_without_sidecars(env):
    log = ObjectionLog(str(_odir(env)))
    assert log.raise_objection(_objection("mis_AAAAAAAAAA", 0)).error is None
    assert not any(n.endswith(("-wal", "-shm")) for n in os.listdir(_odir(env)))
    before = _snapshot(_odir(env))
    assert _read(env, "mis_AAAAAAAAAA")["known"] is True
    assert _snapshot(_odir(env)) == before


def test_report_read_leaves_objection_dir_unchanged_with_wal_sidecars(env):
    log = ObjectionLog(str(_odir(env)))
    assert log.raise_objection(_objection("mis_AAAAAAAAAA", 0)).error is None
    holder = sqlite3.connect(str(log.db_path))          # keeps -wal / -shm in existence
    try:
        holder.execute("PRAGMA journal_mode=WAL")
        holder.execute("SELECT count(*) FROM objections").fetchone()
        names = os.listdir(_odir(env))
        assert "objections.sqlite3-wal" in names and "objections.sqlite3-shm" in names
        before = _snapshot(_odir(env))
        got = _read(env, "mis_AAAAAAAAAA")
        assert got["known"] is True and len(got["items"]) == 1
        assert _snapshot(_odir(env)) == before
    finally:
        holder.close()
