"""Night Shift host scripts (owner Decisions 34, 40, 44, 45): dry-run and argument logic only.

Nothing here runs a script for real: the builder host has no hypervisor, no WSL2 and no Docker.
What is tested: every script's dry run prints its plan and changes nothing; refusals (no
hypervisor, wrong distro name, unpinned requirements, unpinned base image, unknown arguments);
the AC8 streak count; and static rules (shebang, `set -euo pipefail`, LF, no `curl | sh`, no HALT
removal, no docker-group grant, the daemon unit is never enabled). None of this is evidence that
the scripts work on a real host: all of them stay UNVERIFIED-ON-HOST.

The PowerShell test needs `powershell`/`pwsh`; the shell dry-run tests need a real bash (Git Bash
on Windows; the WSL launcher stub is never used). Each skips with a reason when it is missing."""
import json
import os
import pathlib
import re
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[3]
pytestmark = pytest.mark.skipif(not (ROOT / "deploy" / "nightshift").is_dir(),
                                reason="root deploy/nightshift absent (deployed JARVIS_APP layout)")
WSL = ROOT / "deploy" / "wsl"
NS = ROOT / "deploy" / "nightshift"
PS1 = WSL / "New-JarvisKernelDistro.ps1"
PROVISION = WSL / "provision-jarvis-kernel.sh"
DOCKER = NS / "install-docker-in-wsl.sh"
BUILD = NS / "build-sandbox-image.sh"
ACCEPT = NS / "run-acceptance.sh"
NIGHTLY = NS / "nightshift-nightly.sh"
LIB = NS / "lib-nightshift.sh"
RUNNABLE = [PROVISION, DOCKER, BUILD, ACCEPT, NIGHTLY]
ALL_SH = RUNNABLE + [LIB]
UNIT_OF_RECORD = ROOT / "deploy" / "systemd" / "jarvis-platform.service"
PIN_OK = "python:3.12-slim@sha256:" + "a" * 64


def _lf_text(path):
    raw = path.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), f"BOM in {path.name}"
    assert b"\r" not in raw, f"CR in {path.name}"
    return raw.decode("utf-8")


def _code_lines(text):
    """Lines that run: not comments, not printed text."""
    skip = ("#", "ns_say", "say ", "echo", "plan ", "ns_warn", "warn ", "printf", "ns_die", "die ")
    return [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith(skip)]


def _powershell():
    return shutil.which("powershell") or shutil.which("pwsh")


def _bash():
    """A real bash. On Windows never the WSL launcher stub (WindowsApps / System32)."""
    if os.name != "nt":
        return shutil.which("bash")
    for cand in (shutil.which("bash"), r"C:\Program Files\Git\bin\bash.exe",
                 r"C:\Program Files\Git\usr\bin\bash.exe"):
        if cand and os.path.isfile(cand):
            low = cand.lower()
            if "windowsapps" not in low and "system32" not in low:
                return cand
    return None


needs_bash = pytest.mark.skipif(_bash() is None, reason="no real bash on this host (static checks still run)")
needs_ps = pytest.mark.skipif(_powershell() is None, reason="no powershell/pwsh on this host")


def _sh(script, *args, cwd=None):
    res = subprocess.run([_bash(), pathlib.Path(script).as_posix(), *args], capture_output=True, text=True,
                         timeout=120, cwd=str(cwd or ROOT), stdin=subprocess.DEVNULL)
    return res.returncode, res.stderr + res.stdout      # stdout last: its final line is checked


def _ps(tmp_path, *, location="jk", wsl_present=True, **parameters):
    drive_root = tmp_path / "drive"
    drive_root.mkdir()
    env = dict(os.environ)
    # Restrictive-only hook: forces the "no hypervisor" refusal, so no test can ever import a distro.
    env["JARVIS_NIGHTSHIFT_TEST_FORCE_NO_HYPERVISOR"] = "1"
    env["NIGHTSHIFT_FIXTURE_ROOT"] = str(drive_root)
    env["NIGHTSHIFT_FIXTURE_SCRIPT"] = str(PS1)
    env["NIGHTSHIFT_FIXTURE_LOCATION"] = str(pathlib.PureWindowsPath(location))
    env["NIGHTSHIFT_FIXTURE_PARAMETERS"] = json.dumps(parameters)
    powershell = _powershell()
    wrapper = tmp_path / "run-distro.ps1"
    if wsl_present:
        wsl_stub = "function wsl.exe { throw 'The WSL presence stub must never execute' }\n"
    else:
        wsl_stub = ""
        # The interpreter is already resolved. Search only the empty fixture directory for wsl.exe.
        env["PATH"] = str(drive_root)
    wrapper.write_text(wsl_stub + r"""
$ErrorActionPreference = 'Stop'
$drive = 90..65 | ForEach-Object { [string][char]$_ } |
    Where-Object { -not (Get-PSDrive -Name $_ -ErrorAction SilentlyContinue) } |
    Select-Object -First 1
New-PSDrive -Name $drive -PSProvider FileSystem -Root $env:NIGHTSHIFT_FIXTURE_ROOT | Out-Null
$parameters = @{ Location = "${drive}:\$env:NIGHTSHIFT_FIXTURE_LOCATION" }
foreach ($parameter in (ConvertFrom-Json $env:NIGHTSHIFT_FIXTURE_PARAMETERS).PSObject.Properties) {
    $parameters[$parameter.Name] = $parameter.Value
}
& $env:NIGHTSHIFT_FIXTURE_SCRIPT @parameters
exit $LASTEXITCODE
""", encoding="ascii")
    res = subprocess.run([powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                          "-File", str(wrapper)], capture_output=True, text=True, timeout=180,
                         env=env, stdin=subprocess.DEVNULL)
    out = res.stdout + res.stderr
    assert not any(drive_root.iterdir()), f"target or staging artifacts in {drive_root}\n{out}"
    return res.returncode, out


# ------------------------------------------------------------------ static rules (no interpreter needed)
@pytest.mark.parametrize("script", ALL_SH, ids=lambda p: p.name)
def test_shell_script_static_rules(script):
    text = _lf_text(script)
    lines = text.splitlines()
    assert lines[0] == "#!/usr/bin/env bash"
    assert "set -euo pipefail" in lines
    assert "UNVERIFIED-ON-HOST" in text
    assert not re.search(r"(curl|wget)[^\n|]*\|\s*(sudo\s+)?(ba)?sh\b", text), "no curl | sh"
    code = _code_lines(text)
    for ln in code:
        if re.search(r"\brm\b.*HALT", ln):
            # the one allowed form: the denial test, run AS the jarvis account (it must fail)
            assert "runuser -u jarvis -- rm -f /etc/jarvis/HALT" in ln, ln
        assert not re.search(r"usermod\s+-a?G\s+\S*docker|gpasswd\s+-a|adduser\s+\S+\s+docker", ln), ln
        assert not re.search(r"systemctl\s+(enable|restart)\b.*(jarvis-platform|NS_UNIT|UNIT_NAME)", ln), ln
        assert "autonomy" not in ln.lower(), ln
    if script is not LIB:
        assert "--dry-run)" in text, "dry-run flag present"


def test_only_acceptance_starts_the_daemon_and_only_ac6_creates_halt():
    for script in ALL_SH:
        code = "\n".join(_code_lines(_lf_text(script)))
        starts = re.findall(r"systemctl\s+start\b[^\n]*", code)
        if script is ACCEPT:
            assert starts and all('"$NS_UNIT"' in s for s in starts)
        else:
            assert not starts, (script.name, starts)
    accept = _lf_text(ACCEPT)
    assert accept.count('touch "$NS_HALT"') == 1
    ac6 = accept[accept.index("ac6() {"):accept.index("write_table() {")]
    assert 'touch "$NS_HALT"' in ac6 and 'if [ "$HALT_TEST" -ne 1 ]; then' in ac6
    # the provisioning script creates HALT too (the host starts halted); the nightly never does
    assert "run touch /etc/jarvis/HALT" in _lf_text(PROVISION)
    nightly_code = "\n".join(_code_lines(_lf_text(NIGHTLY)))
    assert "touch" not in nightly_code and not re.search(r"\brm\b", nightly_code)


def test_unit_of_record_matches_what_provisioning_requires():
    unit = _lf_text(UNIT_OF_RECORD)
    assert "RestartPreventExitStatus=2 3 64 78" in unit.splitlines()          # Decision 44
    assert "JARVIS-HALT-REFUSAL: /etc/jarvis/HALT present" in unit
    prov = _lf_text(PROVISION)
    assert "RESTART_LINE='RestartPreventExitStatus=2 3 64 78'" in prov
    assert "deploy/systemd/$UNIT_NAME" in prov and "UNIT_NAME=jarvis-platform.service" in prov


def _unit_lines(path):
    return [ln for ln in _lf_text(path).splitlines() if ln and not ln.startswith("#")]


def test_nightshift_units_and_dropin():
    svc = _unit_lines(NS / "jarvis-nightshift.service")
    assert "Type=oneshot" in svc and "ProtectSystem=strict" in svc and "ReadOnlyPaths=/etc/jarvis" in svc
    assert "ExecStart=/bin/bash /usr/local/lib/jarvis-nightshift/nightshift-nightly.sh" in svc
    rw = next(ln for ln in svc if ln.startswith("ReadWritePaths=")).split("=", 1)[1].split()
    assert "/var/lib/jarvis-nightshift" in rw and not any(p.startswith("/etc") for p in rw)
    assert "[Install]" not in svc, "the service is started by the timer only"
    timer = _unit_lines(NS / "jarvis-nightshift.timer")
    assert "OnCalendar=*-*-* 01:30:00" in timer and "Persistent=false" in timer
    assert "Unit=jarvis-nightshift.service" in timer
    engine = _unit_lines(NS / "jarvis-rootless-docker.service")
    assert "User=jarvis" in engine and "Group=jarvis" in engine
    assert "ExecStart=__DOCKERD_ROOTLESS__" in engine and "User=root" not in engine
    dropin = _unit_lines(NS / "20-nightshift.conf")
    assert dropin[0] == "[Service]"
    assert all(ln.startswith("EnvironmentFile=-/etc/jarvis/") for ln in dropin[1:]) and len(dropin) == 4


def test_requirements_are_exact_pins_and_conf_example_parses():
    pins = [ln.strip() for ln in _lf_text(WSL / "requirements-jarvis-kernel.txt").splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")]
    assert pins and all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*==[A-Za-z0-9.]+", p) for p in pins)
    assert "pytest==9.2.0" in pins                                           # the runbook Stage 4 pin
    conf = dict(ln.split("=", 1) for ln in _lf_text(NS / "nightshift.conf.example").splitlines()
                if ln and not ln.startswith("#"))
    assert conf["NIGHTSHIFT_REPO"].startswith("/srv/jarvis/data/") and conf["NIGHTSHIFT_GOAL"]
    assert conf["NIGHTSHIFT_MAX_MINUTES"].isdigit()


def test_owner_checklist_order_and_labels():
    text = _lf_text(NS / "OWNER-CHECKLIST.md")
    heads = re.findall(r"^### (\d+)\. (.+)$", text, flags=re.M)
    assert [int(n) for n, _ in heads] == list(range(1, 12))
    assert all("[UNVERIFIED-ON-HOST]" in title for _, title in heads)
    order = ["second boot entry", "New-JarvisKernelDistro.ps1", "provision-jarvis-kernel.sh",
             "install-docker-in-wsl.sh", "build-sandbox-image.sh", "Claude key", "approved repository",
             "Start the daemon", "run-acceptance.sh", "nightly timer", "Seven verdicts"]
    titles = [t for _, t in heads]
    for want, title in zip(order, titles):
        assert want in title, (want, title)
    assert "Stage 5b" in text and "F-093" in text and "Decision 20" in text
    for dec in ("34", "40", "44", "45"):
        assert dec in text.split("## Two blockers")[0]


def test_powershell_script_static_rules():
    raw = PS1.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf") and all(b < 128 for b in raw), "ASCII, no BOM (PowerShell 5.1)"
    text = raw.decode("ascii")
    for banned in ("--unregister", "--shutdown", "VBoxManage", "bcdedit", "dism ", "Set-ItemProperty",
                   "Remove-Item", "Enable-WindowsOptionalFeature", "--set-default"):
        assert banned not in text, banned
    code = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
    assert not re.search(r"\|\s*&?\s*(wsl|ssh)(\.exe)?\b", code), "nothing is piped into wsl/ssh"
    assert "UTF8Encoding($false)" in code and "--terminate $Distro" in code
    assert "Invoke-WebRequest" in code and code.index("if ($AllowDownload) {") < code.index("Invoke-WebRequest -UseBasicParsing")
    assert "$DedicatedName = 'jarvis-kernel'" in code and "[string]$Location = 'D:\\wsl\\jarvis-kernel'" in code


# ------------------------------------------------------------------ PowerShell dry run / refusals
@needs_ps
def test_ps_dry_run_prints_every_step_and_changes_nothing(tmp_path):
    tar = tmp_path / "rootfs.tar"
    tar.write_bytes(b"not a real rootfs")
    rc, out = _ps(tmp_path, RootfsTar=str(tar), DryRun=True)
    assert rc == 0, out
    assert "REFUSES here (exit 2)" in out and "no hypervisor is running" in out
    for want in ("--import jarvis-kernel", "--version 2", "useradd --create-home", "systemd=true",
                 "appendWindowsPath=false", "default=jadmin", "install -o root -g root -m 0644",
                 "/etc/wsl.conf", "--terminate jarvis-kernel", "no download",
                 "DRY-RUN RESULT: a real run would be REFUSED (exit 2)", "DRY-RUN: nothing was changed."):
        assert want in out, want
    steps = [int(n) for n in re.findall(r"^DRY-RUN step (\d+):", out, flags=re.M)]
    assert steps == list(range(1, len(steps) + 1)) and len(steps) >= 8
    assert "Invoke-WebRequest" not in out


@needs_ps
def test_ps_real_run_refuses_without_virtualization(tmp_path):
    rc, out = _ps(tmp_path, RootfsTar=str(tmp_path / "missing.tar"))
    assert rc == 2, out
    assert "ok: wsl.exe found" in out, out
    assert "REFUSED: no hypervisor is running" in out and "Nothing was changed" in out, out
    assert "STEP 1" not in out, out


@needs_ps
@pytest.mark.skipif(os.name == "nt", reason="needs POSIX command discovery without wsl.exe")
def test_ps_real_run_refuses_without_wsl(tmp_path):
    rc, out = _ps(tmp_path, wsl_present=False)
    assert rc == 2, out
    assert "REFUSED: wsl.exe was not found: WSL is not installed on this Windows." in out, out
    assert "Nothing was changed" in out and "STEP 1" not in out, out


@needs_ps
@pytest.mark.parametrize("parameters, phrase", [
    ({"Distro": "Ubuntu-24.04", "RootfsTar": "x.tar"}, "the distro name must be exactly 'jarvis-kernel'"),
    ({"RootfsTar": "x.tar", "AdminUser": "root"}, "admin user 'root'"),
    ({"AllowDownload": True}, "-AllowDownload needs -RootfsSha256"),
    ({}, "Nothing is downloaded unless you pass -AllowDownload"),
    ({"RootfsTar": "x.tar", "location": "jarvis-vm/x"}, "the Gate B VMs are never touched"),
    ({"RootfsTar": "x.tar", "location": "my folder/x"}, "not a plain drive path"),
], ids=["distro-name", "admin-root", "download-needs-hash", "no-rootfs", "vm-folder", "path-with-space"])
def test_ps_dry_run_reports_input_refusals(tmp_path, parameters, phrase):
    rc, out = _ps(tmp_path, DryRun=True, **parameters)
    assert rc == 0, out
    assert phrase in out, out
    assert "DRY-RUN RESULT: a real run would be REFUSED (exit 2)" in out, out
    assert "DRY-RUN: nothing was changed." in out, out


# ------------------------------------------------------------------ shell dry runs
@needs_bash
@pytest.mark.parametrize("script", ALL_SH, ids=lambda p: p.name)
def test_bash_syntax(script):
    res = subprocess.run([_bash(), "-n", script.as_posix()], capture_output=True, text=True, timeout=60,
                         stdin=subprocess.DEVNULL)
    assert res.returncode == 0, res.stderr


@needs_bash
@pytest.mark.parametrize("script, extra", [(PROVISION, []), (DOCKER, []), (DOCKER, ["--engine", "podman"]),
                                           (BUILD, []), (ACCEPT, []), (ACCEPT, ["--include-halt-test"]),
                                           (NIGHTLY, []), (NIGHTLY, ["--install-timer"])],
                         ids=["provision", "docker", "podman", "build", "accept", "accept-halt", "nightly",
                              "install-timer"])
def test_dry_run_prints_plan_and_changes_nothing(script, extra):
    rc, out = _sh(script, "--dry-run", *extra)
    assert rc == 0, out
    assert "DRY-RUN" in out and out.rstrip().splitlines()[-1].lower().endswith("nothing was changed.")
    assert not re.search(r"^\+ ", out, flags=re.M), "no command ran for real"


@needs_bash
@pytest.mark.parametrize("script", RUNNABLE, ids=lambda p: p.name)
def test_unknown_argument_is_refused(script):
    rc, out = _sh(script, "--no-such-flag")
    assert rc == 1 and "unknown argument" in out


@needs_bash
def test_provision_plan_and_pin_refusal(tmp_path):
    rc, out = _sh(PROVISION, "--dry-run")
    assert rc == 0, out
    for want in ("useradd --system --user-group --create-home --home-dir /home/jarvis --shell /usr/sbin/nologin jarvis",
                 "install -d -o root -g jarvis -m 1770 /srv/jarvis/safety",
                 "install -d -o root -g root -m 0700 /var/lib/jarvis-interlock",
                 "touch /etc/jarvis/HALT", "chmod 0644 /etc/jarvis/HALT", "/etc/jarvis/jarvis.env",
                 "python3 -I -m venv /srv/jarvis/venv", "requirements-jarvis-kernel.txt",
                 "/etc/systemd/system/jarvis-platform.service", "systemctl daemon-reload",
                 "RestartPreventExitStatus=2 3 64 78", "not enabled and not started",
                 "the jarvis account can neither remove HALT nor write in /etc/jarvis",
                 "Stage 5b", "JARVIS is HALTED"):
        assert want in out, want
    assert "systemctl enable" not in out and "systemctl start" not in out
    bad = tmp_path / "req.txt"
    bad.write_text("pytest>=9\nrequests\n", encoding="utf-8", newline="\n")
    rc, out = _sh(PROVISION, "--dry-run", "--requirements", bad.as_posix())
    assert rc == 1 and "not an exact pin" in out and "pytest>=9" in out and "requests" in out
    good = tmp_path / "ok.txt"
    good.write_text("pytest==9.2.0 --hash=sha256:" + "b" * 64 + "\n", encoding="utf-8", newline="\n")
    rc, out = _sh(PROVISION, "--dry-run", "--requirements", good.as_posix(),
                  "--source-commit", "c" * 40)
    assert rc == 0 and "holds 1 exact pin(s)" in out and "reviewed commit: " + "c" * 40 in out
    rc, out = _sh(PROVISION, "--dry-run", "--source-commit", "HEAD")
    assert rc == 1 and "not 40 lower-case hex" in out


@needs_bash
def test_docker_install_plan_is_rootless():
    rc, out = _sh(DOCKER, "--dry-run")
    assert rc == 0, out
    for want in ("engine=docker, rootless", "systemctl disable --now docker.service docker.socket",
                 "systemctl mask docker.service docker.socket", "the 'docker' group has no member",
                 "usermod --add-subuids 200000-265535 --add-subgids 200000-265535 jarvis",
                 "systemctl enable --now jarvis-rootless-docker.service",
                 "DOCKER_HOST=unix:///run/jarvis-docker/docker.sock",
                 "jarvis-platform.service.d/20-nightshift.conf",
                 "ENGINE ENFORCEMENT STATUS: NOT-RUN (dry run; target is ROOTLESS)"):
        assert want in out, want
    rc, out = _sh(DOCKER, "--dry-run", "--engine", "podman")
    assert rc == 0 and "JARVIS_SANDBOX_ENGINE=podman" in out and "The unit is not loosened" in out
    assert "docker.io" not in out
    rc, out = _sh(DOCKER, "--dry-run", "--engine", "rootful")
    assert rc == 1 and "--engine must be docker or podman" in out


def _src_tree(tmp_path, from_line):
    sandbox = tmp_path / "src" / "deploy" / "sandbox"
    sandbox.mkdir(parents=True)
    (sandbox / "Dockerfile").write_text(f"# test\n{from_line}\nUSER 10001:10001\n", encoding="utf-8", newline="\n")
    return (tmp_path / "src").as_posix()


@needs_bash
def test_build_refuses_unpinned_base_and_records_the_pinned_one(tmp_path):
    rc, out = _sh(BUILD, "--dry-run", "--source-dir", _src_tree(tmp_path / "a", "FROM python:3.12-slim"))
    assert rc == 0 and "a real run REFUSES here: the base image 'python:3.12-slim' is not digest-pinned" in out
    rc, out = _sh(BUILD, "--dry-run", "--source-dir", _src_tree(tmp_path / "b", "FROM " + PIN_OK))
    assert rc == 0, out
    assert "ok: base image is digest-pinned" in out and "REFUSES" not in out
    for want in ("(as jarvis) docker build -t jarvis-sandbox:py312", "/etc/jarvis/jarvis-sandbox-image.env",
                 "JARVIS_SANDBOX_IMAGE=jarvis-sandbox:py312", "JARVIS_SANDBOX_IMAGE_ID=sha256:",
                 "JARVIS_SANDBOX_BASE_IMAGE=" + PIN_OK, "reports ROOTLESS"):
        assert want in out, want
    assert re.search(r"JARVIS_SANDBOX_DOCKERFILE_SHA256=[0-9a-f]{64}", out)
    rc, out = _sh(BUILD, "--dry-run", "--source-dir", (tmp_path / "none").as_posix())
    assert rc == 0 and "does not exist on this branch" in out
    rc, out = _sh(BUILD, "--dry-run", "--tag", "Bad Tag")
    assert rc == 1 and "--tag must look like name:tag" in out


@needs_bash
def test_acceptance_plan_covers_ac1_to_ac7():
    rc, out = _sh(ACCEPT, "--dry-run", "--config", (NS / "nightshift.conf.example").as_posix())
    assert rc == 0, out
    for ac in range(1, 8):
        assert f"DRY-RUN: AC{ac}" in out, ac
    for want in ("systemctl start jarvis-platform.service", "systemctl stop jarvis-platform.service",
                 "-m requires_docker tests/test_sandbox_validation_docker.py", "no skipped / failed / error",
                 "fingerprint of /srv/jarvis/data/repos/approved-repo", "--max-minutes 0.02", "BUDGET_EXCEEDED",
                 "-m jarvis_platform.report <id> --verify", "It NEVER removes HALT",
                 "AC6: NOT-RUN without --include-halt-test", "exit 0 only if all of AC1-AC7 are PASS"):
        assert want in out, want
    assert "touch /etc/jarvis/HALT" not in out
    rc, out = _sh(ACCEPT, "--dry-run", "--include-halt-test")
    assert rc == 0 and "touch /etc/jarvis/HALT" in out and "THE HOST IS LEFT HALTED" in out
    assert "within 5 s" in out and "a real run REFUSES here" in out          # no config on this host
    rc, out = _sh(ACCEPT, "--config", (NS / "no-such.conf").as_posix())
    assert rc == 1 and "not found" in out


@needs_bash
def test_nightly_plan_and_config(tmp_path):
    rc, out = _sh(NIGHTLY, "--dry-run", "--config", (NS / "nightshift.conf.example").as_posix())
    assert rc == 0, out
    for want in ('submit "Run the test suite, find the first failing test, propose a fix on the task branch and report."',
                 "--repo /srv/jarvis/data/repos/approved-repo --max-minutes 45 --max-cost 2.00",
                 "wait up to 60 minute(s)", "It NEVER removes HALT", "It never starts the daemon",
                 "-m jarvis_platform.report <id> --verify", "NIGHTS-LOG.md", "| PENDING |",
                 "only the owner writes USEFUL / NOT-USEFUL"):
        assert want in out, want
    conf = tmp_path / "ns.conf"
    conf.write_text("NIGHTSHIFT_REPO=/r\nNIGHTSHIFT_GOAL=g; rm -rf / $(id) `id`\nNIGHTSHIFT_MAX_MINUTES=ten\n",
                    encoding="utf-8", newline="\n")
    rc, out = _sh(NIGHTLY, "--dry-run", "--config", conf.as_posix())
    assert rc == 1 and "NIGHTSHIFT_MAX_MINUTES must be a whole number" in out
    conf.write_text("NIGHTSHIFT_REPO=/r\nNIGHTSHIFT_GOAL=g; echo $(id) `id` > /x\nNIGHTSHIFT_WAIT_TIMEOUT_MIN=5\n",
                    encoding="utf-8", newline="\n")
    rc, out = _sh(NIGHTLY, "--dry-run", "--config", conf.as_posix())
    assert rc == 0 and 'submit "g; echo $(id) `id` > /x" --repo /r --max-minutes 45' in out   # literal, never evaluated
    assert "wait up to 5 minute(s)" in out and "uid=" not in out
    conf.write_bytes(b"NIGHTSHIFT_REPO=/r\r\nNIGHTSHIFT_GOAL=g\r\n")
    rc, out = _sh(NIGHTLY, "--dry-run", "--config", conf.as_posix())
    assert rc == 1 and "contains CR" in out


def _log(tmp_path, rows):
    log = tmp_path / "NIGHTS-LOG.md"
    head = ("# NIGHTS-LOG\n\n| Night | Date (UTC) | Task id | Final state | Report | Verify | Owner verdict | Owner notes |\n"
            "|---|---|---|---|---|---|---|---|\n")
    body = "".join(f"| {i} | 2026-12-{10 + i} | {i} | {st} | r.md | {ver} | {verdict} | |\n"
                   for i, (st, ver, verdict) in enumerate(rows, 1))
    log.write_text(head + body, encoding="utf-8", newline="\n")
    return log.as_posix()


@needs_bash
@pytest.mark.parametrize("rows, streak, met", [
    ([("DONE", "OK", "USEFUL")] * 7, 7, True),
    ([("DONE", "OK", "USEFUL")] * 6, 6, False),
    ([("DONE", "OK", "USEFUL")] * 7 + [("DONE", "OK", "NOT-USEFUL")], 0, False),
    ([("DONE", "OK", "NOT-USEFUL")] + [("DONE", "OK", "USEFUL")] * 3 + [("DONE", "OK", "PENDING")], 3, False),
    ([("DONE", "OK", "USEFUL")] * 4 + [("HALTED-NOT-RUN", "-", "PENDING")] + [("DONE", "OK", "USEFUL")] * 2, 2, False),
    ([("DONE", "OK", "USEFUL")] * 6 + [("DONE", "2 MISMATCH (exit 1)", "USEFUL")], 0, False),
    ([("DONE", "OK", "useful")] * 7, 0, False),
    ([], 0, False),
], ids=["seven", "six", "reset-by-not-useful", "pending-tail", "gap-night", "unverified-useful", "wrong-case", "empty"])
def test_ac8_streak_count(tmp_path, rows, streak, met):
    rc, out = _sh(NIGHTLY, "--streak", "--log", _log(tmp_path, rows))
    assert rc == 0, out
    assert f"AC8 streak: {streak} of 7 consecutive useful nights" in out, out
    assert ("AC8: MET" in out) is met and ("AC8: NOT MET" in out) is (not met)


@needs_bash
def test_ac8_streak_without_a_log(tmp_path):
    rc, out = _sh(NIGHTLY, "--streak", "--log", (tmp_path / "none.md").as_posix())
    assert rc == 0 and "AC8 streak: 0 of 7" in out and "AC8: NOT MET" in out
