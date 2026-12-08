"""Disposable service protocol worker and cross-platform filesystem test doubles."""

import json
import os
import sqlite3
import stat
import sys
from contextlib import closing, contextmanager
from pathlib import Path
from runpy import run_path
from unittest.mock import patch

from core import safety, safety_binding as binding

INSTALLATION_ID = "0123456789abcdef0123456789abcdef"


class TestDirectory(binding.Directory):
    """Exercise the protocol with real files and emulated Linux ownership/fsync."""

    __test__ = False

    def __init__(self, path):
        super().__init__(path, None, None)
        self.original = binding.identity(os.stat(path))

    def verify(self):
        if self.original != binding.identity(os.stat(self.path, follow_symlinks=False)):
            raise binding.BindingError("test directory replaced")

    def stat(self, name):
        return os.stat(self.path / name, follow_symlinks=False)

    def open(self, name, flags, mode=0o600):
        return os.open(self.path / name, flags | getattr(os, "O_BINARY", 0), mode)

    def check_file(self, info, name, policy):
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise binding.BindingError("test path is not a unique regular file")

    def check_acl(self, fd, name):
        # POSIX ACL refusal is emulated away with the rest of the Linux file
        # policy; refuse_posix_acl itself is unit-tested in test_cp0708_interlock.py.
        pass

    def replace(self, source, target):
        os.replace(self.path / source, self.path / target)

    def unlink(self, name):
        os.unlink(self.path / name)

    def sync(self):
        self.verify()

    @staticmethod
    def set_policy(fd, uid, gid, mode):
        pass


@contextmanager
def test_pin(path, **policy):
    for parent in (*reversed(path.parents), path):
        info = os.stat(parent, follow_symlinks=False)
        if (not stat.S_ISDIR(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise binding.BindingError("test path contains a directory alias")
    directory = TestDirectory(path)
    yield directory
    directory.verify()


def emulate(anchor, monkeypatch):
    monkeypatch.setattr(binding, "ANCHOR", Path(anchor))
    monkeypatch.setattr(binding, "pin_directory", test_pin)
    monkeypatch.setattr(binding.SafetyBinding, "require_daemon", lambda self: None)
    monkeypatch.setattr(safety, "_LATCH_REASON", None)
    monkeypatch.setattr(safety, "_sqlite_descriptor_identities", dict)
    monkeypatch.setattr(safety, "verify_sqlite_descriptor", lambda directory, expected, before: None)


def setup_enrollment(db, halt, monkeypatch, *, create=True):
    db, halt = Path(db), Path(halt)
    db.parent.mkdir(parents=True, exist_ok=True)
    halt.parent.mkdir(parents=True, exist_ok=True)
    emulate(halt.parent, monkeypatch)
    witness = Path(f"{db}.witness")
    manifest = dict(zip(binding.MANIFEST_FIELDS, (
        1, INSTALLATION_ID, str(db), str(witness), str(halt), 1000, 1000, binding.SELF_BIND,
    )))
    (halt.parent / binding.MANIFEST).write_bytes(binding.canonical(manifest))
    if create:
        with sqlite3.connect(db) as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute(safety.STATE_SCHEMA)
            connection.execute(safety.ENROLLMENT_SCHEMA)
            connection.execute("PRAGMA user_version=1")
            connection.execute("INSERT INTO safety_enrollment VALUES (1,1,?,1,'ACTIVE')",
                               (INSTALLATION_ID,))
            connection.execute("INSERT INTO safety_state VALUES ('KILL_SWITCH','ARMED',1.0,'test')")
        connection.close()
        witness.write_bytes(binding.canonical(dict(zip(binding.WITNESS_FIELDS, (
            1, INSTALLATION_ID, 1, "ARMED",
        )))))
    return db, halt


def enroll_disposable(db, halt, *, binding_module=binding, safety_module=safety):
    """Run the draft enrollment primitives with synthetic flags in disposable state."""
    helper = Path(__file__).resolve().parents[1] / "deploy/cp0708/jarvis-safety-maintenance"
    maintenance = run_path(str(helper))
    maintenance["manifest_bytes"].__globals__.update(binding=binding_module, safety=safety_module)

    block = halt.with_name("RESTART_BLOCK")
    with halt.open("xb"), block.open("xb"):
        pass
    with halt.with_name(binding_module.MANIFEST).open("xb") as manifest:
        manifest.write(maintenance["manifest_bytes"](db, 1000, 1000))
    current = binding_module.load_binding()
    if current.db != db or current.halt != halt or not current.halt_present():
        raise binding_module.BindingError("unexpected disposable enrollment binding")

    with closing(sqlite3.connect(db, isolation_level=None)) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        maintenance["_transition"](connection, current, "P1")
    maintenance["stage_armed_witness"](current, 1)
    with closing(sqlite3.connect(db, isolation_level=None)) as connection:
        maintenance["_transition"](connection, current, "ACTIVE")
    if safety_module._read_db(current) != (1, "ACTIVE", safety_module.ARMED):
        raise binding_module.BindingError("disposable enrollment DB read-back failed")
    with current.store() as directory:
        witness = current.read_witness(directory)
    if witness["epoch"] != 1 or witness["state"] != safety_module.ARMED:
        raise binding_module.BindingError("disposable enrollment witness read-back failed")

    halt.unlink()
    block.unlink()


def disposable_pin(db, halt, error):
    """Limit emulated directory operations to the fixture's two safety directories."""
    @contextmanager
    def pin(path, **policy):
        if path not in (halt.parent, db.parent):
            raise error("path is outside the disposable safety layout")
        with test_pin(path, **policy) as directory:
            yield directory

    return pin


def enroll_runtime(db, halt, monkeypatch):
    """Enroll once before any fixture constructs a runtime."""
    halt.parent.mkdir(parents=True, exist_ok=True)
    emulate(halt.parent, monkeypatch)
    monkeypatch.setattr(binding, "pin_directory", disposable_pin(db, halt, binding.BindingError))
    enroll_disposable(db, halt)


def _clean_marker_writer():
    helper = Path(__file__).resolve().parents[1] / "deploy/cp0708/jarvis-death-check"
    return run_path(str(helper))["write_clean_marker"]


def main():
    action = sys.argv[1]
    if action.startswith("emulated-"):
        from pytest import MonkeyPatch

        db, halt = sys.argv[2:4]
        with MonkeyPatch.context() as monkeypatch:
            emulate(Path(halt).parent, monkeypatch)
            switch = safety.KillSwitch(db, halt)
            if action == "emulated-refusal":
                status = switch.status()
                print(json.dumps({"sources": status.sources, "detail": status.detail}))
                try:
                    switch.assert_running("fresh worker")
                except safety.SystemHalted:
                    return 78
                return 0
            if action in ("emulated-clean", "emulated-trip-failure"):
                writer = _clean_marker_writer()
                monkeypatch.setitem(writer.__globals__, "MARKER_DIR", Path(db).parent)
                monkeypatch.setitem(writer.__globals__, "invocation", lambda: (
                    os.environ["INVOCATION_ID"], sys.argv[4],
                ))
                if action == "emulated-clean":
                    writer(switch)
                    return 0
                failure = safety.SinkResult("FAILED", "test", None)
                with patch.object(safety, "_trip_witness", return_value=failure), \
                        patch.object(safety, "_trip_database", return_value=failure):
                    try:
                        switch.trip("test durability failure")
                    except safety.TripPersistenceError:
                        pass
                    else:
                        return 1
                # Both stores are still ARMED. Attempt the orderly-shutdown
                # marker through a fresh instance anyway: only the
                # process-wide latch can refuse it.
                try:
                    writer(safety.KillSwitch(db, halt))
                except safety.SystemHalted:
                    return 78
                return 3
    switch = safety.KillSwitch()
    if action == "trip":
        try:
            switch.trip("disposable service test")
        except safety.TripPersistenceError:
            return 78
        os._exit(137)
    if action == "die":
        os._exit(137)
    if action == "clean":
        switch.assert_running("disposable worker")
        _clean_marker_writer()(switch)
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
