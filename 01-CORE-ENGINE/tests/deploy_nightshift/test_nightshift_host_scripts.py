"""Night Shift host scripts (owner Decisions 34, 40, 44, 45): dry-run and argument logic only.

Nothing here runs a script for real: the builder host has no hypervisor, no WSL2 and no Docker.
What is tested: every script's dry run prints its plan and changes nothing; refusals (no
hypervisor, wrong distro name, unpinned requirements, unpinned base image, unknown arguments);
the AC8 streak count; and static rules (shebang, `set -euo pipefail`, LF, no `curl | sh`, no HALT
removal, no docker-group grant, the daemon unit is never enabled). None of this is evidence that
the scripts work on a real host: all of them stay UNVERIFIED-ON-HOST.

The PowerShell test needs `powershell`/`pwsh`; the shell dry-run tests need a real bash (Git Bash
on Windows; the WSL launcher stub is never used). Each skips with a reason when it is missing."""
import os
import pathlib
import re
import shutil
import subprocess

import pytest
from tests._hermetic_git import hermetic_git_env
from tests._halt_scan import halt_removal_lines
from tests import _dry_run_guard as guard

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
# COUNCIL-m1-hostfix-r1 B1: the documented clone location, outside /srv/jarvis.
SAMPLE_REPO = "/srv/jarvis-repos/approved-repo"
OLD_REPO = "/srv/jarvis/data/repos/approved-repo"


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


# JV-SEC-1207: --dry-run is no longer the only barrier. A root run is skipped unless opted in, and
# the script's shell sees inert stubs for every mutating command (tests/_dry_run_guard.py).
_STUBS = {}


@pytest.fixture(scope="module", autouse=True)
def _mutating_command_stubs(tmp_path_factory):
    _STUBS.update(guard.write_stubs(tmp_path_factory.mktemp("sec1207-stubs")))
    yield
    _STUBS.clear()


def _sh_raw(script, *args, cwd=None):
    """(rc, output, commands the stubs intercepted). Skips a root run that was not opted in."""
    refusal = guard.root_run_refusal()
    if refusal:
        pytest.skip(refusal)
    guard.reset_log(_STUBS)
    res = subprocess.run([_bash(), pathlib.Path(script).as_posix(), *args], capture_output=True, text=True,
                         timeout=120, cwd=str(cwd or ROOT), stdin=subprocess.DEVNULL,
                         env=guard.stub_environment(_STUBS))
    return res.returncode, res.stderr + res.stdout, guard.stub_calls(_STUBS)   # stdout last: its final line is checked


def _sh(script, *args, cwd=None):
    rc, out, calls = _sh_raw(script, *args, cwd=cwd)
    assert calls == [], f"{pathlib.Path(script).name} reached mutating command(s): {calls}"
    return rc, out


def _ps(*args):
    env = dict(os.environ)
    # Restrictive-only hook: forces the "no hypervisor" refusal, so no test can ever import a distro.
    env["JARVIS_NIGHTSHIFT_TEST_FORCE_NO_HYPERVISOR"] = "1"
    res = subprocess.run([_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                          "-File", str(PS1), *args], capture_output=True, text=True, timeout=180,
                         env=env, stdin=subprocess.DEVNULL)
    return res.returncode, res.stdout + res.stderr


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
    assert all(ln.startswith("EnvironmentFile=-/etc/jarvis/") for ln in dropin[1:4]) and len(dropin) == 5
    assert dropin[4] == "Environment=JARVIS_SANDBOX_REQUIRE_PIN=1"   # JV-SEC-208 marker (tightens)


def test_requirements_are_exact_pins_and_conf_example_parses():
    pins = [ln.strip() for ln in _lf_text(WSL / "requirements-jarvis-kernel.txt").splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")]
    # Same grammar as provision-jarvis-kernel.sh check_pinned: name==version, optional sha256 hashes.
    assert pins and all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*==[A-Za-z0-9.]+( --hash=sha256:[0-9a-f]{64})*", p)
                        for p in pins)
    names = [p.split(" ", 1)[0] for p in pins]
    assert "pytest==9.2.0" in names                                          # the runbook Stage 4 pin
    hashed = [" --hash=sha256:" in p for p in pins]
    assert all(hashed) or not any(hashed), "pip --require-hashes needs a hash on every line, or none"
    conf = dict(ln.split("=", 1) for ln in _lf_text(NS / "nightshift.conf.example").splitlines()
                if ln and not ln.startswith("#"))
    assert conf["NIGHTSHIFT_REPO"] == SAMPLE_REPO and conf["NIGHTSHIFT_GOAL"]
    assert not conf["NIGHTSHIFT_REPO"].startswith("/srv/jarvis/")          # B1: never inside JARVIS_HOME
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
    loc = tmp_path / "jk"
    if not re.fullmatch(r"[A-Za-z]:\\[A-Za-z0-9._\-\\]*", str(loc)):
        pytest.skip("temp path has characters the script refuses (it wants a plain drive path)")
    tar = tmp_path / "rootfs.tar"
    tar.write_bytes(b"not a real rootfs")
    rc, out = _ps("-RootfsTar", str(tar), "-Location", str(loc), "-DryRun")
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
    assert not loc.exists() and not (tmp_path / "jk-staging").exists()


@needs_ps
def test_ps_real_run_refuses_without_virtualization(tmp_path):
    loc = tmp_path / "jk"
    rc, out = _ps("-RootfsTar", str(tmp_path / "missing.tar"), "-Location", str(loc))
    assert rc == 2, out
    assert "REFUSED: no hypervisor is running" in out and "Nothing was changed" in out
    assert "STEP 1" not in out and not loc.exists() and not (tmp_path / "jk-staging").exists()


@needs_ps
@pytest.mark.parametrize("args, phrase", [
    (["-Distro", "Ubuntu-24.04", "-RootfsTar", "x.tar"], "the distro name must be exactly 'jarvis-kernel'"),
    (["-RootfsTar", "x.tar", "-AdminUser", "root"], "admin user 'root'"),
    (["-AllowDownload"], "-AllowDownload needs -RootfsSha256"),
    ([], "Nothing is downloaded unless you pass -AllowDownload"),
    (["-RootfsTar", "x.tar", "-Location", "D:\\jarvis-vm\\x"], "the Gate B VMs are never touched"),
    (["-RootfsTar", "x.tar", "-Location", "D:\\my folder\\x"], "not a plain drive path"),
], ids=["distro-name", "admin-root", "download-needs-hash", "no-rootfs", "vm-folder", "path-with-space"])
def test_ps_dry_run_reports_input_refusals(args, phrase):
    rc, out = _ps(*args, "-DryRun")
    assert rc == 0, out
    assert phrase in out and "a real run would be REFUSED" in out, out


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
                 "install -d -o root -g jarvis-state -m 1771 /srv/jarvis/safety",
                 "install -d -o jarvis-state -g jarvis-stateread -m 0710 /srv/jarvis/state",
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
    assert rc == 0 and "not found under --source-dir" in out and "WP-04" not in out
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
                 "fingerprint of " + SAMPLE_REPO, "--max-minutes 0.02", "BUDGET_EXCEEDED",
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
                 "--repo " + SAMPLE_REPO + " --max-minutes 45 --max-cost 2.00",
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


# ------------------------------------------------------------------ COUNCIL-m1-hostfix-r1 B1: repository location
def test_clone_root_is_writable_for_the_daemon_only():
    """The unit of record lists the clone root; the nightly unit does not (ruling B1 condition 3)."""
    unit = _unit_lines(UNIT_OF_RECORD)
    rw = [ln for ln in unit if ln.startswith("ReadWritePaths=")]
    assert rw == ["ReadWritePaths=/srv/jarvis/app/workspace /srv/jarvis/data /srv/jarvis/backups"
                  " /srv/jarvis-repos"]
    assert not any("jarvis-interlock" in p for p in rw[0].split("=", 1)[1].split())   # Council r6
    nightly = next(ln for ln in _unit_lines(NS / "jarvis-nightshift.service") if ln.startswith("ReadWritePaths="))
    assert not any(p.startswith("/srv/jarvis-repos") for p in nightly.split("=", 1)[1].split())
    # the supported provisioner creates it (jarvis:jarvis 0750) before the unit is verified
    prov = _lf_text(PROVISION)
    assert "run install -d -o jarvis -g jarvis -m 0750 /srv/jarvis-repos" in prov
    assert prov.index("/srv/jarvis-repos\n") < prov.index("unit_verifies() {")


@pytest.mark.xfail(strict=True, reason="JV-SEC-950: pins the layout body of the retired installer "
                                       "deploy/wsl/bootstrap-in-wsl.sh (COUNCIL-fix1215-w1 item 7(a)); the "
                                       "provisioner assertion stays active in the test above")
def test_pin_retired_bootstrap_creates_the_clone_root():
    """Split out of test_clone_root_is_writable_for_the_daemon_only."""
    assert "run sudo install -d -o jarvis -g jarvis -m 0750 /srv/jarvis-repos" in _lf_text(WSL / "bootstrap-in-wsl.sh")


def test_owner_checklist_step7_registers_and_checks_the_clone():
    text = _lf_text(NS / "OWNER-CHECKLIST.md")
    step7 = text[text.index("### 7."):text.index("### 8.")]
    for want in ("install -d -o jarvis -g jarvis -m 0750 /srv/jarvis-repos",
                 'runuser -u jarvis -- git clone "$REPO_SOURCE" /srv/jarvis-repos/approved-repo',
                 "chmod 0750 /srv/jarvis-repos/approved-repo",
                 "nano /etc/jarvis/jarvis.env",
                 "JARVIS_APPROVED_REPOS=/srv/jarvis-repos/approved-repo",
                 "NIGHTSHIFT_REPO=/srv/jarvis-repos/approved-repo",
                 "source /root/jarvis-stage/src/deploy/nightshift/lib-nightshift.sh",
                 "ns_load_all_env",
                 "ns_jarvis_py -m jarvis_platform.workspace.approved_repos check /srv/jarvis-repos/approved-repo",
                 "approved: /srv/jarvis-repos/approved-repo"):
        assert want in step7, want
    assert "/srv/jarvis/data/repos" not in text


def _layout(tmp_path):
    """A copy of the documented layout under tmp_path: JARVIS_HOME/srv/jarvis with its data dir,
    and the clone root srv/jarvis-repos next to it (not inside)."""
    home = tmp_path / "srv" / "jarvis"
    (home / "data").mkdir(parents=True)
    (home / "app").mkdir()
    env = {"JARVIS_HOME": str(home), "JARVIS_DATA": str(home / "data"), "JARVIS_APP": str(home / "app"),
           "JARVIS_HALT_FILE": str(tmp_path / "etc" / "jarvis" / "HALT")}
    return home, env


def _git_init(path):
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True, capture_output=True, timeout=60,
                   env=hermetic_git_env())


@pytest.mark.skipif(shutil.which("git") is None, reason="no git on this host")
def test_clone_under_the_new_root_is_refused_until_registered_and_old_root_stays_denied(tmp_path):
    from jarvis_platform.workspace import approved_repos as ar
    home, env = _layout(tmp_path)
    new = tmp_path / "srv" / "jarvis-repos" / "approved-repo"
    old = home / "data" / "repos" / "approved-repo"
    _git_init(new)
    _git_init(old)
    assert ar.deny_reason(str(new), env) is None
    # an existing clone there is refused before exact registration ...
    with pytest.raises(ar.RepoRefused) as exc:
        ar.check(str(new), env)
    assert exc.value.code == ar.NOT_APPROVED
    # ... a parent entry is not an exact registration ...
    with pytest.raises(ar.RepoRefused):
        ar.check(str(new), dict(env, JARVIS_APPROVED_REPOS=str(new.parent)))
    # ... and accepted afterwards
    assert ar.check(str(new), dict(env, JARVIS_APPROVED_REPOS=str(new))) == ar._real(str(new))
    # the old documented location stays denied even when explicitly registered
    both = os.pathsep.join([str(old), str(new)])
    with pytest.raises(ar.RepoRefused) as exc:
        ar.check(str(old), dict(env, JARVIS_APPROVED_REPOS=both))
    assert exc.value.code == ar.DENIED and "JARVIS_HOME" in str(exc.value)


@pytest.mark.skipif(os.name == "nt", reason="the documented /srv paths are POSIX paths")
def test_documented_sample_path_clears_the_deny_list_and_the_old_one_does_not():
    from jarvis_platform.workspace import approved_repos as ar
    layout = {"JARVIS_HOME": "/srv/jarvis", "JARVIS_DATA": "/srv/jarvis/data"}
    assert ar.deny_reason(SAMPLE_REPO, layout) is None
    assert ar.deny_reason(OLD_REPO, layout) is not None
    assert ar.deny_reason(OLD_REPO, dict(layout, JARVIS_APPROVED_REPOS=OLD_REPO)) is not None


# ------------------------------------------------------------------ review B2: the task id comes from stdout only
_STUB = r'''
import os, sys
order = os.environ["STUB_ORDER"]
if order == "refused":
    sys.stderr.write("repo refused: not in the approved-repo registry\n")
    sys.exit(2)
if order == "garbage":
    sys.stdout.write("hello\n")
    sys.exit(0)
out = lambda: (sys.stdout.write("7\n"), sys.stdout.flush())
err = lambda: (sys.stderr.write("queued task 7 for /r; started nothing.\n"), sys.stderr.flush())
if order == "id-first":
    out(); err()
elif order == "notice-first":
    err(); out()
else:                      # like intake.py: print() to stdout, then to stderr, no explicit flush
    print("7")
    print("queued task 7 for /r; started nothing.", file=sys.stderr)
'''

_DRIVER = r'''
set -euo pipefail
. "$LIB"
# Test double for the account switch only: run the stub instead of `runuser ... $NS_PY`.
ns_as_jarvis() { shift; "$PYEXE" "$STUB" "$@"; }
if ns_submit "a goal" /r --max-minutes 5; then echo "RESULT=ID:$NS_TASK_ID"; else echo "RESULT=REFUSED"; fi
printf 'SUBMIT_OUT<<%s>>\n' "$NS_SUBMIT_OUT"
# Control: what a merged stdout+stderr stream ends with (the old parsing took this line).
merged=$("$PYEXE" "$STUB" -m jarvis_platform submit x 2>&1 || true)
printf 'MERGED_LAST=%s\n' "$(printf '%s\n' "$merged" | tail -n 1)"
'''


def _submit(tmp_path, order, unbuffered):
    import sys
    stub = tmp_path / "stub.py"
    stub.write_text(_STUB, encoding="utf-8", newline="\n")
    drv = tmp_path / "drv.sh"
    drv.write_text(_DRIVER, encoding="utf-8", newline="\n")
    env = dict(os.environ, LIB=LIB.as_posix(), STUB=stub.as_posix(), STUB_ORDER=order,
               PYEXE=pathlib.Path(sys.executable).as_posix())
    env.pop("PYTHONUNBUFFERED", None)
    if unbuffered:
        env["PYTHONUNBUFFERED"] = "1"
    res = subprocess.run([_bash(), drv.as_posix()], capture_output=True, text=True, timeout=60, env=env,
                         stdin=subprocess.DEVNULL)
    assert res.returncode == 0, res.stderr + res.stdout
    return res.stdout


@needs_bash
@pytest.mark.parametrize("unbuffered", [True, False], ids=["PYTHONUNBUFFERED=1", "unset"])
@pytest.mark.parametrize("order", ["id-first", "notice-first", "print"])
def test_ns_submit_reads_the_id_from_stdout_only(tmp_path, order, unbuffered):
    out = _submit(tmp_path, order, unbuffered)
    assert "RESULT=ID:7" in out, out
    assert "queued task 7" in out.split("SUBMIT_OUT<<", 1)[1], "stderr is kept for the log"
    if order == "id-first" or (order == "print" and unbuffered):
        # the case that broke: merged output ends with the notice, not the id
        assert "MERGED_LAST=queued task 7" in out, out


@needs_bash
@pytest.mark.parametrize("order", ["refused", "garbage"])
def test_ns_submit_refusal_and_non_numeric_stdout(tmp_path, order):
    out = _submit(tmp_path, order, True)
    assert "RESULT=REFUSED" in out, out
    if order == "refused":
        assert "not in the approved-repo registry" in out.split("SUBMIT_OUT<<", 1)[1]


# ------------------------------------------------------------------ review S6/S7: acceptance reads structured lines
def test_acceptance_reads_the_reports_structured_lines():
    """AC5/AC7 parse exact report lines; they must match what jarvis_platform.report renders."""
    morning = (ROOT / "01-CORE-ENGINE" / "jarvis_platform" / "report" / "morning.py").read_bytes().decode(
        "utf-8").replace("\r\n", "\n")                              # a Python file: CRLF checkouts are fine
    assert 'VERIFIED = "**VERIFIED**"' in morning and 'return f"- {VERIFIED} {text}"' in morning
    assert 'f"{VERIFIED} AUDIT CHAIN: {chain[\'status\']} | FINAL MISSION STATE: {fs}"' in morning
    for frag in ('"budget limit that stopped the task, from the budget record: {code(',
                 '"diff captured at mission end: branch {code(d.get(\'branch\'), 200)}, base commit "',
                 '"diff stat summary: {code(stat[-1], 300)}"', '"diff stat: empty (no file changed)"'):
        assert frag in morning, frag
    accept = _lf_text(ACCEPT)
    assert "AC5_FIRST_LINE='**VERIFIED** AUDIT CHAIN: INTACT | FINAL MISSION STATE: BUDGET_EXCEEDED'" in accept
    assert "grep -m 1 'BUDGET_EXCEEDED'" not in accept            # no match anywhere in the report
    assert '--verify --report "$OUT_DIR/report-$TASK_MAIN.md"' in accept
    assert '--filter "label=jarvis.task=$1"' in _lf_text(LIB)
    assert '--verify --report "$REPORT"' in _lf_text(NIGHTLY)


def _report_diff_check_fn():
    """ac7_hardening + report_diff_check, cut verbatim out of run-acceptance.sh."""
    text = _lf_text(ACCEPT)
    start = text.index('AC7_HARD=()\nac7_hardening() {')
    fn = text.index('DIFF_MSG=""\nreport_diff_check() {', start)
    end = text.index("\n}\n", fn) + 3
    return text[start:end]


_DIFF_DRIVER = r'''
set -euo pipefail
. "$LIB"
ns_as_jarvis() { "$@"; }
. "$FN"
if report_diff_check "$REPORT_FILE"; then echo "RC=0"; else echo "RC=1"; fi
printf 'MSG=%s\n' "$DIFF_MSG"
'''


@needs_bash
@pytest.mark.skipif(shutil.which("git") is None, reason="no git on this host")
@pytest.mark.parametrize("variant", [
    "agree", "stat-differs", "head-differs", "no-worktree",
    # REVIEW-M1-fixes finding 1: a normal mission end releases the worktree (isolation._close_scope
    # -> release), so AC7 falls back to the branch tip plus the saved _patches/<id>.patch.
    "released-agree", "released-patch-differs", "released-tip-differs", "released-no-patch",
    "released-empty-but-patch-not",
    # a HALT keeps the worktree (COUNCIL-m1-safety-r1 S3): the live-worktree path is used even
    # though the saved patch exists too
    "halt-kept",
    # REVIEW-M1-fixes NIT 8: AC7's host git is hardened; a configured filter driver never runs
    "agree-driver-blanked", "released-driver-blanked",
    # REVIEW-M1-fixes-delta A: the released path checks the report's base commit and that the
    # saved patch applies to it; D: positive empty diff, symlinked patch; E: branch-name check
    "released-wrong-base", "released-patch-not-applicable", "released-empty-agree",
    "released-patch-symlink", "released-bad-branch"])
def test_ac7_git_cross_check(tmp_path, variant):
    def git(*a, cwd, env=None):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.autocrlf=false",
                               *a], cwd=str(cwd), check=True, capture_output=True, text=True, timeout=60,
                              env=hermetic_git_env(env)).stdout
    repo = tmp_path / "repo"
    _git_init(repo)
    (repo / "a.txt").write_bytes(b"1\n")
    git("add", "a.txt", cwd=repo)
    git("commit", "-q", "-m", "base", cwd=repo)
    base = git("rev-parse", "HEAD", cwd=repo).strip()
    wt = tmp_path / "wt"
    git("worktree", "add", "-q", "-b", "jarvis/night/7", str(wt), base, cwd=repo)
    empty = variant == "released-empty-agree"                    # the task changed nothing
    if not empty:
        (wt / "a.txt").write_bytes(b"2\n")
        git("commit", "-q", "-am", "task", cwd=wt)
    head = git("rev-parse", "HEAD", cwd=wt).strip()
    if not empty:
        (wt / "b.txt").write_bytes(b"x\ny\n")                   # untracked: still part of the diff
    (wt / ".jarvis_runs").mkdir()
    (wt / ".jarvis_runs" / "junk.txt").write_bytes(b"never counted\n")
    # the saved patch, written the way isolation.capture_diff writes it
    data = tmp_path / "data"
    patches = data / "task_worktrees" / "_patches"
    patches.mkdir(parents=True)
    idx_env = hermetic_git_env(dict(os.environ, GIT_INDEX_FILE=str(tmp_path / "tmp.index")))
    git("add", "-A", "--", ".", ":(exclude).jarvis_runs", cwd=wt, env=idx_env)
    patch = subprocess.run(["git", "diff", "--cached", "--no-ext-diff", "--no-textconv", "--no-color", "--binary",
                            base], cwd=str(wt), env=idx_env, check=True, capture_output=True, timeout=60).stdout
    if variant == "released-patch-differs":                   # committed change only: 1 file
        patch = subprocess.run(["git", "diff", "--binary", base, head], cwd=str(wt), check=True,
                               capture_output=True, timeout=60, env=hermetic_git_env()).stdout
    if empty:
        assert patch == b"", patch
    if variant == "released-patch-not-applicable":            # same stat, but context not in base
        assert b"\n-1\n" in patch, patch
        patch = patch.replace(b"\n-1\n", b"\n-9\n", 1)
    if variant == "released-patch-symlink":                   # a valid patch, reached via a symlink
        (tmp_path / "real.patch").write_bytes(patch)
        try:
            os.symlink(tmp_path / "real.patch", patches / "7.patch")
        except (OSError, NotImplementedError) as e:
            pytest.skip(f"cannot create a symlink on this host: {e}")
    elif variant != "released-no-patch":
        (patches / "7.patch").write_bytes(patch)
    released = variant.startswith("released") or variant == "no-worktree"
    if released:
        git("worktree", "remove", "--force", str(wt), cwd=repo)
        git("worktree", "prune", cwd=repo)
        assert not wt.exists()
    marker = tmp_path / "driver-ran"
    if variant.endswith("driver-blanked"):
        git("config", "filter.evil.clean", f"sh -c 'touch {marker.as_posix()}; cat'", cwd=repo)
        git("config", "filter.evil.smudge", f"sh -c 'touch {marker.as_posix()}; cat'", cwd=repo)
        git("config", "filter.evil.required", "true", cwd=repo)
        info = repo / ".git" / "info"
        info.mkdir(exist_ok=True)
        (info / "attributes").write_bytes(b"* filter=evil\n")
    summary = "2 files changed, 3 insertions(+), 1 deletion(-)"
    if variant == "stat-differs":
        summary = "1 file changed, 1 insertion(+)"
    if variant in ("head-differs", "released-tip-differs"):
        head = base
    branch = {"no-worktree": "jarvis/night/8", "released-bad-branch": "jarvis/night/../7"}.get(
        variant, "jarvis/night/7")
    stat_line = f"- **VERIFIED** diff stat summary: `{summary}`\n"
    if variant in ("released-empty-but-patch-not", "released-empty-agree"):
        stat_line = "- **VERIFIED** diff stat: empty (no file changed)\n"
    report_base = base
    if variant == "released-wrong-base":                      # same tree, but unrelated history
        report_base = git("commit-tree", f"{base}^{{tree}}", "-m", "unrelated", cwd=repo).strip()
        assert report_base != base
    report = tmp_path / "report.md"
    report.write_text("**VERIFIED** AUDIT CHAIN: INTACT | FINAL MISSION STATE: DONE\n\n"
                      f"- **VERIFIED** diff captured at mission end: branch `{branch}`, base commit `{report_base}`, "
                      f"head `{head}`\n" + stat_line, encoding="utf-8", newline="\n")
    fn = tmp_path / "fn.sh"
    fn.write_text(_report_diff_check_fn(), encoding="utf-8", newline="\n")
    drv = tmp_path / "drv.sh"
    drv.write_text(_DIFF_DRIVER, encoding="utf-8", newline="\n")
    env = dict(os.environ, LIB=LIB.as_posix(), FN=fn.as_posix(), REPORT_FILE=report.as_posix(),
               REPO=repo.as_posix(), JARVIS_DATA=data.as_posix())
    res = subprocess.run([_bash(), drv.as_posix()], capture_output=True, text=True, timeout=120, env=env,
                         stdin=subprocess.DEVNULL)
    out = res.stdout + res.stderr
    assert res.returncode == 0, out
    if variant in ("agree", "halt-kept", "agree-driver-blanked"):
        assert "RC=0" in res.stdout and "git diff --stat of" in res.stdout and "agrees with the report" in res.stdout, out
    elif variant in ("released-agree", "released-driver-blanked"):
        assert "RC=0" in res.stdout and "worktree released" in res.stdout, out
        assert "7.patch applies to that base" in res.stdout, out
        assert f"agrees with the report ('{summary}')" in res.stdout, out
        assert "committed-only stat" in res.stdout and "1 file changed" in res.stdout, out
        assert "not an independent recomputation" in res.stdout, out
    elif variant == "released-empty-agree":
        assert "RC=0" in res.stdout and "worktree released" in res.stdout, out
        assert "agrees with the report ('empty')" in res.stdout, out
        assert f"committed-only stat {base}..{head}: 'empty'" in res.stdout, out
    else:
        assert "RC=1" in res.stdout, out
        want = {"stat-differs": "gives '2 files changed", "head-differs": "the report says",
                "no-worktree": "branch tip is 'missing'",
                "released-patch-differs": "git apply --stat of the saved patch",
                "released-tip-differs": "(released) and the branch tip is",
                "released-no-patch": "is missing, so the diff cannot be re-checked",
                "released-empty-but-patch-not": "but the saved patch",
                "released-wrong-base": "is not an ancestor of the branch tip",
                "released-patch-not-applicable": "does not apply to base",
                "released-patch-symlink": "is missing, so the diff cannot be re-checked",
                "released-bad-branch": "unexpected branch name"}[variant]
        assert want in res.stdout, out
    assert not marker.exists(), "a configured filter driver ran during the AC7 cross-check"


# ------------------------------------------------------------------ CONTRACT-B6-R1 E-T10 (review S-5)
def _group_check(groups, stateread_gid="998", gid="1001"):
    """Run ns_jarvis_no_extra_groups with `id` and `getent` replaced by shell functions."""
    getent = (f'getent() {{ [ "$1 $2" = "group jarvis-stateread" ] && echo "jarvis-stateread:x:{stateread_gid}:jarvis"; }}'
              if stateread_gid else 'getent() { return 2; }')
    script = (f'source "{LIB.as_posix()}"\n'
              f'id() {{ case "$1" in -G) echo "{groups}" ;; -g) echo "{gid}" ;; *) return 1 ;; esac; }}\n'
              f'{getent}\n'
              'if ns_jarvis_no_extra_groups; then echo RESULT=yes; else echo RESULT=no; fi\n')
    res = subprocess.run([_bash(), "-c", script], capture_output=True, text=True, timeout=60,
                         stdin=subprocess.DEVNULL)
    assert res.returncode == 0, res.stderr
    return res.stdout.strip().splitlines()[-1] == "RESULT=yes"


@needs_bash
@pytest.mark.parametrize("groups,expected", [
    ("1001", True),                    # {gid}
    ("1001 998", True),                # {gid, stateread}
    ("1001 999", False),               # {gid, docker}
    ("1001 998 999", False),           # {gid, stateread, docker}
    ("1001 999 998", False),           # any other order/extra group refuses
    ("1001 27", False),                # {gid, sudo}
    ("998 1001", False),               # supplementary first: not the id -G shape
    ("", False),
])
def test_e_t10_no_extra_groups_accepts_only_gid_or_gid_plus_stateread(groups, expected):
    assert _group_check(groups) is expected


@needs_bash
def test_e_t10_stateread_missing_accepts_only_gid():
    assert _group_check("1001", stateread_gid=None) is True
    assert _group_check("1001 998", stateread_gid=None) is False
    assert _group_check("1001 1001", stateread_gid="1001") is False   # stateread may not be the primary gid


def test_e_t10_the_three_callers_still_call_it():
    for script, label in ((ACCEPT, "the jarvis account is in no extra group except jarvis-stateread (not docker, not sudo)"),
                          (BUILD, "the jarvis account exists and is in no extra group except jarvis-stateread (not docker)"),
                          (DOCKER, "the jarvis account is in no extra group except jarvis-stateread (not docker, not sudo)")):
        assert f'ns_check "{label}" ns_jarvis_no_extra_groups' in _lf_text(script), script.name
    lib = _lf_text(LIB)
    assert "ns_jarvis_no_extra_groups() {" in lib and "jarvis-stateread" in lib


# ------------------------------------------------------------------ CONTRACT-B6-R1 E-T6 (provision script, static)
def test_e_t6_provision_creates_r1_accounts_and_layout_without_enrolling():
    text = _lf_text(PROVISION)
    code = "\n".join(_code_lines(text))
    for needed in (
            "run useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin jarvis-state",
            "run groupadd --system jarvis-stateread",
            "run usermod -a -G jarvis-stateread jarvis",
            "run install -d -o root -g jarvis-state -m 1771 /srv/jarvis/safety",
            "run install -d -o jarvis-state -g jarvis-stateread -m 0710 /srv/jarvis/state",
            "/proc/sys/kernel/yama/ptrace_scope"):
        assert needed in text, needed
    assert "sysctl" not in code          # reported, never changed
    for forbidden in ("jarvis-safety-enroll", "safety-manifest.json", "systemctl enable", "systemctl start",
                      "jarvis-state-writer"):
        assert forbidden not in code, forbidden
    assert halt_removal_lines(text) == []

# ------------------------------------------------------------------ JV-SEC-1207 (COUNCIL-fix1215-w6c item 10)
def test_sec1207_root_runs_are_skipped_unless_opted_in(monkeypatch):
    assert "JV-SEC-1207" in guard.root_run_refusal(euid=0, environ={})
    assert guard.root_run_refusal(euid=0, environ={guard.OPT_IN: "0"}) is not None
    assert guard.root_run_refusal(euid=0, environ={guard.OPT_IN: "1"}) is None
    assert guard.root_run_refusal(euid=1000, environ={}) is None
    # _sh itself skips before it starts anything.
    monkeypatch.setattr(guard, "effective_uid", lambda: 0)
    monkeypatch.delenv(guard.OPT_IN, raising=False)
    started = []

    def refuse(*a, **k):
        started.append(a)
        raise AssertionError("a script was started in a root run that was not opted in")

    monkeypatch.setattr(subprocess, "run", refuse)
    with pytest.raises(pytest.skip.Exception) as exc:
        _sh(PROVISION, "--dry-run")
    assert "JV-SEC-1207" in str(exc.value) and guard.OPT_IN in str(exc.value)
    assert started == []


@pytest.mark.parametrize("line", [
    "command /usr/bin/rm -rf /srv/x", "  exec /usr/sbin/useradd jarvis", "env /usr/bin/install -d /etc/x",
    "env FOO=1 /bin/rm x", "env -i /usr/bin/systemctl start x", "command -p /bin/mv a b",
    "run command /usr/bin/chown root x", "x=1; exec '/usr/bin/rm' y", "sudo env /usr/bin/rm z"])
def test_sec1207_scanner_refuses_absolute_path_stub_bypasses(line):
    assert guard.absolute_path_bypasses(line + "\n") == [line.strip()]


@pytest.mark.parametrize("line", [
    "command -v /usr/bin/rm", "command -V systemctl", "command rm x", "env rm x", "exec \"$@\"",
    "# exec /usr/bin/rm is not allowed", "env FOO=1 rm x", "printf 'environment /x'"])
def test_sec1207_scanner_accepts_stubbed_forms_lookups_and_comments(line):
    assert guard.absolute_path_bypasses(line + "\n") == []


def test_sec1207_stub_set_covers_bare_names_absolute_paths_and_programs(tmp_path):
    stubs = guard.write_stubs(tmp_path / "stubs")
    functions = pathlib.Path(stubs["BASH_ENV"]).read_text(encoding="utf-8")
    for name in ("sudo", "runuser", "rm", "mv", "install", "useradd", "systemctl", "apt-get", "docker",
                 "/usr/bin/rm", "/bin/rm", "/usr/sbin/useradd", "/usr/bin/install", "/usr/bin/systemctl",
                 "/usr/libexec/docker/dockerd-rootless.sh"):
        assert f"function {name} {{" in functions, name
    for name in guard.MUTATING_COMMANDS:
        assert (pathlib.Path(stubs["stub_bin"]) / name).is_file(), name
    assert 'function python3 { case " $* " in *" -m venv "*|*" -m pip "*|*" -m ensurepip "*)' in functions
    # Every command word the scripts hand to run / ns_run is stubbed, is one of the scripts' own
    # functions, or is listed here with the reason it is covered.
    covered_otherwise = {
        "env": "runs the program that follows it from PATH, where the stub programs come first",
        "find": "its -exec children (chown, chmod) come from PATH, where the stub programs come first",
        '"$VENV/bin/python"': "the fixed venv interpreter path is a filtered interpreter",
    }
    assert "/srv/jarvis/venv/bin/python" in guard.FILTERED_INTERPRETERS
    assert "VENV=/srv/jarvis/venv\n" in _lf_text(PROVISION)
    everything = "\n".join(_lf_text(s) for s in ALL_SH)
    words = set(re.findall(r"^\s*(?:run|ns_run)\s+(?:sudo\s+)?(\S+)", everything, flags=re.M))
    assert {"install", "systemctl", "useradd", "apt-get"} & words, "the inventory must see the scripts"
    for word in sorted(words):
        own_function = re.search(rf"^\s*{re.escape(word)}\s*\(\)", everything, flags=re.M)
        assert (word in guard.MUTATING_COMMANDS or word in guard.FILTERED_INTERPRETERS
                or word in covered_otherwise or own_function), \
            f"`{word}` is run by a host script but is neither stubbed nor accounted for"
    # REVIEW-w3f3r3-w4f1-w6cr3 C.3: `command /abs`, `exec /abs` and `env /abs` reach the real
    # binary past every stub, so no host script may use those forms.
    for s in ALL_SH:
        assert guard.absolute_path_bypasses(_lf_text(s)) == [], s.name
    env = guard.stub_environment(stubs, {"PATH": "/x"})
    assert env["PATH"].split(os.pathsep) == [stubs["stub_bin"], "/x"]
    assert "BASH_ENV" not in os.environ or os.environ["BASH_ENV"] != stubs["BASH_ENV"], "copies, never mutates"


@needs_bash
def test_sec1207_opted_in_root_run_reaches_only_stubs_on_disposable_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(guard, "effective_uid", lambda: 0)
    monkeypatch.setenv(guard.OPT_IN, "1")
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "keep.txt").write_bytes(b"still here\n")
    attempts = [
        'rm -rf "$V"',
        'command rm -rf "$V"',
        'sudo rm -rf "$V"',
        '/usr/bin/rm -rf "$V"',
        '/bin/rm -rf "$V"',
        'runuser -u jarvis -- rm -rf "$V"',
        'mv "$V" "$V.moved"',
        'chmod 000 "$V"',
        'install -d -m 0755 "$V/new-dir"',
        '/usr/sbin/useradd sec1207-probe',
        'systemctl start sec1207-probe.service',
        'apt-get install -y sec1207-probe',
        "bash -c 'rm -rf \"$1\"' _ \"$V\"",
    ]
    script = tmp_path / "disposable.sh"
    body = ["#!/usr/bin/env bash", f'V="{victim.as_posix()}"']
    body += [f"{line}; echo \"rc=$?\"" for line in attempts]
    # A program that starts another program by name (find -exec) gets the stub program from PATH.
    body += ['find "$V" -name keep.txt -exec rm -f {} +; echo "find-rc=$?"', "echo finished"]
    script.write_bytes(("\n".join(body) + "\n").encode("utf-8"))
    rc, out, calls = _sh_raw(script)
    assert rc == 0 and out.rstrip().endswith("finished"), out
    assert out.count(f"rc={guard.STUB_RC}") == len(attempts), out
    assert len(calls) == len(attempts) + 1, calls
    assert "find-rc=0" not in out and any(c.startswith("rm -f ") and c.endswith("keep.txt") for c in calls), calls
    assert (victim / "keep.txt").read_bytes() == b"still here\n", "the disposable target is untouched"
    assert sorted(p.name for p in tmp_path.iterdir() if p.name.startswith("victim")) == ["victim"]
    assert sorted(p.name for p in victim.iterdir()) == ["keep.txt"]
    for want in ("sudo rm -rf", "/usr/bin/rm -rf", "/bin/rm -rf", "runuser -u jarvis -- rm -rf",
                 "/usr/sbin/useradd sec1207-probe", "systemctl start", "apt-get install", "install -d", "chmod 000"):
        assert any(c.startswith(want) for c in calls), (want, calls)
    # The checked runner turns any intercepted command into a failure.
    with pytest.raises(AssertionError, match="reached mutating command"):
        _sh(script)
    # The real dry runs, opted in as root, reach no mutating command at all.
    for real, extra in ((PROVISION, ()), (DOCKER, ()), (BUILD, ()), (ACCEPT, ()), (NIGHTLY, ())):
        rc, out, calls = _sh_raw(real, "--dry-run", *extra)
        assert calls == [], (real.name, calls)
