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
"""

import hashlib
import json
import os
import subprocess
import sys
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
from pathlib import Path
current = binding.load_binding()
out = {"protocol": current.protocol, "policy": current.mount_policy}
with binding.pin_directory(binding.ANCHOR) as anchor:
    out["anchor_mount"] = anchor.mount
    out["flags"] = {n: binding.verified_flag(anchor, n) for n in ("HALT", "RESTART_BLOCK")}
with binding.pin_directory(Path("/var/lib/jarvis-interlock"), private=True,
                           mount_policy=current.mount_policy) as records:
    out["record_mount"] = records.mount
with binding.pin_directory(Path("/var/lib"), mount_policy=current.mount_policy) as parent:
    out["marker_parent_mount"] = parent.mount
print(json.dumps(out, sort_keys=True))
"""


def test_integration_flag_and_record_pins_under_the_alert_sandbox():
    expected = set(filter(None, os.environ["JARVIS_INTERLOCK_EXPECT_FLAGS"].split(",")))
    done = in_alert_sandbox(["/usr/bin/python3", "-I", "-B", "-S", "-c", PIN_PROBE])
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout)
    assert result["protocol"] == 2
    assert {name for name, present in result["flags"].items() if present} == expected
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
    record_dir = Path("/var/lib/jarvis-interlock")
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
