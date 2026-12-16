"""Test-hygiene and record-script checks for fix1215 wave W6c (Council COUNCIL-fix1215-w6c)."""
from __future__ import annotations

import os
import re
import runpy
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parents[1]
REPO = ENGINE.parent


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


# === THEME principals (JV-MNT-1208, JV-SEC-2000 HEAD)
_PERSONAL_PRINCIPAL = re.compile(r"""(?i)["'](?:user:)?(?:aditya|javed)["']""")


def _principal_hits(text: str):
    return [m.group(0) for m in _PERSONAL_PRINCIPAL.finditer(text)]


def test_personal_principal_scan_catches_reintroduced_occurrences():
    assert _principal_hits('m.remember("user:' + 'aditya", "k", "v")') != []
    assert _principal_hits("a.heal('jarvis', '" + "Javed')") != []
    assert _principal_hits('Enrollment({1001: ("alice", 1)}, {"alice": 1})') == []
    assert _principal_hits('"""Owner decision 8 (Aditya, 2026-12-10)."""') == []


def test_no_personal_first_name_is_used_as_a_fixture_principal():
    hits = []
    for root in (ENGINE / "tests", ENGINE / "capabilities" / "tests"):
        for path in sorted(root.rglob("*.py")):
            if path.name == Path(__file__).name:
                continue
            for no, line in enumerate(_read(path).split("\n"), 1):
                if _principal_hits(line):
                    hits.append(f"{path.relative_to(ENGINE).as_posix()}:{no}")
    assert hits == []


def test_fixture_principals_stay_distinct_where_the_tests_need_two_identities():
    helpers = _read(ENGINE / "tests/platform/approval/_approval_helpers.py")
    assert 'Enrollment({1001: ("alice", 1)}, {"alice": 1})' in helpers
    ops = _read(ENGINE / "tests/platform/tier3ops/test_ops_p5.py")
    assert 'a.heal("jarvis", "bob")' in ops, "service name and reviewer stay two identities"


# === THEME git (JV-*-1261, JV-MNT-1311)
PLAIN_GIT_HELPER_FILES = (
    "tests/platform/brain/test_integration_wrapper_chain_m1.py",
    "tests/platform/brain/test_task_wiring_p4f1.py",
    "tests/platform/daemon/test_night_shift_e2e_m1.py",
    "tests/deploy_nightshift/test_nightshift_host_scripts.py",
    "tests/platform/workspace/test_approved_repos_p4f2.py",
    "tests/platform/workspace/test_repo_isolation_wp03.py",
    "tests/platform/workspace/test_scope_close_halt_s3.py",
)


@pytest.mark.parametrize("rel", PLAIN_GIT_HELPER_FILES)
def test_plain_git_helpers_run_with_the_hermetic_git_environment(rel):
    text = _read(ENGINE / rel)
    assert "from tests._hermetic_git import hermetic_git_env" in text
    calls = [m.start() for m in re.finditer(r'subprocess\.run\(\["git"', text)]
    assert calls, f"{rel}: no plain git helper found (update this inventory)"
    for start in calls:
        depth, end = 0, start
        for end in range(start, len(text)):
            depth += {"(": 1, ")": -1}.get(text[end], 0)
            if depth == 0 and text[end] == ")":
                break
        call = text[start:end + 1]
        assert "hermetic_git_env(" in call or "env=idx_env" in call, f"{rel}: {call[:90]}"
    if "idx_env" in text:
        assert "idx_env = hermetic_git_env(" in text


@pytest.mark.skipif(shutil.which("git") is None, reason="no git on this host")
def test_hostile_global_core_hookspath_has_no_effect_across_the_helper_boundary(
        tmp_path, monkeypatch):
    from tests._hermetic_git import hermetic_git_env

    hooks = tmp_path / "hostile-hooks"
    hooks.mkdir()
    marker = tmp_path / "hook-ran"
    hook = hooks / "pre-commit"
    hook.write_bytes(f"#!/bin/sh\n: > '{marker.as_posix()}'\n".encode())
    hook.chmod(0o755)
    fake_global = tmp_path / "fake-global-gitconfig"
    fake_global.write_bytes(
        f"[core]\n\thooksPath = {hooks.as_posix()}\n"
        "[user]\n\tname = hostile\n\temail = hostile@example.invalid\n".encode())
    # The developer-side hazard: a global config that the plain helper would inherit.
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(fake_global))
    monkeypatch.delenv("GIT_CONFIG_NOSYSTEM", raising=False)

    def commit(repo, env):
        repo.mkdir()
        for args in (["init", "-q"], ["config", "user.email", "user@example.invalid"],
                     ["config", "user.name", "user"], ["commit", "-q", "--allow-empty", "-m", "x"]):
            p = subprocess.run(["git", *args], cwd=str(repo), capture_output=True, text=True,
                               env=env, timeout=120)
            assert p.returncode == 0, p.stderr

    commit(tmp_path / "control", dict(os.environ))
    if not marker.exists():
        pytest.skip("this host's git did not run the planted global hook (no sh?): the "
                    "control proves nothing here, so the hermetic result would be vacuous")
    marker.unlink()
    env = hermetic_git_env()
    assert env["GIT_CONFIG_GLOBAL"] == os.devnull and env["GIT_CONFIG_NOSYSTEM"] == "1"
    commit(tmp_path / "hermetic", env)
    assert not marker.exists(), "the global core.hooksPath crossed the helper boundary"
    assert os.environ["GIT_CONFIG_GLOBAL"] == str(fake_global), "the helper copies, never mutates"


# === THEME vacuous (JV-MNT-1206: HALT-removal scan forms; wrong-peer exact result)
HALT_REMOVAL_FORMS = (
    'os.unlink("/etc/jarvis/HALT")',
    'os.remove("/etc/jarvis/HALT")',
    'Path("/etc/jarvis/HALT").unlink()',
    "unlink /etc/jarvis/HALT",
    "sudo rm /etc/jarvis/HALT",
    "rm -f /etc/jarvis/HALT",
    "runuser -u jarvis -- rm -f -- /etc/jarvis/HALT",
    'rm -f "$HALT_FILE"',
    "mv /etc/jarvis/HALT /tmp/HALT.bak",
    "sudo mv -T -- /etc/jarvis/HALT /root/HALT.old",
    "find /etc/jarvis -name HALT -delete",
    "find /etc/jarvis -maxdepth 1 -type f -delete",
    'shutil.move("/etc/jarvis/HALT", "/tmp/x")',
    'os.replace("/etc/jarvis/HALT", "/tmp/x")',
)
READ_ONLY_PROBES = (
    'if sudo -u "$a" test -w "$p"; then',
    "sudo -u jarvis test -w /etc/jarvis/HALT",
    "stat -c '%U:%G %a' /etc/jarvis/HALT",
    "ls -l /etc/jarvis/HALT",
    'test -e "$HALT_FILE" || die "HALT missing"',
    "echo 'It NEVER removes HALT'",
    "find /etc/jarvis -maxdepth 1 -type f -print",
)


@pytest.mark.parametrize("line", HALT_REMOVAL_FORMS)
def test_halt_removal_scan_recognizes_each_form_as_inert_text(line):
    from tests._halt_scan import halt_removal_lines

    assert halt_removal_lines(f"#!/bin/sh\nset -eu\n  {line}\necho done\n") == [line]


@pytest.mark.parametrize("line", READ_ONLY_PROBES)
def test_halt_removal_scan_passes_read_only_probes(line):
    from tests._halt_scan import halt_removal_lines

    assert halt_removal_lines(f"#!/bin/sh\n{line}\n") == []


# B2-L3 (COUNCIL-fix1215-w10 item 8): forms the first scan missed. Each entry is inert text and
# the single logical line the scan must return for it.
B2_L3_FORMS = (
    # the parent directory as the target
    ("rm -rf /etc/jarvis", "rm -rf /etc/jarvis"),
    ("sudo rm -rf -- /etc/jarvis/", "sudo rm -rf -- /etc/jarvis/"),
    ("mv /etc/jarvis /tmp/j", "mv /etc/jarvis /tmp/j"),
    # a continued command
    ("rm -f \\\n    /etc/jarvis/HALT", "rm -f /etc/jarvis/HALT"),
    ("sudo mv -T -- \\\n  /etc/jarvis/HALT \\\n  /root/HALT.old", "sudo mv -T -- /etc/jarvis/HALT /root/HALT.old"),
    ('Remove-Item -Force `\n    "$HaltFile"', 'Remove-Item -Force "$HaltFile"'),
    # a glob that matches the marker's name
    ("rm -f /etc/jarvis/H*", "rm -f /etc/jarvis/H*"),
    ("rm -f /etc/jarvis/*", "rm -f /etc/jarvis/*"),
    ("rm /etc/jarvis/HAL?", "rm /etc/jarvis/HAL?"),
    ("unlink /etc/jarvis/[H]ALT", "unlink /etc/jarvis/[H]ALT"),
    # lowercase and mixed-case variable names
    ('rm -f "$halt"', 'rm -f "$halt"'),
    ('rm -f -- "${halt_file}"', 'rm -f -- "${halt_file}"'),
    ("os.remove(halt_path)", "os.remove(halt_path)"),
    ('mv "$halt_path" /tmp/x', 'mv "$halt_path" /tmp/x'),
    # PowerShell
    ("Remove-Item /etc/jarvis/HALT", "Remove-Item /etc/jarvis/HALT"),
    ("remove-item -LiteralPath $env:JARVIS_HALT_FILE -Force", "remove-item -LiteralPath $env:JARVIS_HALT_FILE -Force"),
    ("Move-Item $HaltFile $HaltFile.bak", "Move-Item $HaltFile $HaltFile.bak"),
    ("Remove-Item -Recurse -Force /etc/jarvis", "Remove-Item -Recurse -Force /etc/jarvis"),
)
B2_L3_NEGATIVE_CONTROLS = (
    # read-only HALT checks
    'test -e "$halt" || die "HALT missing"',
    '[ -f "$halt_path" ] && echo halted',
    "Test-Path /etc/jarvis/HALT",
    "Get-Item -LiteralPath $HaltFile | Select-Object Length",
    "ls -l /etc/jarvis /etc/jarvis/H*",
    "stat -c '%U' /etc/jarvis/",
    'if [ -e /etc/jarvis/HALT ]; then \\\n  echo halted; fi',
    # unrelated removals: HARDWARE_RUNBOOK.md Stage 12 (lines 2872 and 412 at 7d35606) and others
    'if [ -e "$p" ] || [ -L "$p" ]; then rm -f -- "$p"; fi',
    'sudo rm -rf --one-file-system -- "$STAGE/previous"',
    "rm -f /etc/jarvis/jarvis.env.tmp",
    "rm -f /etc/jarvis/*.tmp",
    "rm -rf /etc/jarvis-old",
    "mv /tmp/jarvis.env.new /etc/jarvis/",
    "mv /etc/jarvis/safety-manifest.json.new /etc/jarvis/safety-manifest.json",
    'rm -rf "$halt_test_dir"',
    "Remove-Item $tmp -Force",
    "rm -f /tmp/x; test -e /etc/jarvis/HALT",
    "A code span at a line end: `rm -f /tmp/x`\nthen the marker /etc/jarvis/HALT is read.",
)


@pytest.mark.parametrize("text,expected", B2_L3_FORMS)
def test_halt_removal_scan_recognizes_the_review_b2_l3_forms_as_inert_text(text, expected):
    from tests._halt_scan import halt_removal_lines

    assert halt_removal_lines(f"#!/bin/sh\nset -eu\n  {text}\necho done\n") == [expected]


@pytest.mark.parametrize("text", B2_L3_NEGATIVE_CONTROLS)
def test_halt_removal_scan_passes_read_only_checks_and_unrelated_removals(text):
    from tests._halt_scan import halt_removal_lines

    assert halt_removal_lines(f"#!/bin/sh\n{text}\necho done\n") == []


def test_older_halt_text_checks_use_the_scan():
    sync = _read(ENGINE / "tests/test_deploy_runbook_sync.py")
    enforce = _read(ENGINE / "tests/platform/deploy/test_enforcement_check_fix.py")
    for text in (sync, enforce):
        assert "from tests._halt_scan import halt_removal_lines" in text
        assert '"rm -f /etc/jarvis/HALT" not in' not in text
        assert '"rm -f /etc/jarvis/HALT" in ln' not in text
    assert "assert halt_removal_lines(text) == []" in sync
    assert "assert halt_removal_lines(text) == []" in enforce


def test_no_halt_removal_checks_use_the_extended_scan_and_exact_results():
    ns = _read(ENGINE / "tests/deploy_nightshift/test_nightshift_host_scripts.py")
    wsl = _read(ENGINE / "tests/platform/deploy/test_wsl_deploy_w8_w9.py")
    for text in (ns, wsl):
        assert "from tests._halt_scan import halt_removal_lines" in text
        assert "assert halt_removal_lines(text) == []" in text
    channel = _read(ENGINE / "tests/platform/approval/test_approval_channel_p.py")
    assert 'st.status(cid) == "approved" or st.status(cid) == "spent"' not in channel
    assert '    assert st.status(cid) == "approved"\n' in channel


# === THEME gitignore (JV-SEC-1904)
IGNORED_BASETEMP_PATHS = (
    "01-CORE-ENGINE/jarvis-workbuildp6b-tmp/test_cors0/a.db",
    "01-CORE-ENGINE/jarvis-workbuildp7-tmp/test_x0/s.db",
    "01-CORE-ENGINE/pytest-tmp/test_x0/token",
    "01-CORE-ENGINE/pytest-tmp-w1/test_x0/a.db",
    "01-CORE-ENGINE/pytest-of-someone/pytest-0/a.db",
    "pytest-tmp/test_x0/a.db",
    "pytest-of-someone/pytest-0/a.db",
)
TRACKED_SOURCE_LOCATIONS = (
    "01-CORE-ENGINE/tests/test_new_file.py",
    "01-CORE-ENGINE/tests/platform/api/test_new_file.py",
    "01-CORE-ENGINE/jarvis_platform/api/new_module.py",
    "01-CORE-ENGINE/core/new_module.py",
    "01-CORE-ENGINE/tools/pytest_tmp_helper.py",
    "01-CORE-ENGINE/campaigns/new-campaign/notes.md",
    "02-DOCUMENTATION/04-reports-and-reviews/NEW-REPORT.md",
    "deploy/nightshift/new-script.sh",
)


def _check_ignore(rel):
    if shutil.which("git") is None or not (REPO / ".git").exists():
        pytest.skip("needs git and the repository checkout")
    from tests._hermetic_git import hermetic_git_env

    p = subprocess.run(["git", "check-ignore", "-q", "--no-index", rel], cwd=str(REPO),
                       env=hermetic_git_env(), capture_output=True, text=True, timeout=120)
    assert p.returncode in (0, 1), p.stderr
    return p.returncode == 0


@pytest.mark.parametrize("rel", IGNORED_BASETEMP_PATHS)
def test_in_tree_basetemp_locations_are_ignored(rel):
    assert _check_ignore(rel), f"{rel} is not ignored"


@pytest.mark.parametrize("rel", TRACKED_SOURCE_LOCATIONS)
def test_ordinary_source_locations_stay_outside_the_ignore_patterns(rel):
    assert not _check_ignore(rel), f"{rel} would be ignored"


# === THEME dns (JV-MNT-1008)
DNS_REPRO = ENGINE / "campaigns" / "T2-remediation" / "repro_dns_rebinding.py"


@pytest.mark.parametrize("argv", [[], ["--live"]], ids=["plain", "live-flag"])
def test_retired_dns_rebinding_repro_exits_before_any_network_or_worker(argv, monkeypatch, capsys):
    text = _read(DNS_REPRO)
    assert "SUPERSEDED" in text.split('"""')[1][:400], "the notice leads the docstring"
    touched = []

    def guard(name):
        def refuse(*a, **k):
            touched.append(name)
            raise AssertionError(f"retired repro reached {name}")
        return refuse

    monkeypatch.setattr(socket, "socket", guard("socket.socket"))
    monkeypatch.setattr(socket, "create_connection", guard("socket.create_connection"))
    monkeypatch.setattr(socket, "getaddrinfo", guard("socket.getaddrinfo"))
    monkeypatch.setattr(threading.Thread, "start", guard("threading.Thread.start"))
    monkeypatch.setattr(subprocess, "Popen", guard("subprocess.Popen"))
    monkeypatch.setattr(sys, "argv", [str(DNS_REPRO), *argv])
    monkeypatch.setattr(sys, "path", list(sys.path))
    with pytest.raises(SystemExit) as exc:
        runpy.run_path(str(DNS_REPRO), run_name="__main__")
    assert exc.value.code not in (0, None), "direct invocation must exit nonzero"
    assert touched == []
    assert "SUPERSEDED" in capsys.readouterr().err


# === THEME sqlite (JV-MNT-1007)
PKG24 = (ENGINE / "campaigns" / "F020-F049-authentication" / "experiments-SS177"
         / "pkg24_sqlite_transaction_experiment.py")


def _listing(root: Path):
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))


def test_sqlite_experiment_reports_untested_claims_and_keeps_artifacts_in_a_temp_dir(tmp_path):
    managed_tmp = tmp_path / "managed-tmp"
    managed_tmp.mkdir()
    env = dict(os.environ, TMP=str(managed_tmp), TEMP=str(managed_tmp), TMPDIR=str(managed_tmp))
    before = _listing(PKG24.parent)
    try:
        p = subprocess.run([sys.executable, "-I", str(PKG24)], cwd=str(tmp_path), env=env,
                           capture_output=True, text=True, timeout=180)
        after = _listing(PKG24.parent)
    finally:
        for stray in PKG24.parent.glob("pkg24_test.db*"):   # the unfixed script wrote these
            stray.unlink()
    assert p.returncode == 0, p.stdout + p.stderr
    out = p.stdout
    assert after == before, "the experiment wrote into the checkout"
    assert _listing(tmp_path) == ["managed-tmp"], "artifacts left outside the managed temp dir"
    assert _listing(managed_tmp) == [], "the managed temporary directory was not cleaned up"
    assert "ALL TESTS PASSED" not in out
    sections = re.split(r"\n(?=Test C)", out)
    by_claim = {s.split(":")[0].replace("Test ", ""): s for s in sections if s.startswith("Test C")}
    assert set(by_claim) == {"C1", "C1b", "C2", "C3", "C4"}
    for claim in ("C2", "C3", "C4"):
        assert "NOT TESTED" in by_claim[claim], claim
        assert "PASS" not in by_claim[claim], f"{claim} is not exercised and must not print PASS"
    assert "PASS" in by_claim["C1"]
    assert "EXERCISED: C1, C1b. NOT TESTED: C2, C3, C4." in out


# === THEME newline (COUNCIL-fix1215-w10 item 10: four files lacked a final newline at 7d35606)
FINAL_NEWLINE_FILES = (
    "tests/_halt_scan.py",
    "tests/_hermetic_git.py",
    "tests/platform/deploy/test_wsl_deploy_w8_w9.py",
    "tests/platform/tier3ops/test_ops_p5.py",
)


@pytest.mark.parametrize("rel", FINAL_NEWLINE_FILES)
def test_file_ends_with_a_final_newline(rel):
    raw = (ENGINE / rel).read_bytes()
    assert raw[-1:] == b"\n", f"{rel}: final byte is 0x{raw[-1]:02X}, not 0x0A"
    assert raw[-2:] not in (b"\n\n", b"\r\r"), f"{rel}: more than one final newline"

# === THEME temp (JV-MNT-1204, JV-MNT-1404: temporary paths inside pytest basetemp; Decision 85)
def _root_conftest(request):
    want = (ENGINE / "conftest.py").resolve()
    for plugin in request.config.pluginmanager.get_plugins():
        origin = getattr(plugin, "__file__", None)
        if origin and Path(origin).resolve() == want:
            return plugin
    raise AssertionError("the 01-CORE-ENGINE conftest.py is not loaded")


def _inside(child, parent) -> bool:
    child, parent = os.path.realpath(str(child)), os.path.realpath(str(parent))
    try:
        return os.path.commonpath([child, parent]) == parent
    except ValueError:      # different drives
        return False


def test_temporary_paths_are_created_inside_pytest_basetemp(tmp_path_factory):
    base = tmp_path_factory.getbasetemp()
    assert _inside(tempfile.gettempdir(), base), tempfile.gettempdir()
    for var in ("TMPDIR", "TEMP", "TMP"):
        assert _inside(os.environ[var], base), var
    made_dir = tempfile.mkdtemp()
    handle, made_file = tempfile.mkstemp()
    os.close(handle)
    with tempfile.TemporaryDirectory() as managed:
        assert _inside(managed, base)
    assert _inside(made_dir, base) and _inside(made_file, base)
    # A child process inherits the redirected variables.
    child = subprocess.run([sys.executable, "-I", "-c", "import tempfile; print(tempfile.mkdtemp())"],
                           capture_output=True, text=True, timeout=120)
    assert child.returncode == 0, child.stderr
    assert _inside(child.stdout.strip(), base), "a child process wrote outside basetemp"


def test_temp_redirect_restores_process_settings_after_teardown(request, tmp_path, monkeypatch):
    plugin = _root_conftest(request)
    monkeypatch.setenv("TMP", "sentinel-tmp")
    monkeypatch.setenv("TEMP", "sentinel-temp")
    monkeypatch.delenv("TMPDIR", raising=False)
    monkeypatch.setattr(tempfile, "tempdir", "sentinel-dir")

    def restored():
        return (os.environ["TMP"] == "sentinel-tmp" and os.environ["TEMP"] == "sentinel-temp"
                and "TMPDIR" not in os.environ and tempfile.tempdir == "sentinel-dir")

    target = tmp_path / "redirected"
    target.mkdir()
    with plugin.temp_paths_redirected(target):
        assert tempfile.gettempdir() == str(target)
        assert [os.environ[v] for v in plugin.TEMP_ENV_VARS] == [str(target)] * 3
        assert not restored()
    assert restored(), "settings were not restored after a normal teardown"
    with pytest.raises(RuntimeError):
        with plugin.temp_paths_redirected(target):
            raise RuntimeError("test body failed")
    assert restored(), "settings were not restored after a failing test"
