"""WP-D (CONTRACT-B6-R1 r2.4 section 4): hermetic tests for jarvis-safety-enroll.

The command runs against an emulated host (tests/_cp0708_service_worker.py
emulate(), plus a policy-aware test directory so owner/mode refusals of flags
and the DB file are exercised on Windows too). Real SQLite, the real helper
primitives and the real kernel functions run; only Linux identity, descriptor
corroboration and the privilege drop are emulated (F10). The real fork, real
identity and real SIGKILL cases are in tests/test_cp0708_enroll_linux.py.
"""

import ast
import hashlib
import inspect
import json
import os
import re
import sqlite3
import stat
import subprocess
import sys
import types
from contextlib import contextmanager
from pathlib import Path

import pytest

from core import safety, safety_binding as binding
from tests._cp0708_service_worker import TestDirectory, emulate, emulate_reader, setup_enrollment

ENGINE = Path(__file__).resolve().parents[1]
CP0708 = ENGINE / "deploy" / "cp0708"
ENROLL = CP0708 / "jarvis-safety-enroll"
MAINTENANCE = CP0708 / "jarvis-safety-maintenance"
DEATH_CHECK = CP0708 / "jarvis-death-check"
WORKER = ENGINE / "tests" / "_cp0708_service_worker.py"

HELPER_LF_SHA256 = "0c57e246c1a06b8367e95d3a6e2ea99aeae6654f9c12547d8a06b3fb8a8d224d"
# jarvis-death-check LF bytes: interlock v2 (COUNCIL-b6r1-interlock-v2-r1, WP-I). The enrollment,
# maintenance and kernel pins below are unchanged by WP-I. Council COUNCIL-b6r1-interlock-v2-r6:
# the shared-parent layout (the maintenance and kernel pins stay unchanged).
DEATH_CHECK_LF_SHA256 = "f36d94bc602bdfdc81b17a323250b5bbc9bacb1bf804e26d5d226866cce40bc2"
# D-T19 re-review trigger: the kernel files whose private semantics the enroll
# command relies on, LF bytes at WP-A f2a1896. A change here means re-review.
KERNEL_LF_SHA256 = {
    "core/safety.py": "20084ae90c72c54be771b16b11bd1ede3fcb122e7e214164e49675393f8c6aed",
    "core/safety_binding.py": "c6b292140401525074b0c178ae74ab13c687ba3100ccbca9d7110ec5ffe4e874",
}
HOST_KEY = "0123456789abcdef0123456789abcdef"
DAEMON, READER = "jarvis-state", "jarvis"
PASSWD = ("root:x:0:0:root:/root:/bin/bash\n"
          "jarvis:x:1001:1001::/home/jarvis:/usr/sbin/nologin\n"
          "jarvis-state:x:1000:1000::/nonexistent:/usr/sbin/nologin\n")
GROUP = ("root:x:0:\n"
         "jarvis-state:x:1000:\n"
         "jarvis:x:1001:\n"
         "jarvis-stateread:x:1002:jarvis\n")
# JV-GOV-700 (COUNCIL-fix1215-w6a item 11): distinct, non-degenerate digests (sha256 of two
# fixed test strings); one-repeated-character values are refused since that fix.
CUSTODY = "3c0428e5f648935b02e2384723756dd4101bfc5e7c6e8b8bb06fc94437d0f2d0"
CUSTODIAN = "d4fe588305767ef7f53fe368e3557921512215431fda21e49642bf8d30cf762c"
AUTHORIZATION = "Decision 47 disposable test"


def _lf_sha256(path):
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def load_enroll():
    module = types.ModuleType("jarvis_safety_enroll_under_test")
    module.__file__ = str(ENROLL)
    exec(compile(ENROLL.read_bytes(), str(ENROLL), "exec"), module.__dict__)
    return module


def load_helper():
    """The helper as a library (normal core imports), live globals dict."""
    namespace = {"__name__": "_cp0708_helper_under_test", "__file__": str(MAINTENANCE)}
    exec(compile(MAINTENANCE.read_bytes(), str(MAINTENANCE), "exec"), namespace)
    return namespace


class PolicyDirectory(TestDirectory):
    """TestDirectory plus emulated owner/mode for named files (F4 partial states)."""

    __test__ = False
    overrides = {}

    def check_file(self, info, name, policy):
        super().check_file(info, name, policy)
        actual = self.overrides.get(Path(name).name)
        if actual is not None and tuple(actual) != tuple(policy):
            raise binding.BindingError(f"unexpected owner, mode or alias: {self.path / name}")


class Pins:
    active = 0
    seen = []


@contextmanager
def policy_pin(path, **policy):
    path = Path(path)
    for parent in (*reversed(path.parents), path):
        info = os.stat(parent, follow_symlinks=False)
        if (not stat.S_ISDIR(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise binding.BindingError("test path contains a directory alias")
    Pins.seen.append((path, dict(policy)))
    directory = PolicyDirectory(path)
    Pins.active += 1
    try:
        yield directory
        directory.verify()
    finally:
        Pins.active -= 1


class InjectedCrash(RuntimeError):
    pass


class FakeNss:
    def __init__(self, passwd, group):
        self.users = {f[0]: (int(f[2]), int(f[3])) for f in
                      (line.split(":") for line in passwd.splitlines() if line)}
        self.groups = {f[0]: (int(f[2]), [m for m in f[3].split(",") if m]) for f in
                       (line.split(":") for line in group.splitlines() if line)}

    def getpwnam(self, name):
        return self.users[name]

    def getgrgid(self, gid):
        for name, (number, members) in self.groups.items():
            if number == gid:
                return name, members
        raise KeyError(gid)

    def getgrnam(self, name):
        return self.groups[name]


class Host:
    def __init__(self, tmp_path, monkeypatch, capsys):
        self.tmp, self.mp, self.capsys = tmp_path, monkeypatch, capsys
        self.anchor = tmp_path / "etc-jarvis"
        self.store = tmp_path / "safety"
        self.state = tmp_path / "state"
        self.data = tmp_path / "data"
        self.proc_sys = tmp_path / "proc-sys"
        for directory in (self.anchor, self.store, self.state, self.data,
                          self.proc_sys / "fs", self.proc_sys / "kernel" / "yama"):
            directory.mkdir(parents=True)
        self.halt = self.anchor / "HALT"
        self.halt.write_bytes(b"")
        self.db = self.store / "jarvis_safety.db"
        self.witness = Path(f"{self.db}.witness")
        self.set_sysctl("0", "1")
        self.passwd, self.group, self.nss = PASSWD, GROUP, None
        self.env = None
        self.findings = []
        self.fault = None
        self.leak = False
        self.leaks = []
        self.reader_can_read = False
        self.daemon_write_denied = set()
        self.as_daemon_calls = []
        emulate(self.anchor, monkeypatch)
        monkeypatch.setattr(binding, "pin_directory", policy_pin)
        monkeypatch.setattr(PolicyDirectory, "overrides", {})
        monkeypatch.setattr(Pins, "seen", [])
        if sys.platform != "linux":
            # Linux fsyncs O_RDONLY descriptors (the helper's assert_flag does);
            # Windows answers EBADF. Emulate the Linux behaviour (F10).
            real_fsync = os.fsync

            def linux_fsync(fd):
                try:
                    real_fsync(fd)
                except OSError as exc:
                    if exc.errno != 9:
                        raise

            monkeypatch.setattr(os, "fsync", linux_fsync)
        self.H = load_helper()
        self.E = load_enroll()
        E = self.E
        self.original = dict(vars(E))
        for name, value in (("DB_PATH", self.db), ("DATA_DIR", self.data), ("STATE_DIR", self.state),
                            ("APP", ENGINE), ("PROC_SYS", self.proc_sys)):
            monkeypatch.setattr(E, name, value)
        monkeypatch.setattr(E, "_require_root", lambda: None)
        monkeypatch.setattr(E, "_load_helper", lambda: self.H)
        monkeypatch.setattr(E, "_require_app_acl_free", lambda b: None)
        monkeypatch.setattr(E, "_lock_anchor", lambda b: None)
        monkeypatch.setattr(E, "_list_store", lambda directory: os.listdir(directory.path))
        monkeypatch.setattr(E, "_machine_id", lambda: HOST_KEY)
        monkeypatch.setattr(E, "_accounts", self._accounts)
        monkeypatch.setattr(E, "_check_state_dir", lambda accounts: None)
        monkeypatch.setattr(E, "_env_file", lambda: self.env)
        monkeypatch.setattr(E, "_writer_inventory", lambda *a, **k: list(self.findings))
        # JV-ARCH-2352: the effective DropInPaths of jarvis-platform.service (no systemd here)
        monkeypatch.setattr(E, "_platform_dropin_paths", lambda: [], raising=False)
        monkeypatch.setattr(E, "_as_daemon", self._as_daemon)
        monkeypatch.setattr(E, "_interruption_point", self._interruption_point)

    # seams -------------------------------------------------------------
    def _accounts(self, daemon, reader):
        nss = self.nss or FakeNss(self.passwd, self.group)
        return self.E._parse_accounts(self.passwd, self.group, daemon, reader, nss)

    def _in_store(self, path):
        path = Path(path)
        return path == self.store or path.parent == self.store

    def _as_daemon(self, ctx, role, fn, label):
        self.as_daemon_calls.append((role, label, Pins.active))
        real_open = os.open
        with pytest.MonkeyPatch.context() as child:
            child.setattr(safety, "_LATCH_REASON", None)  # a fresh process
            if role == "daemon":
                child.setattr(binding, "writable", lambda path: self._in_store(path)
                              and Path(path).name not in self.daemon_write_denied)
                ctx.current.require_daemon()
            else:
                emulate_reader(child, self.store)
                child.setattr(binding, "writable", lambda path: False)

                def reader_open(path, flags, *args, **kwargs):
                    if self._in_store(path) and not self.reader_can_read:
                        raise PermissionError(13, "emulated DAC: reader", str(path))
                    return real_open(path, flags, *args, **kwargs)

                child.setattr(os, "open", reader_open)
                ctx.current.require_reader()
            stage = {"name": "run"}
            try:
                result = fn(stage)
            except Exception as exc:  # noqa: BLE001 - the parent sees a child failure
                raise self.E.ChildFailed(stage["name"], f"{label}: {exc!r}") from None
        return json.loads(json.dumps(result))

    def _interruption_point(self, point):
        if self.fault == point:
            self.fault = None
            if self.leak:
                self.open_leak()
            raise InjectedCrash(point)

    # helpers -----------------------------------------------------------
    def set_sysctl(self, dumpable, ptrace):
        for relative, value in (("fs/suid_dumpable", dumpable), ("kernel/yama/ptrace_scope", ptrace)):
            path = self.proc_sys / relative
            if value is None:
                path.unlink(missing_ok=True)
            else:
                path.write_text(value + "\n")

    def open_leak(self):
        connection = sqlite3.connect(self.db)
        connection.execute("SELECT count(*) FROM sqlite_master").fetchone()
        self.leaks.append(connection)

    def close_leaks(self):
        while self.leaks:
            self.leaks.pop().close()

    def run(self, *argv):
        self.capsys.readouterr()
        code = self.E.main(list(argv))
        captured = self.capsys.readouterr()
        return code, captured.out, captured.err

    def prepare(self, *extra):
        return self.run("prepare", "--daemon-user", DAEMON, "--reader-user", READER, *extra)

    def verify(self):
        return self.run("verify", "--daemon-user", DAEMON, "--reader-user", READER)

    def commit(self, prep, *, drop=(), **replace):
        values = {"--manifest-sha256": prep["manifest_sha256"], "--intent-utc": prep["utc"],
                  "--intent-sha256": prep["intent_sha256"], "--custody-sha256": CUSTODY,
                  "--custodian-confirmation-sha256": CUSTODIAN, "--authorization": AUTHORIZATION}
        for key, value in replace.items():
            values["--" + key.replace("_", "-")] = value
        argv = ["commit", "--daemon-user", DAEMON, "--reader-user", READER]
        for key, value in values.items():
            if key not in drop:
                argv += [key, value]
        for flag in ("--continuous-custody-confirmed", "--no-prior-install"):
            if flag not in drop:
                argv.append(flag)
        return self.run(*argv)

    def prepared(self):
        code, out, err = self.prepare()
        assert code == 0, out + err
        return parse_prepare(out)

    def enrolled(self):
        prep = self.prepared()
        code, out, err = self.commit(prep)
        assert code == 0, out + err
        return prep, out

    def snapshot(self):
        """F12 'nothing written': names, bytes; -shm by identity only."""
        result = {}
        for root in (self.anchor, self.store, self.state, self.data):
            for path in sorted(root.rglob("*")):
                info = path.stat(follow_symlinks=False) if not path.is_symlink() else path.lstat()
                if path.is_symlink():
                    result[str(path)] = ("link", os.readlink(path))
                elif path.is_dir():
                    result[str(path)] = "dir"
                elif path.name.endswith("-shm"):
                    result[str(path)] = ("shm", info.st_dev, info.st_ino, info.st_mode)
                else:
                    result[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
        return result

    def current(self):
        return binding.load_binding()

    def read_db(self):
        return safety._read_db(self.current())


def parse_prepare(out):
    values = {}
    for line in out.splitlines():
        key, separator, value = line.partition("=")
        if separator and key in ("manifest_sha256", "installation_id", "host_key", "utc",
                                 "intent_sha256", "intent", "manifest_bytes"):
            values[key] = value
    return values


def fresh_worker(host):
    # Keep any caller PYTHONPATH (the CQ-11 proof supplies pytest only that way), as d9d8215 does.
    extra = os.environ.get("PYTHONPATH")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ENGINE)] + ([extra] if extra else []))}
    result = subprocess.run([sys.executable, str(WORKER), "emulated-refusal", str(host.db),
                             str(host.halt)], cwd=ENGINE, env=env, capture_output=True, timeout=30)
    status = json.loads(result.stdout) if result.stdout.strip() else {}
    return result.returncode, set(status.get("sources", [])) - {"process_latch"}


@pytest.fixture
def host(tmp_path, monkeypatch, capsys):
    instance = Host(tmp_path, monkeypatch, capsys)
    yield instance
    instance.close_leaks()


def assert_enrolled_end_state(host, prep):
    assert tuple(host.read_db()) == (1, "ACTIVE", "ARMED")
    current = host.current()
    with current.store() as directory:
        witness = current.read_witness(directory)
    assert witness == {"protocol_version": 1, "installation_id": prep["installation_id"],
                       "epoch": 1, "state": "ARMED"}
    assert (host.anchor / "INSTALLED").read_bytes() == (prep["intent"] + "\n").encode("ascii")
    assert (host.anchor / "RESTART_BLOCK").read_bytes() == binding.canonical(
        {"event": "RESTART_BLOCK", "reason": "B6-P1-enrollment", "host_key": HOST_KEY})
    assert host.halt.exists()
    code, sources = fresh_worker(host)
    assert code == 78 and sources == {"halt_file"}, (code, sources)


# --------------------------------------------------------------------------- D-T1, D-T2


@pytest.mark.parametrize("ids", [
    ((1000, 1000, 1000), (0, 0, 0)),          # D-T1 non-root
    ((1000, 0, 0), (0, 0, 0)),                # D-T2 euid 0, real uid 1000
    ((0, 0, 1000), (0, 0, 0)),                # saved uid nonzero
    ((0, 0, 0), (1000, 0, 0)),                # real gid nonzero
    ((0, 0, 0), (0, 1000, 0)),                # D-T2 egid nonzero
])
def test_d_t1_t2_refuses_non_root(host, monkeypatch, ids):
    real = types.SimpleNamespace(**host.original)
    monkeypatch.setattr(os, "getresuid", lambda: ids[0], raising=False)
    monkeypatch.setattr(os, "getresgid", lambda: ids[1], raising=False)
    monkeypatch.setattr(host.E, "_require_root", real._require_root)
    loaded = []
    monkeypatch.setattr(host.E, "_load_helper", lambda: loaded.append(1) or host.H)
    before = host.snapshot()
    code, out, _ = host.prepare()
    assert code == 1 and "REFUSED: must run as root" in out
    assert loaded == [] and host.snapshot() == before


def test_d_t1_root_check_refuses_without_getresuid(host, monkeypatch):
    real = types.SimpleNamespace(**host.original)
    monkeypatch.delattr(os, "getresuid", raising=False)
    monkeypatch.setattr(host.E, "_require_root", real._require_root)
    code, out, _ = host.prepare()
    assert code == 1 and "must run as root" in out


# --------------------------------------------------------------------------- D-T3


def _make(host, case):
    db = host.db.name
    if case == "manifest":
        (host.anchor / binding.MANIFEST).write_bytes(b"{}\n")
    elif case == "INSTALLED":
        (host.anchor / "INSTALLED").write_bytes(b"x")
    elif case in ("db", "wal", "shm", "journal", "witness"):
        suffix = {"db": "", "wal": "-wal", "shm": "-shm", "journal": "-journal", "witness": ".witness"}[case]
        (host.store / f"{db}{suffix}").write_bytes(b"")
    elif case == "store_other_entry":
        (host.store / "notes.txt").write_bytes(b"")
    elif case == "manifest_tmp":
        (host.anchor / f".{binding.MANIFEST}.0123.tmp").write_bytes(b"")
    elif case == "data_default_db":
        (host.data / "jarvis_safety.db").write_bytes(b"")
    elif case == "data_default_wal":
        (host.data / "jarvis_safety.db-wal").write_bytes(b"")
    elif case == "state_default_db":
        (host.state / "jarvis_safety.db").write_bytes(b"")
    elif case == "state_default_symlink":
        try:
            os.symlink(host.tmp / "nowhere", host.state / "jarvis_safety.db.witness")
        except (OSError, NotImplementedError):
            pytest.skip("symlink creation unavailable on this host")
    else:
        raise AssertionError(case)


@pytest.mark.parametrize("case", ["manifest", "INSTALLED", "db", "wal", "shm", "journal", "witness",
                                  "store_other_entry", "manifest_tmp", "data_default_db",
                                  "data_default_wal", "state_default_db", "state_default_symlink"])
def test_d_t3_prepare_refuses_existing_state(host, case):
    _make(host, case)
    before = host.snapshot()
    code, out, _ = host.prepare()
    if case == "manifest":
        assert code == 1 and "manifest exists (state Pb)" in out
    elif case.startswith(("data_", "state_")):
        assert code == 1 and "default-name safety artifact present" in out
        assert ("data" if case.startswith("data_") else "state") in out
    else:
        assert code == 4 and out.startswith("STOP:"), out
    assert host.snapshot() == before
    assert not (host.anchor / "RESTART_BLOCK").exists()


# --------------------------------------------------------------------------- D-T4


def test_d_t4_prepare_and_commit_refuse_without_halt(host):
    host.halt.unlink()
    before = host.snapshot()
    code, out, _ = host.prepare()
    assert code == 1 and "REFUSED: HALT absent or unverifiable" in out
    prep = {"manifest_sha256": "0" * 64, "utc": "2026-12-11T00:00:00Z", "intent_sha256": "1" * 64}
    code, out, _ = host.commit(prep)
    assert code == 1 and "HALT absent or unverifiable" in out
    assert not host.halt.exists() and host.snapshot() == before


def test_d_t4_halt_with_wrong_policy_refuses(host):
    PolicyDirectory.overrides["HALT"] = (0, 0, 0o666)
    before = host.snapshot()
    code, out, _ = host.prepare()
    assert code == 1 and "HALT absent or unverifiable" in out
    assert host.snapshot() == before


# --------------------------------------------------------------------------- D-T5


@pytest.mark.parametrize("case", ["own", "other_bytes", "partial_0600", "partial_empty"])
def test_d_t5_restart_block_own_vs_other(host, case):
    block = host.anchor / "RESTART_BLOCK"
    own = binding.canonical({"event": "RESTART_BLOCK", "reason": "B6-P1-enrollment",
                             "host_key": HOST_KEY})
    block.write_bytes({"own": own, "other_bytes": own.replace(b"B6-P1", b"B6-P9"),
                       "partial_0600": own, "partial_empty": b""}[case])
    if case == "partial_0600":
        PolicyDirectory.overrides["RESTART_BLOCK"] = (0, 0, 0o600)
    before = host.snapshot()
    code, out, _ = host.prepare()
    if case == "own":
        assert code == 0 and "PREPARED" in out
        assert block.read_bytes() == own
    else:
        assert code == 4 and out.startswith("STOP:"), out
        assert host.snapshot() == before


# --------------------------------------------------------------------------- D-T6, D-T7


def test_d_t6_prepare_happy_path(host):
    code, out, _ = host.prepare()
    assert code == 0, out
    prep = parse_prepare(out)
    manifest = host.anchor / binding.MANIFEST
    raw = manifest.read_bytes()
    assert prep["manifest_bytes"] == raw.decode("ascii").rstrip("\n")
    assert prep["manifest_sha256"] == hashlib.sha256(raw).hexdigest()
    record = json.loads(raw)
    assert list(record) == list(binding.MANIFEST_FIELDS_V2)
    assert record["protocol_version"] == 2 and record["reader_uid"] == 1001
    assert (record["daemon_uid"], record["store_gid"]) == (1000, 1000)
    assert record["db"] == str(host.db) and record["mount_policy"] == binding.SELF_BIND
    current = host.current()
    assert current.protocol == 2 and current.digest == prep["manifest_sha256"]
    intent = {"event": "INTENT", "operation": "P1", "installation_id": record["installation_id"],
              "host_key": HOST_KEY, "utc": prep["utc"], "manifest_sha256": prep["manifest_sha256"]}
    assert prep["intent"] == binding.canonical(intent).decode("ascii").rstrip("\n")
    assert prep["intent_sha256"] == hashlib.sha256(binding.canonical(intent)).hexdigest()
    assert re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", prep["utc"])
    assert (host.anchor / "RESTART_BLOCK").exists()
    for absent in (host.db, host.witness, host.anchor / "INSTALLED"):
        assert not absent.exists()
    assert sorted(os.listdir(host.store)) == []
    # The printed hashes precede PREPARED (they are on the controller first).
    assert out.index("manifest_sha256=") < out.index("PREPARED")
    store_pins = [policy for path, policy in Pins.seen if path == host.store]
    assert store_pins and all(policy == {"writable_group": 1000, "mount_policy": binding.SELF_BIND,
                                         "store_mode": binding.STORE_MODE_V2} for policy in store_pins)


def test_d_t7_second_prepare_refuses(host):
    host.prepared()
    before = host.snapshot()
    code, out, _ = host.prepare()
    assert code == 1 and "manifest exists (state Pb)" in out
    assert host.snapshot() == before


def test_prepare_crash_after_restart_block_resumes_from_pa(host):
    host.fault = "prepare_after_restart_block"
    code, out, _ = host.prepare()
    assert code == 3 and out.strip().endswith("state Pa"), out
    assert (host.anchor / "RESTART_BLOCK").exists()
    assert not (host.anchor / binding.MANIFEST).exists()
    code, out, _ = host.prepare()
    assert code == 0 and "PREPARED" in out


# --------------------------------------------------------------------------- D-T8


@pytest.mark.parametrize("case", ["manifest_sha", "intent_sha", "intent_utc", "no_custody",
                                  "no_continuous_custody", "no_prior_flag", "no_custodian_confirmation",
                                  "bad_custodian_hex", "bad_custody_hex", "empty_authorization",
                                  "authorization_201_chars", "authorization_non_ascii",
                                  "no_authorization"])
def test_d_t8_commit_refuses_bad_attestations(host, case):
    prep = host.prepared()
    kwargs, drop = {}, ()
    if case == "manifest_sha":
        kwargs["manifest_sha256"] = "f" * 64
    elif case == "intent_sha":
        kwargs["intent_sha256"] = "e" * 64
    elif case == "intent_utc":
        kwargs["intent_utc"] = "2020-01-01T00:00:00Z"
    elif case == "no_custody":
        drop = ("--custody-sha256",)
    elif case == "no_continuous_custody":
        drop = ("--continuous-custody-confirmed",)
    elif case == "no_prior_flag":
        drop = ("--no-prior-install",)
    elif case == "no_custodian_confirmation":
        drop = ("--custodian-confirmation-sha256",)
    elif case == "bad_custodian_hex":
        kwargs["custodian_confirmation_sha256"] = "B" * 64
    elif case == "bad_custody_hex":
        kwargs["custody_sha256"] = "z" * 64
    elif case == "empty_authorization":
        kwargs["authorization"] = ""
    elif case == "authorization_201_chars":
        kwargs["authorization"] = "x" * 201
    elif case == "authorization_non_ascii":
        kwargs["authorization"] = "Decision 47 é"
    elif case == "no_authorization":
        drop = ("--authorization",)
    before = host.snapshot()
    code, out, _ = host.commit(prep, drop=drop, **kwargs)
    assert code == 1 and "REFUSED:" in out, out
    assert not (host.anchor / "INSTALLED").exists() and not host.db.exists()
    assert host.snapshot() == before


def test_d_t8_authorization_200_chars_accepted(host):
    prep = host.prepared()
    code, out, _ = host.commit(prep, authorization="x" * 200)
    assert code == 0, out


# --------------------------------------------------------------------------- D-T9


ROOT_STATUS = "Name:\tsystemd\nUid:\t0\t0\t0\t0\nGid:\t0\t0\t0\t0\nGroups:\t\n"


def _status(uid4, gid4, groups=""):
    return (f"Name:\tx\nUid:\t{uid4[0]}\t{uid4[1]}\t{uid4[2]}\t{uid4[3]}\n"
            f"Gid:\t{gid4[0]}\t{gid4[1]}\t{gid4[2]}\t{gid4[3]}\nGroups:\t{groups}\n")


def _inventory_case(host, monkeypatch, case):
    """Drive the real _writer_inventory against fake /proc, systemctl and fs root."""
    proc, root = host.tmp / "proc", host.tmp / "fsroot"
    (proc / "1").mkdir(parents=True)
    (proc / "1" / "status").write_text(ROOT_STATUS)
    (proc / "self").mkdir()
    root.mkdir()
    processes = {
        "daemon_uid_process": _status((1000, 1000, 1000, 1000), (1000,) * 4),
        "reader_uid_process": _status((1001, 1001, 1001, 1001), (1001,) * 4),
        "saved_uid": _status((0, 0, 1000, 0), (0,) * 4),
        "fs_uid": _status((0, 0, 0, 1001), (0,) * 4),
        "store_gid_group": _status((0,) * 4, (0, 1000, 0, 0)),
        "gid_member": _status((0,) * 4, (0,) * 4, "4 1000"),
    }
    if case in processes:
        (proc / "4242").mkdir()
        (proc / "4242" / "status").write_text(processes[case])
    owners = {}
    if case in ("cron_daemon", "cron_reader"):
        (root / "var/spool/cron/crontabs").mkdir(parents=True)
        (root / "var/spool/cron/crontabs" / (DAEMON if case == "cron_daemon" else READER)).write_text("")
    if case in ("linger_daemon", "linger_reader"):
        (root / "var/lib/systemd/linger").mkdir(parents=True)
        (root / "var/lib/systemd/linger" / (DAEMON if case == "linger_daemon" else READER)).write_text("")
    if case == "atjob":
        (root / "var/spool/cron/atjobs").mkdir(parents=True)
        job = root / "var/spool/cron/atjobs" / "a0000101a2b3c4"
        job.write_text("")
        owners[str(job)] = 1000
    if case == "interlock_libexec_present":
        (root / "usr/local/libexec").mkdir(parents=True)
        (root / "usr/local/libexec/jarvis-death-check").write_text("")
    if case == "interlock_record_present":
        (root / "var/lib/jarvis-interlock").mkdir(parents=True)
        (root / "var/lib/jarvis-interlock/last-invocation").write_text("")
    # Council r6 C8(d): the new record path, the legacy marker directory, the alert unit file,
    # and present interlock directories that fail inspection (residue, unexpected entry).
    if case == "interlock_v2_record_present":
        (root / "var/lib/jarvis-interlock-v2/records").mkdir(parents=True)
        (root / "var/lib/jarvis-interlock-v2/records/last-invocation").write_text("")
    if case == "legacy_marker_dir_present":
        (root / "var/lib/jarvis-clean-exit").mkdir(parents=True)
    if case == "alert_unit_present":
        (root / "etc/systemd/system").mkdir(parents=True)
        (root / "etc/systemd/system/jarvis-halt-alert@.service").write_text("")
    if case == "legacy_record_dir_residue":
        (root / "var/lib/jarvis-interlock").mkdir(parents=True)
        (root / "var/lib/jarvis-interlock/.lock").write_text("")
    if case == "interlock_v2_unexpected_entry":
        (root / "var/lib/jarvis-interlock-v2/stray").mkdir(parents=True)
    if case == "interlock_v2_marker_residue":
        (root / "var/lib/jarvis-interlock-v2/clean-exit").mkdir(parents=True)
        (root / "var/lib/jarvis-interlock-v2/clean-exit/marker").write_text("")
    if case == "interlock_dropin_present":
        (root / "etc/systemd/system/jarvis-platform.service.d").mkdir(parents=True)
        (root / "etc/systemd/system/jarvis-platform.service.d/10-cp0708-interlock.conf").write_text("")

    def systemctl(args):
        if args[0] == "list-units":
            if case == "halt_alert_instance_active":
                return 0, "jarvis-halt-alert@x.service loaded active running JARVIS halt alert\n"
            return 0, ""
        unit = args[-1]
        active, file_state = "inactive", "disabled" if unit in host.E.INSTALL_UNITS else "static"
        if case == f"unit_active[{unit}]":
            active = "active"
        if case == "unit_enabled" and unit == "jarvis-platform.service":
            file_state = "enabled"
        if case == "writer_socket_enabled" and unit == "jarvis-state-writer.socket":
            file_state = "enabled"
        return 0, f"LoadState=loaded\nActiveState={active}\nUnitFileState={file_state}\n"

    def lstat(path):
        info = os.lstat(path)
        if str(path) in owners:
            return types.SimpleNamespace(st_uid=owners[str(path)], st_mode=info.st_mode)
        return info

    real = load_enroll()._writer_inventory
    monkeypatch.setattr(host.E, "_writer_inventory",
                        lambda proc_root, systemctl_, spool_root, **kw: real(
                            proc, systemctl, root, accounts=kw["accounts"],
                            exclude=kw.get("exclude", frozenset()), lstat=lstat))


UNIT_CASES = [f"unit_active[{unit}]" for unit in load_enroll().UNITS]
B0_CASES = ["daemon_uid_process", "reader_uid_process", "saved_uid", "fs_uid", "store_gid_group",
            "gid_member", "second_primary_gid_account", *UNIT_CASES, "unit_enabled",
            "writer_socket_enabled", "halt_alert_instance_active", "cron_daemon", "cron_reader",
            "linger_daemon", "linger_reader", "atjob", "interlock_libexec_present",
            "interlock_record_present", "interlock_dropin_present",
            "interlock_v2_record_present", "legacy_marker_dir_present", "alert_unit_present",
            "legacy_record_dir_residue", "interlock_v2_unexpected_entry",
            "interlock_v2_marker_residue"]


@pytest.mark.parametrize("command", ["prepare", "commit"])
@pytest.mark.parametrize("case", B0_CASES)
def test_d_t9_b0_findings_refuse(host, monkeypatch, case, command):
    prep = host.prepared() if command == "commit" else None
    _inventory_case(host, monkeypatch, case)
    if case == "second_primary_gid_account":
        host.passwd += "other:x:1005:1000::/:/usr/sbin/nologin\n"
    before = host.snapshot()
    code, out, _ = host.prepare() if command == "prepare" else host.commit(prep)
    assert code == 1 and "REFUSED:" in out, out
    if case in ("daemon_uid_process", "reader_uid_process", "saved_uid", "fs_uid",
                "store_gid_group", "gid_member"):
        assert "process 4242" in out
    elif case.startswith("unit_active["):
        assert case[len("unit_active["):-1] in out
    elif case in C8D_FINDING:
        # Council r6 C8(d): the refusal names the intended path. The specific inspection branch
        # (entries) is visible only where the test directories can carry the reviewed custody
        # (root on Linux); otherwise owner/mode (non-root Linux) or the failed descriptor
        # observation (Windows) fires first. The branches are tested directly below.
        needle, root_detail = C8D_FINDING[case]
        assert needle in out, out
        if root_detail and sys.platform == "linux" and os.geteuid() == 0:
            assert root_detail in out, out
    assert host.snapshot() == before


C8D_FINDING = {
    "interlock_v2_record_present": ("records" + os.sep + "last-invocation", None),
    "legacy_marker_dir_present": ("present: ", None),
    "alert_unit_present": ("jarvis-halt-alert@.service", None),
    "legacy_record_dir_residue": ("cp0708 interlock directory ", "unexpected entries '.lock'"),
    "interlock_v2_unexpected_entry": ("cp0708 interlock directory ", "unexpected entries 'stray'"),
    "interlock_v2_marker_residue": ("cp0708 interlock directory ", None),
}


def test_c8d_present_directories_are_inspected_with_the_reviewed_policy(tmp_path, monkeypatch):
    """Platform-independent wiring: each present C8(d) directory is inspected exactly once with
    its reviewed owner, mode and permitted entries; absent ones are skipped; an inspection
    finding refuses."""
    E = load_enroll()
    proc = tmp_path / "proc"
    proc.mkdir()
    root = tmp_path / "fsroot"
    for relative in ("var/lib/jarvis-interlock", "var/lib/jarvis-interlock-v2/records",
                     "var/lib/jarvis-interlock-v2/clean-exit"):
        (root / relative).mkdir(parents=True)
    accounts = {"daemon_uid": 1000, "reader_uid": 1001, "reader_gid": 1002, "store_gid": 1000,
                "daemon_user": DAEMON, "reader_user": READER}
    calls = []

    def inspect_dir(root_, relative, owner, mode, permitted):
        calls.append((relative, owner, mode, tuple(permitted)))
        return [f"inspected {relative}"]

    monkeypatch.setattr(E, "_interlock_dir_findings", inspect_dir)
    show = lambda a: (0, "LoadState=not-found\nActiveState=inactive\nUnitFileState=\n") if (
        a[0] == "show") else (0, "")
    findings = E._writer_inventory(proc, show, root, accounts=accounts)
    assert calls == [
        ("var/lib/jarvis-interlock", (0, 0), 0o700, ()),
        ("var/lib/jarvis-interlock-v2", (0, 0), 0o755, ("clean-exit", "records")),
        ("var/lib/jarvis-interlock-v2/records", (0, 0), 0o700, ()),
        ("var/lib/jarvis-interlock-v2/clean-exit", (1001, 1002), 0o700, ()),
    ]
    assert findings == [f"inspected {relative}" for relative, *_ in calls]
    (root / "var/lib/jarvis-interlock").rmdir()
    calls.clear()
    E._writer_inventory(proc, show, root, accounts=accounts)
    assert [relative for relative, *_ in calls] == [
        "var/lib/jarvis-interlock-v2", "var/lib/jarvis-interlock-v2/records",
        "var/lib/jarvis-interlock-v2/clean-exit"]


LINUX_FD = pytest.mark.skipif(sys.platform != "linux",
                              reason="directory descriptors (O_DIRECTORY, dir_fd, fdinfo) are Linux")


@pytest.fixture
def c8d_tree(tmp_path, monkeypatch):
    """A verified-empty r6 layout owned by the test user (the owner policy is a parameter of
    the inspection), on a filesystem whose xattr layer is emulated as ACL-free."""
    import errno as errno_module
    E = load_enroll()
    root = tmp_path / "fsroot"
    ilroot = root / "var/lib/jarvis-interlock-v2"
    for path, mode in ((ilroot, 0o755), (ilroot / "records", 0o700), (ilroot / "clean-exit", 0o700)):
        path.mkdir(parents=True, exist_ok=True)
        os.chmod(path, mode)

    def getxattr(fd, name):
        raise OSError(errno_module.ENODATA, "no such attribute")

    monkeypatch.setattr(os, "listxattr", lambda fd: [], raising=False)
    monkeypatch.setattr(os, "getxattr", getxattr, raising=False)
    owner = (os.getuid(), os.getgid()) if hasattr(os, "getuid") else (0, 0)
    specs = {"parent": ("var/lib/jarvis-interlock-v2", 0o755, ("clean-exit", "records")),
             "records": ("var/lib/jarvis-interlock-v2/records", 0o700, ()),
             "clean-exit": ("var/lib/jarvis-interlock-v2/clean-exit", 0o700, ())}

    def inspect_dir(name, mode=None):
        relative, reviewed_mode, permitted = specs[name]
        return E._interlock_dir_findings(root, relative, owner, reviewed_mode if mode is None
                                         else mode, permitted)

    return types.SimpleNamespace(E=E, root=root, ilroot=ilroot, inspect=inspect_dir)


@LINUX_FD
def test_c8d_a_verified_empty_layout_has_no_finding(c8d_tree):
    for name in ("parent", "records", "clean-exit"):
        assert c8d_tree.inspect(name) == [], name


@LINUX_FD
def test_c8d_b_stray_entry_in_the_parent(c8d_tree):
    (c8d_tree.ilroot / "stray").mkdir()
    findings = c8d_tree.inspect("parent")
    assert len(findings) == 1 and "unexpected entries 'stray'" in findings[0], findings


@LINUX_FD
def test_c8d_c_file_in_records(c8d_tree):
    (c8d_tree.ilroot / "records" / "last-invocation").write_bytes(b"")
    findings = c8d_tree.inspect("records")
    assert len(findings) == 1 and "unexpected entries 'last-invocation'" in findings[0], findings


@LINUX_FD
def test_c8d_d_symlinked_child_is_an_unsafe_path(c8d_tree, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir(mode=0o700)
    os.rmdir(c8d_tree.ilroot / "records")
    os.symlink(elsewhere, c8d_tree.ilroot / "records")
    findings = c8d_tree.inspect("records")
    assert len(findings) == 1 and "unsafe path or failed observation" in findings[0], findings


@LINUX_FD
def test_c8d_e_wrong_mode(c8d_tree):
    os.chmod(c8d_tree.ilroot / "clean-exit", 0o750)
    findings = c8d_tree.inspect("clean-exit")
    assert len(findings) == 1 and "unexpected owner, group or mode" in findings[0], findings
    os.chmod(c8d_tree.ilroot / "clean-exit", 0o700)
    findings = c8d_tree.inspect("parent", mode=0o700)       # the parent is 0755, not 0700
    assert len(findings) == 1 and "unexpected owner, group or mode" in findings[0], findings


@LINUX_FD
def test_c8d_f_separate_leaf_mount(c8d_tree, monkeypatch):
    E = c8d_tree.E
    real = E._fd_mount_id
    leaf = os.stat(c8d_tree.ilroot / "records").st_ino
    monkeypatch.setattr(E, "_fd_mount_id",
                        lambda fd: "999999" if os.fstat(fd).st_ino == leaf else real(fd))
    findings = c8d_tree.inspect("records")
    assert len(findings) == 1 and "not on its parent directory's mount" in findings[0], findings
    assert c8d_tree.inspect("parent") == []                  # only the leaf moved


@LINUX_FD
@pytest.mark.parametrize("fault", ["listed", "getxattr-present", "getxattr-error"])
def test_c8d_g_posix_acl(c8d_tree, monkeypatch, fault):
    import errno as errno_module
    if fault == "listed":
        monkeypatch.setattr(os, "listxattr", lambda fd: ["system.posix_acl_access"])
        expected = "POSIX ACL present"
    elif fault == "getxattr-present":
        monkeypatch.setattr(os, "getxattr", lambda fd, name: b"\x02\x00\x00\x00")
        expected = "POSIX ACL present"
    else:
        def getxattr(fd, name):
            raise OSError(errno_module.EOPNOTSUPP, "not supported")
        monkeypatch.setattr(os, "getxattr", getxattr)
        expected = "cannot verify ACL absence"
    findings = c8d_tree.inspect("clean-exit")
    assert len(findings) == 1 and expected in findings[0], findings


def test_d_t9_clean_inventory_passes(host, monkeypatch):
    _inventory_case(host, monkeypatch, "none")
    prep = host.prepared()
    code, out, _ = host.commit(prep)
    assert code == 0, out


def test_d_t9_unlistable_proc_is_a_finding(tmp_path):
    E = load_enroll()
    accounts = {"daemon_uid": 1000, "reader_uid": 1001, "store_gid": 1000,
                "daemon_user": DAEMON, "reader_user": READER}
    findings = E._writer_inventory(tmp_path / "no-proc", lambda a: (0, ""), tmp_path,
                                   accounts=accounts)
    assert any("cannot list" in finding for finding in findings)


def test_d_t9_systemctl_failure_is_a_finding_and_own_children_excluded(tmp_path):
    E = load_enroll()
    proc = tmp_path / "proc"
    proc.mkdir()
    accounts = {"daemon_uid": 1000, "reader_uid": 1001, "store_gid": 1000,
                "daemon_user": DAEMON, "reader_user": READER}

    def broken(args):
        if args[0] == "show":
            return 1, ""
        raise OSError("no systemctl")

    findings = E._writer_inventory(proc, broken, tmp_path, accounts=accounts)
    assert sum("unreadable systemctl show output" in f for f in findings) == len(E.UNITS)
    assert any("list-units failed" in f for f in findings)

    (proc / "77").mkdir()
    (proc / "77" / "status").write_text(_status((1000,) * 4, (1000,) * 4))
    ok = E._writer_inventory(proc, lambda a: (0, "LoadState=not-found\nActiveState=inactive\n"
                                                 "UnitFileState=\n") if a[0] == "show" else (0, ""),
                             tmp_path, accounts=accounts, exclude=frozenset({77}))
    assert ok == []


# --------------------------------------------------------------------------- D-T10


@pytest.mark.parametrize("case", ["daemon_has_supplementary", "reader_in_store_gid",
                                  "stateread_extra_member", "reader_equals_daemon",
                                  "passwd_vs_nss_mismatch", "stateread_missing",
                                  "daemon_uid_alias", "malformed_passwd", "nis_entry"])
def test_d_t10_account_checks_refuse(host, case):
    reader = READER
    if case == "daemon_has_supplementary":
        host.group += "adm:x:4:jarvis-state\n"
    elif case == "reader_in_store_gid":
        host.group = host.group.replace("jarvis-state:x:1000:\n", "jarvis-state:x:1000:jarvis\n")
    elif case == "stateread_extra_member":
        host.group = host.group.replace("1002:jarvis", "1002:jarvis,bob")
    elif case == "reader_equals_daemon":
        reader = DAEMON
    elif case == "passwd_vs_nss_mismatch":
        host.nss = FakeNss(PASSWD.replace("jarvis-state:x:1000:1000", "jarvis-state:x:1009:1000"), GROUP)
    elif case == "stateread_missing":
        host.group = host.group.replace("jarvis-stateread:x:1002:jarvis\n", "")
    elif case == "daemon_uid_alias":
        host.passwd += "alias:x:1000:2000::/:/usr/sbin/nologin\n"
    elif case == "malformed_passwd":
        host.passwd += "broken:x:1\n"
    elif case == "nis_entry":
        host.passwd += "+::::::\n"
    before = host.snapshot()
    code, out, _ = host.run("prepare", "--daemon-user", DAEMON, "--reader-user", reader)
    assert code == 1 and "REFUSED:" in out, out
    assert host.snapshot() == before


# --------------------------------------------------------------------------- D-T11


def test_d_t11_commit_happy_path(host):
    prep = host.prepared()
    halt_before = (host.halt.read_bytes(), os.stat(host.halt).st_ino, os.stat(host.halt).st_mtime_ns)
    code, out, err = host.commit(prep)
    assert code == 0, out + err
    last = out.strip().splitlines()[-1]
    assert last.startswith("ENROLLED installation_id=") and "protocol=2" in last
    assert last == (f"ENROLLED installation_id={prep['installation_id']} protocol=2 epoch=1 "
                    "state=ACTIVE/ARMED witness=ARMED halted_by=HALT restart_block=PRESENT")
    assert "ALREADY ENROLLED" not in out
    assert (host.halt.read_bytes(), os.stat(host.halt).st_ino,
            os.stat(host.halt).st_mtime_ns) == halt_before
    assert_enrolled_end_state(host, prep)
    evidence = json.loads(out.strip().splitlines()[-2])
    assert evidence["entry_state"] == "S0"
    children = evidence["children"]
    assert children["13 verify daemon"]["sources"] == ["halt_file"]
    assert children["13 verify daemon"]["os_enforced"] is True
    assert children["13 verify reader"]["store_open_denied"] is True
    assert [step["step"] for step in evidence["steps"]] == [
        "8 intent", "9 create db", "10 p1", "11 witness", "12 active", "13 verify",
        "14 final inventory", "15 evidence"]
    assert set(os.listdir(host.store)) <= {host.db.name, host.witness.name,
                                           f"{host.db.name}-wal", f"{host.db.name}-shm"}


def test_d_t11_rerun_commit_is_already_enrolled(host):
    prep, _ = host.enrolled()
    before = host.snapshot()
    code, out, _ = host.commit(prep)
    assert code == 0 and out.strip().splitlines()[-1] == "ALREADY ENROLLED (verified)"
    assert host.snapshot() == before


# --------------------------------------------------------------------------- D-T12

CRASHES = {
    "after_intent": ("after_intent", False, "S1", "8 intent"),
    "after_db_create": ("after_db_create", False, "S2", "9 create db"),
    "p1_before_wal": ("p1_before_wal", False, "S2", "10 p1"),
    "p1_after_wal_pragma_before_read": ("p1_after_wal_pragma", False, "S2", "10 p1"),
    "p1_after_wal_switch_sidecars_left": ("p1_after_wal", True, "S2", "10 p1"),
    "p1_before_commit": ("p1_before_commit", False, "S2", "10 p1"),
    "after_p1_commit_before_close": ("p1_after_commit", False, "S3", "10 p1"),
    "witness_before_replace": (None, False, "S3", "11 witness"),
    "after_witness": ("witness_after_stage", False, "S4", "11 witness"),
    "active_after_wal_pragma_before_read": ("active_after_wal_pragma", False, "S4", "12 active"),
    "active_before_commit": ("active_before_commit", False, "S4", "12 active"),
    "active_crash_sidecars_left": ("active_after_commit", True, "S5", "12 active"),
    "after_active": ("after_active", False, "S5", "12 active"),
    "before_verify": ("before_verify", False, "S5", "13 verify"),
}


@pytest.mark.parametrize("case", list(CRASHES))
def test_d_t12_crash_then_resume(host, monkeypatch, case):
    point, leak, state, step = CRASHES[case]
    prep = host.prepared()
    if case == "witness_before_replace":
        real_replace = PolicyDirectory.replace
        calls = []

        def failing_replace(self, source, target):
            if target == host.witness.name and not calls:
                calls.append(target)
                raise InjectedCrash("witness_before_replace")
            return real_replace(self, source, target)

        monkeypatch.setattr(PolicyDirectory, "replace", failing_replace)
    host.fault, host.leak = point, leak
    code, out, err = host.commit(prep)
    assert code == 3, out + err
    assert out.strip().splitlines()[-1] == f"INTERRUPTED at step {step}; state {state}", out
    assert host.halt.exists()
    worker_code, _ = fresh_worker(host)
    assert worker_code == 78
    if leak:
        assert (host.store / f"{host.db.name}-wal").exists()
        assert (host.store / f"{host.db.name}-shm").exists()
    assert not list(host.store.glob(".*.tmp"))
    code, out, err = host.commit(prep)
    assert code == 0, out + err
    assert_enrolled_end_state(host, prep)


# --------------------------------------------------------------------------- D-T13


def _rewrite_manifest(host, **changes):
    path = host.anchor / binding.MANIFEST
    record = json.loads(path.read_bytes())
    record.update(changes)
    raw = binding.canonical(record)
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


@pytest.mark.parametrize("case", ["installed_other_bytes", "installed_partial_0600", "db_root_root_0600",
                                  "journal_present", "witness_tmp_left", "witness_tripped", "epoch2",
                                  "active_without_witness", "foreign_entry", "nonempty_bad_schema",
                                  "shm_without_wal", "manifest_uid_mismatch", "manifest_protocol1",
                                  "manifest_same_as_root"])
def test_d_t13_unrecognized_states(host, case):
    if case.startswith("manifest_"):
        prep = host.prepared()
        if case == "manifest_uid_mismatch":
            prep["manifest_sha256"] = _rewrite_manifest(host, daemon_uid=1009)
        elif case == "manifest_protocol1":
            raw = host.H["manifest_bytes"](host.db, 1000, 1000)
            (host.anchor / binding.MANIFEST).write_bytes(raw)
            prep["manifest_sha256"] = hashlib.sha256(raw).hexdigest()
        else:
            prep["manifest_sha256"] = _rewrite_manifest(host, mount_policy=binding.SAME_AS_ROOT)
        before = host.snapshot()
        code, out, _ = host.commit(prep)
        assert code == 1 and "REFUSED:" in out, out
        assert host.snapshot() == before
        return
    if case == "nonempty_bad_schema":
        prep = host.prepared()
        host.fault = "after_db_create"
        assert host.commit(prep)[0] == 3
        with sqlite3.connect(host.db) as connection:
            connection.execute("CREATE TABLE unrelated (x)")
        connection.close()
    else:
        prep, _ = host.enrolled()
    db = host.db.name
    if case == "installed_other_bytes":
        intent = json.loads(prep["intent"])
        (host.anchor / "INSTALLED").write_bytes(binding.canonical({**intent, "utc": "2020-01-01T00:00:00Z"}))
    elif case == "installed_partial_0600":
        PolicyDirectory.overrides["INSTALLED"] = (0, 0, 0o600)
    elif case == "db_root_root_0600":
        PolicyDirectory.overrides[db] = (0, 0, 0o600)
    elif case == "journal_present":
        (host.store / f"{db}-journal").write_bytes(b"")
    elif case == "witness_tmp_left":
        (host.store / f".{db}.witness.0123abcd.tmp").write_bytes(b"")
    elif case in ("witness_tripped", "epoch2"):
        record = json.loads(host.witness.read_bytes())
        record.update({"state": "TRIPPED"} if case == "witness_tripped" else {"epoch": 2})
        host.witness.write_bytes(binding.canonical(record))
    elif case == "active_without_witness":
        host.witness.unlink()
    elif case == "foreign_entry":
        (host.store / "notes.txt").write_bytes(b"")
    elif case == "shm_without_wal":
        (host.store / f"{db}-shm").write_bytes(b"")
    before = host.snapshot()
    code, out, _ = host.commit(prep)
    assert code == 4 and out.startswith("STOP:"), out
    assert host.snapshot() == before


# --------------------------------------------------------------------------- D-T14


def test_d_t14_no_production_reference():
    roots = ["core", "security", "infrastructure", "capabilities", "jarvis_platform", "tools"]
    needles = ("jarvis-safety-enroll", "jarvis-safety-maintenance", "_as_daemon")
    hits = []
    for root in roots:
        base = ENGINE / root
        if not base.exists():
            continue
        for path in base.rglob("*"):
            if not path.is_file() or "__pycache__" in path.parts or "deploy" in path.parts:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            hits += [f"{path}:{needle}" for needle in needles if needle in text]
    assert hits == []


# --------------------------------------------------------------------------- D-T15


def test_d_t15_never_writes_halt(host, monkeypatch):
    written = []
    for method in ("publish", "unlink", "replace"):
        real = getattr(PolicyDirectory, method)

        def spy(self, *args, _real=real, _method=method, **kwargs):
            written.append((_method, args[0] if _method != "replace" else (args[0], args[1])))
            return _real(self, *args, **kwargs)

        monkeypatch.setattr(PolicyDirectory, method, spy)
    real_unlink, real_replace = os.unlink, os.replace
    os_calls = []
    monkeypatch.setattr(os, "unlink", lambda path, *a, **k: os_calls.append(("unlink", str(path)))
                        or real_unlink(path, *a, **k))
    monkeypatch.setattr(os, "replace", lambda s, d, *a, **k: os_calls.append(("replace", str(s), str(d)))
                        or real_replace(s, d, *a, **k))
    flags = []
    real_assert_flag = host.H["assert_flag"]
    host.H["assert_flag"] = lambda name, fields: flags.append(name) or real_assert_flag(name, fields)
    before = set(p.name for p in host.anchor.iterdir()) | set(p.name for p in host.store.iterdir())
    host.enrolled()
    after = set(p.name for p in host.anchor.iterdir()) | set(p.name for p in host.store.iterdir())
    db = host.db.name
    assert after - before <= {"RESTART_BLOCK", binding.MANIFEST, "INSTALLED", db, f"{db}.witness",
                              f"{db}-wal", f"{db}-shm"}
    assert flags == ["RESTART_BLOCK", "INSTALLED"]
    published = [target for method, target in written if method == "publish"]
    assert published == [binding.MANIFEST, f"{db}.witness"]
    for method, target in written:
        names = target if isinstance(target, tuple) else (target,)
        assert binding.HALT not in names
        if method == "unlink":
            assert target.startswith(".") and target.endswith(".tmp")  # publish's own temp (N4)
        if method == "replace":
            assert target[0].startswith(".") and target[1] in (binding.MANIFEST, f"{db}.witness")
    assert all(Path(path).name != binding.HALT for call in os_calls for path in call[1:])
    assert host.halt.exists()
    # fd-count spy: no pinned directory is held when a child is forked.
    assert host.as_daemon_calls and all(active == 0 for _, _, active in host.as_daemon_calls)


def test_d_t15_ast_no_halt_write_path():
    tree = ast.parse(ENROLL.read_text(encoding="utf-8"))
    forbidden_calls = {"unlink", "remove", "rename", "replace", "rmdir", "removedirs", "truncate",
                       "symlink", "link", "chmod", "chown", "utime"}
    for node in ast.walk(tree):
        assert not (isinstance(node, ast.Constant) and node.value == "HALT"), "HALT literal"
        if isinstance(node, ast.Call):
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            assert name not in forbidden_calls, f"{name} call at line {node.lineno}"
            if name in ("publish", "assert_flag", "open"):
                for argument in node.args:
                    assert not (isinstance(argument, ast.Attribute) and argument.attr == "HALT"), \
                        f"HALT passed to {name} at line {node.lineno}"
    source = ENROLL.read_text(encoding="utf-8")
    for word in ("CREATE TABLE", "INSERT", "UPDATE"):
        assert word not in source
    # canonical( only for the RESTART_BLOCK fields and the INTENT rebuild/ack.
    lines = [line.strip() for line in source.splitlines() if "canonical(" in line]
    assert all("_restart_block_fields" in line or "INTENT" in line or "entry" in line
               for line in lines), lines
    assert "manifest_bytes(protocol=2" in source
    assert "MANIFEST_FIELDS))" not in source  # no manifest construction of its own


# --------------------------------------------------------------------------- D-T18


@pytest.mark.parametrize("argv", [
    [],
    ["unknown", "--daemon-user", DAEMON, "--reader-user", READER],
    ["prepare", "--daemon-user", DAEMON, "--reader-user", READER, "extra"],
    ["commit", "--daemon-user", DAEMON, "--reader-user", READER, "--manifest-sha256", "xyz",
     "--intent-utc", "2026-12-11T00:00:00Z", "--intent-sha256", "0" * 64],
    ["commit", "--daemon-user", DAEMON, "--reader-user", READER, "--manifest-sha256", "0" * 64],
    ["prepare", "--daemon-user", DAEMON, "--reader-user", READER, "--db", "/tmp/x.db"],
    ["prepare", "--daemon-user", DAEMON],
    ["prepare", "--daemon-user", DAEMON, "--daemon-user", DAEMON, "--reader-user", READER],
    ["prepare", "--daemon-user", "Bad User", "--reader-user", READER],
    ["commit", "--daemon-user", DAEMON, "--reader-user", READER, "--manifest-sha256", "0" * 64,
     "--intent-utc", "2026-12-11 00:00:00", "--intent-sha256", "0" * 64],
    ["prepare", "--daemon-user", DAEMON, "--reader-user", READER, "--manifest-sha256", "0" * 64],
    ["prepare", "--daemon", DAEMON, "--reader-user", READER],
    ["prepare", "-h"],
], ids=["no_subcommand", "unknown", "extra_arg", "bad_hex", "missing_required", "db_flag_given",
        "missing_reader", "duplicate_option", "bad_account", "bad_utc", "commit_option_on_prepare",
        "abbreviation", "help"])
def test_d_t18_usage_errors(host, argv):
    before = host.snapshot()
    code, out, _ = host.run(*argv)
    assert code == 2, out
    assert host.snapshot() == before


# --------------------------------------------------------------------------- D-T19


def test_d_t19_kernel_private_api_pinned():
    helper = load_helper()
    sig = lambda fn: str(inspect.signature(fn))  # noqa: E731
    assert sig(safety._verify_open) == "(current, directory, previous, sidecars, descriptors_before)"
    assert sig(safety._trip_sidecars) == "(current, directory, previous)"
    assert sig(safety._sqlite_descriptor_identities) == "()"
    assert sig(safety._read_db) == "(current)"
    assert sig(helper["_transition"]) == "(conn, current, operation, *, expected=None, epoch=1)"
    assert sig(helper["record_intent"]) == "(current, operation, host_key, utc, acknowledge)"
    assert sig(helper["stage_armed_witness"]) == "(current, epoch)"
    assert sig(helper["assert_flag"]) == "(name, fields)"
    assert sig(binding.manifest_bytes) == "(*, protocol, db, daemon_uid, store_gid, reader_uid)"
    for relative, expected in KERNEL_LF_SHA256.items():
        assert _lf_sha256(ENGINE / relative) == expected, (
            f"{relative} changed: re-review jarvis-safety-enroll (D-T19 trigger)")


# --------------------------------------------------------------------------- D-T20


def test_d_t20_helper_hash_pinned_and_checked(host, tmp_path, monkeypatch):
    E = host.E
    assert E.HELPER_SHA256 == HELPER_LF_SHA256 == _lf_sha256(MAINTENANCE)
    real = E
    fake_cp0708 = tmp_path / "app" / "deploy" / "cp0708"
    fake_cp0708.mkdir(parents=True)
    helper = fake_cp0708 / "jarvis-safety-maintenance"
    raw = MAINTENANCE.read_bytes().replace(b"\r\n", b"\n")
    executed = []
    for name in ("_check_load_paths", "_require_protected"):
        monkeypatch.setattr(real, name, lambda *a, **k: None)
    monkeypatch.setattr(real, "_cp0708", lambda: fake_cp0708)
    monkeypatch.setattr(real, "_exec_helper", lambda data, path: executed.append(data) or host.H)
    helper.write_bytes(raw + b"# modified\n")
    monkeypatch.setattr(E, "_load_helper", host.original["_load_helper"])
    before = host.snapshot()
    code, out, _ = host.prepare()
    assert code == 1 and "helper bytes differ from the reviewed SHA-256" in out
    assert executed == [] and host.snapshot() == before
    helper.write_bytes(raw)
    assert E._load_helper() is host.H and executed == [raw]


def test_d_t20_helper_load_executes_hashed_bytes_as_installed(tmp_path):
    E = load_enroll()
    raw = b"seen_name = __name__\nseen_file = __file__\n"
    namespace = E._exec_helper(raw, tmp_path / "h")
    assert namespace["seen_name"] == "_cp0708_installed"
    assert namespace["seen_file"] == str(tmp_path / "h")


def test_d_t20_helper_main_still_prepublication_only():
    helper = load_helper()
    assert "prepublication" in inspect.getsource(helper["main"])


# --------------------------------------------------------------------------- D-T21


def test_d_t21_verify(host):
    code, out, _ = host.verify()
    assert code == 1 and "NOT ENROLLED (no manifest)" in out
    prep = host.prepared()
    host.fault = "p1_after_commit"
    assert host.commit(prep)[0] == 3
    before = host.snapshot()
    code, out, _ = host.verify()
    assert code == 1 and out.strip().endswith("NOT ENROLLED (state S3)"), out
    assert host.snapshot() == before
    assert host.commit(prep)[0] == 0
    before = host.snapshot()
    code, out, _ = host.verify()
    assert code == 0 and out.strip().splitlines()[-1] == "VERIFIED", out
    assert host.snapshot() == before
    (host.store / "notes.txt").write_bytes(b"")
    before = host.snapshot()
    code, out, _ = host.verify()
    assert code == 4 and out.startswith("STOP:")
    assert host.snapshot() == before


def test_d_t21_verify_rejects_foreign_installed(host):
    prep, _ = host.enrolled()
    intent = json.loads(prep["intent"])
    (host.anchor / "INSTALLED").write_bytes(binding.canonical({**intent, "host_key": "f" * 32}))
    code, out, _ = host.verify()
    assert code == 4 and out.startswith("STOP:")


# --------------------------------------------------------------------------- D-T24


@pytest.mark.parametrize(("dumpable", "ptrace", "ok"), [
    ("1", "1", False), ("0", "1", True), ("2", "2", True), ("0", "3", True),
    ("0", "0", False), ("0", None, False), (None, "1", False), ("x", "1", False),
])
def test_d_t24_sysctl(host, dumpable, ptrace, ok):
    host.set_sysctl(dumpable, ptrace)
    if not ok:
        before = host.snapshot()
        code, out, _ = host.prepare()
        assert code == 1 and "REFUSED:" in out
        assert host.snapshot() == before
        return
    prep = host.prepared()
    code, out, _ = host.commit(prep)
    assert code == 0, out
    evidence = json.loads(out.strip().splitlines()[-2])
    assert evidence["suid_dumpable"] == int(dumpable) and evidence["ptrace_scope"] == int(ptrace)


# --------------------------------------------------------------------------- D-T25


@pytest.mark.parametrize(("env", "ok"), [
    (None, True),
    (b"JARVIS_HOME=/srv/jarvis\nJARVIS_DATA=/srv/jarvis/data\nJARVIS_STATE=/srv/jarvis/state\n", True),
    (b"# JARVIS_DATA=/elsewhere\nJARVIS_APP=/srv/jarvis/app\n", True),
    (b"JARVIS_DATA=/srv/jarvis/data2\n", False),
    (b"JARVIS_STATE=/var/state\n", False),
    (b'JARVIS_DATA="/srv/jarvis/data"\n', False),
    (b"export JARVIS_DATA=/srv/jarvis/data\n", False),
    (b"JARVIS_DATA=/srv/jarvis/data \n", False),
    (b"JARVIS_\\\nDATA=/x\n", False),
    (b"\xff\n", False),
])
def test_d_t25_env_file(host, env, ok):
    host.env = env
    before = host.snapshot()
    code, out, _ = host.prepare()
    if ok:
        assert code == 0, out
    else:
        assert code == 1 and "REFUSED:" in out
        assert host.snapshot() == before


def test_d_t25_env_file_owner_checked(tmp_path, monkeypatch):
    E = load_enroll()
    path = tmp_path / "jarvis.env"
    monkeypatch.setattr(E, "ENV_FILE", path)
    assert E._env_file() is None
    path.write_bytes(b"JARVIS_DATA=/srv/jarvis/data\n")
    if sys.platform == "linux" and os.geteuid() != 0:
        with pytest.raises(E.Refused, match="root:root 0644"):
            E._env_file()


# --------------------------------------------------------------------------- D-T26


def test_d_t26_evidence_record(host):
    prep = host.prepared()
    names_before = {p for p in host.tmp.rglob("*")}
    code, out, _ = host.commit(prep)
    assert code == 0
    line = out.strip().splitlines()[-2]
    assert '"acknowledgement":"operator-attested"' in line
    assert '"custody":"attested-not-verified"' in line
    evidence = json.loads(line)
    assert evidence["inputs"]["custodian_confirmation_sha256"] == CUSTODIAN
    assert evidence["inputs"]["custody_sha256"] == CUSTODY
    assert evidence["inputs"]["authorization"] == AUTHORIZATION
    assert evidence["hashes"]["manifest"] == prep["manifest_sha256"]
    assert evidence["hashes"]["installed"] == hashlib.sha256((host.anchor / "INSTALLED").read_bytes()).hexdigest()
    assert evidence["hashes"][host.witness.name] == hashlib.sha256(host.witness.read_bytes()).hexdigest()
    assert set(evidence["sources_sha256"]) == {"jarvis-safety-enroll", "jarvis-safety-maintenance",
                                                "core/safety.py", "core/safety_binding.py"}
    assert evidence["sources_sha256"]["jarvis-safety-maintenance"] == hashlib.sha256(
        MAINTENANCE.read_bytes()).hexdigest()
    assert evidence["sqlite_version"] == sqlite3.sqlite_version
    assert [entry["when"] for entry in evidence["b0"]] == [
        "initial", "before step 10 p1", "before step 11 witness", "before step 12 active",
        "before step 13 verify", "final"]
    names_after = {p for p in host.tmp.rglob("*")}
    created = {p.name for p in names_after - names_before}
    db = host.db.name
    assert created <= {"INSTALLED", db, f"{db}.witness", f"{db}-wal", f"{db}-shm"}, created


# --------------------------------------------------------------------------- D-T27


def _death_check(monkeypatch):
    import runpy
    namespace = runpy.run_path(str(DEATH_CHECK))
    return namespace["main"].__globals__


def _v2_interlock(tmp_path, monkeypatch, protocol):
    """The reviewed v2 death-check against an emulated enrollment; only the
    manager identity, the marker-directory descriptor and flock are emulated."""
    db, halt = setup_enrollment(tmp_path / "safety/s.db", tmp_path / "anchor/HALT", monkeypatch,
                                protocol=protocol)
    g = _death_check(monkeypatch)
    # Council r6 layout: one shared parent holding the record and marker children.
    ilroot = tmp_path / "varlib/jarvis-interlock-v2"
    record_dir, marker_dir = ilroot / "records", ilroot / "clean-exit"
    record_dir.mkdir(parents=True)
    marker_dir.mkdir()
    flags = []

    @contextmanager
    def pinned_records(policy):
        with binding.pin_directory(record_dir, private=True, mount_policy=policy) as directory:
            yield directory

    @contextmanager
    def marker_directory(current, reader, records_directory):
        class Markers:
            def names(self):
                return sorted(os.listdir(marker_dir))

            def claim(self, directory, target):
                os.rename(marker_dir / "marker", directory.path / target)
        yield Markers()

    def reader_identity(current):
        if current.protocol != 2:
            raise binding.BindingError("interlock v2 requires safety manifest protocol 2")
        return g["Reader"](current.reader_uid, current.reader_uid, "jarvis")

    for name, value in (("ILROOT", ilroot), ("RECORD_DIR", record_dir), ("MARKER_DIR", marker_dir),
                        ("pinned_records", pinned_records),
                        ("manager_identity", lambda unit, env: (env["INVOCATION_ID"], BOOT_ID)),
                        ("check_environment_files", lambda: None), ("_flock", lambda fd, t: None),
                        ("directory_entries", lambda d: sorted(os.listdir(d.path))),
                        ("open_marker_dir", marker_directory), ("reader_identity", reader_identity),
                        ("assert_flag", lambda name, fields: flags.append(name))):
        monkeypatch.setitem(g, name, value)
    env = {"JARVIS_CLEAN_EXIT_DIR": str(marker_dir)}
    return g, record_dir, marker_dir, env, flags


BOOT_ID = "01234567-89ab-cdef-0123-456789abcdef"


def test_d_t27_interlock_v2_accepts_protocol_2(tmp_path, monkeypatch):
    """Rewritten D-T27 (COUNCIL-b6r1-interlock-v2-r1 Condition 7, S-8/BF-e): protocol-2
    acceptance. The historical layout-v2 incompatibility no longer holds."""
    assert _lf_sha256(DEATH_CHECK) == DEATH_CHECK_LF_SHA256
    g, record_dir, marker_dir, env, flags = _v2_interlock(tmp_path, monkeypatch, 2)
    first, second = "0123456789abcdef0123456789abcdef", "fedcba9876543210fedcba9876543210"
    (record_dir / "last-invocation").write_bytes(g["record_bytes"]("RELEASED"))
    assert g["main"]([], {**env, "INVOCATION_ID": first}) == 0
    from core import interlock_marker
    (marker_dir / "marker").write_bytes(interlock_marker.marker_bytes(first, BOOT_ID))
    clean = {"SERVICE_RESULT": "success", "EXIT_CODE": "exited", "EXIT_STATUS": "0"}
    assert g["main"](["--post-stop"], {**env, "INVOCATION_ID": first, **clean}) == 0
    assert g["main"]([], {**env, "INVOCATION_ID": second}) == 0
    record = binding.read_record((record_dir / "last-invocation").read_bytes(), g["RECORD_FIELDS"])
    assert (record["state"], record["invocation_id"]) == ("PENDING", second)
    assert flags == [] and os.listdir(marker_dir) == []


def test_d_t27_interlock_v2_refuses_protocol_1(tmp_path, monkeypatch):
    """Protocol-1 refusal control: a v1 manifest never admits and opens an incident."""
    g, record_dir, _, env, flags = _v2_interlock(tmp_path, monkeypatch, 1)
    (record_dir / "last-invocation").write_bytes(g["record_bytes"]("RELEASED"))
    invocation = "0123456789abcdef0123456789abcdef"
    assert g["main"]([], {**env, "INVOCATION_ID": invocation}) == 1
    incident = json.loads((record_dir / f"incident-{invocation}").read_bytes())
    assert incident["class"] == "READER_IDENTITY" and "protocol 2" in incident["detail"]
    assert flags == ["HALT", "RESTART_BLOCK"]
    # The obsolete protocol-1 marker writer is gone.
    assert "write_clean_marker" not in g and "consume_marker" not in g


def test_d_t27_readme_documents_interlock_v2():
    text = (CP0708 / "README.md").read_text(encoding="utf-8")
    assert "The cp0708 layout-v2 restart interlock guards `jarvis-platform.service` only." in text
    assert "Layout v2 incompatibility" not in text
    assert "jarvis-safety-enroll" in text and "refuses while" in text


def test_i2_t21_enroll_refuses_the_installed_v2_interlock(host, monkeypatch):
    """Option U: C8(d) unchanged; the exact reviewed v2 drop-in, helpers and record are
    each refused by prepare (the D-T9 cases cover empty placeholders)."""
    _inventory_case(host, monkeypatch, "none")
    root = host.tmp / "fsroot"
    dropin = root / "etc/systemd/system/jarvis-platform.service.d/10-cp0708-interlock.conf"
    dropin.parent.mkdir(parents=True)
    dropin.write_bytes((CP0708 / "10-cp0708-interlock.conf").read_bytes())
    libexec = root / "usr/local/libexec"
    libexec.mkdir(parents=True)
    for name in ("jarvis-death-check", "jarvis-restart-block-check"):
        (libexec / name).write_bytes((CP0708 / name).read_bytes())
    code, out, _ = host.prepare()
    assert code == 1 and "REFUSED:" in out
    for needle in ("10-cp0708-interlock.conf", "jarvis-death-check", "jarvis-restart-block-check"):
        assert needle in out, needle

# --------------------------------------------------------------------------- D-T28 (emulated)


def test_d_t28_reader_able_to_read_store_stops(host):
    prep = host.prepared()
    host.reader_can_read = True
    code, out, _ = host.commit(prep)
    assert code == 4 and "post-commit live verification failed" in out
    assert "db_open_denied" in out


def test_d_t28_daemon_losing_store_write_stops(host):
    prep = host.prepared()
    host.daemon_write_denied = {host.witness.name}
    code, out, _ = host.commit(prep)
    assert code == 4 and "daemon store writes" in out


def test_d_t28_live_sidecars_checked_by_both_children(host):
    prep = host.prepared()
    host.fault, host.leak = "active_after_commit", True
    assert host.commit(prep)[0] == 3
    code, out, _ = host.commit(prep)
    assert code == 0, out
    evidence = json.loads(out.strip().splitlines()[-3])
    daemon = evidence["children"]["13 verify daemon"]["writable"]
    reader = evidence["children"]["13 verify reader"]["stat"]
    assert daemon["-wal"] is True and daemon["-shm"] is True
    assert reader == {"db": True, "witness": True, "-wal": True, "-shm": True}


# --------------------------------------------------------------------------- post-commit checks


def test_post_commit_live_check_failure_is_stop(host, monkeypatch):
    prep = host.prepared()
    real = safety._trip_sidecars
    calls = []

    def failing(current, directory, previous):
        calls.append(previous)
        if previous:  # the post-commit call carries the pre-transaction sidecars
            raise binding.BindingError("SQLite sidecar replaced during trip")
        return real(current, directory, previous)

    monkeypatch.setattr(safety, "_trip_sidecars", failing)
    code, out, _ = host.commit(prep)
    assert code == 4 and "post-commit live check failed at step 10 p1" in out


def test_pre_transaction_live_check_failure_is_interrupted(host, monkeypatch):
    prep = host.prepared()

    def failing(current, directory, previous):
        raise binding.BindingError("no newly observed matching SQLite file descriptor")

    monkeypatch.setattr(safety, "_trip_sidecars", failing)
    code, out, _ = host.commit(prep)
    assert code == 3 and out.strip().endswith("state S2")
    monkeypatch.undo()


def test_halt_removed_during_activation_is_stop(host, monkeypatch):
    prep = host.prepared()
    real = host.E._halt_and_block
    calls = []

    def flaky(ctx, current):
        calls.append(1)
        if len(calls) == 2:  # the post-commit re-check in step 12
            return False
        return real(ctx, current)

    monkeypatch.setattr(host.E, "_halt_and_block", flaky)
    code, out, _ = host.commit(prep)
    assert code == 4 and "HALT changed during enrollment" in out


def test_b0_finding_before_child_step_is_interrupted(host, monkeypatch):
    prep = host.prepared()
    calls = []

    def inventory(*args, **kwargs):
        calls.append(1)
        return ["process 99: real/effective/saved/fs uid [1000]"] if len(calls) == 2 else []

    monkeypatch.setattr(host.E, "_writer_inventory", inventory)
    code, out, _ = host.commit(prep)
    assert code == 3 and "B0 finding" in out and out.strip().endswith("state S2")


@pytest.mark.parametrize("change", ["removed", "rewritten"])
def test_halt_changed_before_final_inventory_is_stop(host, monkeypatch, change):
    """Emulated tmp HALT only (never a real one): a HALT change after the
    verify children is caught by the final inventory as STOP, never exit 0/1."""
    prep = host.prepared()
    real = host.E._verify_children

    def then_change(ctx):
        real(ctx)
        if change == "removed":
            host.halt.unlink()
        else:
            host.halt.write_bytes(b"changed")

    monkeypatch.setattr(host.E, "_verify_children", then_change)
    code, out, _ = host.commit(prep)
    assert code == 4 and "HALT changed during the run" in out, out

# --------------------------------------------------------------------------- review F-1, F-2


@pytest.mark.parametrize("child", ["_child_verify_reader", "_child_verify_daemon"])
def test_f1_step13_child_exception_is_stop(host, monkeypatch, child):
    prep = host.prepared()

    def broken(ctx, stage, *args):
        stage["name"] = "identity"
        raise binding.BindingError("reader holds the safety store group")

    monkeypatch.setattr(host.E, child, broken)
    code, out, _ = host.commit(prep)
    assert code == 4 and "post-commit live verification failed at step 13" in out, out
    # Still recognized S5 on disk; a later (fixed) run verifies it.
    monkeypatch.undo()


@pytest.mark.parametrize(("point", "step"), [("p1_after_commit", "10 p1"),
                                             ("active_after_commit", "12 active")])
def test_f2_post_commit_read_back_mismatch_is_stop(host, monkeypatch, point, step):
    prep = host.prepared()
    armed = []
    real_read = safety._read_db

    def hook(name):
        if name == point:
            armed.append(name)

    def lying_read(current):
        value = real_read(current)
        if armed:
            armed.clear()
            return (1, "PENDING", "ARMED")
        return value

    monkeypatch.setattr(host.E, "_interruption_point", hook)
    monkeypatch.setattr(safety, "_read_db", lying_read)
    code, out, _ = host.commit(prep)
    assert code == 4 and f"post-commit live check failed at step {step}" in out, out