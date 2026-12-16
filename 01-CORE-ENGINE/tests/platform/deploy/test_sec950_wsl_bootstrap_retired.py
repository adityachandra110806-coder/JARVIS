"""JV-SEC-950 (COUNCIL-fix1215-w1 item 7(a)): deploy/wsl/bootstrap-in-wsl.sh is retired as an
installer, and every pip install under both deploy trees is hash-checked and binary-only.

Three groups:
  1. the retired path refuses before any setup command (static shape, and a real run when a real
     bash is available);
  2. a scan of deploy/** and 01-CORE-ENGINE/deploy/** for pip install lines;
  3. the safety assertions that used to be made on the retired script, carried to the supported
     provisioner deploy/wsl/provision-jarvis-kernel.sh (root-owned HALT, the non-mutating
     permission check, no HALT removal, /srv/jarvis-repos, owners and modes).

All of this is text and refusal-path evidence only. Neither script has run on a real WSL2 host:
provision-jarvis-kernel.sh stays UNVERIFIED-ON-HOST."""
import os
import pathlib
import re
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[4]
pytestmark = pytest.mark.skipif(not (ROOT / "deploy").is_dir(),
                                reason="root deploy/ absent (deployed JARVIS_APP layout)")
WSL = ROOT / "deploy" / "wsl"
RETIRED = WSL / "bootstrap-in-wsl.sh"
PROVISION = WSL / "provision-jarvis-kernel.sh"
DEPLOY_TREES = (ROOT / "deploy", ROOT / "01-CORE-ENGINE" / "deploy")
HASHED_PROVISION_LINE = ('run "$VENV/bin/python" -I -m pip install --disable-pip-version-check --no-input '
                         '--require-hashes --only-binary=:all: -r "$r"')


def _lf_text(path):
    raw = path.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), f"BOM in {path.name}"
    assert b"\r" not in raw, f"CR in {path.name}"
    return raw.decode("utf-8")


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


# ------------------------------------------------------------------ 1. the retired path
def _retired_code_lines():
    return [ln for ln in _lf_text(RETIRED).splitlines() if ln.strip() and not ln.lstrip().startswith("#")]


def test_retired_bootstrap_is_only_a_refusal():
    """Nothing but `set`, one printf of fixed strings to stderr, and `exit 2`: no command that
    could set anything up, and no variable, so no argument or environment value changes it."""
    text = _lf_text(RETIRED)
    assert text.splitlines()[0] == "#!/usr/bin/env bash"
    code = _retired_code_lines()
    assert code[0] == "set -euo pipefail"
    assert code[1] == "printf '%s\\n' \\"
    assert code[-1] == "exit 2"
    body = code[2:-1]
    assert body, "the refusal prints a message"
    for ln in body[:-1]:
        assert re.fullmatch(r'  "[^"$`]*" \\', ln), ln
    assert re.fullmatch(r'  "[^"$`]*" >&2', body[-1]), body[-1]
    assert "$" not in "\n".join(code[2:]) and "`" not in "\n".join(code)
    for word in ("sudo", "apt-get", "useradd", "usermod", "groupadd", "mkdir", "chown", "chmod", "touch",
                 "systemctl", "git ", "read ", "tee", "venv"):
        assert not any(re.match(rf"\s*(run\s+)?{re.escape(word)}", ln) for ln in code), word
    assert not re.search(r"\bpip3?\b[^\n]*\binstall\b", text)
    assert "HALT" not in "\n".join(ln for ln in code if not ln.lstrip().startswith('"'))


def test_retired_bootstrap_message_points_to_the_supported_path():
    said = "\n".join(_retired_code_lines())
    assert "REFUSED" in said and "retired" in said and "JV-SEC-950" in said
    assert "New-JarvisKernelDistro.ps1" in said and "provision-jarvis-kernel.sh" in said
    assert "Nothing was changed" in said
    assert (WSL / "New-JarvisKernelDistro.ps1").is_file() and PROVISION.is_file()


@needs_bash
@pytest.mark.parametrize("args", [(), ("/some/checkout",), ("/some/checkout", "HEAD"), ("--force",), ("--help",)])
def test_retired_bootstrap_exits_before_any_setup(tmp_path, args):
    """A real run: exit 2, the refusal on stderr, nothing on stdout, and no `sudo` call. A fake
    `sudo` is first on PATH and would leave a marker file if the script ever reached one."""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    marker = tmp_path / "sudo-was-called"
    for name in ("sudo", "apt-get", "pip", "python3"):
        (fake_bin / name).write_bytes(b"#!/bin/sh\necho called >> '" + marker.as_posix().encode() + b"'\nexit 0\n")
        os.chmod(fake_bin / name, 0o755)
    env = dict(os.environ)
    env["PATH"] = str(fake_bin) + os.pathsep + env.get("PATH", "")
    env["JARVIS_BOOTSTRAP_FORCE"] = "1"                    # no such override exists; it must change nothing
    res = subprocess.run([_bash(), RETIRED.as_posix(), *args], capture_output=True, text=True, timeout=60,
                         cwd=str(tmp_path), env=env, input="YES\nYES\nYES\n")
    assert res.returncode == 2, res.stdout + res.stderr
    assert res.stdout == ""
    assert res.stderr.startswith("REFUSED: deploy/wsl/bootstrap-in-wsl.sh is retired as an installer")
    assert "New-JarvisKernelDistro.ps1" in res.stderr and "provision-jarvis-kernel.sh" in res.stderr
    assert not marker.exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["bin"]


def test_setup_wsl_and_docs_no_longer_direct_the_owner_to_the_retired_script():
    setup = (WSL / "setup-wsl.ps1").read_bytes().decode("utf-8")
    assert "bash deploy/wsl/bootstrap-in-wsl.sh" not in setup
    assert "New-JarvisKernelDistro.ps1" in setup and "provision-jarvis-kernel.sh" in setup
    assert "bootstrap-in-wsl.sh is RETIRED" in setup
    for rel in ("deploy/wsl/README.md", "deploy/systemd/README.md", "deploy/BUILD-NOTES-P3.md"):
        doc = _lf_text(ROOT / rel)
        assert "bootstrap-in-wsl.sh" in doc, rel
        assert re.search(r"retired as an installer", doc, re.I), rel
        assert "JV-SEC-950" in doc, rel
        assert "provision-jarvis-kernel.sh" in doc, rel
    # no file under deploy/ tells anyone to run the retired script
    for tree in DEPLOY_TREES:
        for path in sorted(p for p in tree.rglob("*") if p.is_file()):
            text = path.read_bytes().decode("utf-8", errors="replace")
            assert not re.search(r"\bbash\s+\S*bootstrap-in-wsl\.sh", text), path


# ------------------------------------------------------------------ 2. every deploy pip install
_PIP_INSTALL = re.compile(r"\bpip3?\b[^\n]*\binstall\b")


def _logical_lines(text):
    """Physical lines joined across a trailing backslash (shell and Dockerfile continuations)."""
    out, buf = [], ""
    for ln in text.splitlines():
        if ln.rstrip().endswith("\\"):
            buf += ln.rstrip()[:-1] + " "
            continue
        out.append(buf + ln)
        buf = ""
    if buf:
        out.append(buf)
    return out


def unhashed_pip_installs(text):
    """Every logical line that names a pip install without BOTH --require-hashes and
    --only-binary=:all:. Comments and documentation count too: a deploy doc must not show an
    unhashed install either."""
    return [ln.strip() for ln in _logical_lines(text)
            if _PIP_INSTALL.search(ln) and not ("--require-hashes" in ln and "--only-binary=:all:" in ln)]


def _deploy_files():
    files = []
    for tree in DEPLOY_TREES:
        assert tree.is_dir(), tree
        files += sorted(p for p in tree.rglob("*") if p.is_file())
    return files


def test_every_deploy_pip_install_is_hashed_and_binary_only():
    offenders, hashed = [], []
    for path in _deploy_files():
        raw = path.read_bytes()
        if b"\x00" in raw:
            continue                                            # a binary file holds no command line
        text = raw.decode("utf-8", errors="replace")
        rel = path.relative_to(ROOT).as_posix()
        offenders += [f"{rel}: {ln}" for ln in unhashed_pip_installs(text)]
        hashed += [rel for ln in _logical_lines(text)
                   if _PIP_INSTALL.search(ln) and "--require-hashes" in ln and "--only-binary=:all:" in ln]
    assert offenders == [], "\n".join(offenders)
    # not vacuous: the supported provisioner and the sandbox image are found and pass
    assert "deploy/wsl/provision-jarvis-kernel.sh" in hashed
    assert "deploy/sandbox/Dockerfile" in hashed


@pytest.mark.parametrize("line", [
    "run sudo -H /srv/jarvis/venv/bin/python -I -m pip install --upgrade pip",
    "run sudo -H /srv/jarvis/venv/bin/python -I -m pip install pytest pytest-cov",
    'run sudo -H /srv/jarvis/venv/bin/python -I -m pip install -r "$APP/capabilities/requirements.txt"',
    "pip3 install requests",
    "pip install --require-hashes -r r.txt",                     # hashed but not binary-only
    "pip install --only-binary=:all: -r r.txt",                  # binary-only but not hashed
    "RUN pip --no-cache-dir install \\\n    flask",              # continuation, option before the verb
])
def test_scanner_reports_an_unhashed_or_source_install(line):
    assert unhashed_pip_installs("echo before\n" + line + "\necho after\n") != []


@pytest.mark.parametrize("line", [
    HASHED_PROVISION_LINE,
    "RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r /tmp/r.txt \\\n && rm /tmp/r.txt",
    "# pip installs from requirements-sandbox.txt",              # not an install command
    "pip download --only-binary=:all: -d wheels -r r.txt",
])
def test_scanner_accepts_a_hashed_binary_only_install_and_non_installs(line):
    assert unhashed_pip_installs(line + "\n") == []


def test_supported_provisioner_still_installs_only_hash_checked_pins():
    prov = _lf_text(PROVISION)
    assert HASHED_PROVISION_LINE in [ln.strip() for ln in prov.splitlines()]
    assert len([ln for ln in prov.splitlines() if _PIP_INSTALL.search(ln)]) == 1
    # the default requirements file is the hash-locked one, and every line is checked as a pin first
    assert 'REQS=("$SRC/deploy/wsl/requirements-jarvis-kernel.txt")' in prov
    assert prov.index('for r in "${REQS[@]}"; do check_pinned "$r"; done') < prov.index(HASHED_PROVISION_LINE)
    lock = _lf_text(WSL / "requirements-jarvis-kernel.txt")
    pins = [ln for ln in lock.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    assert pins and all("==" in ln and "--hash=sha256:" in ln for ln in pins)
    # New-JarvisKernelDistro.ps1 installs no Python package at all
    assert not _PIP_INSTALL.search((WSL / "New-JarvisKernelDistro.ps1").read_bytes().decode("utf-8"))
    assert not _PIP_INSTALL.search((WSL / "setup-wsl.ps1").read_bytes().decode("utf-8"))


# ------------------------------------------------------------------ 3. carried to the provisioner
def _prov_code(text):
    skip = ("#", "say ", "echo", "warn ", "printf", "die ")
    return [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith(skip)]


def test_provisioner_creates_root_owned_halt_before_the_permission_check():
    """Carried from test_wsl_bootstrap_starts_halted_and_checks_jarvis_cannot_clear_it and
    test_bootstrap_creates_b6_layout_with_runbook_owners_and_modes."""
    prov = _lf_text(PROVISION)
    lines = [ln.strip() for ln in prov.splitlines()]
    for needed in ("run touch /etc/jarvis/HALT",
                   "run chown -h root:root /etc/jarvis/HALT",        # -h: never follow a symlink
                   "run chmod 0644 /etc/jarvis/HALT"):
        assert needed in lines, needed
    recheck = prov.index('check "no symlink at /etc/jarvis or /etc/jarvis/HALT (re-checked right before the write)" no_symlinks')
    order = [recheck] + [prov.index(s) for s in (
        "run touch /etc/jarvis/HALT", "run chown -h root:root /etc/jarvis/HALT", "run chmod 0644 /etc/jarvis/HALT",
        'check "HALT is a root:root 0644 single-link regular file" halt_ok',
        'check "the jarvis account can neither remove HALT nor write in /etc/jarvis" jarvis_cannot_unhalt',
        'check "the jarvis-state account can neither remove HALT nor write in /etc/jarvis" state_cannot_unhalt')]
    assert order == sorted(order)
    assert '"root:root 644 1 regular empty file"|"root:root 644 1 regular file") return 0 ;;' in prov
    # Decision 13: HALT is never a symlink and never written with install(1)
    code = "\n".join(_prov_code(prov))
    assert "ln -s" not in code
    assert not re.search(r"install[^\n]*/etc/jarvis/HALT", code)
    assert "HALT:-0" not in prov                                  # HALT is not opt-in
    assert "JARVIS is HALTED" in prov and "It never removes HALT." in prov


_ETC_GUARD = 'check "/etc/jarvis is a real root:root 0755 directory, not a symlink (Decision 99)" etc_jarvis_dir_ok'
_HALT_START = "# ---------------------------------------------------------------- 4. HALT"
_HALT_END = "# ---------------------------------------------------------------- 5. env files"


def test_provisioner_verifies_etc_jarvis_directory_right_before_the_first_halt_write():
    """COUNCIL-fix1215-w14 item 1 / Decision 99: immediately before the first HALT write, /etc/jarvis
    must be a real (lstat) root:root 0755 directory; the guard precedes touch, chown and chmod."""
    prov = _lf_text(PROVISION)
    assert "etc_jarvis_dir_ok() {" in prov
    assert "s=$(stat -c '%u:%g %a %F' /etc/jarvis" in prov           # stat without -L: a symlink is reported
    assert '[ "$s" = "0:0 755 directory" ]' in prov
    code = [ln.strip() for ln in prov.splitlines()]
    guard = code.index(_ETC_GUARD)
    writes = [i for i, ln in enumerate(code) if re.match(r"run \S+ .*/etc/jarvis/HALT\b", ln)]
    assert writes and guard < min(writes)
    assert code[guard - 1].startswith('check "no symlink at /etc/jarvis or /etc/jarvis/HALT')  # re-check kept
    assert code[guard + 1] == "run touch /etc/jarvis/HALT"


def _halt_block_harness(tmp_path, stat_out):
    """Runs the provisioner's REAL section-4 text (guard + HALT writes) and its real say/die/check
    helpers with DRY_RUN=0. Only `stat` (fake lstat answer), `no_symlinks` (pass) and `run` (records
    each attempted command, executes nothing) are stubbed, so no host file is touched."""
    prov = _lf_text(PROVISION)
    helpers = _between(prov, "say()  {", "# need:")
    halt_block = _between(prov, _HALT_START, _HALT_END)
    log = tmp_path / "attempts.log"
    script = "\n".join([
        "set -euo pipefail", "DRY_RUN=0", "WARNINGS=()", helpers,
        'run() { printf "%s\\n" "$*" >> "$ATTEMPT_LOG"; }',
        "no_symlinks() { return 0; }",
        'stat() { printf "%s\\n" "$FAKE_STAT"; }',
        halt_block, "exit 0", ""])
    sh = tmp_path / "harness.sh"
    sh.write_bytes(script.encode())
    env = dict(os.environ, ATTEMPT_LOG=log.as_posix(), FAKE_STAT=stat_out)
    res = subprocess.run([_bash(), sh.as_posix()], capture_output=True, text=True, timeout=60, env=env)
    attempts = log.read_text().splitlines() if log.exists() else []
    return res, attempts


@needs_bash
@pytest.mark.parametrize("stat_out", ["0:0 775 directory",      # group-writable
                                      "0:0 757 directory",      # world-writable
                                      "0:0 777 directory",
                                      "1000:0 755 directory",   # not root-owned
                                      "0:1000 755 directory",   # not root group
                                      "0:0 777 symbolic link",
                                      ""])                      # stat failed
def test_etc_jarvis_guard_refuses_before_any_halt_write(tmp_path, stat_out):
    """Decision 99 dry-run cases for the Ubuntu clone (W1e): nonzero exit, zero HALT write attempts."""
    res, attempts = _halt_block_harness(tmp_path, stat_out)
    assert res.returncode != 0, res.stdout + res.stderr
    assert "check failed: /etc/jarvis is a real root:root 0755 directory" in res.stderr
    assert attempts == []


@needs_bash
def test_etc_jarvis_guard_admits_a_root_0755_directory_and_then_writes_halt(tmp_path):
    """Control: the same harness with a correct directory reaches the three HALT writes in order."""
    res, attempts = _halt_block_harness(tmp_path, "0:0 755 directory")
    assert res.returncode == 0, res.stdout + res.stderr
    assert attempts == ["touch /etc/jarvis/HALT", "chown -h root:root /etc/jarvis/HALT", "chmod 0644 /etc/jarvis/HALT"]


def test_provisioner_permission_check_is_non_mutating_and_never_removes_halt():
    """CONTRACT-B6-R1 R-6: write permission is tested for both service accounts; no removal,
    move, truncation or replacement of HALT is attempted anywhere in the script."""
    prov = _lf_text(PROVISION)
    assert '! runuser -u "$a" -- test -w "$p" || { say "$a can write $p"; return 1; }' in prov
    assert "for p in /etc/jarvis /etc/jarvis/HALT; do" in prov
    assert "jarvis_cannot_unhalt() { account_cannot_unhalt jarvis; }" in prov
    assert "state_cannot_unhalt() { account_cannot_unhalt jarvis-state; }" in prov
    assert "[ -f /etc/jarvis/HALT ] || return 1" in prov
    for ln in _prov_code(prov):
        assert not re.search(r"\b(rm|unlink|mv|truncate|shred|ln)\b[^\n]*HALT", ln), ln
        assert not re.search(r">\s*/etc/jarvis/HALT", ln), ln
    assert not any("rm -f /etc/jarvis/HALT" in ln for ln in prov.splitlines())


def test_provisioner_creates_the_clone_root_and_the_b6_layout():
    """Carried from the bootstrap layout pins: owners and modes of the governed directories, and
    the Night Shift clone root /srv/jarvis-repos (COUNCIL-m1-hostfix-r1 B1)."""
    prov = _lf_text(PROVISION)
    lines = [ln.strip() for ln in prov.splitlines()]
    for needed in ("run install -d -o root -g root -m 0755 /etc/jarvis /srv /srv/jarvis",
                   "run install -d -o jarvis -g jarvis -m 0750 /srv/jarvis/data /srv/jarvis/backups",
                   "run install -d -o root -g jarvis-state -m 1771 /srv/jarvis/safety",
                   "run install -d -o jarvis-state -g jarvis-stateread -m 0710 /srv/jarvis/state",
                   "run install -d -o root -g root -m 0700 /var/lib/jarvis-interlock",
                   "run install -d -o jarvis -g jarvis -m 0750 /srv/jarvis-repos"):
        assert needed in lines, needed
    assert prov.index("/srv/jarvis-repos\n") < prov.index("unit_verifies() {")
    # symlinks on the governed paths stop the script before the first layout command
    assert prov.index('check "no symlink on the HALT, store or interlock paths (Decision 13)" no_symlinks') < \
        prov.index("run install -d -o root -g root -m 0755 /etc/jarvis /srv /srv/jarvis")
    # read-only end checks: exact owners and modes, same mount and device, POSIX ACL absence
    for frag in ('= "root:jarvis-state 1771 directory" ]', '= "jarvis-state:jarvis-stateread 710 directory" ]',
                 '= "root:root 700 directory" ]', "findmnt -n -o TARGET --target", "root_dev=$(stat -c '%d' /)",
                 "system.posix_acl_access", "system.posix_acl_default", "errno.ENODATA",
                 "SYS_UID_MAX", "/usr/sbin/nologin", "passwd -S jarvis", "sudo -l -U jarvis"):
        assert frag in prov, frag


def test_provisioner_does_not_enroll_b6_and_does_not_start_the_unit():
    prov = _lf_text(PROVISION)
    code = "\n".join(_prov_code(prov))
    for forbidden in ("safety-manifest", "jarvis_safety.db", "RESTART_BLOCK", "witness", "jarvis-safety-enroll",
                      "jarvis-state-writer", "systemctl enable", "systemctl start", "sysctl -w"):
        assert forbidden not in code, forbidden
    assert "Stage 5b" in prov and "Decision 20" in prov and "enrollment command exists" in prov
    assert "the unit is not enabled and not started by this script" in prov


# ------------------------------------------------------------------ 4. w13 item 3: retired-xfail gaps
# COUNCIL-fix1215-w13 item 3: still-required assertions of the eight retired whole-test xfails in
# test_wsl_deploy_w8_w9.py, asserted here against the supported provisioner. Text evidence only.
def _between(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i)]


def test_provisioner_walks_root_ancestors_and_checks_acl_on_every_governed_path():
    """Carried from test_bootstrap_read_only_checks_fail_loudly: / /etc /var /var/lib must be
    root-owned and not group/other-writable before the layout is made; the ACL walk names every
    governed path including HALT; the script runs under set -euo pipefail."""
    prov = _lf_text(PROVISION)
    assert "set -euo pipefail" in [ln.strip() for ln in prov.splitlines()]
    walk = _between(prov, "ancestors_ok() {", "\n}\n")
    assert "for d in / /etc /var /var/lib; do" in walk
    assert "[ \"$u\" = 0 ] && ! (( 8#$m & 8#022 ))" in walk
    chk = prov.index('check "/, /etc, /var, /var/lib are root-owned and not group/other-writable" ancestors_ok')
    assert chk < prov.index("run install -d -o root -g root -m 0755 /etc/jarvis /srv /srv/jarvis")
    acl = _between(prov, "no_acl() {", "\nPY\n")
    head = acl.splitlines()[1].split()
    for path in ("/", "/etc", "/etc/jarvis", "/etc/jarvis/HALT", "/srv", "/srv/jarvis", "/srv/jarvis/safety",
                 "/srv/jarvis/state", "/var", "/var/lib", "/var/lib/jarvis-interlock"):
        assert path in head, path
    assert "os.O_NOFOLLOW" in acl
    end = _between(prov, "modes_ok() {", "\n}\n")
    assert "for d in / /etc /etc/jarvis /srv /srv/jarvis; do" in end and "= 'root:root 755' ]" in end
    assert 'check "no POSIX ACL on any governed directory or on HALT" no_acl' in prov


def test_provisioner_checks_no_sudo_grant_and_systemd_pid1_by_name():
    """Carried from test_bootstrap_sudo_review_gate_is_enforced and
    test_bootstrap_installs_wsl_conf_for_a_plain_admin_user (the non-interactive parts)."""
    prov = _lf_text(PROVISION)
    for fn, account in (("no_sudo_grant", "jarvis"), ("no_state_sudo_grant", "jarvis-state")):
        body = _between(prov, fn + "() {", "\n}\n")
        assert f"sudo -l -U {account} 2>&1" in body and "grep -q 'is not allowed to run sudo'" in body
        assert re.search(rf'^check "no sudo grant applies to {re.escape(account)} [^\n]*" {fn}$', prov, re.M), fn
    assert "pid1_systemd()   { [ \"$(ps -p 1 -o comm= | tr -d ' ')\" = systemd ]; }" in prov
    assert re.search(r'^check "PID 1 is systemd [^\n]*" pid1_systemd$', prov, re.M)


def test_provisioner_refuses_cr_or_bom_in_every_file_it_installs():
    """Carried from test_bootstrap_installs_files_from_the_reviewed_commit_and_refuses_cr: the
    requirements files, the unit of record, the env template and the platform env example all
    pass refuse_cr_bom before step 0, so the refusal also fires in a dry run."""
    prov = _lf_text(PROVISION)
    body = _between(prov, "refuse_cr_bom() {", "\n}\n")
    assert "tr -d -c '\\r'" in body and "contains CR" in body and "= efbbbf ]" in body and "BOM" in body
    assert 'refuse_cr_bom "$file"' in _between(prov, "check_pinned() {", "\n}\n")
    assert 'refuse_cr_bom "$UNIT_SRC"' in _between(prov, "check_unit_text() {", "\n}\n")
    lines = [ln.strip() for ln in prov.splitlines()]
    assert 'refuse_cr_bom "$ENV_TEMPLATE"' in lines
    assert '[ ! -f "$PLATFORM_ENV_EXAMPLE" ] || refuse_cr_bom "$PLATFORM_ENV_EXAMPLE"' in lines
    first_change = prov.index("# ---------------------------------------------------------------- 0. start checks")
    assert prov.index('refuse_cr_bom "$ENV_TEMPLATE"') < first_change
    assert prov.index("check_unit_text\n", prov.index("reviewed commit: $COMMIT")) < first_change


@needs_bash
@pytest.mark.parametrize("raw, said", [(b"pytest==9.2.0\r\n", "contains CR"),
                                       (b"\xef\xbb\xbfpytest==9.2.0\n", "starts with a BOM")])
def test_provisioner_dry_run_refuses_a_cr_or_bom_requirements_file(tmp_path, raw, said):
    req = tmp_path / "req.txt"
    req.write_bytes(raw)
    res = subprocess.run([_bash(), PROVISION.as_posix(), "--dry-run", "--requirements", req.as_posix(),
                          "--source-commit", "c" * 40], capture_output=True, text=True, timeout=120,
                         cwd=str(ROOT), stdin=subprocess.DEVNULL)
    assert res.returncode == 1, res.stdout + res.stderr
    assert said in res.stderr and "STOP:" in res.stderr


def test_provisioner_installs_the_app_root_owned_with_a_jarvis_workspace_and_a_receipt():
    """Carried from test_bootstrap_copies_app_root_owned_with_jarvis_workspace (runbook Stage 3,
    first install)."""
    prov = _lf_text(PROVISION)
    app = _between(prov, "install_app() {", "\n}\n")
    order = [app.index(s) for s in (
        "tar -C \"$SRC/01-CORE-ENGINE\" --exclude=./workspace",
        "tar -x -C \"$stage/app\" --no-same-owner",
        '[ ! -e "$stage/app/workspace" ] || die "the copied tree contained workspace/"',
        'find "$stage/app" -exec chown -h root:root {} +',
        'find "$stage/app" -type d -exec chmod 0755 {} +',
        'find "$stage/app" -type f -exec chmod u=rwX,go=rX {} +',
        'install -d -o jarvis -g jarvis -m 0750 "$stage/app/workspace"',
        'mv -T -- "$stage/app" "$APP"',
        'printf \'%s\\n\' "$COMMIT" > "$pending"',
        'chown root:root "$pending"; chmod 0644 "$pending"',
        'mv -T -- "$pending" /srv/jarvis/app.source-commit')]
    assert order == sorted(order)
    assert "APP=/srv/jarvis/app" in prov.splitlines()
    assert '[ "$DRY_RUN" -eq 1 ] || [ ! -L "$APP" ] || die "$APP is a symlink"' in prov
    assert 'die "$APP exists with receipt \'${have:-none}\', not $COMMIT.' in prov
    ok = _between(prov, "app_ok() {", "\n}\n")
    for frag in ("= 'root:root 755' ] && ! runuser -u jarvis -- test -w \"$APP\"",
                 "= 'jarvis:jarvis 750' ] && runuser -u jarvis -- test -w \"$APP/workspace\"",
                 '-path "$APP/workspace" -prune -o \\( ! -user root -o -perm /022 \\) -print -quit'):
        assert frag in ok, frag
    assert re.search(r'^check "\$APP is root:root 755 [^\n]*" app_ok$', prov, re.M)
    # the source commit is a full 40-hex sha, and a real run without one refuses
    assert "grep -Eq '^[0-9a-f]{40}$'" in prov and "the receipt needs the reviewed commit" in prov


def test_provisioner_normalizes_the_venv_to_root_and_checks_jarvis_cannot_write_it():
    """Carried from test_bootstrap_venv_follows_runbook_stage_4 (the still-required parts)."""
    prov = _lf_text(PROVISION)
    lines = [ln.strip() for ln in prov.splitlines()]
    norm = ['run chown -hR root:root "$VENV"', 'run find "$VENV" -type d -exec chmod 0755 {} +',
            'run find "$VENV" -type f -exec chmod u=rwX,go=rX {} +']
    for ln in norm:
        assert ln in lines, ln
    assert "VENV=/srv/jarvis/venv" in lines
    assert prov.index(HASHED_PROVISION_LINE) < prov.index(norm[0])
    assert "venv_ok() { ! runuser -u jarvis -- test -w \"$VENV\" && runuser -u jarvis -- \"$VENV/bin/python\" -I -c" in prov
    assert prov.index(norm[-1]) < prov.index('check "jarvis can run the venv python but cannot write the venv" venv_ok')
    assert 'install -o root -g root -m 0644 "$t" /srv/jarvis/venv.freeze.txt' in prov