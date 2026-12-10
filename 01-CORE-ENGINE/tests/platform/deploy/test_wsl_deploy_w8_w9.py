"""Owner Decision 34 (W8, W9): WSL2 deploy gaps (WSL2-KERNEL-DESIGN-1210 section 3).

What can be tested on Windows without WSL: the wsl.conf template parses and hardens; the bootstrap
script carries the runbook's owners/modes/checks and does no B6 enrollment; the platform unit's
ReadWritePaths equals the runbook unit's; setup-wsl.ps1 only checks unless told to import a given
image; the token helper writes raw token bytes (no BOM/CR/LF); the apps show the honest
"daemon not running" hint instead of faking HALTED. None of this is evidence that the scripts work
in a real WSL2 distro (that needs the W7 probe run by the owner)."""
import configparser
import json
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[4]
pytestmark = pytest.mark.skipif(not (ROOT / "deploy").is_dir(),
                                reason="root deploy/ absent (deployed JARVIS_APP layout)")
WSL = ROOT / "deploy" / "wsl"
HINT = ("daemon not running: check HALT on the host (the service refuses to start while "
        "/etc/jarvis/HALT exists; the app cannot reach the API, so it cannot tell why)")


def _lf_text(path):
    raw = path.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), f"BOM in {path.name}"
    assert b"\r" not in raw, f"CR in {path.name}"
    return raw.decode("utf-8")


def _code(text):
    """Lines that are not comments or echoed text."""
    return "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith(("#", "echo", "warn")))


def _powershell():
    return shutil.which("powershell") or shutil.which("pwsh")


def _ps(script, *args, timeout=120):
    return subprocess.run([_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                           "-File", str(script), *args], capture_output=True, text=True, timeout=timeout)


# ------------------------------------------------------------------ wsl.conf (W4)
def test_wsl_conf_template_parses_and_hardens():
    text = _lf_text(WSL / "wsl.conf.template")
    cp = configparser.ConfigParser()
    cp.optionxform = str                      # keys are case-sensitive in wsl.conf
    cp.read_string(text)
    assert cp.sections() == ["boot", "interop", "automount", "user"]
    assert cp["boot"]["systemd"] == "true"
    assert cp["interop"]["enabled"] == "false"
    assert cp["interop"]["appendWindowsPath"] == "false"
    assert cp["automount"]["enabled"] == "false"
    user = cp["user"]["default"]
    assert user == "__DEFAULT_USER__" and user not in ("root", "jarvis")
    # The 'wsl -u root' gap is disclosed in the file itself.
    header = "\n".join(ln for ln in text.splitlines() if ln.startswith("#"))
    assert "wsl -u root" in header and "KNOWN GAP" in header and "HALT" in header


def test_wsl_conf_template_is_lf_by_gitattributes():
    attrs = (ROOT / "deploy/.gitattributes").read_text(encoding="utf-8").splitlines()
    assert "wsl/*.template text eol=lf" in attrs


# ------------------------------------------------------------------ bootstrap (W8)
def _bootstrap():
    return _lf_text(WSL / "bootstrap-in-wsl.sh")


def test_bootstrap_creates_b6_layout_with_runbook_owners_and_modes():
    text = _bootstrap()
    lines = [ln.strip() for ln in text.splitlines()]
    for needed in (
            "run sudo install -d -o root -g root -m 0755 /srv /srv/jarvis",
            "run sudo install -d -o jarvis -g jarvis -m 0750 /srv/jarvis/data /srv/jarvis/backups",
            "run sudo install -d -o root -g jarvis -m 1770 /srv/jarvis/safety",
            "run sudo install -d -o root -g root -m 0700 /var/lib/jarvis-interlock",
            "run sudo touch /etc/jarvis/HALT",
            "run sudo chown root:root /etc/jarvis/HALT",
            "run sudo chmod 0644 /etc/jarvis/HALT"):
        assert needed in lines, needed
    # touch -> chown -> chmod, all before the jarvis-cannot-remove check
    i = [text.index(s) for s in ("sudo touch /etc/jarvis/HALT", "sudo chown root:root /etc/jarvis/HALT",
                                 "sudo chmod 0644 /etc/jarvis/HALT", "sudo -u jarvis rm -f /etc/jarvis/HALT 2>")]
    assert i == sorted(i)
    # Decision 13: never a symlink or install(1) for HALT; symlinks on the path STOP first
    assert "ln -s" not in _code(text)
    assert not re.search(r"install[^\n]*/etc/jarvis/HALT", text)
    assert 'if [ -L "$p" ]; then die' in text
    assert text.index('if [ -L "$p" ]') < text.index("sudo touch /etc/jarvis/HALT")


def test_bootstrap_read_only_checks_fail_loudly():
    text = _bootstrap()
    assert "set -euo pipefail" in text
    assert 'die() { echo "STOP: $*" >&2; exit 1; }' in text
    # exact stat checks (runbook Stage 2)
    assert '"root:root 644 1 regular empty file"|"root:root 644 1 regular file") ;;' in text
    assert '= "root:jarvis 1770 directory" || die' in text
    assert '= "root:root 700 directory" || die' in text
    assert '= "root:root 755 directory" || die' in text
    # same mount and same device as /
    assert 'findmnt -n -o TARGET --target "$d")" = / || die' in text
    assert "root_dev=$(stat -c '%d' /)" in text and '= "$root_dev" || die' in text
    assert "for d in /etc /etc/jarvis /srv /srv/jarvis /srv/jarvis/safety; do" in text
    # POSIX ACL absence: only ENODATA counts (EOPNOTSUPP refuses), as core/safety_binding.py
    assert "system.posix_acl_access" in text and "system.posix_acl_default" in text
    assert "errno.ENODATA" in text and "STOP: POSIX ACL present" in text
    # account sanity: system UID range, not uid/gid 0, nologin, own group only, locked
    for frag in ("SYS_UID_MAX", '"$uid" -eq 0', '"$gid" -eq 0', '"$uid" -gt "$sys_uid_max"',
                 "/usr/sbin/nologin", '"$(id -G jarvis)" != "$gid"', "passwd -S jarvis", "!= L ]]"):
        assert frag in text, frag
    assert "sudo -l -U jarvis" in text


def test_bootstrap_copies_app_root_owned_with_jarvis_workspace():
    text = _bootstrap()
    assert 'git -C "$APP_SRC" archive --format=tar "$FULL" 01-CORE-ENGINE |' in text
    assert "--no-same-owner" in text
    assert 'sudo find "$APP" -exec chown -h root:root {} +' in text
    assert 'run sudo install -d -o jarvis -g jarvis -m 0750 "$APP/workspace"' in text
    assert "/srv/jarvis/app.source-commit" in text
    # never over an existing app (a redeploy is runbook Stage 3's staged swap)
    assert 'if [ -e "$APP" ] || [ -L "$APP" ]; then' in text


def test_bootstrap_does_not_enroll_b6_and_says_so():
    text = _bootstrap()
    code = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith(("#", "echo", "warn")))
    for forbidden in ("safety-manifest", "jarvis_safety.db", "RESTART_BLOCK", "witness",
                      "systemctl enable", "systemctl start", "cp0708", "rm -f /etc/jarvis/HALT\n"):
        assert forbidden not in code, forbidden
    # the only HALT removal attempt is the must-be-denied check as jarvis
    assert [ln.strip() for ln in text.splitlines() if "rm -f /etc/jarvis/HALT" in ln and "echo" not in ln] == \
        ["sudo -u jarvis rm -f /etc/jarvis/HALT 2>/dev/null || true"]
    assert "Stage 5b" in text and "Decision 20" in text
    assert "reviewed enrollment command" in text and "stays halted" in text
    assert "No unit was installed or started." in text


def test_bootstrap_installs_wsl_conf_for_a_plain_admin_user():
    text = _bootstrap()
    assert 'WSLCONF="${APP_SRC:+$APP_SRC/deploy/wsl/wsl.conf.template}"' in text
    assert 's/__DEFAULT_USER__/$me/' in text
    assert '"$me" != root && "$me" != jarvis' in text
    assert 'run sudo install -o root -g root -m 0644 "$tmp" /etc/wsl.conf' in text
    assert "ps -p 1 -o comm=" in text                 # systemd PID-1 check (warns; applies after shutdown)


@pytest.mark.skipif(sys.platform == "win32", reason="on Windows, 'bash' may be WSL's bash.exe (would start WSL)")
def test_bootstrap_bash_syntax():
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("no bash")
    assert subprocess.run([bash, "-n", str(WSL / "bootstrap-in-wsl.sh")]).returncode == 0


# ------------------------------------------------------------------ systemd unit (W8)
def _rw(path):
    return [ln for ln in _lf_text(path).splitlines() if ln.startswith("ReadWritePaths=")]


def test_platform_unit_read_write_paths_match_the_runbook_unit():
    expected = ("ReadWritePaths=/srv/jarvis/app/workspace /srv/jarvis/data /srv/jarvis/backups"
                " /srv/jarvis/safety /var/lib/jarvis-interlock")
    assert _rw(ROOT / "deploy/systemd/jarvis-platform.service") == [expected]
    # the runbook copy has no eol=lf attribute, so it may be checked out with CRLF on Windows
    runbook_unit = (ROOT / "01-CORE-ENGINE/deploy/systemd/jarvis.service").read_bytes().decode("utf-8")
    assert [ln for ln in runbook_unit.splitlines() if ln.startswith("ReadWritePaths=")] == [expected]


def test_platform_unit_keeps_the_exec_start_pre_halt_refusal():
    lines = _lf_text(ROOT / "deploy/systemd/jarvis-platform.service").splitlines()
    assert ("ExecStartPre=/bin/sh -c 'if test -f /etc/jarvis/HALT; then echo \"JARVIS-HALT-REFUSAL: "
            "/etc/jarvis/HALT present\" >&2; exit 3; fi'") in lines


# ------------------------------------------------------------------ setup-wsl.ps1 (W8: W2/W3)
def test_setup_wsl_targets_dedicated_distro_and_only_checks_by_default():
    text = (WSL / "setup-wsl.ps1").read_text(encoding="utf-8")
    assert "[string]$Distro = 'jarvis-kernel'" in text
    assert "[string]$Location = 'D:\\wsl\\jarvis-kernel'" in text
    assert "Win32_ComputerSystem" in text and "HypervisorPresent" in text
    assert "SECOND BOOT ENTRY" in text and "does NOT run any of the commands below" in text
    # No line executes bcdedit/dism/feature enabling/download: they appear only inside quoted text.
    for ln in text.splitlines():
        s = ln.strip()
        assert not re.match(r"(&\s*)?(bcdedit|dism|Enable-WindowsOptionalFeature|Invoke-WebRequest|"
                            r"Start-BitsTransfer|curl|wget)\b", s, re.I), ln
        if "--install" in s:
            assert s.startswith(("Write-Host", "#", "'")), ln
    # The only wsl.exe that changes anything is --import, behind -Import and a user-given image.
    calls = [ln.strip() for ln in text.splitlines() if ln.strip().startswith("& wsl.exe")]
    assert calls == ["& wsl.exe --import $Distro $Location $ImageTar --version 2"]
    assert text.index("if (-not $ImageTar)") < text.index("& wsl.exe --import")
    assert "} elseif ($Import) {" in text
    assert "'Ubuntu-24.04'" in text and "REFUSED" in text


@pytest.mark.skipif(sys.platform != "win32" or not _powershell(), reason="needs Windows PowerShell")
def test_setup_wsl_check_only_runs_read_only():
    p = _ps(WSL / "setup-wsl.ps1", "-CheckOnly")
    out = p.stdout + p.stderr
    assert "ok: wsl.exe found" in out or "wsl.exe not found" in out, out
    if "wsl.exe not found" in out:
        assert p.returncode == 1
    elif "No hypervisor is running" in out:              # this laptop today (L0)
        assert p.returncode == 2 and "bcdedit /copy" in out and "does NOT run" in out
    else:
        assert p.returncode == 0 and "CheckOnly: no changes were made." in out, out


@pytest.mark.skipif(sys.platform != "win32" or not _powershell(), reason="needs Windows PowerShell")
def test_setup_wsl_refuses_general_purpose_distro():
    p = _ps(WSL / "setup-wsl.ps1", "-CheckOnly", "-Distro", "Ubuntu-24.04")
    assert p.returncode == 1 and "REFUSED" in p.stdout


# ------------------------------------------------------------------ token helper (W8: G5)
TOKEN = "Ab3_-" + "x" * 38                                 # 43 chars, like server.py's tokens


def _copy_token(tmp_path, source_bytes, dest_name="api_token"):
    src = tmp_path / "src_token"
    src.write_bytes(source_bytes)
    dst = tmp_path / "out" / dest_name
    p = _ps(WSL / "copy-api-token.ps1", "-SourceFile", str(src), "-Destination", str(dst))
    return p, dst


needs_ps = pytest.mark.skipif(sys.platform != "win32" or not _powershell(), reason="needs Windows PowerShell")


@needs_ps
@pytest.mark.parametrize("src", [TOKEN.encode(), (TOKEN + "\n").encode(), (TOKEN + "\r\n").encode()])
def test_token_helper_writes_raw_token_bytes(tmp_path, src):
    p, dst = _copy_token(tmp_path, src)
    assert p.returncode == 0, p.stdout + p.stderr
    raw = dst.read_bytes()
    assert raw == TOKEN.encode("ascii")                    # no BOM, no CR, no LF
    assert TOKEN not in p.stdout + p.stderr                # the token is never printed


@needs_ps
@pytest.mark.parametrize("src", [b"\xef\xbb\xbf" + TOKEN.encode(), b"short", b"x" * 200,
                                 (TOKEN[:-1] + "!").encode(), TOKEN.encode("utf-16")])
def test_token_helper_refuses_non_token_source(tmp_path, src):
    p, dst = _copy_token(tmp_path, src)
    assert p.returncode == 1 and "refused" in p.stdout
    assert not dst.exists()


@needs_ps
def test_token_helper_refuses_a_destination_the_app_would_not_read(tmp_path):
    p, dst = _copy_token(tmp_path, TOKEN.encode(), dest_name="token.txt")
    assert p.returncode == 1 and "must be named api_token" in p.stdout
    assert not dst.exists()


def test_token_helper_uses_raw_bytes_not_a_powershell_redirect():
    text = (WSL / "copy-api-token.ps1").read_text(encoding="utf-8")
    assert "[System.IO.File]::WriteAllBytes($Destination, $bytes)" in text
    assert "StandardOutput.BaseStream.CopyTo" in text      # raw wsl.exe stdout, no console decoding
    assert "cat /srv/jarvis/data/api_token" in text
    for bad in ("Set-Content", "Out-File", "Add-Content"):
        assert bad not in _code(text), bad
    assert "'wsl -u root'" in text                          # gap disclosed


# ------------------------------------------------------------------ app hint (W9)
def test_desktop_app_shows_daemon_down_hint_not_a_fake_halted():
    api = (ROOT / "apps/desktop/src/api.ts").read_text(encoding="utf-8")
    app = (ROOT / "apps/desktop/src/App.tsx").read_text(encoding="utf-8")
    assert json.dumps(HINT) in api                          # the exact string literal
    req = api[api.index("async function req<T>"):api.index("export const api =")]
    assert req.index("try {") < req.index("await fetch(") < req.index("throw new DaemonUnreachable();")
    assert "class DaemonUnreachable extends ApiError" in api
    # header: HALTED only from the daemon's own state; unreachable -> DAEMON NOT RUNNING + hint
    assert '{state?.halted ? "HALTED" : state ? "RUNNING" : down ? "DAEMON NOT RUNNING" : "OFFLINE"}' in app
    assert "e instanceof DaemonUnreachable" in app and "setState(null)" in app
    assert "title={!state && down ? DAEMON_DOWN_HINT" in app
    assert app.count('"HALTED"') == 1


def test_phone_app_has_the_same_hint():
    js = (ROOT / "apps/phone/app.js").read_text(encoding="utf-8")
    assert json.dumps(HINT) in js
    assert "catch (e) { const d = new Error(DAEMON_DOWN_HINT); d.daemonDown = true; throw d; }" in js


_NODE_HARNESS = r"""
const fs = require("fs"), vm = require("vm");
const els = {};
const el = (id) => els[id] || (els[id] = { id, value: "", textContent: "", onclick: null, appendChild() {} });
const store = () => { const m = {}; return { getItem: (k) => (k in m ? m[k] : null), setItem: (k, v) => { m[k] = String(v); } }; };
const ctx = {
  document: { getElementById: el, createElement: () => ({}) },
  localStorage: store(), sessionStorage: store(),
  window: { JarvisSync: {} }, navigator: {}, console,
  setInterval: () => 0, setTimeout: () => 0, JSON, Object, String, Error, Promise, Array,
  fetch: () => Promise.reject(new TypeError("Failed to fetch")),
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), ctx);
setImmediate(() => setImmediate(() => process.stdout.write(JSON.stringify({ err: el("err").textContent, state: el("state").textContent }))));
"""


@pytest.mark.skipif(not shutil.which("node"), reason="node not on PATH")
def test_phone_app_shows_hint_when_the_api_is_unreachable(tmp_path):
    harness = tmp_path / "harness.js"
    harness.write_text(_NODE_HARNESS, encoding="utf-8")
    p = subprocess.run([shutil.which("node"), str(harness), str(ROOT / "apps/phone/app.js")],
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout)
    assert out["err"] == HINT
    assert "halted" not in out["state"].lower()             # no fabricated state
