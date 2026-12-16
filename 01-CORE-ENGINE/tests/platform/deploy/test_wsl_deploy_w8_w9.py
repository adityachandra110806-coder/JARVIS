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
# JV-SEC-950 (COUNCIL-fix1215-w1 item 7(a)): bootstrap-in-wsl.sh is retired as an installer and is
# now only a refusal. The tests below that pin the text of the retired installer body are strict
# xfails. The safety assertions they made (root-owned HALT, the non-mutating permission check, no
# HALT removal, owners and modes, no B6 enrollment) are active on the supported provisioner in
# test_sec950_wsl_bootstrap_retired.py; assertions that still hold for the refusal stay active here.
_SEC950_RETIRED = ("JV-SEC-950: pins the body of the retired installer deploy/wsl/bootstrap-in-wsl.sh "
                   "(COUNCIL-fix1215-w1 item 7(a)); the script is now only a refusal")


def _bootstrap():
    return _lf_text(WSL / "bootstrap-in-wsl.sh")


@pytest.mark.xfail(strict=True, reason=_SEC950_RETIRED)
def test_bootstrap_creates_b6_layout_with_runbook_owners_and_modes():
    text = _bootstrap()
    lines = [ln.strip() for ln in text.splitlines()]
    for needed in (
            "run sudo install -d -o root -g root -m 0755 /srv /srv/jarvis",
            "run sudo install -d -o jarvis -g jarvis -m 0750 /srv/jarvis/data /srv/jarvis/backups",
            "run sudo install -d -o root -g jarvis-state -m 1771 /srv/jarvis/safety",
            "run sudo install -d -o jarvis-state -g jarvis-stateread -m 0710 /srv/jarvis/state",
            "run sudo install -d -o root -g root -m 0700 /var/lib/jarvis-interlock",
            "run sudo touch /etc/jarvis/HALT",
            "run sudo chown -h root:root /etc/jarvis/HALT",
            "run sudo chmod 0644 /etc/jarvis/HALT"):
        assert needed in lines, needed
    # touch -> chown -> chmod, all before the jarvis-cannot-remove check
    i = [text.index(s) for s in ("sudo touch /etc/jarvis/HALT", "sudo chown -h root:root /etc/jarvis/HALT",
                                 "sudo chmod 0644 /etc/jarvis/HALT", 'if sudo -u "$a" test -w "$p"; then')]
    assert i == sorted(i)
    # Decision 13: never a symlink or install(1) for HALT; symlinks on the path STOP first
    assert "ln -s" not in _code(text)
    assert not re.search(r"install[^\n]*/etc/jarvis/HALT", text)
    assert 'if [ -L "$p" ]; then die' in text
    assert text.index('if [ -L "$p" ]') < text.index("sudo touch /etc/jarvis/HALT")


@pytest.mark.xfail(strict=True, reason=_SEC950_RETIRED)
def test_bootstrap_rechecks_halt_path_after_locking_etc_jarvis():
    """Review F3: after /etc/jarvis is root:root 755, re-check it and the HALT symlink right before
    the write, and chown with -h (never follow a link)."""
    text = _bootstrap()
    lock = text.index("run sudo chmod 755 /etc/jarvis")
    recheck_mode = text.index('test "$(stat -c \'%U:%G %a %F\' /etc/jarvis)" = "root:root 755 directory" || die')
    recheck_link = text.index("if [ -L /etc/jarvis ] || [ -L /etc/jarvis/HALT ]; then die")
    touch = text.index("run sudo touch /etc/jarvis/HALT")
    assert lock < recheck_mode < touch and lock < recheck_link < touch
    assert "run sudo chown -h root:root /etc/jarvis" in text
    assert not re.search(r"chown root:root /etc/jarvis", _code(text))     # every chown there has -h


@pytest.mark.xfail(strict=True, reason=_SEC950_RETIRED)
def test_bootstrap_read_only_checks_fail_loudly():
    text = _bootstrap()
    assert "set -euo pipefail" in text
    assert 'die() { echo "STOP: $*" >&2; exit 1; }' in text
    # exact stat checks (runbook Stage 2)
    assert '"root:root 644 1 regular empty file"|"root:root 644 1 regular file") ;;' in text
    assert '= "root:jarvis-state 1771 directory" || die' in text
    assert '= "jarvis-state:jarvis-stateread 710 directory" || die' in text
    assert '= "root:root 700 directory" || die' in text
    assert '= "root:root 755 directory" || die' in text
    # same mount and same device as /
    assert 'findmnt -n -o TARGET --target "$d")" = / || die' in text
    assert "root_dev=$(stat -c '%d' /)" in text and '= "$root_dev" || die' in text
    # Review F5: /var, /var/lib and the interlock dir are walked too
    assert ("for d in /etc /etc/jarvis /srv /srv/jarvis /srv/jarvis/safety /var /var/lib "
            "/var/lib/jarvis-interlock; do") in text
    # POSIX ACL absence: only ENODATA counts (EOPNOTSUPP refuses), as the runbook Stage 2 block
    assert "system.posix_acl_access" in text and "system.posix_acl_default" in text
    assert "errno.ENODATA" in text and "STOP: POSIX ACL present" in text
    assert ("sudo python3 -I - / /etc /etc/jarvis /etc/jarvis/HALT /srv /srv/jarvis /srv/jarvis/safety "
            "/srv/jarvis/state /var /var/lib /var/lib/jarvis-interlock <<'PY'") in text
    # Review F5: /etc (and /var, /var/lib) owner and mode are checked
    assert "for d in / /etc /srv /srv/jarvis; do" in text
    assert "for d in / /etc /var /var/lib; do" in text and "(( 8#$o_mode & 8#022 ))" in text
    assert ("for p in /etc /etc/jarvis /etc/jarvis/HALT /srv /srv/jarvis /srv/jarvis/safety /srv/jarvis/state "
            "/var /var/lib /var/lib/jarvis-interlock; do") in text
    # account sanity: system UID range, not uid/gid 0, nologin, own group only, locked
    for frag in ("SYS_UID_MAX", '"$uid" -eq 0', '"$gid" -eq 0', '"$uid" -gt "$sys_uid_max"',
                 "/usr/sbin/nologin", '"$(id -G jarvis)" != "$gid"', "passwd -S jarvis", "!= L ]]"):
        assert frag in text, frag
    assert "sudo -l -U jarvis" in text


@pytest.mark.xfail(strict=True, reason=_SEC950_RETIRED)
def test_bootstrap_sudo_review_gate_is_enforced():
    """Review F1: listed grants STOP, an inconclusive answer STOPs, and the operator must type YES
    after reading the output, before any layout command."""
    text = _bootstrap()
    gate = text.index("sudo_out=$(LC_ALL=C sudo -l -U jarvis 2>&1) || true")
    grants = text.index("grep -q 'may run the following commands'")
    inconclusive = text.index("grep -q 'is not allowed to run sudo'")
    yes = text.index('[ "$ans2" = "YES" ] || { echo aborted; exit 1; }')
    layout = text.index("run sudo mkdir -p /etc/jarvis")
    assert gate < grants < inconclusive < yes < layout
    assert 'die "sudo grants apply to jarvis' in text and "was inconclusive" in text


@pytest.mark.xfail(strict=True, reason=_SEC950_RETIRED)
def test_bootstrap_installs_files_from_the_reviewed_commit_and_refuses_cr():
    """Review F2: env files and wsl.conf come from `git show $FULL:path`, never the working tree;
    CR or a BOM refuses."""
    text = _bootstrap()
    assert 'git -C "$APP_SRC" show "$FULL:$1" > "$2"' in text
    assert "if grep -q $'\\r' \"$2\"; then die" in text
    assert "efbbbf ]; then die" in text
    assert "install_env 01-CORE-ENGINE/deploy/env/jarvis.env.template /etc/jarvis/jarvis.env" in text
    assert "install_env deploy/env/jarvis-platform.env.example /etc/jarvis/jarvis-platform.env" in text
    assert 'from_commit deploy/wsl/wsl.conf.template "$tpl"' in text
    # no install straight from a checkout path any more
    assert "$APP_SRC/01-CORE-ENGINE/deploy/env" not in text and "$APP_SRC/deploy/" not in text
    # FULL is resolved before the first YES, so every later step uses the same commit
    assert text.index('FULL=$(git -C "$APP_SRC" rev-parse --verify "$COMMIT^{commit}")') < \
        text.index('read -r -p "Type YES to continue: "')


def test_env_template_is_lf_by_gitattributes():
    # the env template is LF by attribute (split out of the retired-body test above; still active)
    attrs = (ROOT / "01-CORE-ENGINE/deploy/.gitattributes").read_text(encoding="utf-8").splitlines()
    assert "env/*.template text eol=lf" in attrs


@pytest.mark.xfail(strict=True, reason=_SEC950_RETIRED)
def test_bootstrap_copies_app_root_owned_with_jarvis_workspace():
    text = _bootstrap()
    assert 'git -C "$APP_SRC" archive --format=tar "$FULL" 01-CORE-ENGINE |' in text
    assert "--no-same-owner" in text
    # Review F10: normalized in the staging dir before publishing, workspace writable by jarvis,
    # receipt published atomically
    chown = text.index('sudo find "$STAGE/app" -exec chown -h root:root {} +')
    ws = text.index('run sudo install -d -o jarvis -g jarvis -m 0750 "$STAGE/app/workspace"')
    publish = text.index('run sudo mv -T -- "$STAGE/app" "$APP"')
    assert chown < ws < publish
    assert 'sudo -u jarvis test -w "$APP/workspace" || die' in text
    assert "PENDING=$(sudo mktemp /srv/jarvis/.app-source-commit.XXXXXXXX)" in text
    assert 'run sudo mv -T -- "$PENDING" /srv/jarvis/app.source-commit' in text
    assert "sudo tee /srv/jarvis/app.source-commit" not in text
    # never over an existing app (a redeploy is runbook Stage 3's staged swap)
    assert 'if [ -e "$APP" ] || [ -L "$APP" ]; then' in text


def test_bootstrap_does_not_enroll_b6_and_says_so():
    text = _bootstrap()
    code = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith(("#", "echo", "warn")))
    for forbidden in ("safety-manifest", "jarvis_safety.db", "RESTART_BLOCK", "witness",
                      "systemctl enable", "systemctl start", "cp0708", "rm -f /etc/jarvis/HALT\n"):
        assert forbidden not in code, forbidden
    # CONTRACT-B6-R1 R-6: no HALT removal is even attempted; the check is a non-mutating test -w
    assert [ln.strip() for ln in text.splitlines() if "rm -f /etc/jarvis/HALT" in ln] == []


@pytest.mark.xfail(strict=True, reason=_SEC950_RETIRED)
def test_pin_bootstrap_unhalt_check_and_stage_5b_text():
    """Split out of test_bootstrap_does_not_enroll_b6_and_says_so (JV-SEC-950): text of the retired body."""
    text = _bootstrap()
    assert 'if sudo -u "$a" test -w "$p"; then' in text
    assert "Stage 5b" in text and "Decision 20" in text
    assert "reviewed enrollment command" in text and "stays halted" in text
    assert "No unit was installed or started." in text


@pytest.mark.xfail(strict=True, reason=_SEC950_RETIRED)
def test_bootstrap_installs_wsl_conf_for_a_plain_admin_user():
    text = _bootstrap()
    assert "if in_commit deploy/wsl/wsl.conf.template; then" in text
    assert 's/__DEFAULT_USER__/$me/' in text
    assert '"$me" != root && "$me" != jarvis' in text
    assert 'run sudo install -o root -g root -m 0644 "$tmp" /etc/wsl.conf' in text
    assert "ps -p 1 -o comm=" in text                 # systemd PID-1 check (warns; applies after shutdown)
    # Review F9: a differing existing file is shown, backed up with a timestamp, replaced only on YES
    assert 'diff -u /etc/wsl.conf "$tmp" || true' in text
    assert 'backup="/etc/wsl.conf.bak.$(date +%Y%m%dT%H%M%S)"' in text
    assert '[ "$ans3" = "YES" ] || replace=no' in text
    assert text.index('run sudo cp -p /etc/wsl.conf "$backup"') < text.index('read -r -p "Type YES to replace')


@pytest.mark.xfail(strict=True, reason="JV-SEC-950 / JV-SEC-1252: pins the unpinned, unhashed root pip installs "
                                       "of the retired bootstrap-in-wsl.sh Stage 4 (COUNCIL-fix1215-w1 items 7(a), 16)")
def test_bootstrap_venv_follows_runbook_stage_4():
    """Review F8: sudo -H, python -I, pytest + capabilities requirements, root normalization."""
    text = _bootstrap()
    lines = [ln.strip() for ln in text.splitlines()]
    for needed in ("run sudo -H python3 -I -m venv /srv/jarvis/venv",
                   "run sudo -H /srv/jarvis/venv/bin/python -I -m pip install pytest pytest-cov",
                   'run sudo -H /srv/jarvis/venv/bin/python -I -m pip install -r "$APP/capabilities/requirements.txt"',
                   "run sudo chown -hR root:root /srv/jarvis/venv",
                   "run sudo find /srv/jarvis/venv -type d -exec chmod 0755 {} +",
                   "run sudo find /srv/jarvis/venv -type f -exec chmod u=rwX,go=rX {} +"):
        assert needed in lines, needed


@pytest.mark.skipif(sys.platform == "win32", reason="on Windows, 'bash' may be WSL's bash.exe (would start WSL)")
def test_bootstrap_bash_syntax():
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("no bash")
    assert subprocess.run([bash, "-n", str(WSL / "bootstrap-in-wsl.sh")]).returncode == 0


# ------------------------------------------------------------------ systemd unit (W8)
def _rw(path):
    return [ln for ln in _lf_text(path).splitlines() if ln.startswith("ReadWritePaths=")]


def test_platform_unit_read_write_paths_match_the_runbook_stage9_block():
    expected = ("ReadWritePaths=/srv/jarvis/app/workspace /srv/jarvis/data /srv/jarvis/backups"
                " /srv/jarvis-repos")   # Council B1
    assert _rw(ROOT / "deploy/systemd/jarvis-platform.service") == [expected]
    # Council r6: the legacy W8 directory is no longer a platform write path.
    assert "/var/lib/jarvis-interlock" not in expected
    # Owner Decision 44: the runbook's Stage 9 block is this unit (the jarvis.service mirror is
    # retired). The runbook may be checked out with CRLF on Windows; splitlines() handles it.
    runbook = (ROOT / "02-DOCUMENTATION/03-governance/HARDWARE_RUNBOOK.md").read_bytes().decode("utf-8")
    begin = "<!-- UNIT-OF-RECORD-BEGIN deploy/systemd/jarvis-platform.service -->"
    end = "<!-- UNIT-OF-RECORD-END deploy/systemd/jarvis-platform.service -->"
    assert runbook.count(begin) == 1 and runbook.count(end) == 1
    block = runbook[runbook.index(begin):runbook.index(end)]
    assert [ln for ln in block.splitlines() if ln.startswith("ReadWritePaths=")] == [expected]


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


def _registered_distros():
    import winreg
    names = []
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Lxss")
    except OSError:
        return names
    with key:
        for i in range(winreg.QueryInfoKey(key)[0]):
            with winreg.OpenKey(key, winreg.EnumKey(key, i)) as sub:
                try:
                    names.append(str(winreg.QueryValueEx(sub, "DistributionName")[0]))
                except OSError:
                    pass
    return names


def test_setup_wsl_refuses_any_registered_distro_but_jarvis_kernel_source():
    """Review F6: the refusal runs before the hypervisor check and covers every registered name."""
    text = (WSL / "setup-wsl.ps1").read_text(encoding="utf-8")
    assert "if ($Distro -cne 'jarvis-kernel' -and ($all | Where-Object { $_.Name -ieq $Distro })) {" in text
    assert text.index("$Distro -cne 'jarvis-kernel' -and") < text.index("if (-not (Test-HypervisorRunning))")


@pytest.mark.skipif(sys.platform != "win32" or not _powershell(), reason="needs Windows PowerShell")
def test_setup_wsl_refuses_an_existing_non_dedicated_distro():
    others = [n for n in _registered_distros()
              if n != "jarvis-kernel" and n not in ("Ubuntu", "Ubuntu-24.04", "Ubuntu-22.04")
              and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", n)]
    if not others:
        pytest.skip("no other registered distro on this host")
    p = _ps(WSL / "setup-wsl.ps1", "-CheckOnly", "-Distro", others[0])
    assert p.returncode == 1 and "is already registered and is not 'jarvis-kernel'" in p.stdout, p.stdout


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


_ACL_PS = (
    "$a = Get-Acl -LiteralPath $args[0]; "
    "$r = $a.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier]); "
    "'protected=' + $a.AreAccessRulesProtected; "
    "foreach ($x in $r) { 'rule=' + $x.IdentityReference.Value + ' inherited=' + $x.IsInherited }; "
    "'me=' + [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value"
)


def _acl(path):
    p = subprocess.run([_powershell(), "-NoProfile", "-NonInteractive", "-Command",
                        "& {" + _ACL_PS + "}", str(path)], capture_output=True, text=True, timeout=60)
    lines = p.stdout.split()
    me = [x for x in lines if x.startswith("me=")][0][3:]
    rules = [x[5:] for x in lines if x.startswith("rule=")]
    return "protected=True" in lines, rules, [x for x in lines if x.startswith("inherited=")], me


@needs_ps
def test_token_helper_sets_a_private_acl_and_replaces_an_existing_file(tmp_path):
    """Review F4: protected ACL with only the current user and SYSTEM; an existing file (with a
    broader ACL) is replaced, not written through."""
    (tmp_path / "out").mkdir()
    old = tmp_path / "out" / "api_token"
    old.write_bytes(b"old")
    p, dst = _copy_token(tmp_path, TOKEN.encode())
    assert p.returncode == 0, p.stdout + p.stderr
    assert dst.read_bytes() == TOKEN.encode("ascii")
    protected, rules, inherited, me = _acl(dst)
    assert protected
    assert sorted(set(rules)) == sorted({me, "S-1-5-18"})
    assert all(x == "inherited=False" for x in inherited)


def test_token_helper_uses_raw_bytes_not_a_powershell_redirect():
    text = (WSL / "copy-api-token.ps1").read_text(encoding="utf-8")
    assert "$fs.Write($Bytes, 0, $Bytes.Length)" in text and "[System.IO.FileMode]::CreateNew" in text
    assert "SetAccessRuleProtection($true, $false)" in text
    assert "StandardOutput.BaseStream.CopyTo" in text      # raw wsl.exe stdout, no console decoding
    # Review F11: stderr drained concurrently, started before stdout is read
    assert text.index("$p.StandardError.ReadToEndAsync()") < text.index("StandardOutput.BaseStream.CopyTo")
    assert "ReparsePoint" in text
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
    # Review F7: 'down' follows the error type (an HTTP error clears it); approvals cleared too
    assert "const unreachable = e instanceof DaemonUnreachable;" in app
    assert "setDown(unreachable);" in app
    assert "if (unreachable) { setState(null); setApprovals([]); }" in app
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


# ------------------------------------------------------------ CONTRACT-B6-R1 E-T6 (bootstrap, static)
@pytest.mark.xfail(strict=True, reason=_SEC950_RETIRED)
def test_pin_e_t6_bootstrap_creates_r1_accounts_and_layout():
    """Split out of the E-T6 test below (JV-SEC-950): text of the retired body."""
    text = _bootstrap()
    lines = [ln.strip() for ln in text.splitlines()]
    for needed in (
            "run sudo useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin jarvis-state",
            "getent group jarvis-stateread >/dev/null || run sudo groupadd --system jarvis-stateread",
            "run sudo install -d -o root -g jarvis-state -m 1771 /srv/jarvis/safety",
            "run sudo install -d -o jarvis-state -g jarvis-stateread -m 0710 /srv/jarvis/state"):
        assert needed in lines, needed
    assert "run sudo usermod -a -G jarvis-stateread jarvis" in text
    assert "/proc/sys/kernel/yama/ptrace_scope" in text


def test_e_t6_bootstrap_creates_r1_accounts_and_layout_without_enrolling_or_starting():
    text = _bootstrap()
    code = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith(("#", "echo", "warn")))
    assert "sysctl" not in code
    for forbidden in ("jarvis-safety-enroll", "jarvis-state-writer", "systemctl enable", "systemctl start"):
        assert forbidden not in code, forbidden
    # the predicate is valid bash: no `! { ...; }` group inside [[ ]] (proof-kit F-ALIGN-4 / D-K1)
    assert "! { [" not in text