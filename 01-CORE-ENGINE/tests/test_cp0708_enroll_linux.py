"""WP-D Linux tests for jarvis-safety-enroll (CONTRACT-B6-R1 r2.4, 6 WP-D, 7.2 A7).

L  = Linux, any uid (D-T16 non-root, D-T22).
LR = Linux root on a disposable VM clone / CI-root only (D-T17, D-T23, D-T28,
     the 4.7 sidecar facts). They build a root-owned tree directly under "/"
     (monkeypatched binding.ANCHOR; never /etc/jarvis) and need the real
     accounts jarvis-state and jarvis plus group jarvis-stateread (Stage 2).
"""

import hashlib
import json
import os
import shutil
import signal
import sys
import tempfile
import types
from contextlib import contextmanager
from pathlib import Path

import pytest

if sys.platform != "linux":
    pytest.skip("Linux-only WP-D tests (run on clone A, CONTRACT-B6-R1 7.2 A7)",
                allow_module_level=True)

import fcntl  # noqa: E402

from core import safety, safety_binding as binding  # noqa: E402
from tests.test_cp0708_enroll import (  # noqa: E402
    CUSTODIAN, CUSTODY, DAEMON, READER, Host, load_enroll, load_helper, parse_prepare,
)

IS_ROOT = os.geteuid() == 0
nonroot = pytest.mark.skipif(IS_ROOT, reason="non-root Linux test (D-T16)")
root_only = pytest.mark.skipif(not IS_ROOT, reason=(
    "needs root on a disposable VM clone or CI-root (CONTRACT-B6-R1 7.2 A7); never a real host"))


@pytest.fixture
def host(tmp_path, monkeypatch, capsys):
    instance = Host(tmp_path, monkeypatch, capsys)
    yield instance
    instance.close_leaks()


# --------------------------------------------------------------------------- D-T16 (L)


@nonroot
def test_d_t16_real_as_daemon_without_privilege(host, monkeypatch):
    prep = host.prepared()
    host.fault = "after_db_create"
    assert host.commit(prep)[0] == 3  # S2 via the emulated runner
    E = host.E
    real = host.original["_as_daemon"]
    monkeypatch.setattr(E, "_as_daemon", real)
    ctx = types.SimpleNamespace(accounts={"daemon_uid": os.getuid() + 1, "store_gid": os.getgid() + 1,
                                          "reader_uid": os.getuid() + 2, "reader_gid": os.getgid() + 2,
                                          "stateread_gid": os.getgid() + 3}, current=None)
    with pytest.raises(E.ChildFailed) as caught:
        real(ctx, "daemon", lambda stage: {"ran": True}, "privilege probe")
    assert caught.value.stage == "privilege_drop"
    before = host.snapshot()
    code, out, _ = host.commit(prep)
    assert code == 4, out  # the state read itself cannot drop privileges: unrecognized
    assert host.snapshot() == before


# --------------------------------------------------------------------------- D-T22 (L)


def test_d_t22_anchor_lock_held_refuses(host, monkeypatch):
    E = host.E
    real_lock = host.original["_lock_anchor"]

    @contextmanager
    def real_fd_pin(path, **policy):
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            yield types.SimpleNamespace(fd=fd)
        finally:
            os.close(fd)

    stub = types.SimpleNamespace(ANCHOR=host.anchor, pin_directory=real_fd_pin)
    monkeypatch.setattr(E, "_lock_anchor", lambda b: real_lock(stub))
    held = os.open(host.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        before = host.snapshot()
        code, out, _ = host.prepare()
        assert code == 1 and "anchor lock" in out
        assert host.snapshot() == before
    finally:
        os.close(held)
    code, out, _ = host.prepare()
    assert code == 0, out


# --------------------------------------------------------------------------- LR fixtures


def _real_accounts(E):
    try:
        return E._accounts(DAEMON, READER)
    except E.Refused as exc:
        pytest.skip(f"Stage 2 accounts unavailable or not as designed: {exc}")
    except OSError as exc:
        pytest.skip(f"cannot read accounts: {exc}")


class RootTree:
    """A root-owned layout-v2 tree directly under / (anchor + store + state + data)."""

    def __init__(self, monkeypatch, capsys):
        self.mp, self.capsys = monkeypatch, capsys
        self.E = load_enroll()
        self.H = load_helper()
        self.accounts = _real_accounts(self.E)
        self.base = Path(tempfile.mkdtemp(prefix="b6r1-enroll-", dir="/"))
        try:
            self._setup(monkeypatch)
        except BaseException:
            shutil.rmtree(self.base, ignore_errors=True)
            raise

    def _setup(self, monkeypatch):
        os.chmod(self.base, 0o755)
        self.anchor = self.base / "etc-jarvis"
        self.srv = self.base / "srv"
        self.store = self.srv / "safety"
        self.state = self.srv / "state"
        self.data = self.srv / "data"
        for directory in (self.anchor, self.srv, self.store, self.state, self.data):
            directory.mkdir()
            os.chmod(directory, 0o755)
        os.chown(self.store, 0, self.accounts["store_gid"])
        os.chmod(self.store, binding.STORE_MODE_V2)
        os.chown(self.state, self.accounts["daemon_uid"], self.accounts["stateread_gid"])
        os.chmod(self.state, 0o710)
        self.halt = self.anchor / "HALT"
        self.halt.touch()
        os.chmod(self.halt, 0o644)
        self.db = self.store / "jarvis_safety.db"
        E = self.E
        monkeypatch.setattr(binding, "ANCHOR", self.anchor)
        monkeypatch.setattr(safety, "_LATCH_REASON", None)
        for name, value in (("DB_PATH", self.db), ("DATA_DIR", self.data), ("STATE_DIR", self.state),
                            ("ENV_FILE", self.anchor / "jarvis.env")):
            monkeypatch.setattr(E, name, value)
        # The test checkout is not /srv/jarvis/app: load the helper as a library
        # (same bytes, normal core import) and skip the app-tree ACL check.
        monkeypatch.setattr(E, "_load_helper", lambda: self.H)
        monkeypatch.setattr(E, "_require_app_acl_free", lambda b: None)
        self.kill_at = None
        monkeypatch.setattr(E, "_interruption_point", self._point)

    def _point(self, point):
        if point == self.kill_at:
            os.kill(os.getpid(), signal.SIGKILL)

    def run(self, *argv):
        self.capsys.readouterr()
        code = self.E.main(list(argv))
        captured = self.capsys.readouterr()
        return code, captured.out, captured.err

    def prepare(self):
        code, out, err = self.run("prepare", "--daemon-user", DAEMON, "--reader-user", READER)
        assert code == 0, out + err
        return parse_prepare(out)

    def commit(self, prep):
        return self.run("commit", "--daemon-user", DAEMON, "--reader-user", READER,
                        "--manifest-sha256", prep["manifest_sha256"], "--intent-utc", prep["utc"],
                        "--intent-sha256", prep["intent_sha256"], "--custody-sha256", CUSTODY,
                        "--continuous-custody-confirmed", "--no-prior-install",
                        "--custodian-confirmation-sha256", CUSTODIAN,
                        "--authorization", "Decision 47 clone A proof")

    def verify(self):
        return self.run("verify", "--daemon-user", DAEMON, "--reader-user", READER)

    def listing(self):
        """Store entries: owner, mode, links, inode, size, SHA-256 (-shm by identity only, F12)."""
        result = {}
        for name in sorted(os.listdir(self.store)):
            info = os.lstat(self.store / name)
            digest = (None if name.endswith("-shm")
                      else hashlib.sha256((self.store / name).read_bytes()).hexdigest())
            result[name] = (info.st_uid, info.st_gid, oct(info.st_mode & 0o7777), info.st_nlink,
                            info.st_ino, None if name.endswith("-shm") else info.st_size, digest)
        return result

    def anchor_hashes(self):
        return {name: hashlib.sha256((self.anchor / name).read_bytes()).hexdigest()
                for name in sorted(os.listdir(self.anchor))
                if (self.anchor / name).is_file()}

    def remove(self):
        shutil.rmtree(self.base, ignore_errors=True)


@pytest.fixture
def tree(monkeypatch, capsys):
    if not IS_ROOT:
        pytest.skip("needs root on a disposable VM clone or CI-root (A7)")
    instance = RootTree(monkeypatch, capsys)
    yield instance
    instance.remove()


def _binding_for(tree):
    accounts = tree.accounts
    return binding.SafetyBinding(tree.anchor / binding.MANIFEST, tree.db, Path(f"{tree.db}.witness"),
                                 tree.halt, "0" * 32, accounts["daemon_uid"], accounts["store_gid"],
                                 "0" * 64, binding.SELF_BIND, 2, accounts["reader_uid"])


def _proc_caps():
    caps = {}
    with open("/proc/self/status", encoding="ascii") as status:
        for line in status:
            key, _, value = line.partition(":")
            if key in ("CapInh", "CapPrm", "CapEff", "CapAmb", "CapBnd"):
                caps[key] = int(value, 16)
    return caps


# --------------------------------------------------------------------------- D-T17 (LR)


@root_only
def test_d_t17_real_child_identity(tree):
    E = tree.E
    ctx = types.SimpleNamespace(accounts=tree.accounts, current=_binding_for(tree))
    accounts = tree.accounts

    def identity(stage):
        return {"resuid": list(os.getresuid()), "resgid": list(os.getresgid()),
                "groups": sorted(os.getgroups()), "caps": _proc_caps(),
                "store_open_denied": E._denied(lambda: os.open(tree.store, os.O_RDONLY | os.O_DIRECTORY))}

    daemon = E._as_daemon(ctx, "daemon", identity, "D-T17 daemon")
    assert daemon["resuid"] == [accounts["daemon_uid"]] * 3
    assert daemon["resgid"] == [accounts["store_gid"]] * 3
    assert daemon["groups"] == [accounts["store_gid"]]
    assert all(daemon["caps"][key] == 0 for key in ("CapInh", "CapPrm", "CapEff", "CapAmb"))
    assert daemon["store_open_denied"] is False  # the writer pins the store (group rwx)
    reader = E._as_daemon(ctx, "reader", identity, "D-T17 reader")
    assert reader["resuid"] == [accounts["reader_uid"]] * 3
    assert accounts["store_gid"] not in reader["groups"] + reader["resgid"]
    assert all(reader["caps"][key] == 0 for key in ("CapInh", "CapPrm", "CapEff", "CapAmb"))
    assert reader["store_open_denied"] is True  # EACCES on the 1771 store


@root_only
def test_sidecar_facts_after_wal_switch(tree):
    """4.7 UNVERIFIED items (A7 record): sidecars exist at the pre-transaction
    check and are created jarvis-state:jarvis-state 0660 by the daemon child."""
    E = tree.E
    # Reproduce the step-10 open on a scratch DB in the same store as the daemon.
    ctx = types.SimpleNamespace(accounts=tree.accounts, current=_binding_for(tree))
    scratch = tree.store / "sidecar-probe.db"
    fd = os.open(scratch, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.fchown(fd, 0, tree.accounts["store_gid"])
    os.fchmod(fd, 0o660)
    os.close(fd)
    try:
        def probe(stage):
            import sqlite3
            conn = sqlite3.connect(f"{scratch.as_uri()}?mode=rw", uri=True, isolation_level=None)
            try:
                after_switch = conn.execute("PRAGMA journal_mode=WAL").fetchone()[0]
                before_read = sorted(p.name for p in tree.store.glob("sidecar-probe.db-*"))
                conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
                facts = {}
                for suffix in ("-wal", "-shm"):
                    info = os.stat(f"{scratch}{suffix}")
                    facts[suffix] = [info.st_uid, info.st_gid, info.st_mode & 0o7777, info.st_nlink]
                return {"mode": after_switch, "sidecars_right_after_switch": before_read, "facts": facts}
            finally:
                conn.close()

        result = E._as_daemon(ctx, "daemon", probe, "sidecar probe")
        print("A7 sidecar facts:", json.dumps(result))
        expected = [tree.accounts["daemon_uid"], tree.accounts["store_gid"], 0o660, 1]
        assert result["mode"] == "wal"
        assert result["facts"] == {"-wal": expected, "-shm": expected}
    finally:
        for suffix in ("", "-wal", "-shm", "-journal"):
            Path(f"{scratch}{suffix}").unlink(missing_ok=True)


# --------------------------------------------------------------------------- D-T23 / D-T28 (LR)


@root_only
def test_real_enrollment_verify_and_access(tree):
    prep = tree.prepare()
    code, out, err = tree.commit(prep)
    assert code == 0, out + err
    assert out.strip().splitlines()[-1].startswith(f"ENROLLED installation_id={prep['installation_id']}")
    listing = tree.listing()
    accounts = tree.accounts
    # listing() returns (uid, gid, mode, nlink, inode, size, sha256) since REVIEW-D2 N-4; the ownership
    # contract is the first four fields (clone A A7, 2026-12-11).
    assert listing["jarvis_safety.db"][:4] == (0, accounts["store_gid"], "0o660", 1)
    assert listing["jarvis_safety.db.witness"][:4] == (accounts["daemon_uid"], accounts["store_gid"], "0o640", 1)
    assert set(listing) <= {"jarvis_safety.db", "jarvis_safety.db.witness", "jarvis_safety.db-wal",
                            "jarvis_safety.db-shm"}
    code, out, _ = tree.verify()
    assert code == 0 and out.strip().splitlines()[-1] == "VERIFIED"
    evidence = json.loads(out.strip().splitlines()[-2])
    daemon = evidence["children"]["13 verify daemon"]  # D-T28
    reader = evidence["children"]["13 verify reader"]
    assert daemon["sources"] == ["halt_file"] and daemon["os_enforced"] is True
    assert all(daemon["writable"].values())
    assert all(reader["stat"].values())
    assert reader["store_open_denied"] and reader["db_open_denied"] and reader["witness_open_denied"]
    assert not any(reader["writable"].values()) and reader["anchor_writable"] is False
    assert os.stat(tree.halt).st_mode & 0o7777 == 0o644
    print("A11 store listing:", json.dumps(listing))


@root_only
@pytest.mark.parametrize(("point", "state"), [
    ("p1_after_wal_pragma", "S2"),   # (a0) after the successful WAL pragma, before the schema read
    ("p1_after_wal", "S2"),          # (a) after the schema read
    ("p1_after_commit", "S3"),       # (b) after the P1 COMMIT, before close
    ("active_after_commit", "S5"),   # (c) after the ACTIVE COMMIT, before close
])
def test_d_t23_real_sigkill_resume(tree, point, state):
    prep = tree.prepare()
    tree.kill_at = point
    code, out, err = tree.commit(prep)
    assert code == 3, out + err
    assert out.strip().endswith(f"state {state}"), out
    print(f"D-T23 {point}: {out.strip().splitlines()[-1]}; store {json.dumps(tree.listing())}")
    tree.kill_at = None
    code, out, err = tree.commit(prep)
    assert code == 0, out + err
    lines = out.strip().splitlines()
    enrolled = f"ENROLLED installation_id={prep['installation_id']} protocol=2 epoch=1"
    if state == "S5":
        assert lines[-1] == "ALREADY ENROLLED (verified)" and lines[-2].startswith(enrolled), out
    else:
        assert lines[-1].startswith(enrolled), out
    code, out, _ = tree.verify()
    assert code == 0 and out.strip().splitlines()[-1] == "VERIFIED"
    evidence = json.loads(out.strip().splitlines()[-2])
    assert evidence["children"]["13 verify daemon"]["sources"] == ["halt_file"]
    assert tree.halt.exists()
    with binding.pin_directory(binding.ANCHOR) as anchor:
        assert binding.verified_flag(anchor, "HALT")
        assert binding.verified_flag(anchor, "RESTART_BLOCK")


@root_only
def test_d_t23_hot_journal_stops(tree):
    prep = tree.prepare()
    tree.kill_at = "p1_before_wal"
    code, out, _ = tree.commit(prep)
    assert code == 3 and out.strip().endswith("state S2"), out
    tree.kill_at = None
    journal = Path(f"{tree.db}-journal")
    journal.write_bytes(b"\0" * 512)
    os.chown(journal, tree.accounts["daemon_uid"], tree.accounts["store_gid"])
    os.chmod(journal, 0o660)
    before, anchor_before = tree.listing(), tree.anchor_hashes()
    code, out, _ = tree.commit(prep)
    assert code == 4 and out.startswith("STOP:")
    assert tree.listing() == before
    assert tree.anchor_hashes() == anchor_before
