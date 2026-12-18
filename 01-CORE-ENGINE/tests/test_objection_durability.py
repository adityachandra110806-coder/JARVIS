"""F-015 sub-claim 2 / F-111: durable pending payload with exactly-once replay.

Kills use a REAL subprocess that terminates itself with os._exit (no cleanup,
no finally blocks, no atexit) at a named point; the parent then reopens the
log and checks recovery. Runs on both Windows and POSIX.
"""

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from core import objection as module
from core.objection import GENESIS, Objection, ObjectionCategory, ObjectionLog

ROOT = str(Path(__file__).resolve().parent.parent)
MISSION = "mis_0123456789"
KILLED = 37

CHILD = textwrap.dedent('''
    import os, sys
    sys.path.insert(0, sys.argv[1])
    from core import objection as m
    from core.objection import Objection, ObjectionCategory, ObjectionLog

    def die(*args, **kwargs):
        os._exit(37)

    directory, point, index = sys.argv[2], sys.argv[3], int(sys.argv[4])
    cls = ObjectionLog
    if point == "open_commit":
        cls._commit_row = die
    elif point == "open_clear":
        cls._clear_pending = die
    log = cls(directory)
    item = Objection("mis_0123456789", "cor_existing_%d" % index,
                     ObjectionCategory.SAFETY_RISK, "evidence %d" % index, float(index))
    if point == "checkpoint":
        log._append_checkpoint = die
    elif point == "ckpt_done":
        original = log._append_checkpoint
        def after(*args):
            original(*args)
            os._exit(37)
        log._append_checkpoint = after
    elif point == "commit":
        log._commit_row = die
    elif point == "pointer":
        log._publish_current = die
    if point in ("checkpoint", "ckpt_done", "commit", "pointer"):
        log.raise_objection(item)
''')


def objection(index=0, **overrides):
    return Objection(**{
        "mission_id": MISSION, "correlation_id": f"cor_existing_{index}",
        "primary_category": ObjectionCategory.SAFETY_RISK,
        "evidence": f"evidence {index}", "raised_at": float(index), **overrides,
    })


@pytest.fixture
def directory(tmp_path):
    return tmp_path / "dissent"


@pytest.fixture
def child_script(tmp_path):
    path = tmp_path / "child_objection.py"
    path.write_text(CHILD, encoding="utf-8")
    return path


def kill_at(child_script, directory, point, index=0):
    done = subprocess.run([sys.executable, "-I", str(child_script), ROOT, str(directory),
                           point, str(index)], capture_output=True, timeout=120)
    assert done.returncode == KILLED, (done.returncode, done.stderr.decode()[-2000:])


def pending_file(directory):
    return Path(directory) / "objections.pending"


def checkpoint_count(directory):
    path = Path(directory) / "objections.checkpoint"
    return len(path.read_text(encoding="utf-8").splitlines()) if path.exists() else 0


def test_kill_after_pending_before_checkpoint_recovers_once(child_script, directory):
    kill_at(child_script, directory, "checkpoint")
    assert pending_file(directory).exists()
    assert checkpoint_count(directory) == 0
    log = ObjectionLog(directory)  # open reconciles
    assert not pending_file(directory).exists()
    assert log.history() == (objection(0),)
    assert log.verify_chain()["rows"] == 1 and checkpoint_count(directory) == 1
    log = ObjectionLog(directory)  # a second open must not duplicate
    assert log.history() == (objection(0),)


@pytest.mark.parametrize("point", ["ckpt_done", "commit"])
def test_kill_after_checkpoint_before_commit_recovers_same_seq(child_script, directory, point):
    kill_at(child_script, directory, point)
    assert checkpoint_count(directory) == 1 and pending_file(directory).exists()
    witnessed = Path(directory, "objections.checkpoint").read_text(encoding="utf-8")
    log = ObjectionLog(directory)
    assert log.history() == (objection(0),)
    assert Path(directory, "objections.checkpoint").read_text(encoding="utf-8") == witnessed
    assert log.verify_chain()["intact"] and not pending_file(directory).exists()
    assert log.raise_objection(objection(1)).sequence == 2


def test_kill_after_commit_before_pointer_repairs_pointer(child_script, directory):
    kill_at(child_script, directory, "pointer")
    assert not pending_file(directory).exists()
    log = ObjectionLog(directory)  # open repairs the stale pointer through the CAS
    assert log.current(MISSION) == objection(0)
    assert log.history() == (objection(0),)


def test_kill_before_pointer_is_stale_until_reopened(child_script, directory, monkeypatch):
    kill_at(child_script, directory, "pointer")
    monkeypatch.setattr(ObjectionLog, "_repair_pointers", lambda self, repair: None)
    log = ObjectionLog(directory)
    with pytest.raises(ValueError, match="stale"):
        log.current(MISSION)
    monkeypatch.undo()
    assert ObjectionLog(directory).current(MISSION) == objection(0)


def test_two_consecutive_kills_do_not_wedge(child_script, directory):
    """F-111: two crashes after the checkpoint fsync no longer leave 2 orphans."""
    kill_at(child_script, directory, "ckpt_done", 0)
    kill_at(child_script, directory, "ckpt_done", 1)  # reopens (replays 0), then dies again
    kill_at(child_script, directory, "checkpoint", 2)  # a third, earlier-stage kill
    log = ObjectionLog(directory)
    assert log.history() == (objection(0), objection(1), objection(2))
    assert log.verify_chain()["intact"]
    result = log.raise_objection(objection(3))
    assert result.sequence == 4 and result.error is None
    assert [item.correlation_id for item in log.history()] == [
        f"cor_existing_{i}" for i in range(4)]
    assert checkpoint_count(directory) == 4


def test_kill_during_replay_is_idempotent(child_script, directory):
    kill_at(child_script, directory, "commit")
    kill_at(child_script, directory, "open_commit")  # dies while replaying, post-checkpoint
    kill_at(child_script, directory, "open_clear")  # replays+commits, dies before clearing
    assert pending_file(directory).exists()
    log = ObjectionLog(directory)
    assert log.history() == (objection(0),)  # exactly once, no duplicate
    assert not pending_file(directory).exists()
    assert log.verify_chain()["intact"] and checkpoint_count(directory) == 1


def _prepare_pending(child_script, directory):
    kill_at(child_script, directory, "commit")
    return pending_file(directory)


def _snapshot(directory):
    return {p.name: p.read_bytes() for p in Path(directory).iterdir()
            if p.suffix in (".sqlite3", ".checkpoint") or p.name == "objections.pending"}


def _tamper_evidence(data):
    data["fields"]["evidence"] = "forged"


def _tamper_previous(data):
    data["previous"] = "a" * 64


def _tamper_seq(data):
    data["seq"] = 5


def _reforge_previous(data):
    """Internally consistent record (hash recomputed) that does not extend the chain."""
    data["previous"] = "a" * 64
    data["row_hash"] = module._hash(data["previous"], {"seq": data["seq"], **data["fields"]})


@pytest.mark.parametrize("tamper", [_tamper_evidence, _tamper_previous, _tamper_seq, _reforge_previous,
                                    "garbage"],
                         ids=["evidence", "previous", "seq", "reforged-previous", "malformed"])
def test_pending_mismatch_refuses_integrity(child_script, directory, tamper):
    path = _prepare_pending(child_script, directory)
    if tamper == "garbage":
        path.write_bytes(b"{not json")
    else:
        data = json.loads(path.read_text(encoding="utf-8"))
        tamper(data)
        path.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
    before = _snapshot(directory)
    log = ObjectionLog(directory)  # construction must not raise nor "fix" anything
    assert not log.verify_chain()["intact"]
    result = log.raise_objection(objection(1))
    assert result.sequence is None and result.error == "ValueError"
    assert _snapshot(directory) == before  # nothing written, pending never auto-deleted
    assert pending_file(directory).exists()


def test_unwitnessed_pending_not_extending_chain_refuses(child_script, directory):
    """Staged-before-checkpoint record, internally consistent but on a foreign chain."""
    kill_at(child_script, directory, "checkpoint")
    path = pending_file(directory)
    data = json.loads(path.read_text(encoding="utf-8"))
    _reforge_previous(data)
    path.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
    before = _snapshot(directory)
    log = ObjectionLog(directory)
    assert not log.verify_chain()["intact"]
    result = log.raise_objection(objection(1))
    assert result.sequence is None and result.error == "ValueError"
    assert _snapshot(directory) == before and checkpoint_count(directory) == 0


def test_pending_conflicting_with_committed_row_refuses(child_script, directory):
    path = _prepare_pending(child_script, directory)
    saved = path.read_bytes()
    log = ObjectionLog(directory)
    assert log.history() == (objection(0),)
    # re-plant a pending record for an already-committed seq with a different hash
    data = json.loads(saved.decode("utf-8"))
    data["fields"]["evidence"] = "other"
    data["row_hash"] = module._hash(data["previous"], {
        "seq": data["seq"], **data["fields"]})
    path.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
    assert not log.verify_chain()["intact"]
    assert log.raise_objection(objection(1)).sequence is None
    assert pending_file(directory).exists()


def test_legacy_single_orphan_still_skipped(directory):
    log = ObjectionLog(directory)
    assert log.raise_objection(objection(0)).sequence == 1
    log._append_checkpoint(2, "f" * 64, log._read_checkpoints())  # hash-only orphan
    assert log.verify_chain()["reason"] == "uncommitted checkpoint"
    result = log.raise_objection(objection(1))
    assert result.sequence == 3 and result.error is None
    assert log.verify_chain()["intact"]


def test_legacy_double_orphan_still_rollback(directory):
    log = ObjectionLog(directory)
    log.raise_objection(objection(0))
    for seq in (2, 3):
        log._append_checkpoint(seq, "f" * 64, log._read_checkpoints())
    assert "rollback" in log.verify_chain()["reason"]
    assert log.raise_objection(objection(1)).sequence is None
    assert checkpoint_count(directory) == 3


def test_pending_durable_before_checkpoint_order(directory, monkeypatch):
    log = ObjectionLog(directory)
    events = []
    real_fsync, real_replace = module._fsync, os.replace
    real_checkpoint = log._append_checkpoint
    real_commit = log._commit_row
    real_clear = log._clear_pending

    def spy_fsync(fd):
        events.append("fsync")
        real_fsync(fd)

    def spy_replace(src, dst, *a, **k):
        events.append("replace")
        return real_replace(src, dst, *a, **k)

    def spy_checkpoint(*a):
        events.append("checkpoint")
        return real_checkpoint(*a)

    def spy_commit(*a):
        events.append("commit")
        return real_commit(*a)

    def spy_clear():
        events.append("clear")
        return real_clear()

    monkeypatch.setattr(module, "_fsync", spy_fsync)
    monkeypatch.setattr(module.os, "replace", spy_replace)
    monkeypatch.setattr(log, "_append_checkpoint", spy_checkpoint)
    monkeypatch.setattr(log, "_commit_row", spy_commit)
    monkeypatch.setattr(log, "_clear_pending", spy_clear)
    assert log.raise_objection(objection(0)).sequence == 1
    monkeypatch.undo()
    assert events.index("fsync") < events.index("replace") < events.index("checkpoint")
    if os.name != "nt":  # directory fsync after the replace, before the checkpoint
        assert "fsync" in events[events.index("replace"):events.index("checkpoint")]
    assert events.index("checkpoint") < events.index("commit") < events.index("clear")


def test_truncation_and_replacement_detection_preserved(directory):
    log = ObjectionLog(directory)
    log.raise_objection(objection(0))
    log.raise_objection(objection(1))
    path = log.checkpoint_path
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    path.write_text(lines[0], encoding="utf-8")
    assert "truncation" in log.verify_chain()["reason"]
    entry = json.loads(lines[0])
    fields = {"seq": 1, "row_hash": "e" * 64}
    forged = {**fields, "previous": GENESIS, "hash": module._hash(GENESIS, fields)}
    second_fields = {"seq": 2, "row_hash": json.loads(lines[1])["row_hash"]}
    second = {**second_fields, "previous": forged["hash"],
              "hash": module._hash(forged["hash"], second_fields)}
    assert entry["seq"] == 1
    path.write_text(json.dumps(forged) + "\n" + json.dumps(second) + "\n", encoding="utf-8")
    assert "replacement" in log.verify_chain()["reason"]
    assert log.raise_objection(objection(2)).sequence is None


def _trigger(log, on=True):
    with sqlite3.connect(log.db_path) as conn:
        if on:
            conn.execute("CREATE TRIGGER fail_commit BEFORE INSERT ON objections "
                         "BEGIN SELECT RAISE(ABORT, 'injected'); END")
        else:
            conn.execute("DROP TRIGGER fail_commit")


@pytest.mark.parametrize("fault", ["insert_trigger", "begin_immediate"])
def test_two_consecutive_caught_failures_do_not_wedge(directory, monkeypatch, fault):
    """F-111 as registered: caught post-checkpoint faults (not kills), repeated."""
    log = ObjectionLog(directory)
    assert log.raise_objection(objection(0)).sequence == 1
    if fault == "insert_trigger":
        _trigger(log)
    else:
        real = ObjectionLog._commit_row
        state = {"fail": True}

        def flaky(self, conn, *a, **k):
            if state["fail"]:
                raise sqlite3.OperationalError("database is locked")  # as a failed BEGIN
            return real(self, conn, *a, **k)

        monkeypatch.setattr(ObjectionLog, "_commit_row", flaky)
    assert log.raise_objection(objection(1)).sequence is None  # first: legacy orphan
    assert log.raise_objection(objection(2)).sequence is None  # second: pending kept
    before = checkpoint_count(directory)
    assert log.raise_objection(objection(5)).sequence is None  # fault persists: refused
    assert checkpoint_count(directory) == before  # no checkpoint, no stage
    if fault == "insert_trigger":
        _trigger(log, False)
    else:
        state["fail"] = False
    assert log.raise_objection(objection(3)).sequence is not None
    reopened = ObjectionLog(directory)
    assert reopened.verify_chain()["intact"], reopened.verify_chain()
    assert [o.correlation_id for o in reopened.history()] == [
        "cor_existing_0", "cor_existing_2", "cor_existing_3"]
    assert not pending_file(directory).exists()


def test_caught_failure_then_kill_after_checkpoint_recovers(child_script, directory):
    log = ObjectionLog(directory)
    assert log.raise_objection(objection(0)).sequence == 1
    _trigger(log)
    assert log.raise_objection(objection(1)).sequence is None  # legacy orphan seq 2
    _trigger(log, False)
    kill_at(child_script, directory, "ckpt_done", 2)  # seq 3 witnessed, then killed
    log = ObjectionLog(directory)
    assert log.verify_chain()["intact"], log.verify_chain()
    assert [o.correlation_id for o in log.history()] == ["cor_existing_0", "cor_existing_2"]


def test_witnessed_pending_conflicting_checkpoint_refuses(directory):
    log = ObjectionLog(directory)
    _trigger(log)
    assert log.raise_objection(objection(9)).sequence is None  # orphan checkpoint seq 1
    _trigger(log, False)
    fields = {**vars(objection(0)), "primary_category": "SAFETY_RISK"}
    row_hash = module._hash(module.GENESIS, {"seq": 1, **fields})
    pending_file(directory).write_text(json.dumps(
        {"seq": 1, "previous": module.GENESIS, "row_hash": row_hash, "fields": fields}),
        encoding="utf-8")
    log = ObjectionLog(directory)
    assert not log.verify_chain()["intact"]
    assert log.raise_objection(objection(1)).sequence is None
    assert pending_file(directory).exists()


def test_post_commit_clear_failure_is_contained_and_not_duplicated(directory, monkeypatch):
    log = ObjectionLog(directory)

    def boom():
        raise OSError("clear failed")

    monkeypatch.setattr(log, "_clear_pending", boom)
    assert log.raise_objection(objection(0)).sequence == 1  # committed; clear failure logged
    monkeypatch.undo()
    reopened = ObjectionLog(directory)
    assert reopened.history() == (objection(0),)
    assert not pending_file(directory).exists()
    assert reopened.verify_chain()["intact"]
