"""Exercise the draft interlock with temporary, unprivileged files."""

import errno
import os
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

from core import safety, safety_binding as binding
from tests._cp0708_service_worker import TestDirectory, setup_enrollment
from tests.test_cp0708_maintenance import _fresh

ENGINE = Path(__file__).resolve().parents[1]
HELPER = ENGINE / "deploy/cp0708/jarvis-death-check"
FIRST, SECOND = "a" * 32, "b" * 32
BOOT = "a18d8a38-6a4a-4961-91a0-dee9762e48e2"


@pytest.fixture
def state(tmp_path, monkeypatch):
    db, halt = setup_enrollment(tmp_path / "data/s.db", tmp_path / "anchor/HALT", monkeypatch)
    record_dir = tmp_path / "record"
    record_dir.mkdir()
    namespace = runpy.run_path(str(HELPER))["consume_marker"].__globals__
    monkeypatch.setitem(namespace, "RECORD_DIR", record_dir)
    monkeypatch.setitem(namespace, "MARKER_DIR", db.parent)
    marker = db.parent / namespace["MARKER"]
    record = record_dir / namespace["RECORD"]
    return db, halt, namespace, marker, record


def test_released_start_and_clean_marker_consumption(state):
    _, _, helper, marker, record = state
    current = binding.load_binding()
    record.write_bytes(b"RELEASED\n")
    helper["consume_marker"](current, FIRST, BOOT)
    marker.write_bytes(binding.canonical(dict(invocation_id=FIRST, boot_id=BOOT, trip_state="NONE")))
    helper["consume_marker"](current, SECOND, BOOT)
    assert not marker.exists()
    assert record.read_bytes() == binding.canonical(dict(invocation_id=SECOND, boot_id=BOOT))


@pytest.mark.parametrize("fault", ["missing-record", "missing-marker", "stale-id", "stale-boot", "reused"])
def test_unknown_invocation_keeps_marker_for_forensics(state, fault):
    _, _, helper, marker, record = state
    current = binding.load_binding()
    if fault != "missing-record":
        record.write_bytes(binding.canonical(dict(invocation_id=FIRST, boot_id=BOOT)))
    if fault != "missing-marker":
        marker.write_bytes(binding.canonical(dict(
            invocation_id=("c" * 32 if fault == "stale-id" else FIRST),
            boot_id=(BOOT.replace("a18", "b18") if fault == "stale-boot" else BOOT),
            trip_state="NONE",
        )))
    with pytest.raises((binding.BindingError, FileNotFoundError)):
        helper["consume_marker"](current, FIRST if fault == "reused" else SECOND, BOOT)
    assert marker.exists() == (fault != "missing-marker")


def test_interruption_after_marker_consumption_refuses_next_start(state, monkeypatch):
    _, _, helper, marker, record = state
    current = binding.load_binding()
    original = binding.canonical(dict(invocation_id=FIRST, boot_id=BOOT))
    record.write_bytes(original)
    marker.write_bytes(binding.canonical(dict(invocation_id=FIRST, boot_id=BOOT, trip_state="NONE")))
    with monkeypatch.context() as fault:
        def broken_publish(*args, **kwargs):
            raise OSError("interruption before record replacement")
        fault.setattr(TestDirectory, "publish", broken_publish)
        with pytest.raises(OSError):
            helper["consume_marker"](current, SECOND, BOOT)
    assert not marker.exists()
    assert record.read_bytes() == original
    with pytest.raises(FileNotFoundError):
        helper["consume_marker"](current, "c" * 32, BOOT)


@pytest.mark.parametrize("stage", ["HALT", "F2", "F3", "F4", "F4-unsynced", "all-fail"])
def test_ordered_halt_fallback_and_fresh_launcher(state, monkeypatch, stage):
    db, halt, helper, _, _ = state
    witness = Path(f"{db}.witness")
    armed = witness.read_bytes()
    order = []

    def flag(name, event):
        order.append(name)
        if name == "HALT":
            if stage != "HALT":
                error = {"F2": errno.EACCES, "F3": errno.ENOSPC}.get(stage, errno.EROFS)
                raise OSError(error, "fault-injected HALT")
            halt.touch()

    def deliver(event):
        order.append("alert")
        expected = "NO_REFUSAL_CONFIRMED" if stage in ("F4-unsynced", "all-fail") else stage
        assert event["refusal"] == expected
        return True

    monkeypatch.setitem(helper, "assert_flag", flag)
    monkeypatch.setitem(helper, "deliver", deliver)
    monkeypatch.setitem(helper, "trip_database_as_daemon", lambda current: (
        stage == "F3" and safety._trip_database(current, "test").outcome == "CONFIRMED"
    ))
    if stage not in ("HALT", "F2"):
        monkeypatch.setattr(safety, "_trip_witness", lambda current: safety.SinkResult("FAILED", "fault", None))
    if stage == "all-fail":
        monkeypatch.setitem(helper, "quarantine", lambda current, invocation: False)
    if stage == "F4-unsynced":
        def broken_sync(self):
            raise OSError("directory fsync failure")
        monkeypatch.setattr(TestDirectory, "sync", broken_sync)
    helper["block_and_alert"]("test")
    assert order == ["HALT"] * (1 if stage == "HALT" else 2) + ["RESTART_BLOCK", "alert"]
    if stage == "F4-unsynced":
        assert not witness.exists()
        witness.write_bytes(armed)  # Model crash rollback of the unsynced quarantine rename.
    assert _fresh(db, halt) == (0 if stage in ("F4-unsynced", "all-fail") else 78)


def test_exit_78_has_no_clean_marker(state):
    db, halt, _, marker, _ = state
    worker = ENGINE / "tests" / "_cp0708_service_worker.py"
    env = {**os.environ, "PYTHONPATH": str(ENGINE), "INVOCATION_ID": FIRST}
    def run(action):
        return subprocess.run([sys.executable, worker, action, db, halt, BOOT],
                              cwd=ENGINE, env=env, capture_output=True, timeout=15)

    clean = run("emulated-clean")
    assert clean.returncode == 0, clean.stderr
    assert marker.read_bytes() == binding.canonical(dict(
        invocation_id=FIRST, boot_id=BOOT, trip_state="NONE",
    ))
    marker.unlink()

    # The worker attempts the same writer after the failed trip through a
    # fresh KillSwitch; exit 3 would mean the marker was written.
    failed = run("emulated-trip-failure")
    assert failed.returncode == 78, failed.stderr
    assert not marker.exists()
    assert _fresh(db, halt) == 0  # Neither persistence sink altered the armed stores.


def test_alert_outage_is_bounded_and_retains_flags(state, monkeypatch, capsys):
    _, halt, helper, _, _ = state
    attempts = []

    def deliver(event):
        attempts.append(event)
        return False

    def flag(name, event):
        (halt.parent / name).touch()

    monkeypatch.setitem(helper, "assert_flag", flag)
    monkeypatch.setitem(helper, "deliver", deliver)
    monkeypatch.setattr(helper["time"], "sleep", lambda seconds: None)
    assert helper["block_and_alert"]("outage") is False
    assert len(attempts) == 3
    assert halt.exists() and (halt.parent / "RESTART_BLOCK").exists()
    assert "ALERT_UNDELIVERED" in capsys.readouterr().err
