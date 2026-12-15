"""Functional evidence for runtime refusal and offline transaction boundaries."""

import json
import os
import runpy
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from core import safety, safety_binding as binding
from tests._cp0708_service_worker import TestDirectory, setup_enrollment

ENGINE = Path(__file__).resolve().parents[1]
MAINTENANCE = ENGINE / "deploy/cp0708/jarvis-safety-maintenance"


@pytest.fixture
def enrolled(tmp_path, monkeypatch):
    return setup_enrollment(tmp_path / "data/s.db", tmp_path / "anchor/HALT", monkeypatch)


@pytest.fixture
def maintenance():
    return runpy.run_path(str(MAINTENANCE))


def _fresh_process(db, halt):
    worker = ENGINE / "tests" / "_cp0708_service_worker.py"
    # Keep any caller PYTHONPATH (the clone A proof supplies pytest only via command-scoped PYTHONPATH,
    # Council CQ-11) after the engine root; the worker imports pytest's MonkeyPatch.
    extra = os.environ.get("PYTHONPATH")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ENGINE)] + ([extra] if extra else []))}
    return subprocess.run([sys.executable, "-B", worker, "emulated-refusal", db, halt],
                          cwd=ENGINE, env=env, capture_output=True, timeout=15)


def _fresh(db, halt):
    return _fresh_process(db, halt).returncode


def _assert_fresh_refusal(db, halt, sources, *details):
    result = _fresh_process(db, halt)
    assert result.returncode == 78, result.stderr
    status = json.loads(result.stdout)
    assert set(status["sources"]) - {safety.HaltSource.PROCESS_LATCH} == set(sources), status
    for detail in details:
        assert detail in status["detail"], status


@pytest.mark.parametrize("damage", [
    "delete", "zero", "same-schema-empty", "unrelated", "drop-table", "delete-row",
    "armed-db-only", "bytes",
])
def test_fresh_process_refuses_each_db_damage_after_confirmed_trip(enrolled, damage):
    db, halt = enrolled
    assert _fresh(db, halt) == 0
    witness = Path(f"{db}.witness")
    armed = witness.read_bytes()
    assert safety.KillSwitch(db, halt).trip("test").code == "TRIPPED"
    if damage == "delete":
        for suffix in ("", *binding.SIDECARS):
            Path(f"{db}{suffix}").unlink(missing_ok=True)
    elif damage in ("zero", "bytes"):
        db.write_bytes(b"" if damage == "zero" else b"this is not SQLite")
    else:
        if damage in ("same-schema-empty", "unrelated"):
            db.unlink()
        statements = {
            "same-schema-empty": (safety.STATE_SCHEMA, safety.ENROLLMENT_SCHEMA, "PRAGMA user_version=1"),
            "unrelated": ("CREATE TABLE unrelated (key TEXT)",),
            "drop-table": ("DROP TABLE safety_state",),
            "delete-row": ("DELETE FROM safety_state",),
            "armed-db-only": ("UPDATE safety_state SET value='ARMED'",),
        }
        with closing(sqlite3.connect(db, isolation_level=None)) as connection:
            for statement in statements[damage]:
                connection.execute(statement)
    if damage == "armed-db-only":
        _assert_fresh_refusal(db, halt, [safety.HaltSource.WITNESS], "safety witness is TRIPPED")
        # Prove the forged DB is otherwise admissible with the original witness.
        witness.write_bytes(armed)
        assert _fresh(db, halt) == 0
        return

    # Each damage must be refused by the DB check itself, not only by the
    # TRIPPED witness: restore the ARMED witness and require the DB reason.
    detail = {
        "delete": ("safety DB unavailable: [", " 2]"),  # ENOENT: "[Errno 2]" on Linux, "[WinError 2]" on Windows
        "zero": ("unexpected safety schema or version",),
        "same-schema-empty": ("safety tables must each contain exactly one row",),
        "unrelated": ("unexpected safety schema or version",),
        "drop-table": ("unexpected safety schema or version",),
        "delete-row": ("safety tables must each contain exactly one row",),
        "bytes": ("safety DB unavailable: file is not a database",),
    }[damage]
    _assert_fresh_refusal(db, halt, [safety.HaltSource.FAIL_CLOSED, safety.HaltSource.WITNESS],
                          *detail, "safety witness is TRIPPED")
    witness.write_bytes(armed)
    _assert_fresh_refusal(db, halt, [safety.HaltSource.FAIL_CLOSED], *detail)


@pytest.mark.parametrize("damage", ["missing", "truncated", "duplicate", "stale", "wrong-id"])
def test_witness_damage_refuses_valid_armed_db(enrolled, damage):
    db, halt = enrolled
    witness = Path(f"{db}.witness")
    raw = witness.read_bytes()
    if damage == "missing":
        witness.unlink()
    else:
        witness.write_bytes({
            "truncated": raw[:24],
            "duplicate": raw.replace(b'"epoch":1', b'"epoch":1,"epoch":1'),
            "stale": raw.replace(b'"epoch":1', b'"epoch":2'),
            "wrong-id": raw.replace(b'01234567', b'10234567'),
        }[damage])
    detail = "DB and witness epochs differ" if damage == "stale" else "safety witness unavailable:"
    _assert_fresh_refusal(db, halt, [safety.HaltSource.FAIL_CLOSED], detail)


@pytest.mark.parametrize(("db_failed", "witness_fault", "code", "outcomes"), [
    (True, "none", "HALT_PERSIST_DEGRADED", ("CONFIRMED", "FAILED")),
    (False, "failed", "HALT_PERSIST_DEGRADED", ("FAILED", "CONFIRMED")),
    (True, "failed", "NO_DURABLE_HALT_CONFIRMED", ("FAILED", "FAILED")),
    (False, "sync", "HALT_PERSIST_DEGRADED", ("UNCERTAIN", "CONFIRMED")),
    (True, "sync", "NO_DURABLE_HALT_CONFIRMED", ("UNCERTAIN", "FAILED")),
])
def test_independent_trip_sinks(enrolled, monkeypatch, db_failed, witness_fault, code, outcomes):
    db, halt = enrolled
    switch = safety.KillSwitch(db, halt)
    witness_path = Path(f"{db}.witness")
    armed = witness_path.read_bytes()

    def fail(*args, **kwargs):
        raise PermissionError("simulated failure")

    connection = sqlite3.connect
    if db_failed:
        def db_readonly(database, **options):
            if "mode=rw" in os.fspath(database):
                fail()
            return connection(database, **options)
        monkeypatch.setattr(sqlite3, "connect", db_readonly)
    if witness_fault == "failed":
        monkeypatch.setattr(TestDirectory, "publish", fail)
    elif witness_fault == "sync":
        monkeypatch.setattr(TestDirectory, "sync", fail)
    with pytest.raises(safety.TripPersistenceError) as caught:
        switch.trip("fault injection")
    result = caught.value.result
    assert result.code == code
    assert (result.witness.outcome, result.database.outcome) == outcomes
    assert result.restart_refusal_confirmed == (code == "HALT_PERSIST_DEGRADED")
    assert safety.HaltSource.PROCESS_LATCH in switch.status().sources
    if witness_fault == "sync":
        witness_path.write_bytes(armed)  # emulate loss of the unsynced directory entry
    assert _fresh(db, halt) == (78 if result.restart_refusal_confirmed else 0)
    if code == "NO_DURABLE_HALT_CONFIRMED":
        assert safety.KillSwitch(db, halt).status().sources == [safety.HaltSource.PROCESS_LATCH]


@pytest.mark.parametrize("legacy_value", [None, "ARMED", "TRIPPED"])
def test_legacy_migration_starts_pending_tripped_and_preserves_prior_trip(
        tmp_path, monkeypatch, maintenance, legacy_value):
    db, halt = setup_enrollment(tmp_path / "data/s.db", tmp_path / "anchor/HALT",
                                monkeypatch, create=False)
    current = binding.load_binding()
    with closing(sqlite3.connect(db, isolation_level=None)) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(safety.LEGACY_STATE_SCHEMA)
        if legacy_value:
            conn.execute("INSERT INTO safety_state VALUES ('KILL_SWITCH',?,9.0,'legacy')", (legacy_value,))
        initial = maintenance["_legacy_rows"](conn)
        with pytest.raises(binding.BindingError, match="classification changed"):
            maintenance["_transition"](conn, current, "M1", expected=[("stale",)])
        assert maintenance["_legacy_rows"](conn) == initial
        assert maintenance["_transition"](conn, current, "M1", expected=initial) == (1, "PENDING", "TRIPPED")
        if legacy_value == "TRIPPED":
            assert conn.execute("SELECT * FROM safety_state").fetchall() == initial
    assert _fresh(db, halt) == 78


def test_wal_only_trip_is_folded_and_original_files_preserved(tmp_path, monkeypatch, maintenance):
    db, _ = setup_enrollment(tmp_path / "data/s.db", tmp_path / "anchor/HALT",
                             monkeypatch, create=False)
    current = binding.load_binding()
    backup, work = tmp_path / "backup", tmp_path / "work"
    backup.mkdir()
    work.mkdir()
    with closing(sqlite3.connect(db, isolation_level=None)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute(safety.LEGACY_STATE_SCHEMA)
        writer.execute("INSERT INTO safety_state VALUES ('KILL_SWITCH','ARMED',1.0,'before')")
        writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        writer.execute("UPDATE safety_state SET value='TRIPPED'")
        entries = maintenance["inventory"](current)
        assert entries[f"{db.name}-wal"][0] > 0
        folded = maintenance["fold_backup"](current, entries, backup, work)
        assert maintenance["inventory"](current) == entries
        assert maintenance["classify"](current, entries, folded) == (
            "L0", [("KILL_SWITCH", "TRIPPED", 1.0, "before")],
        )


def test_missing_state_requires_corroborated_custody(maintenance, tmp_path, monkeypatch):
    setup_enrollment(tmp_path / "data/s.db", tmp_path / "anchor/HALT", monkeypatch, create=False)
    current = binding.load_binding()
    assert maintenance["classify"](current, {}) == ("X", None)
    assert maintenance["classify"](current, {}, custody_confirmed=True) == ("X", None)
    assert maintenance["classify"](current, {}, custody_confirmed=True, prior_install=False) == ("N", None)
    (current.manifest.parent / "INSTALLED").touch()
    assert maintenance["classify"](current, {}, custody_confirmed=True, prior_install=False) == ("X", None)


def test_classification_reads_archived_witness(enrolled, tmp_path, maintenance):
    db, _ = enrolled
    current = binding.load_binding()
    backup, work = tmp_path / "backup", tmp_path / "work"
    backup.mkdir()
    work.mkdir()
    entries = maintenance["inventory"](current)
    folded = maintenance["fold_backup"](current, entries, backup, work)
    current.witness.unlink()
    assert maintenance["classify"](current, entries, folded, backup=backup) == (
        "V1", (1, "ACTIVE", "ARMED"),
    )
    assert maintenance["inventory"](current) != entries


@pytest.mark.parametrize("operation", ["P1", "C1"])
def test_maintenance_boundaries_keep_fresh_process_halted(tmp_path, monkeypatch, maintenance, operation):
    db, halt = setup_enrollment(tmp_path / "data/s.db", tmp_path / "anchor/HALT", monkeypatch,
                                create=operation == "C1")
    current = binding.load_binding()
    halt.touch()
    block = halt.with_name("RESTART_BLOCK")
    block.touch()
    epoch = 1 if operation == "P1" else 2

    def transition(stage):
        with closing(sqlite3.connect(db, isolation_level=None)) as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            return maintenance["_transition"](connection, current, stage, epoch=epoch)

    def assert_store_refusal(sources, *details):
        halt.unlink()
        try:
            _assert_fresh_refusal(db, halt, sources, *details)
        finally:
            halt.touch()

    pending = "safety enrollment is pending"
    tripped = "safety_state.KILL_SWITCH = TRIPPED"
    witness_problem = ("safety witness unavailable:" if operation == "P1"
                       else "DB and witness epochs differ")
    pending_sources = [safety.HaltSource.DATABASE, safety.HaltSource.FAIL_CLOSED]

    assert transition(operation) == (epoch, "PENDING", "TRIPPED")
    _assert_fresh_refusal(db, halt, [*pending_sources, safety.HaltSource.HALT_FILE],
                          pending, tripped, witness_problem)
    assert_store_refusal(pending_sources, pending, tripped, witness_problem)
    with pytest.raises((FileNotFoundError, binding.BindingError)):
        transition("ACTIVE")
    maintenance["stage_armed_witness"](current, epoch)
    _assert_fresh_refusal(db, halt, [*pending_sources, safety.HaltSource.HALT_FILE],
                          pending, tripped)
    assert_store_refusal(pending_sources, pending, tripped)

    # Even if the switch row is forged ARMED, PENDING alone must refuse.
    with closing(sqlite3.connect(db, isolation_level=None)) as connection:
        connection.execute("UPDATE safety_state SET value='ARMED'")
    try:
        assert_store_refusal([safety.HaltSource.FAIL_CLOSED], pending)
    finally:
        with closing(sqlite3.connect(db, isolation_level=None)) as connection:
            connection.execute("UPDATE safety_state SET value='TRIPPED'")

    assert transition("ACTIVE") == (epoch, "ACTIVE", "ARMED")
    _assert_fresh_refusal(db, halt, [safety.HaltSource.HALT_FILE], "halt file present:")

    # Synthetic operator release. The service block alone is not an admission source.
    halt.unlink()
    assert block.exists()
    assert _fresh(db, halt) == 0


def test_prepublished_manifest_uses_the_exact_self_bind_policy(enrolled, maintenance):
    db, halt = enrolled
    raw = maintenance["manifest_bytes"](db, 1000, 1000)
    assert json.loads(raw)["mount_policy"] == binding.SELF_BIND
    (halt.parent / binding.MANIFEST).write_bytes(raw)
    current = binding.load_binding()
    assert current.mount_policy == binding.SELF_BIND


@pytest.mark.parametrize("policy", [binding.SAME_AS_ROOT, binding.SELF_BIND])
def test_manifest_accepts_only_exact_mount_policies(enrolled, policy):
    db, halt = enrolled
    path = halt.parent / binding.MANIFEST
    record = json.loads(path.read_bytes())
    path.write_bytes(binding.canonical({**record, "mount_policy": policy}))
    assert binding.load_binding().mount_policy == policy


@pytest.mark.parametrize("policy", [
    "", "same-device-or-self-bind", "SAME-AS-ROOT", "same-as-root ", binding.SELF_BIND.upper(),
    None, 1, ["same-as-root"],
])
def test_manifest_refuses_unknown_mount_policy_without_fallback(enrolled, policy):
    db, halt = enrolled
    path = halt.parent / binding.MANIFEST
    record = json.loads(path.read_bytes())
    path.write_bytes(binding.canonical({**record, "mount_policy": policy}))
    with pytest.raises(binding.BindingError, match="invalid manifest policy"):
        binding.load_binding()


def test_store_pins_with_the_manifest_mount_policy(enrolled, monkeypatch):
    seen = []

    def recording_pin(path, **policy):
        seen.append(policy)
        raise binding.BindingError("recorded")

    monkeypatch.setattr(binding, "pin_directory", recording_pin)
    current = binding.SafetyBinding(*(Path("/x"),) * 4, "0" * 32, 1, 1, "d", binding.SELF_BIND)
    with pytest.raises(binding.BindingError):
        with current.store():
            pass
    with pytest.raises(binding.BindingError):
        with current.anchor():
            pass
    # The store honours the manifest; the fixed anchor is always same-as-root.
    assert seen == [{"writable_group": 1, "mount_policy": binding.SELF_BIND}, {}]
