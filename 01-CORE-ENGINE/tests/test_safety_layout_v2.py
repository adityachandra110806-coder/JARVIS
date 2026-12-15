"""CONTRACT-B6-R1 WP-A: versioned B6 layout (manifest protocol 2, reader role).

Tests A-T1..A-T12 and A-T14 of contract r2 (A-T13 is the unchanged existing
suite) plus the Council CQ-1 approval conditions for STORE_MODE_V2 = 0o1771:
the reader path never opens the store; a reader stats DB, witness and live
sidecars while listing and reads fail; the writer pin succeeds; ScopeGuard
passes unweakened. OS legend as in the contract: W = every platform (emulated
Linux file policy), L = Linux, LR = Linux as root (skipped elsewhere, with a
reason).
"""

import hashlib
import inspect
import json
import os
import shutil
import subprocess
import sys
import threading
import types
import uuid
from pathlib import Path

import pytest

from core import safety, safety_binding as binding
from tests import _cp0708_service_worker as worker
from tests._cp0708_service_worker import INSTALLATION_ID, TestDirectory, setup_enrollment

ENGINE = Path(__file__).resolve().parents[1]
HELPER = ENGINE / "deploy/cp0708/jarvis-safety-maintenance"
HELPER_SHA256 = "c44a39ce63e60aa58ab564cbc1e1a49a7d50154730909457e2b9eadf1f784552"
READER = 1001

linux_only = pytest.mark.skipif(sys.platform != "linux", reason="Linux-only: real identity/kernel behaviour")
linux_root_only = pytest.mark.skipif(
    sys.platform != "linux" or not hasattr(os, "geteuid") or os.geteuid() != 0,
    reason="Linux root only (VM clone / CI-root): real root-owned trees and setresuid",
)


def _manifest_path():
    return binding.ANCHOR / binding.MANIFEST


def _record():
    return json.loads(_manifest_path().read_bytes())


def _write(record):
    _manifest_path().write_bytes(binding.canonical(record))


@pytest.fixture
def v1(tmp_path, monkeypatch):
    return setup_enrollment(tmp_path / "data/s.db", tmp_path / "anchor/HALT", monkeypatch)


@pytest.fixture
def v2(tmp_path, monkeypatch):
    return setup_enrollment(tmp_path / "data/s.db", tmp_path / "anchor/HALT", monkeypatch,
                            protocol=2, reader_uid=READER)


# --- A-T1 / A-T2: parsing -------------------------------------------------------------

def test_a_t1_protocol_1_manifest_parses_exactly_as_before(v1):
    db, halt = v1
    raw = _manifest_path().read_bytes()
    assert list(json.loads(raw)) == list(binding.MANIFEST_FIELDS)
    current = binding.load_binding()
    # The nine positional fields of the pre-WP-A SafetyBinding, plus the two
    # trailing defaults a protocol-1 manifest must produce.
    legacy = binding.SafetyBinding(binding.ANCHOR / binding.MANIFEST, db, Path(f"{db}.witness"), halt,
                                   INSTALLATION_ID, 1000, 1000, hashlib.sha256(raw).hexdigest(),
                                   binding.SELF_BIND)
    assert current == legacy
    assert current.protocol == 1 and type(current.protocol) is int
    assert current.reader_uid is None


def test_a_t2_protocol_2_manifest_parses(v2):
    db, halt = v2
    raw = _manifest_path().read_bytes()
    assert list(json.loads(raw)) == list(binding.MANIFEST_FIELDS_V2)
    assert binding.MANIFEST_FIELDS_V2 == (
        "protocol_version", "installation_id", "db", "witness", "halt",
        "daemon_uid", "store_gid", "reader_uid", "mount_policy")
    current = binding.load_binding()
    assert (current.protocol, current.reader_uid) == (2, READER)
    assert (current.db, current.witness, current.halt) == (db, Path(f"{db}.witness"), halt)
    assert (current.uid, current.gid, current.installation_id) == (1000, 1000, INSTALLATION_ID)
    assert current.digest == hashlib.sha256(raw).hexdigest()
    assert current.mount_policy == binding.SELF_BIND


def test_manifest_field_tables_are_read_only():
    assert binding.MANIFEST_FIELDS_BY_PROTOCOL[1] is binding.MANIFEST_FIELDS
    assert binding.MANIFEST_FIELDS_BY_PROTOCOL[2] is binding.MANIFEST_FIELDS_V2
    for table in (binding.MANIFEST_FIELDS_BY_PROTOCOL, binding.STORE_MODE):
        with pytest.raises(TypeError):
            table[3] = None
    assert set(binding.MANIFEST_FIELDS_BY_PROTOCOL) == set(binding.STORE_MODE) == {1, 2}


# --- A-T3 / A-T4: refusals -------------------------------------------------------------

def _drop(record, key):
    return {k: v for k, v in record.items() if k != key}


def _reorder(record):
    moved = _drop(record, "reader_uid")
    moved["reader_uid"] = record["reader_uid"]  # canonical bytes, but not the V2 order
    return moved


@pytest.mark.parametrize("mutate", [
    pytest.param(lambda r: _drop(r, "reader_uid"), id="missing-reader_uid"),
    pytest.param(lambda r: {**r, "reader_uid": r["daemon_uid"]}, id="reader-equals-daemon"),
    pytest.param(lambda r: {**r, "reader_uid": 0}, id="reader-0"),
    pytest.param(lambda r: {**r, "reader_uid": -1}, id="reader-negative"),
    pytest.param(lambda r: {**r, "reader_uid": True}, id="reader-bool"),
    pytest.param(lambda r: {**r, "reader_uid": "1001"}, id="reader-str"),
    pytest.param(lambda r: {**r, "reader_uid": None}, id="reader-null"),
    pytest.param(lambda r: {**r, "reader_uid": 1001.0}, id="reader-float"),
    pytest.param(lambda r: {**r, "extra": 1}, id="extra-field"),
    pytest.param(_reorder, id="field-order-changed"),
    pytest.param(lambda r: {**r, "protocol_version": 3}, id="protocol-3"),
    pytest.param(lambda r: {**r, "protocol_version": "2"}, id="protocol-str"),
    pytest.param(lambda r: {**r, "protocol_version": True}, id="protocol-bool"),
    pytest.param(lambda r: {**r, "protocol_version": 1}, id="protocol-1-with-v2-fields"),
    pytest.param(lambda r: {**r, "protocol_version": 2.0}, id="protocol-float"),
    pytest.param(lambda r: _drop(r, "protocol_version"), id="protocol-missing"),
    pytest.param(lambda r: {**r, "daemon_uid": 0}, id="daemon-0"),
    pytest.param(lambda r: {**r, "witness": r["db"] + ".other"}, id="witness-path"),
])
def test_a_t3_protocol_2_refusals(v2, mutate):
    _write(mutate(_record()))
    with pytest.raises(binding.BindingError):
        binding.load_binding()


def test_a_t3_noncanonical_bytes_refused(v2):
    raw = _manifest_path().read_bytes()
    _manifest_path().write_bytes(raw.replace(b",", b", ", 1))
    with pytest.raises(binding.BindingError, match="noncanonical record"):
        binding.load_binding()


@pytest.mark.parametrize("position", ["before-mount-policy", "last"])
def test_a_t4_protocol_1_manifest_carrying_reader_uid(v1, position):
    record = _record()
    if position == "last":
        record["reader_uid"] = READER
    else:
        record = dict(zip(binding.MANIFEST_FIELDS_V2,
                          (*[record[k] for k in binding.MANIFEST_FIELDS[:-1]], READER,
                           record["mount_policy"])))
    _write(record)
    with pytest.raises(binding.BindingError):
        binding.load_binding()


# --- A-T5: store mode selection ---------------------------------------------------------

def test_a_t5_store_mode_selection():
    assert binding.STORE_MODE[1] == 0o1770
    assert binding.STORE_MODE[2] == binding.STORE_MODE_V2 == 0o1771  # CQ-1: contract choice
    assert binding.store_mode_for(1) == 0o1770
    assert binding.store_mode_for(2) == 0o1771
    for bad in (0, 3, True, "2", 2.0, None):
        with pytest.raises(binding.BindingError, match="unknown safety layout protocol"):
            binding.store_mode_for(bad)
    # Protocol-1 callers that pass no store_mode keep 0o1770.
    assert inspect.signature(binding.pin_directory).parameters["store_mode"].default == 0o1770


@pytest.mark.parametrize("mode", [0o1775, 0o777, 0o1777, 0o771, 0o770, 0o1700, True, "0o1771", 1771])
def test_a_t5_pin_directory_refuses_unknown_store_mode(mode):
    with pytest.raises(binding.BindingError, match="unknown safety store mode"):
        with binding.pin_directory(Path("/srv/jarvis/safety"), writable_group=1, store_mode=mode):
            pass


def _recorded_store_pins(monkeypatch, current):
    seen = []

    def recording_pin(path, **policy):
        seen.append((path, policy))
        raise binding.BindingError("recorded")

    monkeypatch.setattr(binding, "pin_directory", recording_pin)
    with pytest.raises(binding.BindingError, match="recorded"):
        with current.store():
            pass
    return seen


def test_a_t14_store_passes_the_protocol_store_mode(monkeypatch):
    common = (*(Path("/x"),) * 4, "0" * 32, 1, 2, "d", binding.SELF_BIND)
    v1_binding = binding.SafetyBinding(*common)
    v2_binding = binding.SafetyBinding(*common, 2, 7)
    assert _recorded_store_pins(monkeypatch, v1_binding) == [
        (Path("/"), {"writable_group": 2, "mount_policy": binding.SELF_BIND})]
    assert _recorded_store_pins(monkeypatch, v2_binding) == [
        (Path("/"), {"writable_group": 2, "mount_policy": binding.SELF_BIND, "store_mode": 0o1771})]
    for bad in (3, True, 0):
        with pytest.raises(binding.BindingError, match="unknown safety layout protocol"):
            binding.SafetyBinding(*common, bad, 7).store()


def _emulated_root_walk(monkeypatch, store, gid):
    """Real pin_directory walk; only ownership, mount identity and ACLs are emulated."""
    real_fstat = os.fstat

    class RootOwned:
        def __init__(self, result):
            self._result = result
            self.st_uid = 0
            self.st_gid = gid if (result.st_dev, result.st_ino) == store else result.st_gid
            self.st_mode = result.st_mode if (result.st_dev, result.st_ino) == store \
                else result.st_mode & ~0o022

        def __getattr__(self, name):
            return getattr(self._result, name)

    monkeypatch.setattr(binding.os, "fstat", lambda fd: RootOwned(real_fstat(fd)))
    monkeypatch.setattr(binding, "writable", lambda path: False)
    monkeypatch.setattr(binding, "mount_id", lambda fd: "1")
    monkeypatch.setattr(binding, "refuse_posix_acl", lambda fd, label: None)


_MODE_MATRIX = [
    (0o1771, 0o1771, True), (0o1771, 0o1770, False), (0o1770, 0o1770, True), (0o1770, 0o1771, False),
    (0o1775, 0o1771, False), (0o1777, 0o1771, False), (0o771, 0o1771, False),
    (0o1775, 0o1770, False), (0o1777, 0o1770, False), (0o771, 0o1770, False),
]


@linux_only
@pytest.mark.parametrize(("on_disk", "requested", "accepted"), _MODE_MATRIX)
def test_a_t5_real_walk_store_mode_emulated_owner(tmp_path, monkeypatch, on_disk, requested, accepted):
    store = tmp_path / "safety"
    store.mkdir()
    os.chmod(store, on_disk)
    info = os.stat(store)
    _emulated_root_walk(monkeypatch, (info.st_dev, info.st_ino), 4242)
    pin = binding.pin_directory(store, writable_group=4242, store_mode=requested)
    if accepted:
        with pin as directory:
            assert directory.path == store
    else:
        with pytest.raises(binding.BindingError, match="expected root-owned sticky safety store"):
            with pin:
                pass


@pytest.fixture
def root_tree():
    """A root-owned 0755 directory directly under / (same mount as /)."""
    top = Path("/") / f"jarvis-wpa-test-{uuid.uuid4().hex}"
    os.mkdir(top, 0o755)
    try:
        os.chown(top, 0, 0)
        os.chmod(top, 0o755)
        yield top
    finally:
        shutil.rmtree(top)


@linux_root_only
@pytest.mark.parametrize(("on_disk", "requested", "accepted"), _MODE_MATRIX)
def test_a_t5_real_pin_directory_on_root_tree(root_tree, on_disk, requested, accepted):
    store = root_tree / "safety"
    os.mkdir(store)
    os.chown(store, 0, 4242)
    os.chmod(store, on_disk)
    pin = binding.pin_directory(store, writable_group=4242, store_mode=requested)
    if accepted:
        with pin:
            pass
    else:
        with pytest.raises(binding.BindingError, match="expected root-owned sticky safety store"):
            with pin:
                pass


# --- A-T6: require_reader ---------------------------------------------------------------

def _reader_binding(protocol=2, reader_uid=READER, gid=2000):
    return binding.SafetyBinding(*(Path("/x"),) * 4, "0" * 32, 1500, gid, "d", binding.SELF_BIND,
                                 protocol, reader_uid)


@pytest.fixture
def reader_seams(tmp_path, monkeypatch):
    """Seams for getresuid/getresgid/getgroups and the capability status file."""
    state = {"resuid": (READER,) * 3, "resgid": (READER,) * 3, "groups": [READER, 3000],
             "status": "Name:\tx\nCapInh:\t0\nCapPrm:\t0\nCapEff:\t0\nCapBnd:\t1ff\nCapAmb:\t0\n"}
    status = tmp_path / "status"
    monkeypatch.setattr(binding, "sys", types.SimpleNamespace(platform="linux"))
    monkeypatch.setattr(binding.os, "getresuid", lambda: state["resuid"], raising=False)
    monkeypatch.setattr(binding.os, "getresgid", lambda: state["resgid"], raising=False)
    monkeypatch.setattr(binding.os, "getgroups", lambda: list(state["groups"]), raising=False)

    def status_path():
        status.write_text(state["status"], encoding="ascii")
        return str(status)

    monkeypatch.setattr(binding, "_proc_self_status", status_path)
    return state


def test_a_t6_require_reader_accepts_exact_reader(reader_seams):
    _reader_binding().require_reader()


@pytest.mark.parametrize(("change", "message"), [
    ({"groups": [READER, 2000]}, "reader holds the safety store group"),
    ({"resgid": (READER, 2000, READER)}, "reader holds the safety store group"),
    ({"resgid": (2000,) * 3}, "reader holds the safety store group"),
    ({"resuid": (READER, READER, 0)}, "runtime UID differs from the manifest reader"),
    ({"resuid": (1500,) * 3}, "runtime UID differs from the manifest reader"),
    ({"status": "CapPrm:\t0\nCapEff:\t20\nCapAmb:\t0\n"}, "reader has Linux capabilities"),
    ({"status": "CapPrm:\t1\nCapEff:\t0\nCapAmb:\t0\n"}, "reader has Linux capabilities"),
    ({"status": "CapPrm:\t0\nCapEff:\t0\nCapAmb:\t4\n"}, "reader has Linux capabilities"),
    ({"status": "CapPrm:\t0\nCapEff:\t0\n"}, "reader capabilities could not be verified"),
])
def test_a_t6_require_reader_refusals(reader_seams, change, message):
    reader_seams.update(change)
    with pytest.raises(binding.BindingError, match=message):
        _reader_binding().require_reader()


@pytest.mark.parametrize(("protocol", "reader_uid"), [(1, None), (1, READER), (2, None), (True, READER), (3, READER)])
def test_a_t6_require_reader_requires_protocol_2(reader_seams, protocol, reader_uid):
    with pytest.raises(binding.BindingError, match="reader role requires protocol 2"):
        _reader_binding(protocol, reader_uid).require_reader()


def test_a_t6_require_reader_is_linux_only(monkeypatch):
    monkeypatch.setattr(binding, "sys", types.SimpleNamespace(platform="win32"))
    with pytest.raises(binding.BindingError, match="Linux reader identity checks unavailable"):
        _reader_binding().require_reader()


@linux_only
def test_a_t6_require_reader_real_process():
    uid = os.getuid()
    gid = max([*os.getgroups(), *os.getresgid()]) + 1
    current = _reader_binding(reader_uid=uid, gid=gid) if uid > 0 else None
    if current is None:
        pytest.skip("running as root: reader_uid must be > 0")
    current.require_reader()  # unprivileged, uncapable test process
    with pytest.raises(binding.BindingError, match="reader holds the safety store group"):
        _reader_binding(reader_uid=uid, gid=os.getgroups()[0] if os.getgroups() else os.getgid()).require_reader()


# --- A-T7: manifest builder --------------------------------------------------------------

def test_a_t7_manifest_bytes_round_trip(v2):
    db, halt = v2
    before = sorted(os.listdir(binding.ANCHOR))
    raw = binding.manifest_bytes(protocol=2, db=str(db), daemon_uid=1000, store_gid=1000, reader_uid=READER)
    assert sorted(os.listdir(binding.ANCHOR)) == before  # builds bytes only, writes nothing
    record = json.loads(raw)
    assert raw == binding.canonical(record)
    assert list(record) == list(binding.MANIFEST_FIELDS_V2)
    assert binding.ID_PATTERN.fullmatch(record["installation_id"])
    assert record["mount_policy"] == binding.SELF_BIND
    assert (record["protocol_version"], record["db"], record["witness"], record["halt"]) == (
        2, str(db), f"{db}.witness", str(binding.ANCHOR / binding.HALT))
    assert (record["daemon_uid"], record["store_gid"], record["reader_uid"]) == (1000, 1000, READER)
    _manifest_path().write_bytes(raw)
    current = binding.load_binding()
    assert (current.protocol, current.reader_uid, current.installation_id) == (2, READER, record["installation_id"])
    assert current.digest == hashlib.sha256(raw).hexdigest()
    other = binding.manifest_bytes(protocol=2, db=db, daemon_uid=1000, store_gid=1000, reader_uid=READER)
    assert json.loads(other)["installation_id"] != record["installation_id"]


@pytest.mark.parametrize("kwargs", [
    {"protocol": 1}, {"protocol": 3}, {"protocol": True}, {"protocol": "2"},
    {"reader_uid": 1000}, {"reader_uid": 0}, {"reader_uid": True}, {"reader_uid": None},
    {"daemon_uid": 0}, {"store_gid": -1}, {"db": "relative/s.db"}, {"db": b"/s.db"}, {"db": None},
])
def test_a_t7_manifest_bytes_refusals(v2, kwargs):
    db, _ = v2
    args = {"protocol": 2, "db": str(db), "daemon_uid": 1000, "store_gid": 1000, "reader_uid": READER, **kwargs}
    with pytest.raises(binding.BindingError):
        binding.manifest_bytes(**args)


def test_a_t7_manifest_bytes_is_keyword_only():
    with pytest.raises(TypeError):
        binding.manifest_bytes(2, "/srv/jarvis/safety/jarvis_safety.db", 1, 1, 2)


# --- A-T8: shared process latch ----------------------------------------------------------

def test_a_t8_process_latch_is_set_once(monkeypatch):
    monkeypatch.setattr(safety, "_LATCH_REASON", None)
    assert safety.process_latch_reason() is None
    safety.process_latch("first")
    safety.process_latch("second")
    assert safety.process_latch_reason() == "first" == safety._LATCH_REASON


@pytest.mark.parametrize("reason", [None, "", 0])
def test_a_t8_process_latch_without_reason_still_latches(monkeypatch, reason):
    monkeypatch.setattr(safety, "_LATCH_REASON", None)
    safety.process_latch(reason)
    assert safety.process_latch_reason()


def test_a_t8_process_latch_concurrent_set_once(monkeypatch):
    monkeypatch.setattr(safety, "_LATCH_REASON", None)
    barrier = threading.Barrier(16)

    def race(n):
        barrier.wait()
        safety.process_latch(f"reason-{n}")

    threads = [threading.Thread(target=race, args=(n,)) for n in range(16)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert safety.process_latch_reason() in {f"reason-{n}" for n in range(16)}


def test_a_t8_killswitch_latch_delegates(monkeypatch):
    calls = []
    monkeypatch.setattr(safety, "process_latch", calls.append)
    safety.KillSwitch._latch(object(), "delegated")
    assert calls == ["delegated"]


def test_a_t8_killswitch_latch_and_status_share_the_latch(v1, monkeypatch):
    db, halt = v1
    switch = safety.KillSwitch(db, halt)
    assert switch.status().running
    safety.process_latch("external latch")
    status = switch.status()
    assert status.sources == [safety.HaltSource.PROCESS_LATCH]
    assert status.detail == "external latch"
    switch._latch("ignored second reason")
    assert safety.process_latch_reason() == "external latch"


# --- A-T9: file policies identical for both protocols --------------------------------------

def _recorded_policies(monkeypatch):
    calls = []
    regular, read = TestDirectory.regular, TestDirectory.read

    def recording_regular(self, name, **policy):
        calls.append(("regular", name, policy))
        return regular(self, name, **policy)

    def recording_read(self, name, limit, **policy):
        calls.append(("read", name, limit, policy))
        return read(self, name, limit, **policy)

    monkeypatch.setattr(TestDirectory, "regular", recording_regular)
    monkeypatch.setattr(TestDirectory, "read", recording_read)
    return calls


@pytest.mark.parametrize("protocol", [1, 2])
def test_a_t9_db_witness_sidecar_policies(tmp_path, monkeypatch, protocol):
    db, _ = setup_enrollment(tmp_path / "data/s.db", tmp_path / "anchor/HALT", monkeypatch,
                             protocol=protocol, reader_uid=READER if protocol == 2 else None)
    current = binding.load_binding()
    assert current.protocol == protocol
    Path(f"{db}-wal").touch()
    calls = _recorded_policies(monkeypatch)
    with current.store() as directory:
        info, sidecars = current.db_inventory(directory)
        witness = current.read_witness(directory)
    assert set(sidecars) == {"-wal"} and witness["state"] == "ARMED"
    assert calls == [
        ("regular", "s.db", {"uid": 0, "gid": 1000, "mode": 0o660}),
        ("regular", "s.db-wal", {"uid": 1000, "gid": 1000, "mode": 0o660}),
        ("regular", "s.db-shm", {"uid": 1000, "gid": 1000, "mode": 0o660}),
        ("regular", "s.db-journal", {"uid": 1000, "gid": 1000, "mode": 0o660}),
        ("read", "s.db.witness", 256, {"uid": 1000, "gid": 1000, "mode": 0o640}),
    ]


def test_a_t9_witness_and_db_formats_stay_protocol_1(v2):
    db, _ = v2
    current = binding.load_binding()
    assert current.protocol == 2
    assert binding.WITNESS_FIELDS == ("protocol_version", "installation_id", "epoch", "state")
    assert "CHECK (protocol_version = 1)" in safety.ENROLLMENT_SCHEMA
    assert safety._read_db(current) == (1, "ACTIVE", "ARMED")
    with current.store() as directory:
        assert current.read_witness(directory)["protocol_version"] == 1


# --- A-T10: maintenance boundaries under protocol 2 ----------------------------------------

@pytest.mark.parametrize("operation", ["P1", "C1"])
def test_a_t10_maintenance_boundaries_protocol_2(tmp_path, monkeypatch, operation):
    from tests import test_cp0708_maintenance as maintenance_tests

    seen = []

    def setup_v2(*args, **kwargs):
        result = setup_enrollment(*args, protocol=2, reader_uid=READER, **kwargs)
        seen.append(binding.load_binding().protocol)
        return result

    monkeypatch.setattr(maintenance_tests, "setup_enrollment", setup_v2)
    import runpy
    maintenance = runpy.run_path(str(HELPER))
    maintenance_tests.test_maintenance_boundaries_keep_fresh_process_halted(
        tmp_path, monkeypatch, maintenance, operation)
    assert seen == [2]
    assert binding.load_binding().protocol == 2


# --- A-T11: helper byte identity -----------------------------------------------------------

def test_a_t11_helper_byte_identity():
    lf = HELPER.read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(lf).hexdigest() == HELPER_SHA256


def test_a_t11_helper_blob_at_head_byte_identity():
    git = shutil.which("git")
    if git is None:
        pytest.skip("git not available")
    result = subprocess.run([git, "-C", str(ENGINE), "show",
                             "HEAD:01-CORE-ENGINE/deploy/cp0708/jarvis-safety-maintenance"],
                            capture_output=True, timeout=30)
    if result.returncode != 0:
        pytest.skip(f"not a git checkout with the helper at HEAD: {result.stderr[:200]!r}")
    assert hashlib.sha256(result.stdout).hexdigest() == HELPER_SHA256


# --- A-T12: protocol-2 manifest read by KillSwitch outside daemon_uid fails closed ------------

def _killswitch_status_with_real_require_daemon(monkeypatch, db, halt, real_require_daemon):
    monkeypatch.setattr(binding.SafetyBinding, "require_daemon", real_require_daemon)
    return safety.KillSwitch(db, halt, _defer_status=True).status()


@linux_only
def test_a_t12_protocol_2_killswitch_outside_daemon_uid_fails_closed(tmp_path, monkeypatch):
    real_require_daemon = binding.SafetyBinding.require_daemon
    db, halt = setup_enrollment(tmp_path / "data/s.db", tmp_path / "anchor/HALT", monkeypatch,
                                protocol=2, reader_uid=READER)
    uid = os.getuid()
    record = _record()
    # This process plays the reader (jarvis); the manifest daemon is someone else.
    record.update(daemon_uid=uid + 1, reader_uid=uid if uid > 0 else READER)
    _write(record)
    status = _killswitch_status_with_real_require_daemon(monkeypatch, db, halt, real_require_daemon)
    assert status.halted
    assert safety.HaltSource.FAIL_CLOSED in status.sources
    assert "runtime UID or primary GID differs from the manifest" in status.detail
    assert safety.process_latch_reason() is not None


def test_a_t12_protocol_2_killswitch_without_daemon_identity_fails_closed(tmp_path, monkeypatch):
    real_require_daemon = binding.SafetyBinding.require_daemon
    db, halt = setup_enrollment(tmp_path / "data/s.db", tmp_path / "anchor/HALT", monkeypatch,
                                protocol=2, reader_uid=READER)

    def refuse(self):
        raise binding.BindingError("runtime UID or primary GID differs from the manifest")

    status = _killswitch_status_with_real_require_daemon(
        monkeypatch, db, halt, refuse if sys.platform == "linux" else real_require_daemon)
    assert status.halted and safety.HaltSource.FAIL_CLOSED in status.sources
    assert "safety binding unavailable:" in status.detail


# --- CQ-1 guard: the reader path never opens the store directory -----------------------------

def test_cq1_store_mode_v2_is_traverse_only_for_others():
    mode = binding.STORE_MODE_V2
    assert mode & 0o001 and not mode & 0o006  # others: search only, no read, no write
    assert mode & 0o1000  # sticky


def test_cq1_reader_path_never_opens_the_store_directory(v2, monkeypatch, reader_seams):
    db, halt = v2
    pins, opens = [], []
    pin = binding.pin_directory  # the emulated test_pin installed by setup_enrollment

    def recording_pin(path, **policy):
        pins.append(Path(path))
        return pin(path, **policy)

    real_open = os.open

    def recording_open(path, *args, **kwargs):
        opens.append(Path(os.fsdecode(path)) if not isinstance(path, int) else path)
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(binding, "pin_directory", recording_pin)
    monkeypatch.setattr(binding.os, "open", recording_open)
    # Every reader-side primitive WP-A provides: anchor-only manifest read,
    # reader identity, local HALT, and stat-only (traverse) probes of the store.
    current = binding.load_binding()
    reader_seams["resuid"] = (current.reader_uid,) * 3
    current.require_reader()
    assert current.halt_present() is False
    with current.anchor() as anchor:
        binding.verified_flag(anchor, binding.HALT)
    os.stat(current.db)
    os.stat(current.witness)
    binding.writable(current.db)
    store = current.db.parent
    assert store not in pins, pins
    assert store not in opens, opens
    assert set(pins) == {binding.ANCHOR}


# --- CQ-1 approval conditions on a real 0o1771 store (Council ruling; contract 7.2 A12/A17) ------

WRITER_UID, STORE_GID_LR, NOBODY = 4243, 4242, 65534


def _real_v2_store(root_tree):
    """root:G 0o1771 store with db (root:G 0660), witness (writer:G 0640) and
    live -wal/-shm (writer:G 0660): exactly the layout-v2 policies."""
    store = root_tree / "safety"
    os.mkdir(store)
    os.chown(store, 0, STORE_GID_LR)
    os.chmod(store, binding.STORE_MODE_V2)
    db = store / "jarvis_safety.db"
    files = {db: (0, 0o660), Path(f"{db}.witness"): (WRITER_UID, 0o640),
             Path(f"{db}-wal"): (WRITER_UID, 0o660), Path(f"{db}-shm"): (WRITER_UID, 0o660)}
    for path, (uid, mode) in files.items():
        path.write_bytes(b"x")
        os.chown(path, uid, STORE_GID_LR)
        os.chmod(path, mode)
    return store, db, list(files)


def _in_child(uid, gid, groups, fn):
    """Run fn() in a forked child with exactly (uid, gid, groups)."""
    read_fd, write_fd = os.pipe()
    pid = os.fork()
    if pid == 0:  # pragma: no cover - child
        code, message = 1, b""
        try:
            os.close(read_fd)
            os.setgroups(groups)
            os.setresgid(gid, gid, gid)
            os.setresuid(uid, uid, uid)
            fn()
            code, message = 0, b"ok"
        except BaseException as exc:
            message = f"{type(exc).__name__}: {exc}".encode()
        finally:
            os.write(write_fd, message[:4000])
            os._exit(code)
    os.close(write_fd)
    with os.fdopen(read_fd, "rb") as pipe:
        message = pipe.read().decode()
    _, status = os.waitpid(pid, 0)
    assert os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0, message


def _refused(probe):
    try:
        probe()
    except PermissionError:
        return True
    return False


@linux_root_only
def test_cq1_reader_stat_succeeds_while_listing_and_reads_fail(root_tree):
    store, db, files = _real_v2_store(root_tree)

    def reader():
        for path in files:
            os.stat(path)  # search permission suffices
            assert not binding.writable(path), path
            assert _refused(lambda: os.close(os.open(path, os.O_RDONLY))), path
        assert _refused(lambda: os.listdir(store))
        assert _refused(lambda: os.close(os.open(store, os.O_RDONLY | os.O_DIRECTORY)))
        assert not binding.writable(store)

    _in_child(NOBODY, NOBODY, [], reader)


@linux_root_only
def test_cq1_writer_pin_succeeds_on_v2_store(root_tree):
    store, db, files = _real_v2_store(root_tree)
    current = binding.SafetyBinding(root_tree / "m.json", db, Path(f"{db}.witness"), root_tree / "HALT",
                                    INSTALLATION_ID, WRITER_UID, STORE_GID_LR, "d", binding.SELF_BIND,
                                    2, NOBODY)

    def writer():
        with current.store() as directory:
            names = sorted(os.listdir(directory.fd))
            directory.stat(db.name)
        assert names == sorted(path.name for path in files), names
        # The same store refuses a protocol-1 pin: the mode is exact per protocol.
        try:
            with binding.pin_directory(store, writable_group=STORE_GID_LR, mount_policy=binding.SELF_BIND):
                pass
        except binding.BindingError as exc:
            # REVIEW-A finding 2: refuse for the mode reason, not an unrelated one (e.g. mount).
            assert "expected root-owned sticky safety store" in str(exc), exc
            return
        raise AssertionError("protocol-1 pin accepted a 0o1771 store")

    _in_child(WRITER_UID, STORE_GID_LR, [STORE_GID_LR], writer)


@linux_root_only
def test_cq1_scope_guard_passes_unweakened_on_v2_store(root_tree):
    from security.scope_guard import ScopeGuard, ScopeViolation

    store, db, files = _real_v2_store(root_tree)
    repo = root_tree / "repo"
    os.mkdir(repo, 0o755)
    safety_paths = [str(path) for path in files] + [f"{db}-journal"]

    def reader():
        guard = ScopeGuard(str(repo), safety_paths=safety_paths)
        report = guard.enforcement_report()
        about_store = [entry for entry in report["writable_governance_targets"]
                       if entry.startswith(str(store)) or entry.startswith(f"{root_tree}/ ")]
        assert not about_store, about_store
        for path in safety_paths:
            try:
                guard.check_path(path)
            except ScopeViolation:
                continue
            raise AssertionError(f"ScopeGuard admitted a write to {path}")

    _in_child(NOBODY, NOBODY, [], reader)


@linux_only
@pytest.mark.parametrize("protocol", [1, 2])
def test_cq1_writer_store_pin_real_walk_emulated_owner(tmp_path, monkeypatch, protocol):
    """Hermetic (non-root) counterpart: SafetyBinding.store() walks a real
    directory whose mode is the protocol's store mode."""
    store = tmp_path / "safety"
    store.mkdir()
    os.chmod(store, binding.STORE_MODE[protocol])
    info = os.stat(store)
    _emulated_root_walk(monkeypatch, (info.st_dev, info.st_ino), 4242)
    current = binding.SafetyBinding(tmp_path / "m.json", store / "s.db", store / "s.db.witness",
                                    tmp_path / "HALT", INSTALLATION_ID, 4243, 4242, "d",
                                    binding.SELF_BIND, protocol, NOBODY if protocol == 2 else None)
    with current.store() as directory:
        assert directory.path == store
    other = 2 if protocol == 1 else 1
    os.chmod(store, binding.STORE_MODE[other])
    with pytest.raises(binding.BindingError, match="expected root-owned sticky safety store"):
        with current.store():
            pass


# --- protocol-2 reader fixture in the shared worker -----------------------------------------

def test_setup_reader_fixture_plays_the_reader_role(tmp_path, monkeypatch):
    db, halt = worker.setup_reader(tmp_path / "data/s.db", tmp_path / "anchor/HALT", monkeypatch)
    current = binding.load_binding()
    assert (current.protocol, current.reader_uid) == (2, worker.READER_UID)
    current.require_reader()
    with pytest.raises(binding.BindingError, match="runtime UID or primary GID differs"):
        current.require_daemon()
    with pytest.raises(PermissionError):
        with current.store():
            pass
    assert current.halt_present() is False
    os.stat(current.db)
    os.stat(current.witness)
    # A legacy KillSwitch in the reader role fails closed (A-T12 shape).
    status = safety.KillSwitch(db, halt, _defer_status=True).status()
    assert status.halted and safety.HaltSource.FAIL_CLOSED in status.sources
    # The emulation keeps the protocol rule of require_reader.
    v1_binding = binding.SafetyBinding(*(Path("/x"),) * 4, "0" * 32, 1, 2, "d", binding.SELF_BIND)
    with pytest.raises(binding.BindingError, match="reader role requires protocol 2"):
        v1_binding.require_reader()


def test_setup_reader_without_store_denial(tmp_path, monkeypatch):
    worker.setup_reader(tmp_path / "data/s.db", tmp_path / "anchor/HALT", monkeypatch, deny_store=False)
    current = binding.load_binding()
    with current.store() as directory:
        assert current.read_witness(directory)["state"] == "ARMED"


# --- worker helper stays backward compatible -------------------------------------------------

def test_setup_enrollment_signature_is_backward_compatible():
    params = inspect.signature(worker.setup_enrollment).parameters
    assert params["protocol"].default == 1 and params["reader_uid"].default is None
    assert params["create"].default is True


@pytest.mark.parametrize("kwargs", [{"reader_uid": READER}, {"protocol": 3}, {"protocol": True}])
def test_setup_enrollment_refuses_bad_arguments(tmp_path, monkeypatch, kwargs):
    with pytest.raises(ValueError):
        setup_enrollment(tmp_path / "data/s.db", tmp_path / "anchor/HALT", monkeypatch, **kwargs)


