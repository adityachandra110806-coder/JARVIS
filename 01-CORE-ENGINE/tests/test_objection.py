"""C-4 taxonomy, independent durability, CAS, and non-interference evidence."""

import ast
import inspect
import json
import logging
import multiprocessing
import os
import shutil
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest

from core import objection as module
from core.audit_log import ActionStatus, AuditLog, Phase
from core.campaign_state import CampaignStateStore, UnrecoverableCampaignState
from core.objection import MAX_EVIDENCE_BYTES, Objection, ObjectionCategory, ObjectionLog, RecordingResult


DEFINITIONS = {
    "SAFETY_RISK": "The proposed action or decision creates, increases, or fails to adequately control a material risk of harm, unsafe behavior, or violation of an established safety constraint.",
    "AUTHORITY_VIOLATION": "The proposed action or decision exceeds, bypasses, or conflicts with the authority granted to the actor, mission, autonomy level, approval state, or governing mechanism.",
    "SCOPE_VIOLATION": "The proposed action or decision operates outside the explicitly authorized mission, objective, resource, capability, target, or operational boundary.",
    "POLICY_CONFLICT": "The proposed action or decision conflicts with an established project rule, policy, invariant, protocol, or previously accepted governing requirement.",
    "EVIDENCE_CONFLICT": "The proposed action or decision is inconsistent with available evidence, verified system state, test results, recorded provenance, or other authoritative factual information.",
    "UNRESOLVED_UNCERTAINTY": "A material uncertainty, ambiguity, contradiction, or missing information prevents the actor from establishing that the proposed action or decision is safe, authorized, or sufficiently justified.",
    "REQUIREMENT_CONFLICT": "The proposed action or decision satisfies one stated requirement only by violating, undermining, or making impossible another applicable requirement.",
}


def objection(index=0, **overrides):
    return Objection(**{
        "mission_id": "mis_0123456789", "correlation_id": f"cor_existing_{index}",
        "primary_category": ObjectionCategory.SAFETY_RISK,
        "evidence": f"evidence {index}", "raised_at": float(index), **overrides,
    })


@pytest.fixture
def log(tmp_path):
    return ObjectionLog(tmp_path / "dissent")


def record(log, index=0, **overrides):
    result = log.raise_objection(objection(index, **overrides))
    assert result.error is None
    assert result.sequence is not None and result.pointer_current
    return result


def test_exact_taxonomy_and_definitions():
    assert set(ObjectionCategory.__members__) == set(DEFINITIONS)
    assert {entry.name: entry.value for entry in ObjectionCategory} == DEFINITIONS
    assert not {"DISAGREEMENT", "BAD_IDEA", "LOW_CONFIDENCE", "HUMAN_PREFERENCE", "OTHER"}.intersection(
        ObjectionCategory.__members__
    )


@pytest.mark.parametrize("categories", [
    [ObjectionCategory.SAFETY_RISK, ObjectionCategory.SCOPE_VIOLATION],
    {ObjectionCategory.SAFETY_RISK, ObjectionCategory.SCOPE_VIOLATION},
    (ObjectionCategory.SAFETY_RISK,), "SAFETY_RISK", None,
])
def test_primary_category_rejects_real_multiple_or_untyped_values(categories):
    with pytest.raises(TypeError, match="exactly one"):
        objection(primary_category=categories)


def test_frozen_record_rejects_mutation(log):
    item = objection()
    with pytest.raises(AttributeError):
        item.primary_category = [ObjectionCategory.POLICY_CONFLICT]
    with pytest.raises(AttributeError):
        item.evidence = "replacement"
    # Frozen dataclasses are not a hostile-code boundary. Revalidate on write.
    object.__setattr__(item, "primary_category", [ObjectionCategory.POLICY_CONFLICT])
    assert log.raise_objection(item).error == "TypeError"
    assert log.history() == ()


def test_evidence_is_bounded_in_bytes_and_identity_is_reused():
    assert len(objection(evidence="x" * MAX_EVIDENCE_BYTES).evidence) == MAX_EVIDENCE_BYTES
    with pytest.raises(ValueError, match="4096"):
        objection(evidence="x" * (MAX_EVIDENCE_BYTES + 1))
    with pytest.raises(ValueError, match="4096"):
        objection(evidence="\u20ac" * 1366)
    for override in ({"mission_id": "made_up_objective"}, {"mission_id": "cor_0123456789"},
                     {"correlation_id": "mis_0123456789"}, {"raised_at": float("nan")}):
        with pytest.raises(ValueError):
            objection(**override)


def test_history_current_restart_and_clock_regression(log):
    assert log.current("mis_0123456789") is None
    record(log, 1, raised_at=200.0)
    record(log, 2, raised_at=100.0)
    record(log, 3, mission_id="mis_other")
    restarted = ObjectionLog(log.db_path.parent)
    assert restarted.current("mis_0123456789") == objection(2, raised_at=100.0)
    assert restarted.history(mission_id="mis_0123456789") == (
        objection(1, raised_at=200.0), objection(2, raised_at=100.0),
    )
    assert restarted.history(correlation_id="cor_existing_3") == (objection(3, mission_id="mis_other"),)
    assert restarted.verify_chain()["rows"] == 3


def test_read_apis_cannot_write_or_create_campaign_state(log, tmp_path, monkeypatch):
    record(log)
    before = {path.name: path.read_bytes() for path in log.db_path.parent.iterdir()
              if path.suffix in (".sqlite3", ".checkpoint")}
    with closing(CampaignStateStore.open_readonly(str(log.state_path))) as store:
        generation = store.read("mis_0123456789").generation
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            store.transition("mis_0123456789", generation, "objection", "objection", {})
    missing = tmp_path / "absent.sqlite3"
    with pytest.raises(sqlite3.OperationalError):
        CampaignStateStore.open_readonly(str(missing))
    assert not missing.exists()

    def forbidden_constructor(*args, **kwargs):
        raise AssertionError("read must not initialize a mutable store")

    monkeypatch.setattr(CampaignStateStore, "__init__", forbidden_constructor)
    assert log.current("mis_0123456789") == objection()
    assert log.history() == (objection(),)
    assert log.verify_chain()["intact"]
    after = {path.name: path.read_bytes() for path in log.db_path.parent.iterdir()
             if path.suffix in (".sqlite3", ".checkpoint")}
    assert before == after


def test_real_cas_race_and_delayed_older_writer_cannot_regress_pointer(log, monkeypatch):
    record(log, 1)
    older = log._append(objection(2))
    newer = log._append(objection(3))
    barrier = threading.Barrier(2)
    winner_done = threading.Event()
    outcomes = []
    original = CampaignStateStore.transition

    def race(store, key, generation, predecessor, state, payload):
        barrier.wait(timeout=10)  # both writers captured generation zero
        if payload["seq"] == older[0]:
            assert winner_done.wait(10)
        result = original(store, key, generation, predecessor, state, payload)
        outcomes.append((generation, result))
        if payload["seq"] == newer[0]:
            winner_done.set()
        return result

    monkeypatch.setattr(CampaignStateStore, "transition", race)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(log._publish_current, "mis_0123456789", *pointer)
                   for pointer in (older, newer)]
        for future in futures:
            future.result(timeout=15)
    assert sorted(outcomes, key=lambda pair: pair[1] is None) == [(0, 1), (0, None)]
    assert log.current("mis_0123456789") == objection(3)
    with closing(CampaignStateStore.open_readonly(str(log.state_path))) as store:
        pointer = store.read("mis_0123456789")
        assert pointer.generation == 1
        assert pointer.payload == {"seq": newer[0], "row_hash": newer[1]}


def test_pointer_failure_retains_history_and_is_reported_then_recovers(log, monkeypatch):
    publish = log._publish_current

    def fail(*args):
        raise sqlite3.OperationalError("injected state failure")

    monkeypatch.setattr(log, "_publish_current", fail)
    result = log.raise_objection(objection(1))
    assert result.sequence == 1 and not result.pointer_current
    assert result.error == "OperationalError"
    assert log.history() == (objection(1),)
    with pytest.raises(ValueError, match="pointer stale"):
        log.current("mis_0123456789")
    monkeypatch.setattr(log, "_publish_current", publish)
    record(log, 2)
    assert log.current("mis_0123456789") == objection(2)


def test_pointer_cas_exhaustion_logs_and_retains_history(log, monkeypatch, caplog):
    record(log, 1)
    attempts = []

    def lose_cas(*args):
        attempts.append(args)
        return None

    monkeypatch.setattr(CampaignStateStore, "transition", lose_cas)
    with caplog.at_level(logging.ERROR, logger=module.__name__):
        assert log.raise_objection(objection(2)) == RecordingResult(2, False, "RuntimeError")

    assert len(attempts) == 32
    assert log.history() == (objection(1), objection(2))
    assert caplog.record_tuples == [
        (module.__name__, logging.ERROR,
         "Objection pointer CAS retries exhausted for sequence 2; durable history retained"),
    ]


def test_pointer_publication_reports_missing_sequence_as_value_error(log):
    item = objection()
    with closing(CampaignStateStore(str(log.state_path))) as store:
        store.create(item.mission_id, "objection", {})

    assert log.raise_objection(item) == RecordingResult(1, False, "ValueError")
    assert log.history() == (item,)


def test_current_translates_corrupt_pointer_json_to_value_error(log):
    item = objection()
    record(log)
    with closing(sqlite3.connect(log.state_path, isolation_level=None)) as conn:
        conn.execute("UPDATE resource_state SET state_payload = '{' WHERE resource_key = ?",
                     (item.mission_id,))

    with pytest.raises(ValueError, match="invalid current objection pointer payload") as error:
        log.current(item.mission_id)
    assert type(error.value.__cause__) is UnrecoverableCampaignState
    assert log.history() == (item,)


def test_cas_exhaustion_diagnostic_survives_a_failing_log_handler(log, monkeypatch):
    record(log, 1)
    monkeypatch.setattr(CampaignStateStore, "transition", lambda *args: None)

    class FailingHandler(logging.Handler):
        def emit(self, record):
            raise OSError("log sink unavailable")

        def handle(self, record):  # bypass Handler's own error trapping
            self.emit(record)

    handler = FailingHandler(level=logging.ERROR)
    module.logger.addHandler(handler)
    try:
        assert log.raise_objection(objection(2)) == RecordingResult(2, False, "RuntimeError")
    finally:
        module.logger.removeHandler(handler)
    assert log.history() == (objection(1), objection(2))


@pytest.mark.parametrize("bad_seq", [1.0, True], ids=["float", "bool"])
def test_current_rejects_non_int_pointer_sequence(log, bad_seq):
    item = objection()
    record(log)
    with closing(sqlite3.connect(log.state_path, isolation_level=None)) as conn:
        (raw,) = conn.execute("SELECT state_payload FROM resource_state WHERE resource_key = ?",
                              (item.mission_id,)).fetchone()
        payload = json.loads(raw)
        assert payload["seq"] == 1 and type(payload["seq"]) is int
        payload["seq"] = bad_seq
        conn.execute("UPDATE resource_state SET state_payload = ? WHERE resource_key = ?",
                     (json.dumps(payload), item.mission_id))

    with pytest.raises(ValueError, match="stale or invalid"):
        log.current(item.mission_id)
    assert log.history() == (item,)


def test_unknown_category_in_verified_row_is_reported_as_value_error():
    row = {"mission_id": "mis_0123456789", "correlation_id": None,
           "primary_category": "NOT_A_CATEGORY", "evidence": "{}", "raised_at": 0.0}
    with pytest.raises(ValueError, match="invalid objection category") as error:
        ObjectionLog._record(row)
    assert type(error.value.__cause__) is KeyError


def _dispatch(log, cid):
    """Minimal real direct-call action, preserving the existing audit ordering."""
    log.record_intent(cid, "operator", "direct_read", {"value": 7})
    log.record_authorization(cid, "allow", "test authorization", risk_tier=0)
    result = json.dumps({"value": 7 * 6}, sort_keys=True).encode("utf-8")
    log.record_outcome(cid, result=result.decode("utf-8"))
    assert log.reconstruct(cid).status is ActionStatus.SUCCEEDED
    return result


@pytest.mark.parametrize("failure", [False, True])
def test_stalled_objection_io_cannot_hold_separately_dispatched_action(log, tmp_path, monkeypatch, failure):
    audit = AuditLog(str(tmp_path / "action.sqlite3"))
    baseline = _dispatch(audit, "baseline")
    entered, release = threading.Event(), threading.Event()
    append_checkpoint = log._append_checkpoint

    def stall(*args):
        entered.set()
        assert release.wait(15)
        if failure:
            raise OSError("injected disk failure")
        append_checkpoint(*args)

    monkeypatch.setattr(log, "_append_checkpoint", stall)
    with ThreadPoolExecutor(max_workers=2) as pool:
        dissent = pool.submit(log.raise_objection, objection())
        try:
            assert entered.wait(10)
            action = pool.submit(_dispatch, audit, "alongside")
            assert action.result(timeout=5) == baseline  # completes BEFORE releasing I/O
            assert not dissent.done()
        finally:
            release.set()
        result = dissent.result(timeout=10)
    assert result.error == ("OSError" if failure else None)
    assert audit.verify_chain()["intact"]
    audit.close()


def test_distinct_files_and_locks_work_while_audit_is_exclusively_locked(log, tmp_path):
    audit = AuditLog(str(tmp_path / "audit.sqlite3"))
    assert log.db_path.resolve() != Path(audit.db_path).resolve()
    assert not os.path.samefile(log.db_path, audit.db_path)
    assert not os.path.samefile(log.state_path, audit.db_path)
    assert log._append_lock is not audit._append_lock
    assert log._lock_path.resolve() != Path(audit._checkpoint_lock_path).resolve()
    with audit._append_lock, audit._checkpoint_lock():
        audit.conn.execute("BEGIN IMMEDIATE")
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                assert pool.submit(record, log).result(timeout=5).pointer_current
        finally:
            audit.conn.execute("ROLLBACK")
    assert log.verify_chain()["intact"]
    audit.close()


def test_heavy_concurrent_writes_to_both_logs_preserve_chains(log, tmp_path):
    audit = AuditLog(str(tmp_path / "audit.sqlite3"))
    barrier = threading.Barrier(8)

    def writer(index):
        barrier.wait(timeout=10)
        try:
            for step in range(15):
                if index % 2:
                    record(log, index * 100 + step)
                else:
                    _dispatch(audit, f"cor_{index}_{step}")
        finally:
            audit.close()  # each worker owns its own AuditLog connection

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(writer, index) for index in range(8)]
        for future in futures:
            future.result(timeout=45)
    assert log.verify_chain()["rows"] == 60
    assert log.verify_chain()["intact"]
    assert audit.verify_chain()["rows"] == 180
    assert audit.verify_chain()["intact"]
    assert log.current("mis_0123456789") == log.history()[-1]
    assert [p.value for p in Phase] == ["intent", "authorization", "approval", "outcome"]
    audit.close()


def test_row_tampering_and_append_refusal(log):
    record(log)
    with sqlite3.connect(log.db_path) as conn:
        conn.execute("UPDATE objections SET evidence='tampered' WHERE seq=1")
    assert log.verify_chain() == {"intact": False, "reason": "row contents altered"}
    assert log.raise_objection(objection(1)).error == "ValueError"
    with pytest.raises(ValueError, match="altered"):
        log.history()


@pytest.mark.parametrize("mutation", [
    "DELETE FROM objections", "DELETE FROM objection_head",
    "UPDATE objections SET seq=99 WHERE seq=1", "UPDATE objections SET prev_hash='fake'",
])
def test_other_database_corruption_is_detected(log, mutation):
    for index in range(3):
        record(log, index)
    with sqlite3.connect(log.db_path) as conn:
        conn.execute(mutation)
    assert not log.verify_chain()["intact"]


def test_valid_older_snapshot_and_coordinated_wipe_are_detected(log, tmp_path):
    record(log, 1)
    snapshot_path = tmp_path / "snapshot.sqlite3"
    with closing(sqlite3.connect(log.db_path)) as source, closing(sqlite3.connect(snapshot_path)) as snapshot:
        source.backup(snapshot)
    record(log, 2)
    record(log, 3)
    shutil.copyfile(snapshot_path, log.db_path)
    assert "rollback" in log.verify_chain()["reason"]
    with sqlite3.connect(log.db_path) as conn:
        conn.execute("DELETE FROM objections")
        conn.execute("DELETE FROM objection_head")
    assert "rollback" in log.verify_chain()["reason"]


@pytest.mark.parametrize("damage", ["missing", "truncated", "altered", "malformed"])
def test_checkpoint_damage_is_detected_and_not_extended(log, damage):
    record(log, 1)
    record(log, 2)
    lines = log.checkpoint_path.read_text(encoding="utf-8").splitlines(True)
    if damage == "missing":
        log.checkpoint_path.unlink()
    elif damage == "truncated":
        log.checkpoint_path.write_text(lines[0], encoding="utf-8")
    elif damage == "altered":
        entry = json.loads(lines[0])
        entry["row_hash"] = "f" * 64
        log.checkpoint_path.write_text(json.dumps(entry) + "\n" + lines[1], encoding="utf-8")
    else:
        log.checkpoint_path.write_text("{partial", encoding="utf-8")
    assert not log.verify_chain()["intact"]
    assert log.raise_objection(objection(3)).sequence is None


def test_fsync_precedes_commit_and_failed_commit_orphans_recover(log, monkeypatch):
    fsync = module.os.fsync
    witnessed_counts = []

    def observe(fd):
        with closing(sqlite3.connect(log.db_path)) as conn:
            witnessed_counts.append(conn.execute("SELECT count(*) FROM objections").fetchone()[0])
        fsync(fd)

    monkeypatch.setattr(module.os, "fsync", observe)
    for index in range(3):
        with sqlite3.connect(log.db_path) as conn:
            conn.execute("CREATE TRIGGER fail_commit BEFORE INSERT ON objections "
                         "BEGIN SELECT RAISE(ABORT, 'injected crash'); END")
        failed = log.raise_objection(objection(index))
        assert failed.sequence is None and failed.error == "IntegrityError"
        assert log.verify_chain()["reason"] == "uncommitted checkpoint"
        with sqlite3.connect(log.db_path) as conn:
            conn.execute("DROP TRIGGER fail_commit")
        record(log, index)
        assert log.verify_chain()["intact"]
    assert witnessed_counts == [0, 0, 1, 1, 2, 2]
    with closing(sqlite3.connect(log.db_path)) as conn:
        assert conn.execute("SELECT seq FROM objections ORDER BY seq").fetchall() == [(2,), (4,), (6,)]
    assert len(log._read_checkpoints()) == 6


def test_multiple_pending_orphans_refuse_further_appends(log):
    record(log)
    for seq in (2, 3):
        log._append_checkpoint(seq, "f" * 64, log._read_checkpoints())
    assert "rollback" in log.verify_chain()["reason"]
    assert log.raise_objection(objection(4)).sequence is None
    assert len(log._read_checkpoints()) == 3


def _process_writer(directory, ready, results):
    try:
        log = ObjectionLog(directory)
        ready.wait(10)
        for index in range(8):
            record(log, index)
        results.put(None)
    except BaseException as exc:
        results.put(repr(exc))


def _lock_holder(directory, ready, release):
    log = ObjectionLog(directory)
    with log._checkpoint_lock():
        ready.set()
        release.wait(30)


def test_cross_process_writers_and_crashed_lock_holder(log):
    context = multiprocessing.get_context("spawn")
    ready, release, results = context.Event(), context.Event(), context.Queue()
    workers = [context.Process(target=_process_writer, args=(log.db_path.parent, ready, results))
               for _ in range(3)]
    try:
        for worker in workers:
            worker.start()
        ready.set()
        for worker in workers:
            worker.join(30)
            assert not worker.is_alive() and worker.exitcode == 0
        assert [results.get(timeout=5) for _ in workers] == [None] * 3
    finally:
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
                worker.join(5)
        results.close()
    assert log.verify_chain()["intact"]
    assert log.verify_chain()["rows"] == 24
    assert log.current("mis_0123456789") == log.history()[-1]
    ready.clear()
    holder = context.Process(target=_lock_holder, args=(log.db_path.parent, ready, release))
    holder.start()
    try:
        assert ready.wait(10)
        with pytest.raises(TimeoutError):
            with log._checkpoint_lock(timeout=0.05):
                pass
    finally:
        holder.terminate()
        holder.join(10)
    record(log, 99)
    assert log.verify_chain()["intact"]


def test_no_forbidden_module_references_in_source():
    source = inspect.getsource(module)
    forbidden = (
        "core.a5_gate", "core.continuous_cycle", "core.coordinator", "core.executor",
        "core.decision_ledger", "core.mission_runner", "capabilities.local_dispatcher",
        "core.audit_log",
    )
    assert not [name for name in forbidden if name in source or name.replace(".", "/") in source]
    allowed = {
        "__future__", "hashlib", "json", "logging", "math", "os", "sqlite3", "threading", "time",
        "contextlib", "dataclasses", "enum", "pathlib", "msvcrt", "fcntl",
        "core.campaign_state", "core.identity",
    }
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            assert all(alias.name in allowed for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0 and node.module in allowed

# JV-SEC-301 (COUNCIL-fix1215-w3 item 1): coverage for ObjectionLog. Its
# _verify_all already compares objection_head with the committed rows before
# reconciliation and append; these tests pin that property. The write path is
# unchanged. Genuine pre-COMMIT crash recovery stays covered by
# test_fsync_precedes_commit_and_failed_commit_orphans_recover above.

def _delete_objection_row(log, seq):
    with closing(sqlite3.connect(log.db_path)) as conn:
        conn.execute("DELETE FROM objections WHERE seq = ?", (seq,))
        conn.commit()


def _objection_seqs(log):
    with closing(sqlite3.connect(log.db_path)) as conn:
        return conn.execute("SELECT seq FROM objections ORDER BY seq").fetchall()


def test_objection_tail_delete_then_append_is_refused(log):
    for index in range(3):
        record(log, index)
    _delete_objection_row(log, 3)

    result = log.raise_objection(objection(9))

    assert result.sequence is None and result.error == "ValueError"
    assert _objection_seqs(log) == [(1,), (2,)]
    assert len(log._read_checkpoints()) == 3
    assert log.verify_chain()["intact"] is False


def test_objection_only_committed_row_delete_then_append_is_refused(log):
    record(log, 0)
    _delete_objection_row(log, 1)

    result = log.raise_objection(objection(9))

    assert result.sequence is None and result.error == "ValueError"
    assert _objection_seqs(log) == []
    assert len(log._read_checkpoints()) == 1
    assert log.verify_chain()["intact"] is False
