"""Audit 2026-12-10 fixes (P3 issues 2, 3, 4, 9, 11; P6 issues 7, 8): deploy files.

enforcement_check is tested against text printed by the REAL core.bootstrap.main(), not a made-up
string. A real passing host cannot be produced here (it needs root-owned files on Linux), so the
passing case uses the real Runtime with only preflight()'s verdict replaced: the PRINTING code and
the status path are the kernel's own. That is a format test; it is not evidence that any host is
ENFORCED."""
import importlib.util
import os
import pathlib
import shutil
import subprocess
import sys

import pytest

import core.bootstrap as bootstrap
from jarvis_platform import __main__ as M
from jarvis_platform.planner.factory import PROVIDERS
from tests._halt_scan import halt_removal_lines

ROOT = pathlib.Path(__file__).resolve().parents[4]
pytestmark = pytest.mark.skipif(not (ROOT / "deploy").is_dir(),
                                reason="root deploy/ absent (deployed JARVIS_APP layout)")


def _ec():
    spec = importlib.util.spec_from_file_location("ec_fix", ROOT / "deploy/check/enforcement_check.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture
def kernel_env(tmp_path, monkeypatch, b6_binding):
    app = tmp_path / "app"
    (app / "workspace").mkdir(parents=True)
    data = tmp_path / "data"
    data.mkdir()
    (tmp_path / "halt").mkdir()          # an existing, user-writable HALT directory: ADVISORY
    for k, v in {"JARVIS_HOME": tmp_path, "JARVIS_APP": app, "JARVIS_WORKSPACE": app / "workspace",
                 "JARVIS_DATA": data, "JARVIS_HALT_FILE": tmp_path / "halt" / "HALT",
                 "JARVIS_SAFETY_DB": data / "jarvis_safety.db",
                 "JARVIS_AUTONOMY_DB": data / "jarvis_autonomy.db",
                 "JARVIS_AUDIT_DB": data / "jarvis_audit.db"}.items():
        monkeypatch.setenv(k, str(v))
    # TEST-ONLY emulated B6 binding (no-op without B6): this is a format test of enforcement_check's
    # parsing of the kernel's printed preflight/status; the emulation verifies only the binding, the
    # kernel's own OS-enforcement checks still report ADVISORY on this host.
    b6_binding(data / "jarvis_safety.db", tmp_path / "halt" / "HALT")
    return tmp_path


def _run(capsys, sub):
    capsys.readouterr()
    rc = bootstrap.main([sub])
    return rc, capsys.readouterr().out


def _passing_runtime(monkeypatch):
    class PassingRuntime(bootstrap.Runtime):
        def preflight(self):
            rep = super().preflight()
            rep["checks"] = {k: (k != "running_as_root") for k in rep["checks"]}
            rep["blockers"], rep["go"] = [], True
            return rep
    monkeypatch.setattr(bootstrap, "Runtime", PassingRuntime)


def test_real_output_of_this_host_is_advisory_with_the_kernel_blockers(kernel_env, capsys):
    ec = _ec()
    pre_rc, pre = _run(capsys, "preflight")          # real kernel, nothing patched
    st_rc, st = _run(capsys, "status")
    assert pre_rc == 1 and st_rc == 0 and "BLOCKERS:" in pre
    verdict, blockers = ec.summarize(pre_rc, pre, st_rc, st)
    assert verdict == "ADVISORY"
    assert any(b.startswith("kill switch is advisory") for b in blockers)
    assert any(b.startswith("scope guard is advisory") for b in blockers)
    assert "check failed: kill_switch_os_enforced = False" in blockers
    assert "preflight exit code 1" in blockers


def test_real_passing_format_is_enforced(kernel_env, capsys, monkeypatch):
    ec = _ec()
    _passing_runtime(monkeypatch)
    pre_rc, pre = _run(capsys, "preflight")
    st_rc, st = _run(capsys, "status")
    # What the kernel really prints when it passes: lowercase keys, no word "ENFORCED" anywhere.
    assert pre_rc == 0 and "[ok  ] kill_switch_os_enforced = True" in pre
    assert "Preflight passed." in pre and "ENFORCED" not in pre + st
    assert ec.summarize(pre_rc, pre, st_rc, st) == ("ENFORCED", [])    # was ADVISORY: no ENFORCED marker

    # Every single thing that should break the verdict does.
    def verdict(p=pre, prc=pre_rc, s=st, src=st_rc):
        return ec.summarize(prc, p, src, s)[0]
    assert verdict(prc=1) == "ADVISORY"
    assert verdict(src=1) == "ADVISORY"
    assert verdict(p=pre.replace("Preflight passed.", "Preflight looked fine.")) == "ADVISORY"
    for name in ec.REQUIRED_OK:
        assert f"[ok  ] {name} = True" in pre, name
        assert verdict(p=pre.replace(f"[ok  ] {name} = True", f"[FAIL] {name} = False")) == "ADVISORY", name
        assert verdict(p=pre.replace(f"  [ok  ] {name} = True\n", "")) == "ADVISORY", name
    assert verdict(p=pre.replace("[ok  ] running_as_root = False", "[FAIL] running_as_root = True")) == "ADVISORY"
    assert verdict(p=pre + "\nBLOCKERS:\n  - something new\n") == "ADVISORY"
    assert verdict(p=pre.replace("halted:   False", "halted:   True")) == "ADVISORY"
    assert verdict(s=st.replace("'intact': True", "'intact': False")) == "ADVISORY"
    assert verdict(s="") == "ADVISORY"
    assert verdict(p="kill switch ENFORCED\nscope guard ENFORCED") == "ADVISORY"
    assert verdict(p="could not run: x", prc=2) == "UNKNOWN"


def test_real_halted_status_is_advisory(kernel_env, capsys, monkeypatch):
    ec = _ec()
    _passing_runtime(monkeypatch)
    pre_rc, pre = _run(capsys, "preflight")
    (kernel_env / "halt").mkdir(exist_ok=True)
    (kernel_env / "halt" / "HALT").write_text("")
    st_rc, st = _run(capsys, "status")
    verdict, blockers = ec.summarize(pre_rc, pre, st_rc, st)
    assert verdict == "ADVISORY" and "status: halted" in blockers


def test_enforcement_check_cli_runs_the_real_kernel(kernel_env):
    p = subprocess.run([sys.executable, str(ROOT / "deploy/check/enforcement_check.py"),
                        "--engine", str(ROOT / "01-CORE-ENGINE")], capture_output=True, text=True,
                       timeout=180, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    assert p.returncode == 1, p.stdout + p.stderr       # ADVISORY on a host without root-owned files
    assert "VERDICT: ADVISORY" in p.stdout and "blocker: kill switch is advisory" in p.stdout


# ------------------------------------------------------------ COUNCIL-fix1215-w13 item 5: host qualifier
WSL2_RELEASE = "5.15.167.4-microsoft-standard-WSL2\n"
PLAIN_RELEASE = "6.8.0-45-generic\n"


def _simulate_host(monkeypatch, tmp_path, release):
    """Simulate the host through path_containment's own inputs (release=None: unreadable)."""
    from security import path_containment as pc
    path = tmp_path / "osrelease"
    if path.exists():
        path.unlink()
    if release is not None:
        path.write_text(release, encoding="ascii")
    monkeypatch.setattr(pc, "_is_linux", lambda: True)
    monkeypatch.setattr(pc, "_OSRELEASE_PATH", str(path))
    monkeypatch.setattr(pc, "_WSL_MARKER_PATHS", ())
    for name in ("WSL_INTEROP", "WSL_DISTRO_NAME"):
        monkeypatch.delenv(name, raising=False)


def _checker_cli(monkeypatch, capsys, ec, pre_rc, pre, st_rc, st):
    """Run the checker's main() on CAPTURED preflight/status output of the real bootstrap."""
    outputs = {"preflight": (pre_rc, pre), "status": (st_rc, st)}
    monkeypatch.setattr(ec, "run_bootstrap", lambda engine, sub, python=None: outputs[sub])
    capsys.readouterr()
    rc = ec.main(["--engine", "unused"])
    out = capsys.readouterr().out
    return rc, [ln for ln in out.splitlines() if ln.startswith(("VERDICT:", "  blocker: "))]


@pytest.mark.parametrize("release, qualifier", [
    (WSL2_RELEASE, "VERDICT: ENFORCED | HOST BOUNDARY (WSL2): ENFORCED against the Linux service "
                   "accounts only; ADVISORY against the Windows user"),
    (None, "VERDICT: ENFORCED | HOST BOUNDARY UNVERIFIED: ENFORCED against the Linux service "
           "accounts only; ADVISORY against any user of an outer host"),
])
def test_checker_qualifies_enforced_on_wsl2_and_unverified_linux(kernel_env, capsys, monkeypatch,
                                                                  release, qualifier):
    ec = _ec()
    _passing_runtime(monkeypatch)
    _simulate_host(monkeypatch, kernel_env, release)
    pre_rc, pre = _run(capsys, "preflight")
    st_rc, st = _run(capsys, "status")
    assert "host boundary: " in pre                                  # bootstrap's emitted marker
    assert ec.summarize(pre_rc, pre, st_rc, st) == ("ENFORCED", [])  # classification unchanged
    rc, lines = _checker_cli(monkeypatch, capsys, ec, pre_rc, pre, st_rc, st)
    assert rc == 0                                                   # exit code unchanged
    assert len(lines) == 1 and lines[0].startswith(qualifier), lines


def test_checker_prints_bare_enforced_on_plain_linux(kernel_env, capsys, monkeypatch):
    ec = _ec()
    _passing_runtime(monkeypatch)
    _simulate_host(monkeypatch, kernel_env, PLAIN_RELEASE)
    pre_rc, pre = _run(capsys, "preflight")
    st_rc, st = _run(capsys, "status")
    assert "host boundary" not in pre.lower()
    rc, lines = _checker_cli(monkeypatch, capsys, ec, pre_rc, pre, st_rc, st)
    assert (rc, lines) == (0, ["VERDICT: ENFORCED"])


@pytest.mark.parametrize("release", [WSL2_RELEASE, None, PLAIN_RELEASE])
def test_checker_advisory_with_a_blocker_is_unchanged_on_every_host(kernel_env, capsys, monkeypatch, release):
    ec = _ec()
    _simulate_host(monkeypatch, kernel_env, release)
    pre_rc, pre = _run(capsys, "preflight")                          # real kernel: advisory here
    st_rc, st = _run(capsys, "status")
    verdict, blockers = ec.summarize(pre_rc, pre, st_rc, st)
    rc, lines = _checker_cli(monkeypatch, capsys, ec, pre_rc, pre, st_rc, st)
    assert verdict == "ADVISORY" and rc == 1
    assert lines[0] == "VERDICT: ADVISORY"
    assert lines[1:] == ["  blocker: " + b for b in dict.fromkeys(blockers)]
    assert any(b.startswith("kill switch is advisory") for b in blockers)


def test_checker_qualifies_an_unknown_host_boundary_marker():
    ec = _ec()
    pre = "host boundary: something-new (enforced against: x)\n"
    assert ec.display_verdict("ENFORCED", pre, "").startswith("ENFORCED | HOST BOUNDARY")
    assert ec.display_verdict("ENFORCED", "", "") == "ENFORCED"
    assert ec.display_verdict("ADVISORY", pre, "") == "ADVISORY"
    assert ec.display_verdict("UNKNOWN", pre, "") == "UNKNOWN"


# ------------------------------------------------------------ systemd unit + env
def _unit():
    return (ROOT / "deploy/systemd/jarvis-platform.service").read_bytes().decode("utf-8")


def test_unit_does_not_restart_on_refusal_halt_or_config_error():
    lines = _unit().splitlines()
    prevent = [ln for ln in lines if ln.startswith("RestartPreventExitStatus=")]
    assert len(prevent) == 1
    codes = {int(x) for x in prevent[0].split("=", 1)[1].split()}
    assert codes == {M.EXIT_REFUSED, M.EXIT_HALTED, M.EXIT_USAGE, M.EXIT_CONFIG} == {2, 3, 64, 78}
    assert "Restart=on-failure" in lines
    assert M.EXIT_OK == 0 and M.EXIT_FAILED == 1        # a crash (1) is still restarted


def test_unit_serves_api_in_daemon_and_loads_platform_env_after_kernel_env():
    text = _unit()
    assert "\r" not in text
    lines = text.splitlines()
    assert "ExecStart=/srv/jarvis/venv/bin/python -m jarvis_platform daemon --api" in lines
    envs = [ln for ln in lines if ln.startswith("EnvironmentFile=")]
    assert envs == ["EnvironmentFile=/etc/jarvis/jarvis.env", "EnvironmentFile=-/etc/jarvis/jarvis-platform.env"]
    assert ("ReadWritePaths=/srv/jarvis/app/workspace /srv/jarvis/data /srv/jarvis/backups"
            " /srv/jarvis-repos") in lines   # Decision 34 (W8); Council B1
    # Council r6: the base unit has exactly one write-path line and no interlock exception.
    assert len([ln for ln in lines if ln.startswith("ReadWritePaths=")]) == 1
    assert "/var/lib/jarvis-interlock" not in text and "/var/lib/jarvis-clean-exit" not in text
    assert "User=jarvis" in lines and "User=root" not in text
    # the flag the unit uses is one main() accepts
    assert M.main(["daemon", "--api", "--bogus"]) == 64


def test_platform_env_example_names_a_real_provider():
    text = (ROOT / "deploy/env/jarvis-platform.env.example").read_bytes().decode("utf-8")
    assert "\r" not in text
    values = [ln.split("=", 1)[1] for ln in text.splitlines() if ln.startswith("JARVIS_PLANNER_PROVIDER=")]
    assert values == ["fake"] and values[0] in PROVIDERS
    assert M.planner_config_error({"JARVIS_PLANNER_PROVIDER": values[0]}) is None
    # The value the runbook's env template sets is the one that must fail clearly.
    msg = M.planner_config_error({"JARVIS_PLANNER_PROVIDER": "deterministic"})
    assert msg and "'deterministic'" in msg and "jarvis-platform.env" in msg


def test_wsl_provisioner_starts_halted_and_checks_jarvis_cannot_clear_it():
    """JV-SEC-950 (COUNCIL-fix1215-w1 items 7(a), 16): bootstrap-in-wsl.sh is retired as an installer.
    These HALT safety assertions are carried to the supported provisioner and stay active."""
    raw = (ROOT / "deploy/wsl/provision-jarvis-kernel.sh").read_bytes()
    assert b"\r" not in raw
    text = raw.decode("utf-8")
    assert "HALT:-0" not in text                         # HALT is not opt-in
    lines = [ln.strip() for ln in text.splitlines()]
    # chown -h: never follow a symlink (review F3 of 66425b4)
    assert "run touch /etc/jarvis/HALT" in lines and "run chown -h root:root /etc/jarvis/HALT" in lines
    # CONTRACT-B6-R1 R-6: non-mutating write check for both service accounts, after HALT exists
    assert "jarvis_cannot_unhalt() { account_cannot_unhalt jarvis; }" in lines
    assert "state_cannot_unhalt() { account_cannot_unhalt jarvis-state; }" in lines
    assert '! runuser -u "$a" -- test -w "$p" || { say "$a can write $p"; return 1; }' in lines
    assert halt_removal_lines(text) == []
    assert text.index("run touch /etc/jarvis/HALT") < text.index(
        'check "the jarvis account can neither remove HALT nor write in /etc/jarvis" jarvis_cannot_unhalt')
    assert text.index("run touch /etc/jarvis/HALT") < text.index(
        'check "the jarvis-state account can neither remove HALT nor write in /etc/jarvis" state_cannot_unhalt')
    assert "wsl.exe -u root" in (ROOT / "deploy/wsl/README.md").read_text(encoding="utf-8")
    # the retired script never removes HALT either, and is still valid bash
    retired = (ROOT / "deploy/wsl/bootstrap-in-wsl.sh").read_bytes()
    assert b"\r" not in retired
    assert not any("rm -f /etc/jarvis/HALT" in ln for ln in retired.decode("utf-8").splitlines())
    bash = shutil.which("bash")
    if bash and sys.platform != "win32":
        assert subprocess.run([bash, "-n", str(ROOT / "deploy/wsl/provision-jarvis-kernel.sh")]).returncode == 0
        assert subprocess.run([bash, "-n", str(ROOT / "deploy/wsl/bootstrap-in-wsl.sh")]).returncode == 0


@pytest.mark.xfail(strict=True, reason="JV-SEC-950: pins the HALT-creating body of the retired installer "
                                       "deploy/wsl/bootstrap-in-wsl.sh (COUNCIL-fix1215-w1 item 7(a)); the "
                                       "active assertions are on provision-jarvis-kernel.sh above")
def test_pin_wsl_bootstrap_creates_halt_itself():
    lines = [ln.strip() for ln in (ROOT / "deploy/wsl/bootstrap-in-wsl.sh").read_bytes().decode("utf-8").splitlines()]
    assert "run sudo touch /etc/jarvis/HALT" in lines


# ------------------------------------------------------------ installer
def _powershell():
    return shutil.which("powershell") or shutil.which("pwsh")


@pytest.mark.skipif(sys.platform != "win32" or not _powershell(), reason="needs Windows PowerShell")
def test_installer_script_fails_early_listing_missing_prerequisites():
    script = str(ROOT / "deploy/installer/build-installer.ps1")
    icon = ROOT / "apps/desktop/src-tauri/icons/icon.ico"

    def run(*flags):
        return subprocess.run([_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                               "-File", script, "-CheckOnly", *flags], capture_output=True, text=True, timeout=120)
    p = run()
    out = p.stdout + p.stderr
    assert p.returncode == 1, out
    assert "REFUSED" in out and "Nothing was built" in out
    assert "BACKEND: bundling the Python backend into the installer is NOT IMPLEMENTED" in out
    if not icon.exists():
        assert "ICON:" in out and "icon.ico does not exist" in out
    if not (ROOT / "apps/desktop/node_modules").is_dir():
        assert "NODE_MODULES:" in out
    if not shutil.which("cargo"):
        assert "RUST: 'cargo' is not on PATH" in out
    p2 = run("-UiOnly")
    assert "BACKEND:" not in p2.stdout                  # acknowledged; the other items still decide
    if not icon.exists():
        assert p2.returncode == 1 and "ICON:" in p2.stdout


def test_installer_docs_say_the_backend_is_not_bundled():
    readme = (ROOT / "deploy/installer/README.md").read_text(encoding="utf-8")
    assert "does not bundle the backend" in readme and "UI-only" in readme
    script = (ROOT / "deploy/installer/build-installer.ps1").read_text(encoding="utf-8")
    assert "pip install" not in script and "npm ci;" not in script   # the script installs nothing
    # the prerequisite check comes before the first network / build command
    assert script.index("Get-MissingPrerequisite -RepoRoot") < script.index("git -C $Repo fetch")


def test_tauri_read_token_is_restricted_to_the_token_file():
    # Source check only: no Rust toolchain here, the command has never been compiled.
    rs = (ROOT / "apps/desktop/src-tauri/src/main.rs").read_text(encoding="utf-8")
    assert 'const TOKEN_FILE_NAME: &str = "api_token";' in rs
    assert "fs::canonicalize" in rs and "Some(TOKEN_FILE_NAME)" in rs and "is_token(token)" in rs
    assert "MAX_TOKEN_FILE_BYTES" in rs
    body = rs[rs.index("fn read_token"):rs.index("fn main()")]
    assert body.index("fs::canonicalize") < body.index("fs::read_to_string")
    assert body.index("Some(TOKEN_FILE_NAME)") < body.index("fs::read_to_string")
    # the name the server writes is the name the app accepts
    from jarvis_platform.api.server import load_or_create_token
    import inspect
    assert '"api_token"' in inspect.getsource(load_or_create_token)
