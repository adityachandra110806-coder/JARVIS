"""cp0708 restart interlock v2 (layout v2): hermetic tests (W = every platform).

Council COUNCIL-b6r1-interlock-v2-r1; Owner Decisions 58, 59. The real helper
runs against an emulated protocol-2 enrollment (tests/_cp0708_service_worker.py):
real record/incident files, real Directory.read/publish, real classification.
Emulated: Linux ownership/mode policy (TestDirectory), the manager identity
(cgroup + invocation xattr), the marker-directory descriptor, flock, the root
flag writer (assert_flag, recorded in order) and the TRIP/transport children
(run_bounded). Linux (L) and Linux-root (LR) tests are in
tests/test_cp0708_interlock_v2_linux.py.
"""

import ast
import errno
import json
import os
import re
import runpy
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

import pytest

from core import interlock_marker, safety_binding as binding
from tests._cp0708_service_worker import READER_UID, setup_enrollment

ENGINE = Path(__file__).resolve().parents[1]
REPO = ENGINE.parent
CP0708 = ENGINE / "deploy" / "cp0708"
DEATH = CP0708 / "jarvis-death-check"
RBC = CP0708 / "jarvis-restart-block-check"
DROPIN = CP0708 / "10-cp0708-interlock.conf"
ALERT_UNIT_FILE = CP0708 / "jarvis-halt-alert@.service"
Y, Z, X, A = "a" * 32, "b" * 32, "c" * 32, "d" * 32
BOOT = "a18d8a38-6a4a-4961-91a0-dee9762e48e2"
OLD_BOOT = "b18d8a38-6a4a-4961-91a0-dee9762e48e2"
ZERO = "0" * 16
CLEAN = {"SERVICE_RESULT": "success", "EXIT_CODE": "exited", "EXIT_STATUS": "0"}
PRE_MAIN = {"SERVICE_RESULT": "exit-code"}
# Manager per-command outcomes of the three start precommands (HALT line, restart-block
# check, admission): None = never ran, else (code, status).
BY_HALT_LINE = [("exited", 3), None, None]
BY_RBC = [("exited", 0), ("exited", 4), None]
BY_ADMISSION_HALT = [("exited", 0), ("exited", 0), ("exited", 3)]
BY_ADMISSION_RB = [("exited", 0), ("exited", 0), ("exited", 4)]
RBC_CHECK_ERROR = [("exited", 0), ("exited", 1), None]


class FakeMarkerDir:
    def __init__(self, path):
        self.path = path

    def names(self):
        return sorted(os.listdir(self.path))

    def claim(self, records_directory, target):
        os.rename(self.path / "marker", records_directory.path / target)


class Ilk:
    def __init__(self, tmp_path, monkeypatch, protocol=2):
        self.db, self.halt = setup_enrollment(tmp_path / "safety/s.db", tmp_path / "anchor/HALT",
                                              monkeypatch, protocol=protocol)
        self.anchor = self.halt.parent
        self.ns = runpy.run_path(str(DEATH))["main"].__globals__
        # Council r6 layout: one shared parent with the record and marker children.
        self.ilroot = tmp_path / "varlib" / "jarvis-interlock-v2"
        self.record_dir = self.ilroot / "records"
        self.record_dir.mkdir(parents=True)
        self.marker_dir = self.ilroot / "clean-exit"
        self.marker_dir.mkdir()
        self.boot = BOOT
        self.flags, self.fail_flags, self.children, self.sleeps = [], set(), [], []
        self.identities, self.env_file_checks = [], 0
        self.trip_result = self.child()
        self.transport_rc = 0
        self.precommands = None
        self.precommand_queries = []
        ns, mp = self.ns, monkeypatch
        mp.setitem(ns, "ILROOT", self.ilroot)
        mp.setitem(ns, "RECORD_DIR", self.record_dir)
        mp.setitem(ns, "MARKER_DIR", self.marker_dir)
        # The descriptor-relative parent/child pin is Linux-only (LR-1 and the r6 Linux-root
        # case): here the record directory is the emulated pin of the real path.
        mp.setitem(ns, "pinned_records", self.pinned_records)
        mp.setitem(ns, "assert_flag", self.assert_flag)
        mp.setitem(ns, "manager_identity", self.manager_identity)
        mp.setitem(ns, "operator_identity", lambda: None)
        mp.setitem(ns, "check_environment_files", self.check_environment_files)
        mp.setitem(ns, "check_import_custody", lambda: None)
        mp.setitem(ns, "_flock", lambda fd, timeout: None)
        mp.setitem(ns, "directory_entries", lambda d: sorted(os.listdir(d.path)))
        mp.setitem(ns, "open_marker_dir", self.open_marker_dir)
        mp.setitem(ns, "reader_identity", self.reader_identity)
        mp.setitem(ns, "run_bounded", self.run_bounded)
        mp.setitem(ns, "precommand_evidence", self.precommand_evidence)
        mp.setattr(ns["time"], "sleep", self.sleeps.append)

    # --- doubles
    def assert_flag(self, name, fields):
        self.flags.append(name)
        if name in self.fail_flags:
            raise OSError(errno.EROFS, "fault-injected flag write")
        path = self.anchor / name
        if not path.exists():
            path.write_bytes(binding.canonical(fields))

    def manager_identity(self, unit, environ):
        self.identities.append(unit)
        return environ["INVOCATION_ID"], self.boot

    def check_environment_files(self):
        self.env_file_checks += 1

    @contextmanager
    def pinned_records(self, policy):
        with binding.pin_directory(self.ns["RECORD_DIR"], private=True,
                                   mount_policy=policy) as directory:
            yield directory

    @contextmanager
    def open_marker_dir(self, current, reader, records_directory):
        yield FakeMarkerDir(self.marker_dir)

    def reader_identity(self, current):
        if current.protocol != 2 or type(current.reader_uid) is not int:
            raise binding.BindingError("interlock v2 requires safety manifest protocol 2")
        return self.ns["Reader"](current.reader_uid, current.reader_uid, "jarvis")

    def precommand_evidence(self, invocation_id):
        self.precommand_queries.append(invocation_id)
        if self.precommands is None:
            raise self.ns["InsufficientEvidence"]("no manager evidence in this test")
        commands = []
        for (path, flags), spec in zip(self.ns["PRECOMMANDS"], self.precommands):
            code, status = spec if spec else ("(null)", 0)
            commands.append({"path": path, "flags": flags, "pid": 100 if spec else 0,
                             "code": code, "status": status, "ran": spec is not None})
        return commands

    def child(self, rc=0, **over):
        result = {"caps": {"CapAmb": ZERO, "CapEff": ZERO, "CapPrm": ZERO}, "code": "TRIPPED",
                  "confirmed": True, "correlation_id": "e" * 32, "delivered": "YES", "fds": [],
                  "groups": [], "nonewprivs": 1, "pid": 4242,
                  "resgid": [READER_UID] * 3, "resuid": [READER_UID] * 3}
        result.update(over)
        out = (json.dumps(result, sort_keys=True) + "\n").encode("ascii")
        return self.ns["Completed"](rc, out, b"", False, False)

    def run_bounded(self, argv, **kwargs):
        self.children.append((argv, kwargs))
        if argv[0] == self.ns["PYTHON"]:
            return self.trip_result
        return self.ns["Completed"](self.transport_rc, b"", b"", False, False)

    # --- helpers
    def env(self, invocation, **extra):
        return {"INVOCATION_ID": invocation, "JARVIS_CLEAN_EXIT_DIR": str(self.marker_dir),
                "PYTHONUNBUFFERED": "1", **extra}

    def alert_env(self, monitored, unit="jarvis-platform.service", **extra):
        return {"INVOCATION_ID": A, "MONITOR_UNIT": unit, "MONITOR_INVOCATION_ID": monitored,
                **extra}

    def main(self, argv, environ):
        return self.ns["main"](argv, environ)

    def record(self):
        path = self.record_dir / "last-invocation"
        return json.loads(path.read_bytes()) if path.exists() else None

    def set_record(self, state, invocation=None, boot=None):
        (self.record_dir / "last-invocation").write_bytes(
            self.ns["record_bytes"](state, invocation, boot))

    def released(self):
        self.set_record("RELEASED")

    def write_marker(self, invocation, boot=BOOT, raw=None):
        (self.marker_dir / "marker").write_bytes(
            interlock_marker.marker_bytes(invocation, boot) if raw is None else raw)

    def incident(self, incident_id):
        path = self.record_dir / f"incident-{incident_id}"
        return json.loads(path.read_bytes()) if path.exists() else None

    def record_entries(self):
        return sorted(name for name in os.listdir(self.record_dir)
                      if name not in (".lock", ".handler.lock"))

    def claims(self):
        return [name for name in self.record_entries() if name.startswith("claim-")]

    def trips(self):
        return [call for call in self.children if call[0][0] == self.ns["PYTHON"]]

    def flag_present(self, name):
        return (self.anchor / name).exists()


@pytest.fixture
def ilk(tmp_path, monkeypatch):
    return Ilk(tmp_path, monkeypatch)


def terminal(err):
    lines = [line for line in err.splitlines() if line.startswith("JARVIS-INTERLOCK-TERMINAL ")]
    assert len(lines) == 1, err
    return lines[0]


def admitted_clean_cycle(ilk, invocation):
    assert ilk.main([], ilk.env(invocation)) == 0
    ilk.write_marker(invocation, ilk.boot)
    assert ilk.main(["--post-stop"], ilk.env(invocation, **CLEAN)) == 0


# ---------------------------------------------------------------- I2-T1 restart-block check

@pytest.fixture
def rbc(tmp_path, monkeypatch):
    anchor = tmp_path / "anchor"
    setup_enrollment(tmp_path / "safety/s.db", anchor / "HALT", monkeypatch, protocol=2)
    namespace = runpy.run_path(str(RBC))["main"].__globals__
    monkeypatch.setitem(namespace, "load_binding_module", lambda: binding)
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setattr(os, "getuid", lambda: 0, raising=False)
    return namespace, anchor


def test_i2_t1_restart_block_check_absent_present_and_errors(rbc, monkeypatch, capsys):
    namespace, anchor = rbc
    assert namespace["main"]({}) == 0
    assert capsys.readouterr().err == ""
    (anchor / "RESTART_BLOCK").write_bytes(b"{}\n")
    assert namespace["main"]({}) == 4
    assert capsys.readouterr().err == (
        "JARVIS-RESTART-BLOCK-REFUSAL: /etc/jarvis/RESTART_BLOCK present\n")
    (anchor / "RESTART_BLOCK").unlink()
    (anchor / "RESTART_BLOCK").mkdir()   # not a regular file: cannot be verified
    assert namespace["main"]({}) == 1
    assert "restart-block check refused: BindingError" in capsys.readouterr().err
    (anchor / "RESTART_BLOCK").rmdir()
    assert namespace["main"]({"LD_PRELOAD": "/tmp/x.so"}) == 1
    assert "loader or interpreter variable LD_PRELOAD" in capsys.readouterr().err
    assert namespace["main"]({"PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1"}) == 0
    (anchor / "RESTART_BLOCK").write_bytes(b"{}\n")
    for uid, euid in ((1000, 0), (0, 1000), (1000, 1000)):
        monkeypatch.setattr(os, "getuid", lambda: uid, raising=False)
        monkeypatch.setattr(os, "geteuid", lambda: euid, raising=False)
        assert namespace["main"]({}) == 1          # before any flag inspection
        err = capsys.readouterr().err
        assert "execution identity: real and effective UID must be 0" in err
        assert "JARVIS-RESTART-BLOCK-REFUSAL" not in err


def test_restart_block_check_logs_helper_custody(monkeypatch, capsys):
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setattr(os, "getuid", lambda: 0, raising=False)
    namespace = runpy.run_path(str(RBC))["main"].__globals__
    real_lstat = Path.lstat

    def lstat(self):
        raise binding.BindingError("specific refusal detail")

    monkeypatch.setattr(Path, "lstat", lstat)
    try:
        assert namespace["main"]({}) == 1
    finally:
        monkeypatch.setattr(Path, "lstat", real_lstat)
    assert "refused: BindingError: specific refusal detail" in capsys.readouterr().err

    def unprotected(path):
        raise namespace["Custody"](f"unprotected helper path: {path}")

    monkeypatch.setitem(namespace, "protect", unprotected)
    assert namespace["main"]({}) == 1
    assert "refused: helper custody: unprotected helper path" in capsys.readouterr().err


# ---------------------------------------------------------------- admission (I2-T2, T8)

def test_i2_t2_released_start_writes_pending(ilk, capsys):
    ilk.released()
    assert ilk.main([], ilk.env(Y)) == 0
    assert ilk.record() == {"record_version": 2, "state": "PENDING", "unit": "jarvis-platform.service",
                            "invocation_id": Y, "boot_id": BOOT}
    assert (ilk.record_dir / "last-invocation").read_bytes() == ilk.ns["record_bytes"](
        "PENDING", Y, BOOT)
    err = capsys.readouterr().err
    assert "JARVIS-INTERLOCK-ADMITTED unit=jarvis-platform.service invocation=" + Y in err
    assert "class=ADMITTED rc=0" in terminal(err)
    assert ilk.identities == ["jarvis-platform.service"] and ilk.env_file_checks == 1
    assert ilk.flags == [] and ilk.trips() == []


def test_released_record_exact_bytes(ilk):
    assert ilk.ns["record_bytes"]("RELEASED") == (
        b'{"record_version":2,"state":"RELEASED","unit":"jarvis-platform.service",'
        b'"invocation_id":null,"boot_id":null}\n')


@pytest.mark.parametrize("flag,status", [("HALT", 3), ("RESTART_BLOCK", 4)])
def test_admission_flag_refusal_is_journal_only(ilk, capsys, flag, status):
    ilk.released()
    (ilk.anchor / flag).write_bytes(b"{}\n")
    assert ilk.main([], ilk.env(Y)) == status
    err = capsys.readouterr().err
    assert (f"JARVIS-INTERLOCK-ADMISSION-FLAG phase=initial unit=jarvis-platform.service "
            f"invocation={Y} flag={flag}") in err
    # The exact refusal lines stay exclusive to the unit's HALT command and the restart-block check.
    assert "JARVIS-HALT-REFUSAL" not in err and "JARVIS-RESTART-BLOCK-REFUSAL" not in err
    assert "JARVIS-INTERLOCK-INCIDENT" not in err
    assert ilk.record()["state"] == "RELEASED" and ilk.flags == [] and ilk.trips() == []
    assert ilk.record_entries() == ["last-invocation"]


def test_final_boundary_flag_restores_the_record(ilk, monkeypatch, capsys):
    ilk.released()
    answers = iter([None, "RESTART_BLOCK"])
    monkeypatch.setitem(ilk.ns, "present_flag", lambda: next(answers))
    assert ilk.main([], ilk.env(Y)) == 4
    assert ilk.record()["state"] == "RELEASED"
    err = capsys.readouterr().err
    assert (f"JARVIS-INTERLOCK-ADMISSION-FLAG phase=final unit=jarvis-platform.service "
            f"invocation={Y} flag=RESTART_BLOCK") in err
    assert "JARVIS-RESTART-BLOCK-REFUSAL" not in err
    assert ilk.flags == []


def test_final_boundary_restore_failure_leaves_pending_for_post_stop(ilk, monkeypatch):
    ilk.released()
    answers = iter([None, "HALT"])
    monkeypatch.setitem(ilk.ns, "present_flag", lambda: next(answers))
    real = ilk.ns["publish_record"]
    calls = []

    def publish(directory, previous, raw):
        calls.append(raw)
        if len(calls) == 2:
            raise OSError("restore interrupted")
        return real(directory, previous, raw)

    monkeypatch.setitem(ilk.ns, "publish_record", publish)
    assert ilk.main([], ilk.env(Y)) == 3
    assert ilk.record()["state"] == "PENDING"
    monkeypatch.setitem(ilk.ns, "present_flag", lambda: "HALT")
    # Post-stop: PENDING for this invocation is never benign.
    assert ilk.main(["--post-stop"], ilk.env(Y, **PRE_MAIN)) == 1
    assert ilk.incident(Y)["class"] == "LAUNCH_FAILURE"


@pytest.mark.parametrize("fault,klass", [
    ("missing", "RECORD_MISSING"), ("invalid", "RECORD_INVALID"),
    ("pending-same-boot", "UNRESOLVED_INVOCATION"), ("pending-previous-boot", "UNRESOLVED_INVOCATION"),
    ("record-residue", "RECORD_RESIDUE"), ("marker-residue", "MARKER_RESIDUE"),
    ("reused", "RECORD_INVALID"), ("released-wrong-unit", "RECORD_INVALID"),
])
def test_i2_t8_admission_refusals_open_an_incident(ilk, capsys, fault, klass):
    if fault == "invalid":
        (ilk.record_dir / "last-invocation").write_bytes(b"RELEASED\n")
    elif fault.startswith("pending"):
        ilk.set_record("PENDING", X, BOOT if fault == "pending-same-boot" else OLD_BOOT)
    elif fault == "reused":
        ilk.set_record("CLEAN", Y, BOOT)
    elif fault == "released-wrong-unit":
        (ilk.record_dir / "last-invocation").write_bytes(binding.canonical(dict(
            record_version=2, state="RELEASED", unit="jarvis-daemon.service",
            invocation_id=None, boot_id=None)))
    elif fault != "missing":
        ilk.released()
    if fault == "record-residue":
        (ilk.record_dir / ".last-invocation.0123.tmp").write_bytes(b"")
    if fault == "marker-residue":
        ilk.write_marker(X)
    path = ilk.record_dir / "last-invocation"
    before = path.read_bytes() if path.exists() else None
    assert ilk.main([], ilk.env(Y)) == 1
    err = capsys.readouterr().err
    assert f"JARVIS-INTERLOCK-REFUSAL unit=jarvis-platform.service invocation={Y} class={klass}" in err
    incident = ilk.incident(Y)
    assert incident["class"] == klass and incident["opened_by"] == "admission"
    assert ilk.flags == ["HALT", "RESTART_BLOCK"]
    assert incident["halt"]["state"] == incident["restart_block"]["state"] == "CONFIRMED"
    assert incident["trip"]["state"] == incident["alert"]["state"] == "PENDING"
    assert ilk.trips() == []        # TRIP and alert belong to the OnFailure handler
    assert (path.read_bytes() if path.exists() else None) == before   # never advanced
    if fault.startswith("pending"):
        assert incident["subject_invocation_id"] == X
        assert ("previous boot" in incident["detail"]) == (fault == "pending-previous-boot")
    if fault == "marker-residue":
        assert (ilk.marker_dir / "marker").exists()   # evidence left in place
    assert "rc=1" in terminal(err)


def test_i2_t20_protocol_1_manifest_is_refused(tmp_path, monkeypatch, capsys):
    ilk = Ilk(tmp_path, monkeypatch, protocol=1)
    ilk.released()
    assert ilk.main([], ilk.env(Y)) == 1
    incident = ilk.incident(Y)
    assert incident["class"] == "READER_IDENTITY"
    assert "requires safety manifest protocol 2" in incident["detail"]
    assert ilk.record()["state"] == "RELEASED"


def test_unresolved_incident_blocks_every_later_admission(ilk):
    ilk.released()
    assert ilk.main([], ilk.env(Y)) == 0
    assert ilk.main(["--post-stop"], ilk.env(Y, **CLEAN)) == 1    # markerless
    for flag in ("HALT", "RESTART_BLOCK"):          # even with both flags (wrongly) removed
        (ilk.anchor / flag).unlink()
    assert ilk.main([], ilk.env(Z)) == 1
    assert ilk.incident(Z)["class"] == "RECORD_RESIDUE"
    assert ilk.record() == {"record_version": 2, "state": "PENDING",
                            "unit": "jarvis-platform.service", "invocation_id": Y, "boot_id": BOOT}


# ---------------------------------------------------------------- clean cycle (I2-T3)

def test_i2_t3_clean_cycles_claim_the_marker_and_never_trip(ilk, capsys):
    ilk.released()
    admitted_clean_cycle(ilk, Y)
    assert ilk.record() == {"record_version": 2, "state": "CLEAN", "unit": "jarvis-platform.service",
                            "invocation_id": Y, "boot_id": BOOT}
    assert os.listdir(ilk.marker_dir) == [] and ilk.claims() == []
    err = capsys.readouterr().err
    assert f"JARVIS-INTERLOCK-CLEAN unit=jarvis-platform.service invocation={Y}" in err
    # A verified clean receipt from a previous boot is admissible.
    ilk.boot = OLD_BOOT
    admitted_clean_cycle(ilk, Z)
    assert ilk.record()["invocation_id"] == Z and ilk.record()["boot_id"] == OLD_BOOT
    assert ilk.flags == [] and ilk.trips() == [] and not any(
        name.startswith("incident-") for name in ilk.record_entries())


def test_only_the_same_invocation_publishes_clean(ilk):
    ilk.released()
    assert ilk.main([], ilk.env(Y)) == 0
    ilk.write_marker(Z)
    # Z's post-stop (another invocation) cannot resolve Y's PENDING.
    assert ilk.main(["--post-stop"], ilk.env(Z, **CLEAN)) == 1
    assert ilk.incident(Z)["class"] == "UNCORRELATED_STOP"
    assert ilk.record()["state"] == "PENDING" and ilk.record()["invocation_id"] == Y


# ---------------------------------------------------------------- abnormal / markerless (I2-T4..T7)

@pytest.mark.parametrize("manager,klass", [
    ({"SERVICE_RESULT": "exit-code", "EXIT_CODE": "exited", "EXIT_STATUS": "1"}, "ABNORMAL_EXIT"),
    ({"SERVICE_RESULT": "signal", "EXIT_CODE": "killed", "EXIT_STATUS": "KILL"}, "ABNORMAL_SIGNAL"),
    # systemd treats SIGTERM as a clean exit: success alone is insufficient.
    ({"SERVICE_RESULT": "success", "EXIT_CODE": "killed", "EXIT_STATUS": "TERM"}, "ABNORMAL_SIGNAL"),
    ({"SERVICE_RESULT": "core-dump", "EXIT_CODE": "dumped", "EXIT_STATUS": "SEGV"}, "ABNORMAL_SIGNAL"),
    ({"SERVICE_RESULT": "timeout", "EXIT_CODE": "exited", "EXIT_STATUS": "0"}, "ABNORMAL_RESULT"),
    ({"SERVICE_RESULT": "exit-code", "EXIT_CODE": "exited", "EXIT_STATUS": "203"}, "LAUNCH_FAILURE"),
    ({"SERVICE_RESULT": "exit-code"}, "LAUNCH_FAILURE"),
    ({"SERVICE_RESULT": "success", "EXIT_CODE": "exited"}, "MALFORMED_MANAGER_METADATA"),
    ({"EXIT_CODE": "exited", "EXIT_STATUS": "0"}, "MALFORMED_MANAGER_METADATA"),
    ({"SERVICE_RESULT": "success", "EXIT_CODE": "exited", "EXIT_STATUS": "0\nX=1"},
     "MALFORMED_MANAGER_METADATA"),
])
@pytest.mark.parametrize("marker", ["none", "forged-matching", "stale"])
def test_i2_t4_abnormal_outcomes_open_an_incident(ilk, capsys, manager, klass, marker):
    ilk.released()
    assert ilk.main([], ilk.env(Y)) == 0
    if marker == "forged-matching":
        ilk.write_marker(Y)
    elif marker == "stale":
        ilk.write_marker(X)
    assert ilk.main(["--post-stop"], ilk.env(Y, **manager)) == 1
    incident = ilk.incident(Y)
    assert incident["class"] == klass and incident["opened_by"] == "post-stop"
    assert incident["subject_invocation_id"] == Y
    assert ilk.flags == ["HALT", "RESTART_BLOCK"]
    assert ilk.record()["state"] == "PENDING"      # never CLEAN
    # A forged or stale marker is claimed into root custody and preserved.
    assert len(ilk.claims()) == (0 if marker == "none" else 1)
    assert os.listdir(ilk.marker_dir) == []
    err = capsys.readouterr().err
    assert err.index("JARVIS-INTERLOCK-HALT CONFIRMED") < err.index(
        "JARVIS-INTERLOCK-RESTART-BLOCK CONFIRMED")


def test_halt_first_then_restart_block_each_persisted(ilk, monkeypatch):
    order = []
    real_flag, real_persist = ilk.ns["assert_flag"], ilk.ns["persist_incident"]

    def flag(name, fields):
        order.append(name)
        return real_flag(name, fields)

    def persist(policy, fresh, change=None):
        stored = real_persist(policy, fresh, change)
        order.append(("persist", stored["halt"]["state"], stored["restart_block"]["state"]))
        return stored

    monkeypatch.setitem(ilk.ns, "assert_flag", flag)
    monkeypatch.setitem(ilk.ns, "persist_incident", persist)
    ilk.released()
    assert ilk.main([], ilk.env(Y)) == 0
    assert ilk.main(["--post-stop"], ilk.env(Y, **CLEAN)) == 1
    assert order == ["HALT", ("persist", "CONFIRMED", "PENDING"),
                     "RESTART_BLOCK", ("persist", "CONFIRMED", "CONFIRMED")]


def test_incident_persistence_failure_still_asserts_both_flags(ilk, monkeypatch, capsys):
    def broken(policy, fresh, change=None):
        raise OSError("record directory unavailable")

    monkeypatch.setitem(ilk.ns, "persist_incident", broken)
    ilk.released()
    assert ilk.main([], ilk.env(Y)) == 0
    assert ilk.main(["--post-stop"], ilk.env(Y, **CLEAN)) == 1
    assert ilk.flags == ["HALT", "RESTART_BLOCK"]
    assert capsys.readouterr().err.count("JARVIS-INTERLOCK-PERSIST UNCONFIRMED") == 2


def test_markerless_clean_exit_is_an_incident(ilk):
    ilk.released()
    assert ilk.main([], ilk.env(Y)) == 0
    assert ilk.main(["--post-stop"], ilk.env(Y, **CLEAN)) == 1
    assert ilk.incident(Y)["class"] == "MARKERLESS_EXIT"


@pytest.mark.parametrize("variant", ["other-invocation", "other-boot", "halt-observed", "extra-field",
                                     "noncanonical", "oversized", "protocol-1-marker", "empty"])
def test_i2_t5_stale_or_invalid_marker_is_refused_and_preserved(ilk, variant):
    ilk.released()
    assert ilk.main([], ilk.env(Y)) == 0
    fields = dict(zip(interlock_marker.MARKER_FIELDS, (2, "jarvis-platform.service", Y, BOOT, False)))
    raw = {
        "other-invocation": interlock_marker.marker_bytes(X, BOOT),
        "other-boot": interlock_marker.marker_bytes(Y, OLD_BOOT),
        "halt-observed": binding.canonical({**fields, "halt_observed": True}),
        "extra-field": binding.canonical({**fields, "extra": 1}),
        "noncanonical": json.dumps(fields, indent=1).encode("ascii") + b"\n",
        "oversized": b" " * 600,
        "protocol-1-marker": binding.canonical(dict(invocation_id=Y, boot_id=BOOT,
                                                    trip_state="NONE")),
        "empty": b"",
    }[variant]
    ilk.write_marker(Y, raw=raw)
    assert ilk.main(["--post-stop"], ilk.env(Y, **CLEAN)) == 1
    assert ilk.incident(Y)["class"] == "MARKER_REFUSED"
    claims = ilk.claims()
    assert len(claims) == 1 and (ilk.record_dir / claims[0]).read_bytes() == raw
    assert ilk.record()["state"] == "PENDING"


def test_marker_numeric_lookalike_is_refused(ilk):
    """halt_observed 0 or marker_version 2.0 compare equal as Python values;
    only the canonical bytes are accepted."""
    ilk.released()
    assert ilk.main([], ilk.env(Y)) == 0
    fields = dict(zip(interlock_marker.MARKER_FIELDS, (2, "jarvis-platform.service", Y, BOOT, 0)))
    ilk.write_marker(Y, raw=binding.canonical(fields))
    assert ilk.main(["--post-stop"], ilk.env(Y, **CLEAN)) == 1
    assert ilk.incident(Y)["class"] == "MARKER_REFUSED"


def test_i2_t6_marker_directory_residue_and_claim_failure(ilk, monkeypatch):
    ilk.released()
    assert ilk.main([], ilk.env(Y)) == 0
    ilk.write_marker(Y)
    (ilk.marker_dir / ".marker.x.tmp").write_bytes(b"")
    assert ilk.main(["--post-stop"], ilk.env(Y, **CLEAN)) == 1
    assert ilk.incident(Y)["class"] == "MARKER_RESIDUE"
    # Next start: the incident and the leftover entry both refuse admission.
    for flag in ("HALT", "RESTART_BLOCK"):
        (ilk.anchor / flag).unlink()
    assert ilk.main([], ilk.env(Z)) == 1


def test_marker_directory_policy_failure_refuses_clean(ilk, monkeypatch):
    ilk.released()
    assert ilk.main([], ilk.env(Y)) == 0
    ilk.write_marker(Y)

    @contextmanager
    def refused(current, reader, records_directory):
        raise binding.BindingError("unexpected marker directory owner or mode")
        yield

    monkeypatch.setitem(ilk.ns, "open_marker_dir", refused)
    assert ilk.main(["--post-stop"], ilk.env(Y, **CLEAN)) == 1
    incident = ilk.incident(Y)
    assert incident["class"] == "MARKER_REFUSED" and "owner or mode" in incident["detail"]


def test_claimed_marker_changed_during_validation_is_refused(ilk, monkeypatch):
    """The claimed inode stays untrusted: a change seen by the bounded read refuses."""
    ilk.released()
    assert ilk.main([], ilk.env(Y)) == 0
    ilk.write_marker(Y)
    real = ilk.ns["validate_claim"]

    def tamper(directory, claim, reader, invocation_id, boot):
        (directory.path / claim).write_bytes(interlock_marker.marker_bytes(X, BOOT))
        return real(directory, claim, reader, invocation_id, boot)

    monkeypatch.setitem(ilk.ns, "validate_claim", tamper)
    assert ilk.main(["--post-stop"], ilk.env(Y, **CLEAN)) == 1
    assert ilk.incident(Y)["class"] == "MARKER_REFUSED"


def test_i2_t22_crash_before_the_receipt_leaves_pending(ilk, monkeypatch):
    ilk.released()
    assert ilk.main([], ilk.env(Y)) == 0
    ilk.write_marker(Y)
    real = ilk.ns["publish_record"]

    def crash(directory, previous, raw):
        if b'"CLEAN"' in raw:
            raise OSError("power loss before the receipt was durable")
        return real(directory, previous, raw)

    monkeypatch.setitem(ilk.ns, "publish_record", crash)
    assert ilk.main(["--post-stop"], ilk.env(Y, **CLEAN)) == 1
    assert ilk.record()["state"] == "PENDING" and len(ilk.claims()) == 1
    monkeypatch.setitem(ilk.ns, "publish_record", real)
    for flag in ("HALT", "RESTART_BLOCK"):
        (ilk.anchor / flag).unlink()
    assert ilk.main([], ilk.env(Z)) == 1          # never admitted across an unresolved record


def test_power_loss_pending_is_found_at_the_next_start(ilk):
    """No post-stop ran (abrupt reset): the next boot's admission opens the incident."""
    ilk.released()
    assert ilk.main([], ilk.env(Y)) == 0
    ilk.boot = OLD_BOOT.replace("b18", "c18")
    assert ilk.main([], ilk.env(Z)) == 1
    incident = ilk.incident(Z)
    assert incident["class"] == "UNRESOLVED_INVOCATION" and incident["subject_invocation_id"] == Y
    assert "previous boot" in incident["detail"]


# ---------------------------------------------------------------- REFUSED_START (I2-T9)

@pytest.mark.parametrize("flag,precommands,manager", [
    ("HALT", BY_HALT_LINE, PRE_MAIN),
    ("RESTART_BLOCK", BY_RBC, PRE_MAIN),
    ("HALT", BY_ADMISSION_HALT, PRE_MAIN),
    ("RESTART_BLOCK", BY_ADMISSION_RB, PRE_MAIN),
    ("HALT", BY_HALT_LINE, {"SERVICE_RESULT": "exit-code", "EXIT_CODE": "exited", "EXIT_STATUS": "3"}),
    ("RESTART_BLOCK", BY_RBC,
     {"SERVICE_RESULT": "exit-code", "EXIT_CODE": "exited", "EXIT_STATUS": "4"}),
])
@pytest.mark.parametrize("record", ["absent", "released", "clean", "pending-other"])
def test_i2_t9_positively_evidenced_refusal_is_journal_only(ilk, capsys, flag, precommands,
                                                            manager, record):
    if record == "released":
        ilk.released()
    elif record == "clean":
        ilk.set_record("CLEAN", X, BOOT)
    elif record == "pending-other":
        ilk.set_record("PENDING", X, BOOT)
    (ilk.anchor / flag).write_bytes(b"{}\n")
    ilk.precommands = precommands
    before = ilk.record_entries()
    assert ilk.main(["--post-stop"], ilk.env(Y, **manager)) == 0
    err = capsys.readouterr().err
    assert len(re.findall(r"^JARVIS-INTERLOCK-REFUSED-START ", err, re.M)) == 1
    precommand = {id(BY_HALT_LINE): "unit-halt-line", id(BY_RBC): "restart-block-check"}.get(
        id(precommands), "admission")
    assert f"invocation={Y} flag={flag} precommand={precommand}" in err
    assert ilk.main(["--alert"], ilk.alert_env(Y, **{f"MONITOR_{k}": v for k, v in manager.items()})) == 0
    err = capsys.readouterr().err
    assert "JARVIS-INTERLOCK-CALLBACK" in err and "class=REFUSED_START" in err
    assert ilk.flags == [] and ilk.trips() == [] and ilk.record_entries() == before
    assert ilk.precommand_queries == [Y, Y]


@pytest.mark.parametrize("case,klass", [
    ("no-flag", "UNCORRELATED_STOP"), ("wrong-status", "UNCORRELATED_STOP"),
    ("status-flag-mismatch", "UNCORRELATED_STOP"), ("timeout", "UNCORRELATED_STOP"),
    ("invalid-record", "RECORD_INVALID"), ("pending-this", "LAUNCH_FAILURE"),
    # r2 Condition 7: a present flag plus missing main-exit metadata is insufficient on its own.
    ("flag-without-precommand-evidence", "UNCORRELATED_STOP"),
    ("precommand-flag-mismatch", "UNCORRELATED_STOP"),
    # The check-error control, exercised while the flag is present: a distinct outcome.
    ("rbc-check-error-with-flag", "PRECOMMAND_CHECK_ERROR"),
    ("halt-line-launch-failure", "PRECOMMAND_FAILURE"),
    ("admission-refused", "ADMISSION_REFUSED"),
])
def test_insufficient_refusal_evidence_is_not_benign(ilk, case, klass):
    manager = dict(PRE_MAIN)
    ilk.precommands = {"status-flag-mismatch": BY_HALT_LINE, "wrong-status": BY_HALT_LINE,
                       "timeout": BY_HALT_LINE, "no-flag": BY_HALT_LINE,
                       "precommand-flag-mismatch": BY_RBC,
                       "rbc-check-error-with-flag": RBC_CHECK_ERROR,
                       "halt-line-launch-failure": [("exited", 226), None, None],
                       "admission-refused": [("exited", 0), ("exited", 0), ("exited", 1)],
                       }.get(case)
    flag = "RESTART_BLOCK" if case in ("status-flag-mismatch", "rbc-check-error-with-flag",
                                       "admission-refused") else "HALT"
    if case != "no-flag":
        (ilk.anchor / flag).write_bytes(b"{}\n")
    if case == "wrong-status":
        manager.update(EXIT_CODE="exited", EXIT_STATUS="1")
    if case == "status-flag-mismatch":
        manager.update(EXIT_CODE="exited", EXIT_STATUS="3")
    if case == "timeout":
        manager["SERVICE_RESULT"] = "timeout"
    if case == "invalid-record":
        (ilk.record_dir / "last-invocation").write_bytes(b"garbage")
    if case == "pending-this":
        ilk.set_record("PENDING", Y, BOOT)
    assert ilk.main(["--post-stop"], ilk.env(Y, **manager)) == 1
    assert ilk.incident(Y)["class"] == klass


# ---------------------------------------------------------------- alert handler (I2-T10..T14)

def abnormal_incident(ilk, invocation=Y):
    ilk.released()
    assert ilk.main([], ilk.env(invocation)) == 0
    manager = {"SERVICE_RESULT": "signal", "EXIT_CODE": "killed", "EXIT_STATUS": "KILL"}
    assert ilk.main(["--post-stop"], ilk.env(invocation, **manager)) == 1
    return {f"MONITOR_{k}": v for k, v in manager.items()}


def test_i2_t10_alert_trips_once_as_the_reader_and_records_each_leg(ilk, capsys):
    monitor = abnormal_incident(ilk)
    capsys.readouterr()
    assert ilk.main(["--alert"], ilk.alert_env(Y, **monitor)) == 1   # NO_TRANSPORT: visible failure
    assert ilk.identities[-1] == "jarvis-halt-alert@jarvis-platform.service.service"
    (argv, kwargs), = ilk.trips()
    assert argv == ["/usr/bin/python3", "-I", "-B", "-S", "-c", ilk.ns["TRIP_CHILD"]]
    assert kwargs["user"] == kwargs["group"] == READER_UID and kwargs["extra_groups"] == []
    assert kwargs["env"] == {"PATH": "/usr/bin:/bin"} and kwargs["cwd"] == "/"
    assert kwargs["umask"] == 0o077 and kwargs["timeout"] == 30.0
    assert json.loads(kwargs["input"]) == {
        "by": "jarvis-interlock", "reason": f"interlock incident {Y} (ABNORMAL_SIGNAL)"}
    incident = ilk.incident(Y)
    assert [incident[key]["state"] for key in ("halt", "restart_block", "trip", "alert")] == [
        "CONFIRMED", "CONFIRMED", "CONFIRMED", "NO_TRANSPORT"]
    assert "correlation_id=" + "e" * 32 in incident["trip"]["detail"]
    assert "peer_pid=4242" in incident["trip"]["detail"]
    assert incident["handler"]["mode"] == "alert" and incident["handler"]["invocation_id"] == A
    assert incident["handler"]["outcome"] == "INCOMPLETE"
    err = capsys.readouterr().err
    assert "JARVIS-INTERLOCK-TRIP CONFIRMED incident=" + Y in err
    assert "JARVIS-INTERLOCK-ALERT NO_TRANSPORT incident=" + Y in err
    assert ilk.sleeps == []                              # NO_TRANSPORT is not retried
    assert ilk.flags == ["HALT", "RESTART_BLOCK"]        # confirmed flag legs are not repeated


def test_duplicate_or_delayed_callback_never_repeats(ilk, capsys):
    monitor = abnormal_incident(ilk)
    ilk.main(["--alert"], ilk.alert_env(Y, **monitor))
    before = ilk.incident(Y)
    capsys.readouterr()
    assert ilk.main(["--alert"], ilk.alert_env(Y, **monitor)) == 1
    assert len(ilk.trips()) == 1 and ilk.incident(Y) == before
    assert "class=DUPLICATE" in capsys.readouterr().err


def test_alert_completes_with_delivery(ilk):
    monitor = abnormal_incident(ilk)
    (ilk.anchor / "alert-transport").write_bytes(b"#!/bin/sh\n")
    assert ilk.main(["--alert"], ilk.alert_env(Y, **monitor)) == 0
    incident = ilk.incident(Y)
    assert incident["alert"]["state"] == "DELIVERED" and incident["handler"]["outcome"] == "COMPLETE"
    (transport_argv, transport_kwargs), = [c for c in ilk.children if c[0][0] != ilk.ns["PYTHON"]]
    event = json.loads(transport_kwargs["input"])
    assert event["incident_id"] == Y and event["trip"]["state"] == "CONFIRMED"


def test_i2_t13_failing_transport_is_bounded(ilk):
    monitor = abnormal_incident(ilk)
    (ilk.anchor / "alert-transport").write_bytes(b"#!/bin/sh\n")
    ilk.transport_rc = 1
    assert ilk.main(["--alert"], ilk.alert_env(Y, **monitor)) == 1
    assert len([c for c in ilk.children if c[0][0] != ilk.ns["PYTHON"]]) == 3
    assert ilk.sleeps == [30.0, 30.0]
    assert ilk.incident(Y)["alert"]["state"] == "UNDELIVERED"
    assert ilk.flag_present("HALT") and ilk.flag_present("RESTART_BLOCK")


@pytest.mark.parametrize("fault,expected", [
    # Definitely no effect (delivered=NO in a valid result): UNCONFIRMED, retryable.
    ("not-delivered", "UNCONFIRMED"), ("wrong-uid-refused", "UNCONFIRMED"),
    # May have reached the writer, or no valid result: INDETERMINATE, never auto-retried.
    ("exit-1", "INDETERMINATE"), ("timeout", "INDETERMINATE"), ("non-json", "INDETERMINATE"),
    ("two-lines", "INDETERMINATE"), ("oversized", "INDETERMINATE"),
    ("wrong-uid", "INDETERMINATE"), ("supplementary-group", "INDETERMINATE"),
    ("capability", "INDETERMINATE"), ("inherited-fd", "INDETERMINATE"),
    ("unconfirmed", "INDETERMINATE"), ("bad-correlation", "INDETERMINATE"),
    ("missing-key", "INDETERMINATE"), ("yes-but-unconfirmed", "INDETERMINATE"),
])
def test_i2_t12_trip_child_failures_are_never_confirmed(ilk, fault, expected):
    monitor = abnormal_incident(ilk)
    Completed = ilk.ns["Completed"]
    ilk.trip_result = {
        "not-delivered": ilk.child(rc=1, confirmed=False, delivered="NO",
                                   code="NO_DURABLE_HALT_CONFIRMED"),
        "wrong-uid-refused": ilk.child(rc=1, confirmed=False, delivered="NO", resuid=[0, 0, 0]),
        "inherited-fd": ilk.child(fds=[5]),
        "yes-but-unconfirmed": ilk.child(confirmed=False),
        "exit-1": ilk.child(rc=1),
        "timeout": Completed(-9, b"", b"", True, False),
        "non-json": Completed(0, b"TRIPPED\n", b"", False, False),
        "two-lines": Completed(0, ilk.child().stdout * 2, b"", False, False),
        "oversized": Completed(0, b"x" * 5000, b"", False, True),
        "wrong-uid": ilk.child(resuid=[0, 0, 0]),
        "supplementary-group": ilk.child(groups=[1000]),
        "capability": ilk.child(caps={"CapAmb": ZERO, "CapEff": "0000000000200000", "CapPrm": ZERO}),
        "unconfirmed": ilk.child(rc=1, confirmed=False, delivered="UNKNOWN",
                                 code="NO_DURABLE_HALT_CONFIRMED"),
        "bad-correlation": ilk.child(correlation_id=None),
        "missing-key": Completed(0, b'{"code":"TRIPPED"}\n', b"", False, False),
    }[fault]
    assert ilk.main(["--alert"], ilk.alert_env(Y, **monitor)) == 1
    incident = ilk.incident(Y)
    assert incident["trip"]["state"] == expected
    assert incident["halt"]["state"] == incident["restart_block"]["state"] == "CONFIRMED"
    # Replay retries only a TRIP that certainly had no effect.
    ilk.trip_result = ilk.child()
    ilk.main(["--replay", Y], {})
    assert len(ilk.trips()) == (2 if expected == "UNCONFIRMED" else 1)
    assert ilk.incident(Y)["trip"]["state"] == ("CONFIRMED" if expected == "UNCONFIRMED"
                                                else "INDETERMINATE")


def test_trip_detail_records_the_child_credential_census(ilk):
    monitor = abnormal_incident(ilk)
    ilk.main(["--alert"], ilk.alert_env(Y, **monitor))
    detail = ilk.incident(Y)["trip"]["detail"]
    for needle in ("peer_pid=4242", f"peer_uid=[{READER_UID}, {READER_UID}, {READER_UID}]",
                   f"peer_gid=[{READER_UID}, {READER_UID}, {READER_UID}]", "groups=[]", "fds=[]",
                   "nonewprivs=1", "delivered=YES", "correlation_id=" + "e" * 32):
        assert needle in detail, needle


@pytest.mark.parametrize("state", ["ATTEMPTING", "INDETERMINATE", "CONFIRMED"])
def test_replay_never_repeats_a_confirmed_or_ambiguous_trip(ilk, capsys, state):
    """r2 Condition 7: a durably confirmed TRIP is never replayed; an interrupted or ambiguous
    one is reconciled against writer evidence under authorized recovery, not retried."""
    abnormal_incident(ilk)
    path = ilk.record_dir / f"incident-{Y}"
    incident = json.loads(path.read_bytes())
    incident["trip"] = {"state": state, "attempts": 1, "detail": "earlier handler"}
    path.write_bytes(binding.canonical(incident))
    capsys.readouterr()
    ilk.main(["--replay", Y], {})
    assert ilk.trips() == [] and ilk.incident(Y)["trip"]["state"] == state
    err = capsys.readouterr().err
    assert ("JARVIS-INTERLOCK-TRIP-INDETERMINATE" in err) == (state != "CONFIRMED")


def test_overlapping_failures_keep_distinct_incidents(ilk, capsys):
    """Shared alert instance: a second failure while the first callback is active is
    coalesced by the manager; its incident stays distinct, is found by --status as
    unhandled, and replay completes it without repeating the first incident's TRIP."""
    first = abnormal_incident(ilk, Y)
    assert ilk.main(["--alert"], ilk.alert_env(Y, **first)) == 1
    for flag in ("HALT", "RESTART_BLOCK"):
        (ilk.anchor / flag).unlink()
    # Second failure: post-stop of Z opens its own incident; its callback never runs.
    ilk.set_record("PENDING", Z, BOOT)
    (ilk.record_dir / f"incident-{Y}").rename(ilk.record_dir / f"held-{Y}")
    assert ilk.main(["--post-stop"], ilk.env(Z, SERVICE_RESULT="signal", EXIT_CODE="killed",
                                             EXIT_STATUS="KILL")) == 1
    (ilk.record_dir / f"held-{Y}").rename(ilk.record_dir / f"incident-{Y}")
    capsys.readouterr()
    assert ilk.main(["--status"], {}) == 2
    err = capsys.readouterr().err
    assert f"id={Z} class=ABNORMAL_SIGNAL" in err and "incidents=2 unhandled=1" in err
    assert ilk.main(["--replay", Z], {}) == 1          # NO_TRANSPORT still a failed leg
    assert len(ilk.trips()) == 2                       # one per incident, Y's not repeated
    assert ilk.incident(Y)["trip"]["state"] == ilk.incident(Z)["trip"]["state"] == "CONFIRMED"


def test_i2_t14_flag_failure_continues_to_every_later_step(ilk):
    ilk.released()
    assert ilk.main([], ilk.env(Y)) == 0
    ilk.fail_flags = {"HALT"}
    manager = {"SERVICE_RESULT": "exit-code", "EXIT_CODE": "exited", "EXIT_STATUS": "1"}
    assert ilk.main(["--post-stop"], ilk.env(Y, **manager)) == 1
    incident = ilk.incident(Y)
    assert incident["halt"]["state"] == "UNCONFIRMED" and incident["restart_block"]["state"] == "CONFIRMED"
    assert ilk.main(["--alert"], ilk.alert_env(Y, **{f"MONITOR_{k}": v for k, v in manager.items()})) == 1
    incident = ilk.incident(Y)
    # The handler retried only the unconfirmed HALT leg, then TRIP and alert.
    assert ilk.flags == ["HALT", "RESTART_BLOCK", "HALT"]
    assert incident["halt"]["attempts"] == 2 and incident["trip"]["state"] == "CONFIRMED"


def test_q6_halt_observed_run_gets_one_correlated_trip(ilk):
    """Decision 59 / Q-6: exit 1 after a run that observed a halt (flags already
    present from the halt) -> the same incident records one TRIP attempt."""
    ilk.released()
    assert ilk.main([], ilk.env(Y)) == 0
    (ilk.anchor / "HALT").write_bytes(b"{}\n")          # the halt the run observed
    manager = {"SERVICE_RESULT": "exit-code", "EXIT_CODE": "exited", "EXIT_STATUS": "1"}
    assert ilk.main(["--post-stop"], ilk.env(Y, **manager)) == 1
    assert ilk.main(["--alert"], ilk.alert_env(Y, **{f"MONITOR_{k}": v for k, v in manager.items()})) == 1
    incident = ilk.incident(Y)
    assert incident["class"] == "ABNORMAL_EXIT" and len(ilk.trips()) == 1
    assert incident["halt"]["state"] == "CONFIRMED"     # verified, never replaced
    assert (ilk.anchor / "HALT").read_bytes() == b"{}\n"


def test_alert_opens_the_incident_when_post_stop_did_not(ilk):
    ilk.released()
    assert ilk.main([], ilk.env(Y)) == 0            # PENDING(Y); post-stop never ran
    monitor = {"MONITOR_SERVICE_RESULT": "signal", "MONITOR_EXIT_CODE": "killed",
               "MONITOR_EXIT_STATUS": "KILL"}
    assert ilk.main(["--alert"], ilk.alert_env(Y, **monitor)) == 1
    incident = ilk.incident(Y)
    assert incident["class"] == "UNRESOLVED_AT_CALLBACK" and incident["opened_by"] == "alert"
    assert ilk.flags == ["HALT", "RESTART_BLOCK"] and len(ilk.trips()) == 1


@pytest.mark.parametrize("case", ["foreign-unit", "malformed-id", "missing-env"])
def test_uncorrelated_callback_fails_closed(ilk, case):
    environ = {"foreign-unit": ilk.alert_env(Y, unit="other.service"),
               "malformed-id": ilk.alert_env("not-an-id"),
               "missing-env": {"INVOCATION_ID": A}}[case]
    assert ilk.main(["--alert"], environ) == 1
    incident = ilk.incident(A)                      # keyed by the handler's own invocation
    assert incident["class"] == "UNCORRELATED_CALLBACK"
    assert ilk.flags == ["HALT", "RESTART_BLOCK"]


def test_handler_unavailable_still_asserts_both_flags(ilk, monkeypatch, capsys):
    @contextmanager
    def busy(policy):
        raise ilk.ns["CheckError"]("record directory lock busy")
        yield

    monkeypatch.setitem(ilk.ns, "handler_lock", busy)
    assert ilk.main(["--alert"], ilk.alert_env(Y)) == 1
    assert ilk.flags == ["HALT", "RESTART_BLOCK"] and ilk.trips() == []
    assert "JARVIS-INTERLOCK-HANDLER UNAVAILABLE" in capsys.readouterr().err


# ---------------------------------------------------------------- status and replay

def test_status_detects_incidents_without_handler_and_replay_runs_unfinished_legs(ilk, capsys):
    abnormal_incident(ilk)
    capsys.readouterr()
    assert ilk.main(["--status"], {}) == 2
    err = capsys.readouterr().err
    assert f"JARVIS-INTERLOCK-STATUS-INCIDENT id={Y} class=ABNORMAL_SIGNAL" in err
    assert "handler=NONE" in err and "unhandled=1" in err
    # Replay by incident ID: TRIP and alert (the flag legs are already CONFIRMED).
    (ilk.anchor / "alert-transport").write_bytes(b"#!/bin/sh\n")
    assert ilk.main(["--replay", Y], {}) == 0
    incident = ilk.incident(Y)
    assert incident["handler"] == {**incident["handler"], "mode": "replay", "outcome": "COMPLETE"}
    assert ilk.flags == ["HALT", "RESTART_BLOCK"] and len(ilk.trips()) == 1
    # A second replay repeats nothing.
    assert ilk.main(["--replay", Y], {}) == 0
    assert len(ilk.trips()) == 1 and len(ilk.children) == 2
    capsys.readouterr()
    assert ilk.main(["--status"], {}) == 2              # still unresolved until the HP archives it
    assert "unhandled=0" in capsys.readouterr().err


def test_status_clean_state(ilk, capsys):
    ilk.released()
    admitted_clean_cycle(ilk, Y)
    capsys.readouterr()
    assert ilk.main(["--status"], {}) == 0
    assert "record=CLEAN incidents=0 unhandled=0 residue=0" in capsys.readouterr().err


def test_replay_refuses_unknown_or_malformed_ids(ilk, capsys):
    assert ilk.main(["--replay", "xyz"], {}) == 1
    assert ilk.main(["--replay", Y], {}) == 1
    err = capsys.readouterr().err
    assert err.count("JARVIS-INTERLOCK-CHECK-ERROR") == 2 and err.count("TERMINAL") == 2


def test_leg_attempts_are_bounded(ilk):
    monitor = abnormal_incident(ilk)
    ilk.trip_result = ilk.child(rc=1, confirmed=False, delivered="NO")
    ilk.main(["--alert"], ilk.alert_env(Y, **monitor))
    for _ in range(12):
        ilk.main(["--replay", Y], {})
    incident = ilk.incident(Y)
    assert incident["trip"]["attempts"] == ilk.ns["MAX_LEG_ATTEMPTS"] == len(ilk.trips())
    assert incident["alert"]["attempts"] == ilk.ns["MAX_LEG_ATTEMPTS"]


# ---------------------------------------------------------------- check errors / identity

def test_every_check_error_is_logged_with_one_terminal_line(ilk, monkeypatch, capsys):
    ilk.released()
    assert ilk.main(["--bogus"], {}) == 1
    err = capsys.readouterr().err
    assert "JARVIS-INTERLOCK-CHECK-ERROR mode=- detail=usage" in err and "rc=1" in terminal(err)

    def bad_identity(unit, environ):
        raise ilk.ns["CheckError"]("execution identity: cgroup /system.slice/x.service is not "
                                   "jarvis-platform.service")

    monkeypatch.setitem(ilk.ns, "manager_identity", bad_identity)
    for argv in ([], ["--post-stop"], ["--alert"]):
        assert ilk.main(argv, ilk.env(Y)) == 1
        err = capsys.readouterr().err
        assert "JARVIS-INTERLOCK-CHECK-ERROR" in err and "execution identity" in err
        assert "class=CHECK_ERROR rc=1" in terminal(err)
    assert ilk.flags == [] and ilk.record()["state"] == "RELEASED"


@pytest.mark.parametrize("environ", [
    {"LD_PRELOAD": "/x.so"}, {"PYTHONPATH": "/tmp"}, {"GLIBC_TUNABLES": "x"},
    {"JARVIS_CLEAN_EXIT_DIR": "/tmp/elsewhere"}, {"JARVIS_CLEAN_EXIT_DIR": None},
    {"JARVIS_CLEAN_EXIT_DIR": "/var/lib/jarvis-clean-exit"},          # Council r6: legacy value
    {"JARVIS_CLEAN_EXIT_PATH": "/var/lib/jarvis-interlock-v2/clean-exit"},   # r6: alias
])
def test_injection_or_marker_setting_refuses_admission(ilk, environ, capsys):
    ilk.released()
    env = ilk.env(Y, **environ)
    env = {key: value for key, value in env.items() if value is not None}
    assert ilk.main([], env) == 1
    assert "JARVIS-INTERLOCK-CHECK-ERROR mode=admit detail=execution environment" in (
        capsys.readouterr().err)
    assert ilk.record()["state"] == "RELEASED" and ilk.flags == []


def test_manager_identity_binds_the_literal_unit(ilk, monkeypatch):
    ns = runpy.run_path(str(DEATH))["main"].__globals__
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setattr(os, "getuid", lambda: 0, raising=False)
    monkeypatch.setitem(ns, "boot_id", lambda: BOOT)
    cgroup = {"path": "/system.slice/jarvis-platform.service", "xattr": Y}
    monkeypatch.setitem(ns, "read_cgroup", lambda: cgroup["path"])
    monkeypatch.setitem(ns, "cgroup_invocation_id", lambda path: cgroup["xattr"])
    identity = ns["manager_identity"]
    assert identity("jarvis-platform.service", {"INVOCATION_ID": Y}) == (Y, BOOT)
    with pytest.raises(ns["CheckError"], match="differs from the manager record"):
        identity("jarvis-platform.service", {"INVOCATION_ID": Z})       # forged by an env file
    with pytest.raises(ns["CheckError"], match="invalid INVOCATION_ID"):
        identity("jarvis-platform.service", {})
    cgroup["path"] = "/system.slice/jarvis-interlock-probe.service"
    with pytest.raises(ns["CheckError"], match="is not jarvis-platform.service"):
        identity("jarvis-platform.service", {"INVOCATION_ID": Y})
    cgroup["path"] = ("/system.slice/system-jarvis\\x2dhalt\\x2dalert.slice/"
                      "jarvis-halt-alert@jarvis-platform.service.service")
    assert identity(ns["ALERT_UNIT"], {"INVOCATION_ID": Y}) == (Y, BOOT)
    monkeypatch.setattr(os, "getuid", lambda: 1000, raising=False)
    with pytest.raises(ns["CheckError"], match="UID must be 0"):
        identity(ns["ALERT_UNIT"], {"INVOCATION_ID": Y})


def test_environment_file_scan(tmp_path, monkeypatch):
    anchor = tmp_path / "anchor"
    setup_enrollment(tmp_path / "safety/s.db", anchor / "HALT", monkeypatch, protocol=2)
    ns = runpy.run_path(str(DEATH))["main"].__globals__
    check = ns["check_environment_files"]
    # Windows reports 0o666 for every file: emulate the Linux mode bits (exercised below).
    monkeypatch.setitem(ns, "replaceable_mode", lambda mode: False)
    with pytest.raises(ns["CheckError"], match="jarvis.env missing"):
        check()
    # The reviewed templates pass.
    template = (ENGINE / "deploy/env/jarvis.env.template").read_bytes().replace(b"\r\n", b"\n")
    example = (REPO / "deploy/env/jarvis-platform.env.example").read_bytes().replace(b"\r\n", b"\n")
    (anchor / "jarvis.env").write_bytes(template)
    check()
    (anchor / "jarvis-platform.env").write_bytes(example)
    check()
    for line, match in ((b"INVOCATION_ID=" + Y.encode(), "assigns INVOCATION_ID"),
                        (b"export SERVICE_RESULT=success", "assigns SERVICE_RESULT"),
                        (b"MONITOR_UNIT=x", "assigns MONITOR_UNIT"),
                        (b"EXIT_STATUS = 0", "assigns EXIT_STATUS"),
                        (b"JARVIS_CLEAN_EXIT_DIR=/tmp/x", "assigns JARVIS_CLEAN_EXIT_DIR"),
                        (b"LD_PRELOAD=/x.so", "assigns LD_PRELOAD"),
                        (b"PYTHONPATH=/tmp", "assigns PYTHONPATH"),
                        (b'A="x\\', "continues a line"),
                        (b"not an assignment", "is not an assignment"),
                        (b"TRIGGER_UNIT=x", "assigns TRIGGER_UNIT"),
                        (b"LISTEN_FDS=3", "assigns LISTEN_FDS"),
                        (b"NOTIFY_SOCKET=/run/x", "assigns NOTIFY_SOCKET"),
                        (b"JARVIS_CLEAN_EXIT_OTHER=1", "assigns JARVIS_CLEAN_EXIT_OTHER")):
        (anchor / "jarvis-platform.env").write_bytes(example + line + b"\n")
        with pytest.raises(ns["CheckError"], match=match):
            check()
    (anchor / "jarvis-platform.env").write_bytes(example)
    monkeypatch.setitem(ns, "replaceable_mode", lambda mode: True)
    with pytest.raises(ns["CheckError"], match="group/other-writable"):
        check()


# ---------------------------------------------------------------- static (I2-T15, T18)

def test_i2_t15_no_direct_safety_writes_or_flag_removal():
    source = DEATH.read_text(encoding="utf-8")
    for forbidden in ("/srv/jarvis/data", "_trip_database", "_trip_witness", "quarantine",
                      "setuid(", "setgid(", "setgroups(", "KillSwitch", "os.remove", "shutil",
                      "os.unlink", "rmdir", "maintenance[\"safety\"]", "F1", "F4"):
        assert forbidden not in source, forbidden
    tree = ast.parse(source)
    unlinks = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
               and isinstance(node.func, ast.Attribute) and node.func.attr == "unlink"]
    # Exactly one unlink: the accepted claimed marker, after the CLEAN receipt is durable.
    assert len(unlinks) == 1 and ast.unparse(unlinks[0]) == "directory.unlink(claim)"
    replaces = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute) and node.func.attr in ("replace", "rename")]
    assert [ast.unparse(node.func) for node in replaces] == ["os.rename"]   # the marker claim
    # Flags are written only through the maintenance helper's create-or-verify assert_flag.
    assert "assert_flag(flag, fields)" in source


def test_shared_marker_constants_agree():
    ns = runpy.run_path(str(DEATH))["main"].__globals__
    assert ns["MARKER_FIELDS"] == interlock_marker.MARKER_FIELDS
    assert ns["MARKER_VERSION"] == interlock_marker.MARKER_VERSION
    assert ns["MARKER_DIR"].as_posix() == interlock_marker.MARKER_DIR
    assert ns["MARKER"] == interlock_marker.MARKER and ns["UNIT"] == interlock_marker.UNIT
    assert ns["MARKER_ENV"] == interlock_marker.MARKER_DIR_ENV
    assert ns["expected_marker"](Y, BOOT) == interlock_marker.marker_bytes(Y, BOOT)


def test_trip_child_imports_are_the_declared_closure():
    ns = runpy.run_path(str(DEATH))["main"].__globals__
    child = ast.parse(ns["TRIP_CHILD"])
    declared = next(node.value for node in ast.walk(child) if isinstance(node, ast.Assign)
                    and getattr(node.targets[0], "id", None) == "MODULES")
    assert ast.literal_eval(declared) == ns["CORE_MODULES"]
    loaded = set(ns["CORE_MODULES"])
    order = list(ns["CORE_MODULES"])
    for name in ns["CORE_MODULES"]:
        tree = ast.parse((ENGINE / "core" / f"{name}.py").read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            targets = []
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("core"):
                targets = [node.module.split(".")[1]] if "." in node.module else [
                    alias.name for alias in node.names]
            elif isinstance(node, ast.Import):
                targets = [alias.name.split(".")[1] for alias in node.names
                           if alias.name.startswith("core.")]
            for target in targets:
                assert target in loaded, f"core/{name}.py imports core.{target}"
                assert order.index(target) < order.index(name), (name, target)
    assert "bytecode" in ns["TRIP_CHILD"] or "compile(" in ns["TRIP_CHILD"]
    assert "sys.path" not in ns["TRIP_CHILD"]


def test_i2_t18_dropin_exact_lines_and_order():
    raw = DROPIN.read_bytes()
    assert b"\r" not in raw and raw.endswith(b"\n")
    directives = [line for line in raw.decode("ascii").splitlines()
                  if line and not line.startswith("#")]
    assert directives == [
        "[Unit]",
        "OnFailure=jarvis-halt-alert@%n.service",
        "After=jarvis-state-writer.service",
        "[Service]",
        "Restart=no",
        "Environment=JARVIS_CLEAN_EXIT_DIR=/var/lib/jarvis-interlock-v2/clean-exit",   # Council r6
        "ReadWritePaths=/var/lib/jarvis-interlock-v2",                                 # Council r6
        "ExecStartPre=+/usr/local/libexec/jarvis-restart-block-check",
        "ExecStartPre=+/usr/local/libexec/jarvis-death-check",
        "ExecStopPost=+/usr/local/libexec/jarvis-death-check --post-stop",
    ]
    text = raw.decode("ascii")
    assert "The cp0708 layout-v2 restart interlock guards jarvis-platform.service only." in text
    assert not [line for line in directives if line.startswith(("RestartPreventExitStatus", "Wants",
                                                                 "Requires", "EnvironmentFile"))]


ALERT_SERVICE_SECTION = [
    # COUNCIL-b6r1-interlock-v2-r2 Condition 1, verbatim.
    "[Service]",
    "Type=oneshot",
    "ExecStart=/usr/local/libexec/jarvis-death-check --alert",
    "TimeoutStartSec=240s",
    "WorkingDirectory=/",
    "UMask=0077",
    "NoNewPrivileges=yes",
    "RestrictAddressFamilies=AF_UNIX",
    "ProtectHome=yes",
    "PrivateTmp=yes",
    "PrivateDevices=yes",
    "ProtectKernelTunables=yes",
    "ProtectKernelModules=yes",
    "ProtectControlGroups=yes",
    "LockPersonality=yes",
    "RestrictSUIDSGID=yes",
]


def test_alert_unit_confinement_and_no_writer_dependency():
    raw = ALERT_UNIT_FILE.read_bytes()
    assert b"\r" not in raw
    directives = [line for line in raw.decode("ascii").splitlines()
                  if line and not line.startswith("#")]
    assert directives == ["[Unit]", "Description=JARVIS restart interlock incident handler for %I",
                          *ALERT_SERVICE_SECTION]
    # r2 Condition 1 / B1: ProtectSystem and ReadWritePaths create mount boundaries that the
    # protected /etc/jarvis (same-as-root) and record-directory pins reject.
    assert not [line for line in directives if line.split("=")[0] in (
        "ProtectSystem", "ReadWritePaths", "ReadOnlyPaths", "InaccessiblePaths", "BindPaths",
        "BindReadOnlyPaths", "TemporaryFileSystem", "RootDirectory", "RootImage",
        "Wants", "Requires", "BindsTo", "Requisite", "After", "Environment", "EnvironmentFile",
        "User", "Group", "DynamicUser", "AmbientCapabilities")]
    timeout = next(int(line.split("=")[1].rstrip("s")) for line in directives
                   if line.startswith("TimeoutStartSec="))
    ns = runpy.run_path(str(DEATH))["main"].__globals__
    budget = (ns["TRIP_TIMEOUT"] * 2 + ns["MANAGER_TIMEOUT"] + ns["LOCK_TIMEOUT"] * 2
              + ns["ALERT_ATTEMPTS"] * ns["ALERT_TIMEOUT"]
              + (ns["ALERT_ATTEMPTS"] - 1) * ns["ALERT_SPACING"])
    assert timeout > budget


def test_dropin_stop_ordering_section_is_the_ruled_text():
    raw = DROPIN.read_text(encoding="ascii")
    unit = raw[raw.index("[Unit]"):raw.index("[Service]")].strip().splitlines()
    assert unit == ["[Unit]", "OnFailure=jarvis-halt-alert@%n.service",
                    "After=jarvis-state-writer.service"]
    assert "A multi-unit `systemctl stop` call supplies no transaction guarantee" in raw


SYSTEMCTL_SHOW = (
    "InvocationID={inv}\n"
    "ExecStartPreEx={{ path=/bin/sh ; argv[]=/bin/sh -c if test -f /etc/jarvis/HALT; then echo "
    "\"JARVIS-HALT-REFUSAL: /etc/jarvis/HALT present\" >&2; exit 3; fi ; flags= ; "
    "start_time=[Sat 2026-12-12 10:00:00 UTC] ; stop_time=[Sat 2026-12-12 10:00:00 UTC] ; "
    "pid=101 ; code=exited ; status=0/SUCCESS }}\n"
    "ExecStartPreEx={{ path=/usr/local/libexec/jarvis-restart-block-check ; "
    "argv[]=/usr/local/libexec/jarvis-restart-block-check ; flags=privileged ; "
    "start_time=[Sat 2026-12-12 10:00:00 UTC] ; stop_time=[Sat 2026-12-12 10:00:00 UTC] ; "
    "pid=102 ; code=exited ; status=4 }}\n"
    "ExecStartPreEx={{ path=/usr/local/libexec/jarvis-death-check ; "
    "argv[]=/usr/local/libexec/jarvis-death-check ; flags=privileged ; start_time=[n/a] ; "
    "stop_time=[n/a] ; pid=0 ; code=(null) ; status=0/0 }}\n")


@pytest.mark.parametrize("case", ["ok", "other-invocation", "no-invocation", "missing-command",
                                  "extra-command", "unprivileged", "rc", "timeout", "non-ascii"])
def test_precommand_evidence_parses_the_manager_record(monkeypatch, case):
    ns = runpy.run_path(str(DEATH))["main"].__globals__
    text = SYSTEMCTL_SHOW.format(inv=Y)
    rc, timed_out = 0, False
    if case == "other-invocation":
        text = SYSTEMCTL_SHOW.format(inv=Z)
    if case == "no-invocation":
        text = text.split("\n", 1)[1]
    if case == "missing-command":
        text = text.rsplit("ExecStartPreEx=", 1)[0]
    if case == "extra-command":
        text += text.splitlines()[-1] + "\n"
    if case == "unprivileged":
        text = text.replace("flags=privileged", "flags=", 1)
    if case == "rc":
        rc = 1
    if case == "timeout":
        timed_out = True
    raw = text.encode("ascii") if case != "non-ascii" else text.encode("ascii") + b"\xff"
    calls = []

    def run_bounded(argv, **kwargs):
        calls.append((argv, kwargs))
        return ns["Completed"](rc, raw, b"", timed_out, False)

    monkeypatch.setitem(ns, "run_bounded", run_bounded)
    if case != "ok":
        with pytest.raises(ns["InsufficientEvidence"]):
            ns["precommand_evidence"](Y)
        return
    commands = ns["precommand_evidence"](Y)
    assert [(c["path"], c["ran"], c["code"], c["status"]) for c in commands] == [
        ("/bin/sh", True, "exited", 0),
        ("/usr/local/libexec/jarvis-restart-block-check", True, "exited", 4),
        ("/usr/local/libexec/jarvis-death-check", False, "(null)", 0)]
    assert ns["classify_precommands"](commands).refusal == ("RESTART_BLOCK", "restart-block-check", 4)
    (argv, kwargs), = calls
    assert argv == ["/usr/bin/systemctl", "show", "--property=InvocationID",
                    "--property=ExecStartPreEx", "--", "jarvis-platform.service"]
    assert kwargs["env"] == {"PATH": "/usr/bin:/bin"} and kwargs["timeout"] == 15.0


def test_unit_of_record_is_unchanged_and_keeps_halt_first():
    unit = (REPO / "deploy/systemd/jarvis-platform.service").read_text(encoding="utf-8")
    pre = [line for line in unit.splitlines() if line.startswith("ExecStartPre=")]
    assert len(pre) == 1 and "JARVIS-HALT-REFUSAL" in pre[0] and "exit 3" in pre[0]
    assert "User=jarvis" in unit


# Council COUNCIL-b6r1-interlock-v2-r6 section 1: the exact five merged write paths.
R6_BASE_WRITE_PATHS = ("/srv/jarvis/app/workspace", "/srv/jarvis/data", "/srv/jarvis/backups",
                       "/srv/jarvis-repos")
R6_INTERLOCK_WRITE_PATH = "/var/lib/jarvis-interlock-v2"


def test_r6_unit_of_record_and_dropin_write_paths():
    unit = (REPO / "deploy/systemd/jarvis-platform.service").read_bytes()
    assert b"\r" not in unit
    lines = unit.decode("utf-8").splitlines()
    assert [line for line in lines if line.startswith("ReadWritePaths=")] == [
        "ReadWritePaths=/srv/jarvis/app/workspace /srv/jarvis/data /srv/jarvis/backups "
        "/srv/jarvis-repos"]
    assert "# /var/lib/jarvis-interlock (cp0708 record dir, Decision 34/W8) must exist." not in lines
    assert "jarvis-interlock" not in unit.decode("utf-8")       # no interlock exception in the base
    dropin = DROPIN.read_text(encoding="ascii").splitlines()
    rw = [line for line in dropin if line.startswith("ReadWritePaths=")]
    env = [line for line in dropin if line.startswith("Environment")]
    assert rw == [f"ReadWritePaths={R6_INTERLOCK_WRITE_PATH}"]
    assert env == ["Environment=JARVIS_CLEAN_EXIT_DIR=/var/lib/jarvis-interlock-v2/clean-exit"]
    merged = [path for line in lines + dropin if line.startswith("ReadWritePaths=")
              for path in line.split("=", 1)[1].split()]
    assert sorted(merged) == sorted(R6_BASE_WRITE_PATHS + (R6_INTERLOCK_WRITE_PATH,))
    for forbidden in ("/var/lib/jarvis-interlock", "/var/lib/jarvis-clean-exit",
                      "/var/lib/jarvis-interlock-v2/records", "/var/lib/jarvis-interlock-v2/clean-exit"):
        assert forbidden not in merged
    for key in ("ReadOnlyPaths", "InaccessiblePaths", "BindPaths", "BindReadOnlyPaths",
                "TemporaryFileSystem"):
        assert not [line for line in lines + dropin if line.startswith(key + "=")], key
    service = [line for line in lines if not line.startswith("#")]
    for setting in ("ProtectSystem=strict", "PrivateTmp=true", "ProtectHome=true",
                    "PrivateDevices=true"):
        assert setting in service, setting


def test_r6_helper_layout_constants():
    ns = runpy.run_path(str(DEATH))["main"].__globals__
    assert ns["ILROOT"].as_posix() == "/var/lib/jarvis-interlock-v2"
    assert ns["ILROOT_POLICY"] == (0, 0, 0o755)
    assert ns["RECORD_DIR"].as_posix() == "/var/lib/jarvis-interlock-v2/records"
    assert ns["MARKER_DIR"].as_posix() == "/var/lib/jarvis-interlock-v2/clean-exit"
    assert sorted(ns["ILROOT_CHILDREN"]) == ["clean-exit", "records"]
    assert "MARKER_PARENT" not in ns
    # Schema versions are unchanged by r6.
    assert (ns["RECORD_VERSION"], ns["MARKER_VERSION"], ns["INCIDENT_VERSION"]) == (2, 2, 1)
    source = DEATH.read_text(encoding="utf-8")
    assert "/var/lib/jarvis-clean-exit" not in source and '"/var/lib/jarvis-interlock"' not in source
    # Both children are opened relative to the pinned shared parent, never by a path walk.
    assert "binding.pin_directory(ILROOT, mount_policy=policy)" in source
    assert "open_child(parent, RECORD_DIRNAME, 0, 0)" in source
    assert "open_child(parent, MARKER_DIRNAME, reader.uid, reader.gid)" in source
    # The anchor (flags, env files, transport check, delivery) and the shared parent only.
    assert source.count("binding.pin_directory(") == 5
    assert source.count("binding.pin_directory(binding.ANCHOR)") == 4


def test_r6_marker_dir_requires_the_shared_parent_pin():
    ns = runpy.run_path(str(DEATH))["main"].__globals__

    class Unpinned:
        mount, fd = "1", None

    reader = ns["Reader"](1001, 1001, "jarvis")
    with pytest.raises(binding.BindingError, match="not pinned under the interlock directory"):
        with ns["open_marker_dir"](None, reader, Unpinned()):
            pass


@pytest.mark.parametrize("environ, match", [
    ({"JARVIS_CLEAN_EXIT_DIR": "/var/lib/jarvis-clean-exit"}, "not the reviewed marker directory"),
    ({"JARVIS_CLEAN_EXIT_DIR": "/var/lib/jarvis-interlock-v2/clean-exit/"},
     "not the reviewed marker directory"),
    ({"JARVIS_CLEAN_EXIT_DIR": "/var/lib/jarvis-interlock-v2"}, "not the reviewed marker directory"),
    ({"JARVIS_CLEAN_EXIT_DIR": "/var/lib/jarvis-interlock-v2/clean-exit",
      "JARVIS_CLEAN_EXIT_DIRECTORY": "/tmp/x"}, "marker setting alias JARVIS_CLEAN_EXIT_DIRECTORY"),
    ({"JARVIS_CLEAN_EXIT": "/tmp/x"}, "marker setting alias JARVIS_CLEAN_EXIT"),
])
def test_r6_helper_marker_setting_exact(environ, match):
    ns = runpy.run_path(str(DEATH))["main"].__globals__
    ns["MARKER_DIR"] = PurePosixPath(ns["MARKER_DIR"].as_posix())   # str() as on Linux
    with pytest.raises(ns["CheckError"], match=match):
        ns["check_process_environment"](environ, marker=True)
    ns["check_process_environment"]({"JARVIS_CLEAN_EXIT_DIR": "/var/lib/jarvis-interlock-v2/clean-exit"},
                                    marker=True)
    if "JARVIS_CLEAN_EXIT_DIR" not in environ or len(environ) > 1:
        with pytest.raises(ns["CheckError"], match="alias"):
            ns["check_process_environment"](environ, marker=False)


def test_r6_helper_refuses_competing_marker_assignments(monkeypatch):
    ns = runpy.run_path(str(DEATH))["main"].__globals__
    ns["MARKER_DIR"] = PurePosixPath(ns["MARKER_DIR"].as_posix())   # str() as on Linux
    value = "/var/lib/jarvis-interlock-v2/clean-exit"
    counts = {"n": 2}
    monkeypatch.setitem(ns, "raw_assignments", lambda name: counts["n"])
    for name in list(os.environ):
        if ns["injected"](name) or name.startswith("JARVIS_CLEAN_EXIT"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("JARVIS_CLEAN_EXIT_DIR", value)
    with pytest.raises(ns["CheckError"], match="competing JARVIS_CLEAN_EXIT_DIR assignments"):
        ns["check_process_environment"](os.environ, marker=True)
    counts["n"] = 1
    ns["check_process_environment"](os.environ, marker=True)
    ns["check_process_environment"]({"JARVIS_CLEAN_EXIT_DIR": value}, marker=True)   # a mapping: no /proc


def test_helper_modes_and_shebangs():
    for path in (DEATH, RBC):
        raw = path.read_bytes()
        assert raw.startswith(b"#!/usr/bin/python3 -I\n") and b"\r" not in raw


# ---------------------------------------------------------------- marker module (I2-T16, W part)

def test_i2_t16_marker_required(monkeypatch):
    assert interlock_marker.marker_required({}) is False
    assert interlock_marker.marker_required(
        {"JARVIS_CLEAN_EXIT_DIR": "/var/lib/jarvis-interlock-v2/clean-exit"})
    for value in ("", "/var/lib/jarvis-interlock-v2/clean-exit/", "/tmp/x", "/var/lib/jarvis-interlock",
                  "/var/lib/jarvis-interlock-v2", "/var/lib/jarvis-interlock-v2/records",
                  "/var/lib/jarvis-interlock-v2//clean-exit"):
        with pytest.raises(interlock_marker.MarkerError):
            interlock_marker.marker_required({"JARVIS_CLEAN_EXIT_DIR": value})
    # Council r6: the legacy value is refused by name.
    with pytest.raises(interlock_marker.MarkerError, match="legacy marker directory"):
        interlock_marker.marker_required({"JARVIS_CLEAN_EXIT_DIR": "/var/lib/jarvis-clean-exit"})
    # Aliases refuse, also when the sole setting is unset (no silent "no interlock").
    for environ in ({"JARVIS_CLEAN_EXIT_PATH": "/var/lib/jarvis-interlock-v2/clean-exit"},
                    {"JARVIS_CLEAN_EXIT_DIR": "/var/lib/jarvis-interlock-v2/clean-exit",
                     "JARVIS_CLEAN_EXIT_DIR_OVERRIDE": "x"}):
        with pytest.raises(interlock_marker.MarkerError, match="not a marker setting"):
            interlock_marker.marker_required(environ)


def test_r6_marker_required_refuses_competing_assignments(tmp_path, monkeypatch):
    value = b"/var/lib/jarvis-interlock-v2/clean-exit"
    environ = tmp_path / "environ"
    for name in list(os.environ):
        if name.startswith("JARVIS_CLEAN_EXIT"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("JARVIS_CLEAN_EXIT_DIR", value.decode())
    real = interlock_marker._raw_assignments
    monkeypatch.setattr(interlock_marker, "_raw_assignments",
                        lambda name, path=None: real(name, str(environ)))
    environ.write_bytes(b"A=1\0JARVIS_CLEAN_EXIT_DIR=" + value + b"\0JARVIS_CLEAN_EXIT_DIR=/tmp/x\0")
    with pytest.raises(interlock_marker.MarkerError, match="competing"):
        interlock_marker.marker_required()
    environ.write_bytes(b"A=1\0JARVIS_CLEAN_EXIT_DIR=" + value + b"\0")
    assert interlock_marker.marker_required() is True
    # An explicit mapping is checked as given.
    environ.write_bytes(b"JARVIS_CLEAN_EXIT_DIR=a\0JARVIS_CLEAN_EXIT_DIR=b\0")
    assert interlock_marker.marker_required({"JARVIS_CLEAN_EXIT_DIR": value.decode()}) is True


def test_marker_bytes_and_validation():
    assert interlock_marker.marker_bytes(Y, BOOT) == (
        b'{"marker_version":2,"unit":"jarvis-platform.service","invocation_id":"' + Y.encode()
        + b'","boot_id":"' + BOOT.encode() + b'","halt_observed":false}\n')
    for invocation, boot in ((Y.upper(), BOOT), ("a" * 31, BOOT), (Y, BOOT.upper()), (Y, "x"),
                             (None, BOOT)):
        with pytest.raises(interlock_marker.MarkerError):
            interlock_marker.marker_bytes(invocation, boot)


def test_marker_writer_refuses_without_the_setting(tmp_path):
    with pytest.raises(interlock_marker.MarkerError, match="unset"):
        interlock_marker.write_clean_exit_marker(environ={"INVOCATION_ID": Y})


def test_marker_module_is_not_safety_code():
    source = (ENGINE / "core" / "interlock_marker.py").read_text(encoding="utf-8")
    assert "core.safety " not in source and "import safety\n" not in source
    assert "KillSwitch" not in source and "SafetyReader" not in source
    assert "/etc/jarvis" not in source and "/srv/jarvis" not in source
    assert "os.replace" not in source and "os.rename" not in source   # never replaces an entry


def test_readme_names_the_guarded_unit_only():
    text = (CP0708 / "README.md").read_text(encoding="utf-8")
    assert "The cp0708 layout-v2 restart interlock guards `jarvis-platform.service` only." in text
    assert "`jarvis-daemon.service` is retired as an interlock target" in text
    assert "Layout v2 incompatibility" not in text
