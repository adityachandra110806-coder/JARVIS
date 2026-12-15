"""cp0708 interlock v2: Linux-root integration on an enrolled disposable clone.

COUNCIL-b6r1-interlock-v2-r2 Condition 1. Runs only as root on Linux with
JARVIS_INTERLOCK_INTEGRATION=1, on an authorized diagnostic clone with the
reviewed interlock installed (runbook Stage 9i). It is deliberately NOT in
tests/test_cp0708_interlock_v2_linux.py, so the formal Clone A A7 command
(`-k test_lr_` on that file, Condition 8) still selects exactly the three LR
tests. It never runs on Windows or the WSL2 host.

Required environment (the fixture's known state; nothing is guessed):
  JARVIS_INTERLOCK_INTEGRATION=1
  JARVIS_INTERLOCK_EXPECT_STATUS_RC   expected `--status` exit (0 or 2)
  JARVIS_INTERLOCK_EXPECT_INCIDENTS   expected incident count in the census
  JARVIS_INTERLOCK_EXPECT_FLAGS       comma list of flags verified present (e.g. HALT,RESTART_BLOCK)
Opt-in, because they act:
  JARVIS_INTERLOCK_INTEGRATION_TRIP=1   the real TRIP child requests TRIP from the real writer
  JARVIS_INTERLOCK_INTEGRATION_START=1  starts jarvis-platform.service once (HALT must be asserted)

A transient unit under another name supplies sandbox evidence only. The
correlated incident whose TRIP reaches the real writer through the literal
OnFailure instance needs an admitted run (the reviewed admission fixture of
Condition 4); that row belongs to the kit (A27i / D-IL-ARMED).

Council COUNCIL-b6r1-interlock-v2-r6 section 3: the `test_r6_` cases are a
separately gated Linux-root gate (select them with `-k test_r6_`; deselect them
from the r2 integration run with `-k 'not test_r6_'`). They run only with
JARVIS_INTERLOCK_R6=1 as well, on the authorized enrolled diagnostic clone
(systemd 255, unified cgroup v2, real HALT and RESTART_BLOCK held and verified,
the r6 candidate installed through Stage 9i, a known RELEASED record), never on
the WSL2 host. Required environment for the admission case:
  JARVIS_INTERLOCK_R6_UNIT             transient unit name (the literal test unit identity)
  JARVIS_INTERLOCK_R6_ADMIT            reviewed, pinned transient admission derivative (ExecStartPre=+,
                                       no arguments): the r2 admission fixture with only the literal
                                       test unit identity adapted
  JARVIS_INTERLOCK_R6_ADMIT_SHA256     its pinned SHA-256
  JARVIS_INTERLOCK_R6_POSTSTOP         reviewed, pinned transient post-stop derivative (ExecStopPost=+,
                                       argument --post-stop), likewise adapted only in the unit identity
  JARVIS_INTERLOCK_R6_POSTSTOP_SHA256  its pinned SHA-256
The transient unit carries the full effective platform namespace settings (the
reviewed unit of record plus the drop-in's environment and write path), keeps
User=jarvis/Group=jarvis for the inert main (the kit's probe daemon), and runs
admission and post-stop as real `+` commands. The negative mount control runs
no admission: it proves the candidate's own record and marker pins refuse a
child bind mount before any record transition, and opens no incident.
"""

import ctypes
import hashlib
import json
import os
import re
import runpy
import select
import stat
import struct
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parents[1]
CP0708 = ENGINE / "deploy" / "cp0708"
LX = Path("/usr/local/libexec")
HELPER = LX / "jarvis-death-check"
ALERT_INSTANCE = "jarvis-halt-alert@jarvis-platform.service.service"
PLATFORM = "jarvis-platform.service"
# Council COUNCIL-b6r1-interlock-v2-r6 layout.
ILROOT = Path("/var/lib/jarvis-interlock-v2")
RECDIR = ILROOT / "records"
MARKDIR = ILROOT / "clean-exit"

pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or not hasattr(os, "geteuid") or os.geteuid() != 0
    or os.environ.get("JARVIS_INTERLOCK_INTEGRATION") != "1",
    reason="root on an authorized disposable Linux clone with JARVIS_INTERLOCK_INTEGRATION=1 only")


def run(argv, timeout=120, check=True):
    done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                          env={"PATH": "/usr/bin:/bin", "SYSTEMD_PAGER": "", "LC_ALL": "C"})
    if check and done.returncode != 0:
        raise AssertionError(f"{argv[:3]} exit {done.returncode}: {done.stderr}")
    return done


def alert_service_properties():
    """The reviewed alert unit's [Service] settings, except ExecStart, as -p arguments."""
    text = (CP0708 / "jarvis-halt-alert@.service").read_text(encoding="ascii")
    section = text[text.index("[Service]"):].splitlines()[1:]
    props = [line for line in section if line and not line.startswith(("#", "ExecStart="))]
    assert not [p for p in props if p.split("=")[0] in ("ProtectSystem", "ReadWritePaths")]
    return [arg for prop in props for arg in ("-p", prop)]


def in_alert_sandbox(argv, timeout=180):
    """argv inside a transient unit with the alert unit's exact execution properties."""
    unit = f"jarvis-ilk-int-{uuid.uuid4().hex[:12]}.service"
    return run(["systemd-run", "--unit", unit, "--wait", "--pipe", "--collect", "--quiet",
                *alert_service_properties(), "--", *argv], timeout=timeout, check=False)


def cursor():
    out = run(["journalctl", "--show-cursor", "-n", "0", "-q"]).stdout
    lines = [line for line in out.splitlines() if line.startswith("-- cursor: ")]
    assert len(lines) == 1, out
    return lines[0][len("-- cursor: "):]


def journal_after(position, unit):
    done = run(["journalctl", f"--after-cursor={position}", "-u", unit, "-o", "cat", "-q",
                "--no-pager"])
    return done.stdout


def lf_sha256(path):
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


# ------------------------------------------------------------------ installed configuration

def test_integration_installed_bytes_and_effective_alert_properties():
    for name, installed in (("jarvis-death-check", HELPER),
                            ("jarvis-restart-block-check", LX / "jarvis-restart-block-check"),
                            ("jarvis-halt-alert@.service",
                             Path("/etc/systemd/system/jarvis-halt-alert@.service")),
                            ("10-cp0708-interlock.conf",
                             Path("/etc/systemd/system/jarvis-platform.service.d/"
                                  "10-cp0708-interlock.conf"))):
        assert lf_sha256(installed) == lf_sha256(CP0708 / name), name
    props = ["ProtectSystem", "ReadWritePaths", "NoNewPrivileges", "RestrictAddressFamilies",
             "PrivateTmp", "PrivateDevices", "ProtectHome", "Wants", "Requires", "BindsTo",
             "After", "User", "Group"]
    out = run(["systemctl", "show", *[f"--property={p}" for p in props], "--",
               ALERT_INSTANCE]).stdout
    shown = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
    assert shown["ProtectSystem"] == "no" and shown["ReadWritePaths"] == ""
    assert shown["NoNewPrivileges"] == "yes" and shown["RestrictAddressFamilies"] == "AF_UNIX"
    for key in ("Wants", "Requires", "BindsTo"):
        assert "jarvis-state-writer" not in shown.get(key, ""), (key, shown.get(key))


# ------------------------------------------------------------------ sandbox: status and pins

def test_integration_status_under_the_alert_sandbox():
    expected_rc = int(os.environ["JARVIS_INTERLOCK_EXPECT_STATUS_RC"])
    expected_incidents = int(os.environ["JARVIS_INTERLOCK_EXPECT_INCIDENTS"])
    done = in_alert_sandbox([str(HELPER), "--status"])
    output = done.stdout + done.stderr
    assert "JARVIS-INTERLOCK-CHECK-ERROR" not in output, output
    assert done.returncode == expected_rc, output
    status = [line for line in output.splitlines() if line.startswith("JARVIS-INTERLOCK-STATUS ")]
    assert len(status) == 1 and f" incidents={expected_incidents} " in status[0], output


PIN_PROBE = r"""
import json, runpy, sys
ns = runpy.run_path("/usr/local/libexec/jarvis-safety-maintenance", run_name="_cp0708_installed")
binding = ns["binding"]
helper = runpy.run_path("/usr/local/libexec/jarvis-death-check", run_name="_ilk_integration")
current = binding.load_binding()
out = {"protocol": current.protocol, "policy": current.mount_policy}
with binding.pin_directory(binding.ANCHOR) as anchor:
    out["anchor_mount"] = anchor.mount
    out["flags"] = {n: binding.verified_flag(anchor, n) for n in ("HALT", "RESTART_BLOCK")}
# Council r6: the candidate's own shared-parent pin and descriptor-relative child opens.
with helper["pinned_records"](current.mount_policy) as records:
    out["interlock_mount"] = records.interlock.mount
    out["record_mount"] = records.mount
    reader = helper["reader_identity"](current)
    with helper["open_marker_dir"](current, reader, records) as markers:
        out["marker_entries"] = len(markers.names())
print(json.dumps(out, sort_keys=True))
"""


def test_integration_flag_and_record_pins_under_the_alert_sandbox():
    expected = set(filter(None, os.environ["JARVIS_INTERLOCK_EXPECT_FLAGS"].split(",")))
    done = in_alert_sandbox(["/usr/bin/python3", "-I", "-B", "-S", "-c", PIN_PROBE])
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout)
    assert result["protocol"] == 2
    assert {name for name, present in result["flags"].items() if present} == expected
    assert result["record_mount"] == result["interlock_mount"]
    # Recorded for the evidence: the mount IDs every pin observed inside the sandbox.
    print("PIN-MOUNTS", json.dumps(result, sort_keys=True))


TRIP_PROBE = r"""
import json, runpy, sys
runpy.run_path("/usr/local/libexec/jarvis-safety-maintenance", run_name="_cp0708_installed")
ns = runpy.run_path("/usr/local/libexec/jarvis-death-check", run_name="_ilk_integration")
current = ns["binding"].load_binding()
incident = {"incident_id": sys.argv[1], "class": "LR_INTEGRATION"}
state, detail = ns["trip_via_writer"](current, incident)
print(json.dumps({"state": state, "detail": detail}))
"""


@pytest.mark.skipif(os.environ.get("JARVIS_INTERLOCK_INTEGRATION_TRIP") != "1",
                    reason="requests a real TRIP: JARVIS_INTERLOCK_INTEGRATION_TRIP=1 only")
def test_integration_real_trip_child_from_the_alert_sandbox():
    position = cursor()
    incident_id = uuid.uuid4().hex
    done = in_alert_sandbox(["/usr/bin/python3", "-I", "-B", "-S", "-c", TRIP_PROBE, incident_id])
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout.strip().splitlines()[-1])
    detail = result["detail"]
    assert result["state"] == "CONFIRMED", detail
    for needle in ("code=TRIPPED", "groups=[]", "fds=[]", "nonewprivs=1", "delivered=YES",
                   "caps={'CapAmb': '0000000000000000', 'CapEff': '0000000000000000', "
                   "'CapPrm': '0000000000000000'}"):
        assert needle in detail, (needle, detail)
    fields = dict(item.split("=", 1) for item in detail.split(" ") if "=" in item)
    time.sleep(1)
    writer = journal_after(position, "jarvis-state-writer.service")
    lines = [line for line in writer.splitlines() if line.startswith("STATE-WRITER-TRIP ")
             and f"peer_pid={fields['peer_pid']}" in line
             and f"correlation_id={fields['correlation_id']}" in line]
    assert len(lines) == 1, writer
    assert "code=TRIPPED" in lines[0]
    print("WRITER-PEER", lines[0])


# ------------------------------------------------------------------ the literal OnFailure instance

@pytest.mark.skipif(os.environ.get("JARVIS_INTERLOCK_INTEGRATION_START") != "1",
                    reason="starts the platform unit: JARVIS_INTERLOCK_INTEGRATION_START=1 only")
def test_integration_literal_onfailure_instance_journal_only_refusal():
    flags = set(filter(None, os.environ["JARVIS_INTERLOCK_EXPECT_FLAGS"].split(",")))
    assert "HALT" in flags, "this row runs only with HALT asserted (the main process never runs)"
    record_dir = RECDIR
    before = sorted(os.listdir(record_dir))
    position = cursor()
    start = run(["systemctl", "start", PLATFORM], check=False)
    assert start.returncode != 0
    invocation = run(["systemctl", "show", "--property=InvocationID", "--value", "--",
                      PLATFORM]).stdout.strip()
    deadline = time.monotonic() + 120
    alert = ""
    while time.monotonic() < deadline:
        alert = journal_after(position, ALERT_INSTANCE)
        if "JARVIS-INTERLOCK-TERMINAL" in alert:
            state = run(["systemctl", "show", "--property=ActiveState", "--value", "--",
                         ALERT_INSTANCE]).stdout.strip()
            if state in ("inactive", "failed"):
                break
        time.sleep(1)
    platform = journal_after(position, PLATFORM)
    try:
        assert len([line for line in platform.splitlines()
                    if line.startswith("JARVIS-HALT-REFUSAL: /etc/jarvis/HALT present")]) == 1
        assert (f"JARVIS-INTERLOCK-REFUSED-START unit={PLATFORM} invocation={invocation} "
                f"flag=HALT precommand=unit-halt-line status=3") in platform, platform
        terminals = [line for line in alert.splitlines()
                     if line.startswith("JARVIS-INTERLOCK-TERMINAL ")]
        assert len(terminals) == 1, alert
        assert f"invocation={invocation} class=REFUSED_START rc=0" in terminals[0], alert
        assert "JARVIS-INTERLOCK-INCIDENT" not in alert + platform
        # Condition 2: lock files may appear; every other record entry is unchanged.
        after = sorted(os.listdir(record_dir))
        locks = {".lock", ".handler.lock"}
        assert [n for n in after if n not in locks] == [n for n in before if n not in locks]
    finally:
        run(["systemctl", "reset-failed", "--", PLATFORM], check=False)


# ------------------------------------------------------------------ Council r6 (separately gated)

R6 = pytest.mark.skipif(os.environ.get("JARVIS_INTERLOCK_R6") != "1",
                        reason="Council r6 Linux-root gate: JARVIS_INTERLOCK_R6=1 only")
REPO = ENGINE.parent
BASE_UNIT = REPO / "deploy" / "systemd" / "jarvis-platform.service"
DROPIN = CP0708 / "10-cp0708-interlock.conf"
R6_WRITE_PATHS = ("/srv/jarvis/app/workspace", "/srv/jarvis/data", "/srv/jarvis/backups",
                  "/srv/jarvis-repos", "/var/lib/jarvis-interlock-v2")
LEGACY_DIRS = ("/var/lib/jarvis-interlock", "/var/lib/jarvis-clean-exit")
MARKER_ENV = "JARVIS_CLEAN_EXIT_DIR=/var/lib/jarvis-interlock-v2/clean-exit"
# The kit's inert main (probe_daemon.py) and its root-written mode file.
PROBE_EXEC = ("/srv/jarvis/venv/bin/python", "-B", "/opt/b6r1proof/probe_daemon.py",
              "--mode-file", "/run/b6r1-probe-mode")
MODE_FILE = Path("/run/b6r1-probe-mode")
FIXTURE_ANCHOR = Path("/var/lib/b6r1-proof-anchor")
EXCLUDED_SERVICE_KEYS = ("Type", "ExecStartPre", "ExecStart", "ExecStopPost", "Restart",
                         "RestartSec", "RestartPreventExitStatus")
NAMESPACE_PROPS = (
    "PrivateTmp", "ProtectSystem", "ProtectHome", "PrivateDevices", "ReadWritePaths",
    "ReadOnlyPaths", "InaccessiblePaths", "BindPaths", "BindReadOnlyPaths", "TemporaryFileSystem",
    "PrivateMounts", "MountAPIVFS", "ProtectKernelTunables", "ProtectKernelModules",
    "ProtectKernelLogs", "ProtectControlGroups", "ProtectClock", "ProtectHostname", "ProtectProc",
    "ProcSubset", "PrivateUsers", "PrivateNetwork", "PrivateIPC", "RootDirectory", "RootImage",
    "NoNewPrivileges", "RestrictSUIDSGID", "RestrictNamespaces", "LockPersonality",
    "CapabilityBoundingSet", "AmbientCapabilities", "SystemCallArchitectures",
    "RestrictAddressFamilies", "User", "Group", "DynamicUser", "SupplementaryGroups",
    "WorkingDirectory", "UMask")
MOUNT_OVERRIDE_PROPS = ("ReadOnlyPaths", "InaccessiblePaths", "BindPaths", "BindReadOnlyPaths",
                        "TemporaryFileSystem")

MOUNT_PROBE = r"""
import json, os, sys
def mnt(fd):
    with open("/proc/self/fdinfo/%d" % fd, encoding="ascii") as info:
        for line in info:
            if line.startswith("mnt_id:"):
                return line.split()[1]
    raise SystemExit("no mnt_id")
def mounts(prefix=""):
    out = {}
    for name, path in (("varlib", "/var/lib"), ("parent", "/var/lib/jarvis-interlock-v2"),
                       ("records", "/var/lib/jarvis-interlock-v2/records"),
                       ("clean-exit", "/var/lib/jarvis-interlock-v2/clean-exit")):
        fd = os.open(prefix + path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            info = os.fstat(fd)
            out[name] = {"mnt_id": mnt(fd), "dev": info.st_dev, "ino": info.st_ino,
                         "uid": info.st_uid, "gid": info.st_gid, "mode": info.st_mode & 0o7777}
        finally:
            os.close(fd)
    return out
"""

CRED_PROBE = MOUNT_PROBE + r"""
status = {}
with open("/proc/self/status", encoding="ascii") as handle:
    for line in handle:
        key, _, value = line.partition(":")
        if key in ("CapEff", "CapPrm", "NoNewPrivs"):
            status[key] = value.strip()
print("R6-CRED " + json.dumps({
    "phase": sys.argv[1], "resuid": list(os.getresuid()), "resgid": list(os.getresgid()),
    "status": status, "mounts": mounts(),
    "env": {k: os.environ.get(k) for k in ("INVOCATION_ID", "SERVICE_RESULT", "EXIT_CODE",
                                           "EXIT_STATUS", "JARVIS_CLEAN_EXIT_DIR")}},
    sort_keys=True), flush=True)
"""

# Run as root on the test host: joins the inert main's mount namespace, takes the main's exact
# credentials (uid, gid, supplementary groups) and reports what that identity can do there.
MAIN_PROBE = MOUNT_PROBE + r"""
import errno
pid = int(sys.argv[1])
fields = {}
with open("/proc/%d/status" % pid, encoding="ascii") as handle:
    for line in handle:
        key, _, value = line.partition(":")
        fields[key] = value.split()
uid, gid = int(fields["Uid"][1]), int(fields["Gid"][1])
groups = [int(g) for g in fields.get("Groups", [])]
view = mounts("/proc/%d/root" % pid)
ns = os.open("/proc/%d/ns/mnt" % pid, os.O_RDONLY | os.O_CLOEXEC)
os.setns(ns, os.CLONE_NEWNS)
os.close(ns)
os.chdir("/")
os.setgroups(groups)
os.setresgid(gid, gid, gid)
os.setresuid(uid, uid, uid)
def attempt(call):
    try:
        call()
        return "ALLOWED"
    except OSError as exc:
        return errno.errorcode.get(exc.errno, str(exc.errno))
probe = "/var/lib/jarvis-interlock-v2/r6-probe-%d" % os.getpid()
print(json.dumps({
    "main": {"uid": fields["Uid"], "gid": fields["Gid"], "groups": groups}, "view": view,
    "resuid": list(os.getresuid()), "resgid": list(os.getresgid()), "groups": os.getgroups(),
    "create_in_parent": attempt(lambda: os.close(os.open(probe, os.O_WRONLY | os.O_CREAT
                                                         | os.O_EXCL, 0o600))),
    "mkdir_in_parent": attempt(lambda: os.mkdir(probe + ".d")),
    "list_records": attempt(lambda: os.listdir("/var/lib/jarvis-interlock-v2/records")),
    "stat_in_records": attempt(lambda: os.stat("/var/lib/jarvis-interlock-v2/records/last-invocation")),
    "marker_dir_writable": os.access("/var/lib/jarvis-interlock-v2/clean-exit", os.W_OK | os.X_OK,
                                     effective_ids=True)}, sort_keys=True))
"""

NEG_PROBE = MOUNT_PROBE + r"""
import runpy
runpy.run_path("/usr/local/libexec/jarvis-safety-maintenance", run_name="_cp0708_installed")
helper = runpy.run_path("/usr/local/libexec/jarvis-death-check", run_name="_ilk_r6_negative")
binding = helper["binding"]
out = {"child": sys.argv[1], "resuid": list(os.getresuid()), "mounts": mounts()}
current = binding.load_binding()
out["policy"] = current.mount_policy
reader = helper["reader_identity"](current)
try:
    with helper["pinned_records"](current.mount_policy) as records:
        out["records_pinned"] = True
        with helper["open_marker_dir"](current, reader, records):
            out["marker_opened"] = True
    out["outcome"] = "ACCEPTED"
except binding.BindingError as exc:
    out["outcome"] = "REFUSED"
    out["detail"] = str(exc)
print("R6-NEG " + json.dumps(out, sort_keys=True), flush=True)
"""


def unit_lines(path):
    raw = Path(path).read_bytes()
    assert b"\r" not in raw, path
    return raw.decode("ascii").splitlines()


def service_settings(path, *, dropin):
    """[Service] assignments of a reviewed unit file, in order, minus the commands and restart
    policy (the transient unit supplies its own commands)."""
    out, section = [], None
    for line in unit_lines(path):
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("["):
            section = line
            continue
        key = line.split("=", 1)[0]
        if section == "[Service]" and key not in EXCLUDED_SERVICE_KEYS:
            if dropin and key not in ("Environment", "ReadWritePaths"):
                raise AssertionError(f"unexpected drop-in service setting {line}")
            out.append(line)
    return out


def platform_properties():
    settings = service_settings(BASE_UNIT, dropin=False) + service_settings(DROPIN, dropin=True)
    return [arg for setting in settings for arg in ("-p", setting)]


# systemctl show prints one line per entry of a command-list property (DIAG3-1215 item 1).
LIST_PROPS = frozenset({"ExecStartPre", "ExecStartPreEx", "ExecStopPost", "ExecStopPostEx"})


def show(unit, props):
    """systemctl show as {key: value}. Every entry of a command-list property is kept, in
    order, joined by one space (exec_entries() splits the { ... } groups again); any other
    property repeated is an unexpected output and fails."""
    out = run(["systemctl", "show", *[f"--property={p}" for p in props], "--", unit]).stdout
    entries = {}
    for line in out.splitlines():
        key, sep, value = line.partition("=")
        if sep:
            entries.setdefault(key, []).append(value)
    repeated = sorted(key for key, values in entries.items()
                      if len(values) > 1 and key not in LIST_PROPS)
    assert not repeated, (repeated, out)
    return {key: " ".join(values) for key, values in entries.items()}


def paths_of(value):
    return sorted(item.lstrip("-+") for item in value.split())


def affects_interlock_tree(path):
    path = path.split(":", 1)[0]
    roots = (str(ILROOT), *LEGACY_DIRS)
    return any(path == root or path.startswith(root + "/") or root.startswith(path.rstrip("/") + "/")
               for root in roots)


def lstat_or_none(path):
    try:
        return os.lstat(path)
    except FileNotFoundError:
        return None


def flag_snapshot():
    """Both real flags present: root:root 0644 single-link regular files, with identity and bytes."""
    snap = {}
    for name in ("HALT", "RESTART_BLOCK"):
        path = Path("/etc/jarvis") / name
        info = os.lstat(path)
        assert (stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == 0
                and info.st_gid == 0 and stat.S_IMODE(info.st_mode) == 0o644), name
        snap[name] = (info.st_dev, info.st_ino, info.st_ctime_ns, info.st_mtime_ns,
                      hashlib.sha256(path.read_bytes()).hexdigest())
    return snap


def verified_flags():
    """The real flags as the installed B6 primitives see them."""
    code = ("import json, runpy\n"
            "ns = runpy.run_path('/usr/local/libexec/jarvis-safety-maintenance',"
            " run_name='_cp0708_installed')\n"
            "b = ns['binding']\n"
            "with b.pin_directory(b.ANCHOR) as a:\n"
            "    print(json.dumps({n: b.verified_flag(a, n) for n in ('HALT', 'RESTART_BLOCK')}))\n")
    done = run(["/usr/bin/python3", "-I", "-B", "-S", "-c", code])
    return json.loads(done.stdout.strip().splitlines()[-1])


def no_posix_acl(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        names = os.listxattr(fd)
    finally:
        os.close(fd)
    return not [n for n in names if n in ("system.posix_acl_access", "system.posix_acl_default")]


def host_mount_id(path):
    fd = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        with open(f"/proc/self/fdinfo/{fd}", encoding="ascii") as info:
            for line in info:
                if line.startswith("mnt_id:"):
                    return line.split()[1]
    finally:
        os.close(fd)
    raise AssertionError(f"no mnt_id for {path}")


def r6_entry_custody(reader_uid, reader_gid):
    """Requirement 1 (host side): verified custody, known RELEASED record, empty marker
    directory, no claim or incident, one mount for the parent and both children."""
    from core.safety_binding import canonical
    expected = {ILROOT: (0, 0, 0o755), RECDIR: (0, 0, 0o700), MARKDIR: (reader_uid, reader_gid, 0o700)}
    for path, policy in expected.items():
        info = os.lstat(path)
        assert stat.S_ISDIR(info.st_mode), path
        assert (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) == policy, path
        assert no_posix_acl(path), path
    assert sorted(os.listdir(ILROOT)) == ["clean-exit", "records"]
    assert os.listdir(MARKDIR) == []
    assert sorted(set(os.listdir(RECDIR)) - {".lock", ".handler.lock"}) == ["last-invocation"]
    for name in (".lock", ".handler.lock"):
        info = lstat_or_none(RECDIR / name)
        assert info is None or (stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                                and (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode))
                                == (0, 0, 0o600)), name
    released = canonical({"record_version": 2, "state": "RELEASED", "unit": PLATFORM,
                          "invocation_id": None, "boot_id": None})
    assert (RECDIR / "last-invocation").read_bytes() == released
    mounts = {name: host_mount_id(path) for name, path in
              (("parent", ILROOT), ("records", RECDIR), ("clean-exit", MARKDIR))}
    assert mounts["records"] == mounts["parent"] == mounts["clean-exit"], mounts
    assert lstat_or_none("/var/lib/jarvis-clean-exit") is None
    legacy = lstat_or_none("/var/lib/jarvis-interlock")
    assert legacy is None or (stat.S_ISDIR(legacy.st_mode) and os.listdir("/var/lib/jarvis-interlock")
                              == [] and (legacy.st_uid, legacy.st_gid,
                                         stat.S_IMODE(legacy.st_mode)) == (0, 0, 0o700))
    return mounts


def r6_derivative(path_var, sha_var, unit):
    path = Path(os.environ[path_var])
    for item in (*reversed(path.parents), path):
        info = os.lstat(item)
        assert info.st_uid == 0 and not info.st_mode & 0o022, item
        assert (stat.S_ISREG(info.st_mode) and info.st_nlink == 1) if item == path else (
            stat.S_ISDIR(info.st_mode)), item
    raw = path.read_bytes()
    # Council r7 item 3: the reviewed sums are LF SHA-256 values.
    assert lf_sha256(path) == os.environ[sha_var], f"{path_var} is not the pinned derivative"
    assert unit.encode("ascii") in raw, f"{path_var} does not name the test unit {unit}"
    return str(path)


class OpenPermissionWatch:
    """fanotify FAN_OPEN_PERM on the children of one directory: every open of an entry waits
    until `on_open(event_fd, pid)` has observed it, then is allowed (never denied). The callback
    must not open entries of the watched directory itself (lstat only)."""

    FAN_CLOEXEC, FAN_CLASS_CONTENT, FAN_MARK_ADD, FAN_ALLOW = 0x1, 0x4, 0x1, 0x1
    FAN_OPEN_PERM, FAN_EVENT_ON_CHILD = 0x00010000, 0x08000000
    META = struct.Struct("=IBBHQii")
    RESPONSE = struct.Struct("=iI")

    def __init__(self, directory, on_open):
        libc = ctypes.CDLL(None, use_errno=True)
        libc.fanotify_init.argtypes = [ctypes.c_uint, ctypes.c_uint]
        libc.fanotify_mark.argtypes = [ctypes.c_int, ctypes.c_uint, ctypes.c_uint64, ctypes.c_int,
                                       ctypes.c_char_p]
        fd = libc.fanotify_init(self.FAN_CLOEXEC | self.FAN_CLASS_CONTENT,
                                os.O_RDONLY | os.O_CLOEXEC | getattr(os, "O_LARGEFILE", 0))
        if fd < 0:
            raise OSError(ctypes.get_errno(), "fanotify_init")
        if libc.fanotify_mark(fd, self.FAN_MARK_ADD, self.FAN_OPEN_PERM | self.FAN_EVENT_ON_CHILD,
                              -100, os.fsencode(str(directory))) != 0:
            error = ctypes.get_errno()
            os.close(fd)
            raise OSError(error, "fanotify_mark")
        self.fd, self.on_open, self.errors = fd, on_open, []
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()

    def loop(self):
        try:
            while not self.stopping.is_set():
                ready, _, _ = select.select([self.fd], [], [], 0.2)
                if not ready:
                    continue
                buffer = os.read(self.fd, 8192)
                offset = 0
                while offset + self.META.size <= len(buffer):
                    length, _, _, _, _, event_fd, pid = self.META.unpack_from(buffer, offset)
                    if length < self.META.size:
                        raise RuntimeError("malformed fanotify event")
                    if event_fd >= 0:
                        try:
                            self.on_open(event_fd, pid)
                        except BaseException as exc:  # noqa: BLE001 - recorded, the open proceeds
                            self.errors.append(f"{type(exc).__name__}: {exc}")
                        finally:
                            os.write(self.fd, self.RESPONSE.pack(event_fd, self.FAN_ALLOW))
                            os.close(event_fd)
                    offset += length
        except BaseException as exc:  # noqa: BLE001
            self.errors.append(f"watch loop: {type(exc).__name__}: {exc}")

    def close(self):
        self.stopping.set()
        self.thread.join(10)
        os.close(self.fd)


def journal_json_lines(text, prefix):
    return [json.loads(line[len(prefix):]) for line in text.splitlines() if line.startswith(prefix)]


def wait_for(predicate, timeout, step=0.2):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(step)
    return predicate()


def exec_entries(value):
    return [dict(re.findall(r"(\w+)=([^;]*?) (?=;|\})", "{ " + entry + " }"))
            for entry in re.findall(r"\{ (.*?) \}", value)]


@R6
def test_r6_platform_namespace_admission_and_clean_exit(tmp_path):
    from core import interlock_marker
    from core.safety_binding import canonical
    import pwd
    unit = os.environ["JARVIS_INTERLOCK_R6_UNIT"]
    assert re.fullmatch(r"[a-z][a-z0-9-]{2,60}\.service", unit) and unit != PLATFORM, unit
    admit = r6_derivative("JARVIS_INTERLOCK_R6_ADMIT", "JARVIS_INTERLOCK_R6_ADMIT_SHA256", unit)
    poststop = r6_derivative("JARVIS_INTERLOCK_R6_POSTSTOP", "JARVIS_INTERLOCK_R6_POSTSTOP_SHA256",
                             unit)
    jarvis = pwd.getpwnam("jarvis")
    boot = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()

    # The reviewed platform configuration is the one installed (unit of record + drop-in).
    fragment = show(PLATFORM, ["FragmentPath", "DropInPaths"])
    assert lf_sha256(fragment["FragmentPath"]) == lf_sha256(BASE_UNIT)
    assert "/etc/systemd/system/jarvis-platform.service.d/10-cp0708-interlock.conf" in (
        fragment["DropInPaths"].split())
    platform = show(PLATFORM, NAMESPACE_PROPS + ("Environment",))
    assert paths_of(platform["ReadWritePaths"]) == sorted(R6_WRITE_PATHS)
    for prop in MOUNT_OVERRIDE_PROPS:
        assert not [p for p in paths_of(platform[prop]) if affects_interlock_tree(p)], (prop, platform)
    assert (platform["PrivateTmp"], platform["ProtectSystem"], platform["ProtectHome"],
            platform["PrivateDevices"]) == ("yes", "strict", "yes", "yes")
    assert MARKER_ENV in platform["Environment"].split()

    # Requirement 1 (entry): custody, RELEASED, empty marker directory, real flags held.
    entry_mounts = r6_entry_custody(jarvis.pw_uid, jarvis.pw_gid)
    flags_before = flag_snapshot()
    assert verified_flags() == {"HALT": True, "RESTART_BLOCK": True}
    for name in ("HALT", "RESTART_BLOCK", "HALT.final", "RESTART_BLOCK.final"):
        assert lstat_or_none(FIXTURE_ANCHOR / name) is None, f"fixture flag {name} present"
    pending_raw = None

    workdir = Path("/run") / f"b6r1-r6-{uuid.uuid4().hex[:12]}"
    workdir.mkdir(mode=0o700)
    credprobe = workdir / "credprobe.py"
    credprobe.write_text(CRED_PROBE, encoding="ascii")
    hold = Path("/run") / f"b6r1-r6-hold-{uuid.uuid4().hex[:12]}"
    previous_mode = MODE_FILE.read_bytes() if MODE_FILE.exists() else None
    MODE_FILE.write_text(f"--hold-file {hold}\n", encoding="ascii")
    os.chmod(MODE_FILE, 0o644)
    position = cursor()
    seen, watch = {}, None
    try:
        start = run(["systemd-run", "--unit", unit, "--quiet", *platform_properties(),
                     "-p", f"ExecStartPre=+/usr/bin/python3 -I -B -S {credprobe} pre",
                     "-p", f"ExecStartPre=+{admit}",
                     "-p", f"ExecStopPost=+{poststop} --post-stop",
                     "-p", f"ExecStopPost=+/usr/bin/python3 -I -B -S {credprobe} post",
                     "--", *PROBE_EXEC], timeout=180, check=False)
        assert start.returncode == 0, start.stderr + journal_after(position, unit)
        ids = show(unit, ["InvocationID", "MainPID", "ExecStartPreEx", "ExecStopPostEx"])
        invocation, main_pid = ids["InvocationID"], int(ids["MainPID"])
        assert re.fullmatch(r"[0-9a-f]{32}", invocation) and main_pid > 0, ids
        assert wait_for(lambda: f"B6R1-PROBE-MAIN-EXEC invocation={invocation}"
                        in journal_after(position, unit), 30)

        # Effective settings: the transient unit equals the reviewed platform unit.
        transient = show(unit, NAMESPACE_PROPS + ("Environment",))
        for prop in NAMESPACE_PROPS:
            if prop == "ReadWritePaths":
                assert paths_of(transient[prop]) == paths_of(platform[prop]) == sorted(R6_WRITE_PATHS)
            else:
                assert transient.get(prop) == platform.get(prop), (prop, transient.get(prop),
                                                                   platform.get(prop))
        assert MARKER_ENV in transient["Environment"].split()
        # The + commands: privileged flags, in the reviewed order.
        pre = exec_entries(ids["ExecStartPreEx"])
        post = exec_entries(ids["ExecStopPostEx"])
        assert [(e.get("path"), e.get("flags")) for e in pre] == [
            ("/usr/bin/python3", "privileged"), (admit, "privileged")], pre
        assert [(e.get("path"), e.get("flags")) for e in post] == [
            (poststop, "privileged"), ("/usr/bin/python3", "privileged")], post

        # Requirement 2: correlated ADMITTED, the fixture's two observations, durable PENDING.
        text = journal_after(position, unit)
        assert (f"JARVIS-INTERLOCK-ADMITTED unit={PLATFORM} invocation={invocation} boot={boot} "
                f"previous=RELEASED") in text, text
        assert f"JARVIS-INTERLOCK-TERMINAL mode=admit unit={PLATFORM} invocation={invocation} " \
               f"class=ADMITTED rc=0" in text, text
        assert [line.split("observation=")[1].split()[0] for line in text.splitlines()
                if line.startswith("B6R1-ADMIT-FIXTURE observation=")] == ["initial", "final"], text
        pending_raw = canonical({"record_version": 2, "state": "PENDING", "unit": PLATFORM,
                                 "invocation_id": invocation, "boot_id": boot})
        assert (RECDIR / "last-invocation").read_bytes() == pending_raw
        pending_info = os.lstat(RECDIR / "last-invocation")
        pre_cred = journal_json_lines(text, "R6-CRED ")
        assert [c["phase"] for c in pre_cred] == ["pre"], text
        cred = pre_cred[0]
        assert cred["resuid"] == [0, 0, 0] and cred["env"]["INVOCATION_ID"] == invocation
        assert cred["mounts"]["records"]["mnt_id"] == cred["mounts"]["parent"]["mnt_id"]
        assert cred["mounts"]["clean-exit"]["mnt_id"] == cred["mounts"]["parent"]["mnt_id"]

        # Requirement 1 (the actual jarvis main): its credentials, its namespace's mount IDs
        # (compared within that view), and what its identity can do there.
        done = run(["/usr/bin/python3", "-I", "-B", "-S", "-c", MAIN_PROBE, str(main_pid)])
        main = json.loads(done.stdout.strip().splitlines()[-1])
        assert main["main"]["uid"] == [str(jarvis.pw_uid)] * 4, main
        assert main["main"]["gid"] == [str(jarvis.pw_gid)] * 4, main
        assert main["resuid"] == [jarvis.pw_uid] * 3 and main["groups"] == main["main"]["groups"]
        view = main["view"]
        assert view["records"]["mnt_id"] == view["parent"]["mnt_id"] == view["clean-exit"]["mnt_id"]
        # Within the main's own namespace view: the write exception is its own mount, distinct
        # from /var/lib there (mount IDs from different namespaces are never compared).
        assert view["parent"]["mnt_id"] != view["varlib"]["mnt_id"], "no unit write exception mount"
        assert main["create_in_parent"] == "EACCES" and main["mkdir_in_parent"] == "EACCES", main
        assert main["list_records"] == "EACCES" and main["stat_in_records"] == "EACCES", main
        assert main["marker_dir_writable"] is True, main
        print("R6-MOUNTS", json.dumps({"host": entry_mounts, "pre": cred["mounts"], "main": view},
                                      sort_keys=True))

        # Requirement 3: stop; the main publishes the marker and is held; the claim is observed.
        expected_marker = interlock_marker.marker_bytes(invocation, boot)
        marker_info = {}

        def on_open(event_fd, pid):
            name = os.path.basename(os.readlink(f"/proc/self/fd/{event_fd}"))
            if not name.startswith(f"claim-{invocation}-") or "claim" in seen:
                return
            info = os.fstat(event_fd)
            claimed = os.lstat(RECDIR / name)
            record = os.lstat(RECDIR / "last-invocation")
            with open(f"/proc/{pid}/cgroup", encoding="ascii") as handle:
                cgroup = handle.read()
            seen["claim"] = {
                "name": name, "pid": pid, "cgroup": cgroup.strip(),
                "event_ino": info.st_ino, "event_dev": info.st_dev,
                "claimed": (claimed.st_ino, claimed.st_dev, claimed.st_uid, claimed.st_gid,
                            stat.S_IMODE(claimed.st_mode), claimed.st_nlink,
                            stat.S_ISREG(claimed.st_mode)),
                "marker_left": lstat_or_none(MARKDIR / "marker") is not None,
                "record_ino_unchanged": (record.st_ino, record.st_dev)
                == (pending_info.st_ino, pending_info.st_dev)}

        watch = OpenPermissionWatch(RECDIR, on_open)
        run(["systemctl", "stop", "--no-block", "--", unit])
        assert wait_for(lambda: lstat_or_none(MARKDIR / "marker") is not None, 30), "no marker"
        info = os.lstat(MARKDIR / "marker")
        assert (stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == jarvis.pw_uid
                and stat.S_IMODE(info.st_mode) == 0o600)
        assert (MARKDIR / "marker").read_bytes() == expected_marker
        marker_info.update(ino=info.st_ino, dev=info.st_dev)
        hold.write_text("release\n", encoding="ascii")
        assert wait_for(lambda: "claim" in seen, 90), journal_after(position, unit)
        assert wait_for(lambda: show(unit, ["ActiveState"]).get("ActiveState") in (
            "inactive", "failed", ""), 120)
        watch.close()
        errors, watch = watch.errors, None
        assert not errors, errors
        claim = seen["claim"]
        assert claim["event_ino"] == marker_info["ino"] and claim["event_dev"] == marker_info["dev"]
        assert claim["claimed"] == (marker_info["ino"], marker_info["dev"], jarvis.pw_uid,
                                    jarvis.pw_gid, 0o600, 1, True), claim
        assert claim["marker_left"] is False, claim
        assert claim["record_ino_unchanged"] is True, claim      # before CLEAN publication
        assert claim["cgroup"].endswith("/" + unit), claim
        print("R6-CLAIM", json.dumps(claim, sort_keys=True))

        text = journal_after(position, unit)
        marker_sha = hashlib.sha256(expected_marker).hexdigest()
        assert (f"JARVIS-INTERLOCK-CLEAN unit={PLATFORM} invocation={invocation} boot={boot} "
                f"marker_sha256={marker_sha}") in text, text
        assert f"JARVIS-INTERLOCK-TERMINAL mode=post-stop unit={PLATFORM} invocation={invocation} " \
               f"class=CLEAN rc=0" in text, text
        assert "B6R1-PROBE-EXIT status=0" in text, text
        for forbidden in ("JARVIS-INTERLOCK-INCIDENT", "JARVIS-INTERLOCK-REFUSAL",
                          "JARVIS-INTERLOCK-CHECK-ERROR", "JARVIS-INTERLOCK-PERSIST",
                          "JARVIS-INTERLOCK-TRIP"):
            assert forbidden not in text, (forbidden, text)
        post_cred = [c for c in journal_json_lines(text, "R6-CRED ") if c["phase"] == "post"]
        assert len(post_cred) == 1, text
        post_env, post_mounts = post_cred[0]["env"], post_cred[0]["mounts"]
        assert post_cred[0]["resuid"] == [0, 0, 0]
        assert (post_env["SERVICE_RESULT"], post_env["EXIT_CODE"], post_env["EXIT_STATUS"]) == (
            "success", "exited", "0"), post_env
        assert post_mounts["records"]["mnt_id"] == post_mounts["parent"]["mnt_id"]
        assert post_mounts["clean-exit"]["mnt_id"] == post_mounts["parent"]["mnt_id"]
        clean_raw = canonical({"record_version": 2, "state": "CLEAN", "unit": PLATFORM,
                               "invocation_id": invocation, "boot_id": boot})
        assert (RECDIR / "last-invocation").read_bytes() == clean_raw
        assert os.lstat(RECDIR / "last-invocation").st_ino != pending_info.st_ino
        assert os.listdir(MARKDIR) == []
        assert sorted(set(os.listdir(RECDIR)) - {".lock", ".handler.lock"}) == ["last-invocation"]
        writer = journal_after(position, "jarvis-state-writer.service")
        assert "STATE-WRITER-TRIP" not in writer, writer
        assert flag_snapshot() == flags_before
        assert verified_flags() == {"HALT": True, "RESTART_BLOCK": True}
    finally:
        if watch is not None:
            watch.close()
            assert not watch.errors, watch.errors
        if lstat_or_none(hold) is None:
            hold.write_text("release\n", encoding="ascii")
        run(["systemctl", "stop", "--", unit], check=False)
        run(["systemctl", "reset-failed", "--", unit], check=False)
        hold.unlink()
        if previous_mode is None:
            MODE_FILE.unlink()
        else:
            MODE_FILE.write_bytes(previous_mode)
        credprobe.unlink()
        workdir.rmdir()


@R6
@pytest.mark.parametrize("child", ["records", "clean-exit"])
def test_r6_negative_child_bind_is_refused_before_the_record_transition(child):
    """Requirement 4, isolated: no admission runs and no incident is opened. A child bind on the
    same filesystem (an identity self-bind the generic walker admits) makes the candidate's own
    record or marker pin refuse; the record and both directories are unchanged."""
    record = RECDIR / "last-invocation"
    before = (record.read_bytes(), os.lstat(record).st_ino, sorted(os.listdir(RECDIR)),
              sorted(os.listdir(MARKDIR)))
    workdir = Path("/run") / f"b6r1-r6n-{uuid.uuid4().hex[:12]}"
    workdir.mkdir(mode=0o700)
    negprobe = workdir / "negprobe.py"
    negprobe.write_text(NEG_PROBE, encoding="ascii")
    unit = f"jarvis-ilk-r6neg-{uuid.uuid4().hex[:12]}.service"
    position = cursor()
    try:
        done = run(["systemd-run", "--unit", unit, "--wait", "--quiet", *platform_properties(),
                    "-p", f"BindPaths={ILROOT / child}",
                    "-p", f"ExecStartPre=+/usr/bin/python3 -I -B -S {negprobe} {child}",
                    "--", "/bin/true"], timeout=180, check=False)
        text = journal_after(position, unit)
        assert done.returncode == 0, done.stderr + text
        results = journal_json_lines(text, "R6-NEG ")
        assert len(results) == 1, text
        result = results[0]
        mounts = result["mounts"]
        other = "clean-exit" if child == "records" else "records"
        # Mount IDs, not st_dev: the bind is on the same filesystem.
        assert mounts[child]["mnt_id"] != mounts["parent"]["mnt_id"], result
        assert mounts[child]["dev"] == mounts["parent"]["dev"], result
        assert mounts[other]["mnt_id"] == mounts["parent"]["mnt_id"], result
        assert result["resuid"] == [0, 0, 0] and result["outcome"] == "REFUSED", result
        if child == "records":
            assert "records_pinned" not in result, result
            assert result["detail"] in ("unexpected file mount: records",
                                        "records directory is not on the interlock directory mount"), result
        else:
            assert result.get("records_pinned") is True and "marker_opened" not in result, result
            assert result["detail"] in ("unexpected file mount: clean-exit",
                                        "clean-exit directory is not on the interlock directory mount"), result
        for forbidden in ("JARVIS-INTERLOCK-ADMITTED", "JARVIS-INTERLOCK-INCIDENT"):
            assert forbidden not in text
        print("R6-NEG-MOUNTS", json.dumps(result, sort_keys=True))
    finally:
        run(["systemctl", "reset-failed", "--", unit], check=False)
        negprobe.unlink()
        workdir.rmdir()
    after = (record.read_bytes(), os.lstat(record).st_ino, sorted(os.listdir(RECDIR)),
             sorted(os.listdir(MARKDIR)))
    assert after == before
