"""cp0708 interlock v2: Linux (L) and Linux-root (LR) tests.

L runs on any Linux as an unprivileged user: real directory descriptors,
O_NOFOLLOW, link(2)/rename(2), a real bounded child and its process group.
LR runs only as root on a disposable VM under the A7 conditions (Council D-1:
recorded commit, CQ-11 command form, never the WSL2 host) and only when
JARVIS_INTERLOCK_LR=1 is set: real privilege drop, real assert_flag and the
real marker-directory policy against a throwaway UID. None of these run on
Windows; the hermetic logic is in tests/test_cp0708_interlock_v2.py.
"""

import json
import os
import runpy
import shutil
import stat
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

from core import interlock_marker, safety_binding as binding

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux descriptor semantics")

ENGINE = Path(__file__).resolve().parents[1]
CP0708 = ENGINE / "deploy" / "cp0708"
DEATH = CP0708 / "jarvis-death-check"
Y = "a" * 32
BOOT = "a18d8a38-6a4a-4961-91a0-dee9762e48e2"
LR = pytest.mark.skipif(
    sys.platform != "linux" or not hasattr(os, "geteuid") or os.geteuid() != 0
    or os.environ.get("JARVIS_INTERLOCK_LR") != "1",
    reason="LR: root on a disposable VM with JARVIS_INTERLOCK_LR=1 only")


def helper():
    return runpy.run_path(str(DEATH))["main"].__globals__


def interlock_parent(tmp_path):
    """The Council r6 layout: one shared parent (0755) holding the record and marker children."""
    parent = tmp_path / "jarvis-interlock-v2"
    parent.mkdir(mode=0o755, exist_ok=True)
    os.chmod(parent, 0o755)
    return parent


@pytest.fixture
def private_dir(tmp_path):
    path = interlock_parent(tmp_path) / "clean-exit"
    path.mkdir(mode=0o700)
    os.chmod(path, 0o700)
    boot = tmp_path / "boot_id"
    boot.write_text(BOOT + "\n")
    return path, str(boot)


def write(private_dir, **env):
    path, boot = private_dir
    return interlock_marker.write_clean_exit_marker(
        environ={"INVOCATION_ID": Y, **env}, boot_id_path=boot, directory=str(path))


# ---------------------------------------------------------------- L: marker writer (I2-T16)

def test_l_marker_written_atomically_and_privately(private_dir):
    path, _ = private_dir
    raw = write(private_dir)
    assert raw == interlock_marker.marker_bytes(Y, BOOT)
    assert os.listdir(path) == ["marker"]
    info = os.lstat(path / "marker")
    assert stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600
    assert (path / "marker").read_bytes() == raw


def test_l_marker_never_replaces_an_entry(private_dir):
    path, _ = private_dir
    (path / "marker").write_bytes(b"forged")
    with pytest.raises(interlock_marker.MarkerError, match="not empty"):
        write(private_dir)
    assert (path / "marker").read_bytes() == b"forged"


@pytest.mark.parametrize("fault", ["mode-0750", "symlinked-dir", "leftover-tmp", "bad-boot",
                                   "bad-invocation"])
def test_l_marker_refusals(private_dir, tmp_path, fault):
    path, boot = private_dir
    target = path
    if fault == "mode-0750":
        os.chmod(path, 0o750)
    if fault == "symlinked-dir":
        target = tmp_path / "alias"
        target.symlink_to(path)
    if fault == "leftover-tmp":
        (path / ".marker.x.tmp").write_bytes(b"")
    if fault == "bad-boot":
        Path(boot).write_text("not-a-boot-id\n")
    env = {"INVOCATION_ID": "X" * 32} if fault == "bad-invocation" else {"INVOCATION_ID": Y}
    with pytest.raises(interlock_marker.MarkerError):
        interlock_marker.write_clean_exit_marker(environ=env, boot_id_path=boot,
                                                 directory=str(target))
    assert "marker" not in os.listdir(path)


# ---------------------------------------------------------------- L: claim and validation (I2-T6/T7)

@pytest.fixture
def records(tmp_path):
    path = interlock_parent(tmp_path) / "records"
    path.mkdir(mode=0o700)
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    directory = binding.Directory(path, fd, binding.mount_id(fd))
    yield directory
    os.close(fd)


def claim_and_validate(private_dir, records, prepare):
    ns = helper()
    path, _ = private_dir
    prepare(path)
    mfd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        ns["MarkerDirectory"](mfd).claim(records, "claim-test")
    finally:
        os.close(mfd)
    reader = ns["Reader"](os.getuid(), os.getgid(), "test")
    return ns["validate_claim"](records, "claim-test", reader, Y, BOOT)


def test_l_valid_marker_is_claimed_and_accepted(private_dir, records, monkeypatch):
    monkeypatch.setattr(binding, "refuse_posix_acl", lambda fd, label: None)  # tmpfs may lack xattrs
    raw = claim_and_validate(private_dir, records, lambda path: write(private_dir))
    assert raw == interlock_marker.marker_bytes(Y, BOOT)
    assert os.listdir(private_dir[0]) == []


@pytest.mark.parametrize("kind", ["symlink", "fifo", "hardlink", "mode-0640", "directory",
                                  "oversized"])
def test_l_hostile_marker_entries_are_refused_never_followed(private_dir, records, tmp_path,
                                                             monkeypatch, kind):
    monkeypatch.setattr(binding, "refuse_posix_acl", lambda fd, label: None)
    secret = tmp_path / "secret"
    secret.write_bytes(interlock_marker.marker_bytes(Y, BOOT))
    os.chmod(secret, 0o600)

    def prepare(path):
        marker = path / "marker"
        if kind == "symlink":
            marker.symlink_to(secret)
        elif kind == "fifo":
            os.mkfifo(marker, 0o600)
        elif kind == "hardlink":
            os.link(secret, marker)
        elif kind == "directory":
            marker.mkdir(mode=0o700)
            (marker / "inner").write_bytes(b"x")
        else:
            marker.write_bytes(b" " * 600 if kind == "oversized"
                               else interlock_marker.marker_bytes(Y, BOOT))
            os.chmod(marker, 0o640 if kind == "mode-0640" else 0o600)

    started = time.monotonic()
    with pytest.raises(binding.BindingError):
        claim_and_validate(private_dir, records, prepare)
    assert time.monotonic() - started < 5                  # a FIFO never blocks the root reader
    assert secret.read_bytes() == interlock_marker.marker_bytes(Y, BOOT)   # never followed
    claimed = records.path / "claim-test"
    assert os.path.lexists(claimed)                        # preserved, not interpreted
    if kind == "directory":
        assert (claimed / "inner").read_bytes() == b"x"    # not traversed or removed


# ---------------------------------------------------------------- L: bounded children

def test_l_run_bounded_kills_the_whole_group_on_timeout(tmp_path):
    ns = helper()
    pidfile = tmp_path / "child.pid"
    script = f"sleep 60 & echo $! > {pidfile}; echo started; sleep 60"
    started = time.monotonic()
    done = ns["run_bounded"](["/bin/sh", "-c", script], input=b"", timeout=1.0, limit=4096)
    assert done.timed_out and time.monotonic() - started < 10
    descendant = int(pidfile.read_text())
    time.sleep(0.2)
    with pytest.raises(ProcessLookupError):
        os.kill(descendant, 0)


def test_l_run_bounded_output_limit(tmp_path):
    ns = helper()
    done = ns["run_bounded"](["/bin/sh", "-c", "yes"], input=b"", timeout=10.0, limit=4096)
    assert done.oversized and len(done.stdout) <= 4097


def test_l_trip_child_emits_one_bounded_json_line():
    """Without the protected /srv/jarvis/app (or as a non-reader) the child refuses,
    still with exactly one valid result line, and the parent never confirms."""
    ns = helper()
    request = json.dumps({"by": "jarvis-interlock", "reason": "test"}).encode("ascii")
    done = ns["run_bounded"]([sys.executable, "-I", "-B", "-S", "-c", ns["TRIP_CHILD"]],
                             input=request, timeout=30.0, limit=4096, cwd="/",
                             env={"PATH": "/usr/bin:/bin"})
    lines = done.stdout.split(b"\n")
    assert len(lines) == 2 and lines[1] == b""
    result = json.loads(lines[0])
    assert sorted(result) == ns["TRIP_RESULT_KEYS"]
    assert result["resuid"] == [os.getuid()] * 3 and result["pid"] > 0
    reader = ns["Reader"](os.getuid(), os.getgid(), "test")
    state, _ = ns["parse_trip_result"](done, reader)
    assert state == "UNCONFIRMED"


def test_l_read_cgroup_is_unified():
    ns = helper()
    try:
        path = ns["read_cgroup"]()
    except ns["CheckError"]:
        pytest.skip("host is not on a unified cgroup v2 hierarchy")
    assert path.startswith("/")


@pytest.mark.skipif(shutil.which("systemd-analyze") is None, reason="needs systemd-analyze")
def test_l_i2_t19_units_parse(tmp_path):
    units = tmp_path / "units"
    (units / "jarvis-platform.service.d").mkdir(parents=True)
    repo = ENGINE.parent
    shutil.copy(repo / "deploy/systemd/jarvis-platform.service", units)
    shutil.copy(CP0708 / "10-cp0708-interlock.conf", units / "jarvis-platform.service.d")
    shutil.copy(CP0708 / "jarvis-halt-alert@.service", units)
    done = subprocess.run(["systemd-analyze", "verify", "--man=no",
                           str(units / "jarvis-platform.service"),
                           str(units / "jarvis-halt-alert@jarvis-platform.service.service")],
                          capture_output=True, text=True, timeout=60,
                          env={**os.environ, "SYSTEMD_UNIT_PATH": f"{units}:"})
    syntax = [line for line in done.stderr.splitlines()
              if ("10-cp0708-interlock.conf" in line or "jarvis-halt-alert@" in line)
              and ("Unknown" in line or "Invalid" in line or "Failed to parse" in line)]
    assert syntax == [], done.stderr
    # Council r6 layout: the unit of record and the drop-in merge to exactly five write paths,
    # with the shared interlock parent as the sole interlock exception and the drop-in's marker
    # setting naming its clean-exit child.
    merged = [path for name in (units / "jarvis-platform.service",
                                units / "jarvis-platform.service.d" / "10-cp0708-interlock.conf")
              for line in name.read_text(encoding="ascii").splitlines()
              if line.startswith("ReadWritePaths=") for path in line.split("=", 1)[1].split()]
    assert sorted(merged) == sorted(["/srv/jarvis/app/workspace", "/srv/jarvis/data",
                                     "/srv/jarvis/backups", "/srv/jarvis-repos",
                                     "/var/lib/jarvis-interlock-v2"])
    dropin = (units / "jarvis-platform.service.d" / "10-cp0708-interlock.conf").read_text(
        encoding="ascii").splitlines()
    assert f"Environment=JARVIS_CLEAN_EXIT_DIR={interlock_marker.MARKER_DIR}" in dropin
    assert interlock_marker.MARKER_DIR == "/var/lib/jarvis-interlock-v2/clean-exit"


# ---------------------------------------------------------------- LR (root, disposable VM only)

THROWAWAY = 65534       # nobody:nogroup on Ubuntu 24.04


@LR
def test_lr_2_trip_child_credentials_are_exactly_the_reader():
    ns = helper()
    probe = ("import json, os\n"
             "caps = {k: v.strip() for k, _, v in (l.partition(':') for l in open('/proc/self/status'))"
             " if k in ('CapEff', 'CapPrm', 'CapAmb')}\n"
             "fds = sorted(int(n) for n in os.listdir('/proc/self/fd'))\n"
             # The environment execve received, from /proc/self/environ, not
             # os.environ: the probe is CPython, whose PEP 538 C-locale coercion
             # setenv()s LC_CTYPE=C.UTF-8 in-process (-I does not disable it).
             # Parsed strictly: NUL-terminated entries, none dropped, each must
             # hold '=', no duplicate names; unreadable or malformed -> no JSON.
             "with open('/proc/self/environ', 'rb') as f:\n"
             "    raw = f.read()\n"
             "if raw and not raw.endswith(b'\\0'):\n"
             "    raise SystemExit('environ not NUL-terminated: %r' % raw)\n"
             "entries = [e.decode('utf-8', 'surrogateescape') for e in raw.split(b'\\0')[:-1]]\n"
             "env = dict(e.split('=', 1) for e in entries)\n"
             "if len(env) != len(entries):\n"
             "    raise SystemExit('duplicate environ names: %r' % entries)\n"
             "print(json.dumps({'resuid': os.getresuid(), 'resgid': os.getresgid(),"
             " 'groups': os.getgroups(), 'caps': caps, 'cwd': os.getcwd(),"
             " 'env': env, 'fds': fds}))\n")
    keep = os.open("/dev/null", os.O_RDONLY)      # an inherited descriptor must not leak
    try:
        done = ns["run_bounded"](["/usr/bin/python3", "-I", "-B", "-S", "-c", probe], input=b"",
                                 timeout=10.0, limit=65536, user=THROWAWAY, group=THROWAWAY,
                                 extra_groups=[], umask=0o077, env={"PATH": "/usr/bin:/bin"},
                                 cwd="/")
    finally:
        os.close(keep)
    result = json.loads(done.stdout)
    assert result["resuid"] == [THROWAWAY] * 3 and result["resgid"] == [THROWAWAY] * 3
    assert result["groups"] == [] and result["cwd"] == "/"
    assert result["caps"] == {"CapEff": "0" * 16, "CapPrm": "0" * 16, "CapAmb": "0" * 16}
    assert result["env"] == {"PATH": "/usr/bin:/bin"}
    assert keep not in result["fds"] or keep <= 2


@pytest.fixture
def root_tree():
    base = Path("/var/lib") / f"jarvis-ilk-lr-{uuid.uuid4().hex}"
    base.mkdir(mode=0o755)
    os.chown(base, 0, 0)
    try:
        yield base
    finally:
        shutil.rmtree(base)


@LR
def test_lr_3_assert_flag_creates_but_never_replaces(root_tree, monkeypatch):
    anchor = root_tree / "anchor"
    anchor.mkdir(mode=0o755)
    monkeypatch.setattr(binding, "ANCHOR", anchor)
    ns = helper()
    ns["assert_flag"]("HALT", {"by": "lr"})
    info = os.lstat(anchor / "HALT")
    assert (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode), info.st_nlink) == (0, 0, 0o644, 1)
    (anchor / "RESTART_BLOCK").write_bytes(b"original\n")
    os.chmod(anchor / "RESTART_BLOCK", 0o644)
    ns["assert_flag"]("RESTART_BLOCK", {"by": "lr"})
    assert (anchor / "RESTART_BLOCK").read_bytes() == b"original\n"


@LR
def test_lr_1_marker_dir_policy_and_symlink_swap(root_tree, monkeypatch):
    ns = helper()
    # Council r6 custody fixture: the shared parent root:root 0755 with exactly records/
    # (root:root 0700) and clean-exit/ (reader 0700), both children pinned relative to it.
    ilroot = root_tree / "jarvis-interlock-v2"
    ilroot.mkdir(mode=0o755)
    os.chown(ilroot, 0, 0)
    os.chmod(ilroot, 0o755)
    marker_dir = ilroot / "clean-exit"
    marker_dir.mkdir(mode=0o700)
    os.chown(marker_dir, THROWAWAY, THROWAWAY)
    record_dir = ilroot / "records"
    record_dir.mkdir(mode=0o700)
    protected = root_tree / "protected"
    protected.write_bytes(b"root data\n")
    monkeypatch.setitem(ns, "ILROOT", ilroot)
    monkeypatch.setitem(ns, "RECORD_DIR", record_dir)
    monkeypatch.setitem(ns, "MARKER_DIR", marker_dir)
    current = binding.SafetyBinding(Path("/etc/jarvis/safety-manifest.json"), Path("/x/s.db"),
                                    Path("/x/s.db.witness"), Path("/etc/jarvis/HALT"), "0" * 32,
                                    1000, 1000, "0" * 64, binding.SAME_AS_ROOT, 2, THROWAWAY)
    reader = ns["Reader"](THROWAWAY, THROWAWAY, "nobody")
    with ns["pinned_records"](binding.SAME_AS_ROOT) as records:
        assert records.mount == records.interlock.mount
        # The swap: the "marker" entry is a symlink to a root file.
        os.symlink(protected, marker_dir / "marker")
        os.lchown(marker_dir / "marker", THROWAWAY, THROWAWAY)
        with ns["open_marker_dir"](current, reader, records) as markers:
            assert markers.names() == ["marker"]
            markers.claim(records, "claim-lr")
        with pytest.raises(binding.BindingError):
            ns["validate_claim"](records, "claim-lr", reader, Y, BOOT)
        assert os.path.islink(record_dir / "claim-lr")
    assert protected.read_bytes() == b"root data\n"
    os.chmod(marker_dir, 0o750)
    with ns["pinned_records"](binding.SAME_AS_ROOT) as records:
        with pytest.raises(binding.BindingError, match="owner or mode"):
            with ns["open_marker_dir"](current, reader, records):
                pass
