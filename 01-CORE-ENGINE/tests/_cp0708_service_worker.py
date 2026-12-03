"""Disposable service protocol worker and cross-platform filesystem test doubles."""

import os
import sqlite3
import stat
import sys
from contextlib import contextmanager
from pathlib import Path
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

    def checked_open(self, name, **policy):
        info = self.stat(name)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise binding.BindingError("test path is not a unique regular file")
        fd = self.open(name, os.O_RDONLY)
        if binding.identity(info) != binding.identity(os.fstat(fd)):
            os.close(fd)
            raise binding.BindingError("test file replaced")
        return fd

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
        if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise binding.BindingError("test path contains a directory alias")
    directory = TestDirectory(path)
    yield directory
    directory.verify()


def emulate(anchor, monkeypatch):
    monkeypatch.setattr(binding, "ANCHOR", Path(anchor))
    monkeypatch.setattr(binding, "pin_directory", test_pin)
    monkeypatch.setattr(binding.SafetyBinding, "require_daemon", lambda self: None)
    monkeypatch.setattr(safety, "verify_sqlite_descriptor", lambda directory, expected: None)


def setup_enrollment(db, halt, monkeypatch, *, create=True):
    db, halt = Path(db), Path(halt)
    db.parent.mkdir(parents=True, exist_ok=True)
    halt.parent.mkdir(parents=True, exist_ok=True)
    emulate(halt.parent, monkeypatch)
    witness = Path(f"{db}.witness")
    manifest = dict(zip(binding.MANIFEST_FIELDS, (
        1, INSTALLATION_ID, str(db), str(witness), str(halt), 1000, 1000, "same-as-root",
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


def main():
    action = sys.argv[1]
    if action.startswith("emulated-"):
        from pytest import MonkeyPatch

        db, halt = sys.argv[2:4]
        with MonkeyPatch.context() as monkeypatch:
            emulate(Path(halt).parent, monkeypatch)
            switch = safety.KillSwitch(db, halt)
            if action == "emulated-refusal":
                try:
                    switch.assert_running("fresh worker")
                except safety.SystemHalted:
                    return 78
                return 0
            if action == "emulated-trip-failure":
                with patch.object(TestDirectory, "sync", side_effect=OSError("test sync")):
                    try:
                        switch.trip("test durability failure")
                    except safety.TripPersistenceError:
                        return 78
                return 1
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
        from runpy import run_path
        helper = Path(__file__).resolve().parents[1] / "deploy/cp0708/jarvis-death-check"
        run_path(str(helper))["write_clean_marker"](switch)
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
