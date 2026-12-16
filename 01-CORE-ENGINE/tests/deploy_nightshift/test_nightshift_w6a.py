"""COUNCIL-fix1215-w6a K1 deploy items (owner Decision 68): static regressions for the Night Shift
and WSL deploy scripts. Nothing here runs a script on a host (UNVERIFIED-ON-HOST)."""
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[3]
pytestmark = pytest.mark.skipif(not (ROOT / "deploy" / "nightshift").is_dir(),
                                reason="root deploy/nightshift absent (deployed JARVIS_APP layout)")
NS = ROOT / "deploy" / "nightshift"
WSL = ROOT / "deploy" / "wsl"


def _text(path):
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def _function(text, name):
    start = text.index(f"\n{name}() {{")
    end = text.index("\n}\n", start)
    return text[start:end + 3]


# --------------------------------------------------------------------------- item 46: JV-SEC-951


def test_sec951_every_fingerprint_git_call_carries_ac7_hardening():
    body = _function(_text(NS / "run-acceptance.sh"), "fingerprint")
    gits = [ln for ln in body.splitlines() if re.search(r"\bgit\s+(-c|\"|-C)", ln)
            and not ln.lstrip().startswith("#")]   # every git INVOCATION (not prose)
    assert len(gits) == 2, gits                 # rev-parse HEAD and status --porcelain
    for ln in gits:
        assert 'ns_as_jarvis git "${AC7_HARD[@]}" -C "$REPO" ' in ln, ln
        assert "safe.directory" not in ln, ln   # it comes from AC7_HARD now
    assert any("rev-parse HEAD" in ln for ln in gits) and any("status --porcelain=v1" in ln for ln in gits)


def test_sec951_fingerprint_failure_handling_is_preserved():
    body = _function(_text(NS / "run-acceptance.sh"), "fingerprint")
    # the hardening is computed for $REPO first and a failure fails the fingerprint (fail closed)
    first = body.index('ac7_hardening "$REPO"')
    assert first < body.index("ns_as_jarvis git ")
    assert re.search(r'ac7_hardening "\$REPO" \|\| \{[^}]*return 1; \}', body), body
    assert body.count("|| return 1") >= 3      # python fingerprint, rev-parse and status
    assert '} > "$1" 2>&1' in body


# --------------------------------------------------------------------------- item 52: JV-SEC-957

PS1 = WSL / "New-JarvisKernelDistro.ps1"
NEED_HASH = "-RootfsTar needs -RootfsSha256"


def _ps_code():
    text = PS1.read_bytes().decode("ascii").replace("\r\n", "\n")
    return "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))


def test_sec957_supplied_tar_without_digest_is_refused_in_input_validation_before_import():
    code = _ps_code()
    check = code.index("if ($RootfsTar -and -not $RootfsSha256) {")
    assert NEED_HASH in code[check:check + 300]
    assert check < code.index("Invoke-Step 'create the staging folder") < code.index("wsl.exe --import")
    # no path imports a supplied tar without the hash check any more
    assert "imported without a hash check" not in code


def test_sec957_digest_is_verified_and_a_mismatch_throws_before_import():
    code = _ps_code()
    verify = code.index("Invoke-Step 'verify the rootfs SHA-256'")
    assert 'if ($got -ine $RootfsSha256) { throw "rootfs SHA-256 mismatch: got $got" }' in code[verify:verify + 400]
    assert verify < code.index('Invoke-Step "import the rootfs')
    # the default acquisition path is unchanged: a download still needs -RootfsSha256
    assert "-AllowDownload needs -RootfsSha256" in code
    assert code.index("if ($AllowDownload) {") < code.index("Invoke-WebRequest -UseBasicParsing")


def _powershell():
    import shutil
    return shutil.which("powershell") or shutil.which("pwsh")


@pytest.mark.skipif(_powershell() is None, reason="no powershell/pwsh on this host")
def test_sec957_dry_run_reports_the_missing_digest_refusal():
    import os
    import subprocess
    env = dict(os.environ, JARVIS_NIGHTSHIFT_TEST_FORCE_NO_HYPERVISOR="1")   # restrictive-only hook
    res = subprocess.run([_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                          "-File", str(PS1), "-RootfsTar", "x.tar", "-DryRun"], capture_output=True,
                         text=True, timeout=180, env=env, stdin=subprocess.DEVNULL)
    out = res.stdout + res.stderr
    assert res.returncode == 0, out
    assert NEED_HASH in out and "a real run would be REFUSED" in out, out


# --------------------------------------------------------------------------- item 53: JV-MNT-958


def test_mnt958_readme_safety_store_owner_group_mode_agree_with_provisioning():
    prov = _text(WSL / "provision-jarvis-kernel.sh")
    m = re.search(r"\binstall -d -o (\w[\w-]*) -g (\w[\w-]*) -m (\d{4}) /srv/jarvis/safety\n", prov)
    assert m, "provision-jarvis-kernel.sh no longer creates /srv/jarvis/safety"
    owner, group, mode = m.groups()
    assert (owner, group, mode) == ("root", "jarvis-state", "1771")
    assert f"= \"{owner}:{group} {mode} directory\"" in prov          # its own verification agrees
    readme = " ".join(_text(WSL / "README.md").split())
    stated = re.findall(r"`/srv/jarvis/safety` \(`([\w-]+):([\w-]+) (\d{4})`\)", readme)
    assert stated == [(owner, group, mode)], stated
    assert "root:jarvis 1770" not in readme


# --------------------------------------------------------------------------- item 49: JV-SEC-953

LIB = NS / "lib-nightshift.sh"


def _bash():
    import os
    import shutil
    if os.name != "nt":
        return shutil.which("bash")
    for cand in (shutil.which("bash"), r"C:\Program Files\Git\bin\bash.exe",
                 r"C:\Program Files\Git\usr\bin\bash.exe"):
        if cand and os.path.isfile(cand) and "windowsapps" not in cand.lower() \
                and "system32" not in cand.lower():
            return cand
    return None


needs_bash = pytest.mark.skipif(_bash() is None, reason="no real bash on this host")

# Sources the real library. POLICY, when set, replaces ONLY the descriptor stat seam (a test
# double, like the ns_as_jarvis double in test_nightshift_host_scripts.py): the real parsing,
# key screening and export run.
_ENV_DRIVER = r'''
set -euo pipefail
. "$LIB"
if [ -n "${POLICY:-}" ]; then ns_env_policy() { printf '%s\n' "$POLICY"; }; fi
unset JARVIS_X JARVIS_Y || true
rc=0
ns_load_env "$ENVFILE" || rc=$?
printf 'RC=%s\nJARVIS_X=%s\nJARVIS_Y=%s\n' "$rc" "${JARVIS_X-<unset>}" "${JARVIS_Y-<unset>}"
'''


def _load(tmp_path, content, policy=None, create=True):
    import os
    import subprocess
    envfile = tmp_path / "x.env"
    if create:
        envfile.write_bytes(content.encode())
    drv = tmp_path / "drv.sh"
    drv.write_text(_ENV_DRIVER, encoding="utf-8", newline="\n")
    env = dict(os.environ, LIB=LIB.as_posix(), ENVFILE=envfile.as_posix())
    env.pop("POLICY", None)
    if policy is not None:
        env["POLICY"] = policy
    res = subprocess.run([_bash(), drv.as_posix()], capture_output=True, text=True, timeout=60,
                         env=env, stdin=subprocess.DEVNULL)
    out = dict(ln.split("=", 1) for ln in res.stdout.splitlines() if "=" in ln)
    return out, res.stderr


ROOT_OK = "0 0 644 regular file"


@needs_bash
def test_sec953_root_owned_file_loads_jarvis_x():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        out, err = _load(pathlib.Path(d), "# c\nJARVIS_X=1\n", ROOT_OK)
    assert out == {"RC": "0", "JARVIS_X": "1", "JARVIS_Y": "<unset>"}, (out, err)


@needs_bash
@pytest.mark.parametrize("key", ["BASH_ENV", "ENV", "PATH", "IFS", "LD_PRELOAD", "PYTHONPATH",
                                 "PYTHONSTARTUP", "MALLOC_CHECK_", "GCONV_PATH", "GLIBC_TUNABLES",
                                 "SHELLOPTS", "BASH_FUNC_X"])
def test_sec953_injection_key_after_a_permitted_assignment_exports_nothing(key):
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        out, err = _load(pathlib.Path(d), f"JARVIS_X=1\n{key}=/tmp/evil\nJARVIS_Y=2\n", ROOT_OK)
    assert out["RC"] == "1" and out["JARVIS_X"] == "<unset>" and out["JARVIS_Y"] == "<unset>", (out, err)
    assert "refusing" in err and key in err, err


@needs_bash
@pytest.mark.parametrize("policy", ["1000 0 644 regular file", "0 1000 644 regular file",
                                    "0 0 664 regular file", "0 0 646 regular file",
                                    "0 0 644 directory", "0 0 644 fifo", ""],
                         ids=["user-owned", "group-not-root", "group-writable", "other-writable",
                              "directory", "fifo", "unreadable-policy"])
def test_sec953_unsafe_owner_group_mode_or_type_is_refused(policy):
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        out, err = _load(pathlib.Path(d), "JARVIS_X=1\n", policy)
    assert out["RC"] == "1" and out["JARVIS_X"] == "<unset>", (out, err)


@needs_bash
def test_sec953_missing_file_is_still_skipped():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        out, err = _load(pathlib.Path(d), "", ROOT_OK, create=False)
    assert out == {"RC": "0", "JARVIS_X": "<unset>", "JARVIS_Y": "<unset>"}, (out, err)


def test_sec953_validation_and_parsing_use_the_same_opened_descriptor():
    lib = _text(LIB)
    body = _function(lib, "ns_load_env")
    assert 'exec {fd}<"$file"' in body
    assert 'ns_env_policy "$fd"' in body
    assert '<&"$fd"' in body                       # the parser reads the validated descriptor
    assert '< "$1"' not in body and '< "$file"' not in body
    # every key is screened before the first export
    assert body.index("ns_env_key_injected") < body.index("export ")


def test_sec953_failure_propagates_through_every_caller():
    lib = _text(LIB)
    assert "ns_load_env \"$f\" || return 1" in _function(lib, "ns_load_all_env") \
        or 'ns_load_env "$f" || return 1' in lib
    callers = {}
    for script in sorted(NS.glob("*.sh")):
        text = _text(script)
        for ln in text.splitlines():
            s = ln.strip()
            if "ns_load_all_env" in s and not s.startswith("#") and not s.startswith("ns_load_all_env()"):
                callers.setdefault(script.name, []).append(s)
    assert set(callers) >= {"build-sandbox-image.sh", "nightshift-nightly.sh", "run-acceptance.sh"}, callers
    for name, lines in callers.items():
        text = _text(NS / name)
        assert "set -euo pipefail" in text, name
        for s in lines:
            # a bare statement, or the LAST command of an || list: set -e exits on its failure
            assert s == "ns_load_all_env" or s.endswith("|| ns_load_all_env") \
                or s.endswith("ns_load_all_env || ns_die \"an environment file was refused\""), (name, s)
            assert "|| true" not in s and not s.startswith("if "), (name, s)


@pytest.mark.skipif(__import__("sys").platform != "linux", reason="real descriptor stat: Linux only")
def test_sec953_linux_real_stat_refuses_a_file_not_owned_by_root(tmp_path):
    """FIXED-UNVERIFIED-ON-LINUX until the lead's Ubuntu run: the real ns_env_policy (stat of the
    opened descriptor) on a file owned by the test user."""
    import os
    if os.geteuid() == 0:
        pytest.skip("run as a non-root user for this leg")
    out, err = _load(tmp_path, "JARVIS_X=1\n", None)
    assert out["RC"] == "1" and out["JARVIS_X"] == "<unset>", (out, err)


@pytest.mark.skipif(__import__("sys").platform != "linux", reason="real descriptor stat: Linux only")
def test_sec953_linux_real_stat_root_file_loads_and_injection_is_refused(tmp_path):
    """FIXED-UNVERIFIED-ON-LINUX: needs root (disposable clone): root:root 0644 file."""
    import os
    if os.geteuid() != 0:
        pytest.skip("needs root on a disposable clone")
    old = os.umask(0o022)
    try:
        out, err = _load(tmp_path, "JARVIS_X=1\n", None)     # created by root: root:root 0644
    finally:
        os.umask(old)
    st = (tmp_path / "x.env").stat()
    assert (st.st_uid, st.st_gid, st.st_mode & 0o777) == (0, 0, 0o644)
    assert out["RC"] == "0" and out["JARVIS_X"] == "1", (out, err)
    out, err = _load(tmp_path, "JARVIS_X=1\nBASH_ENV=/tmp/e\n", None)
    assert out["RC"] == "1" and out["JARVIS_X"] == "<unset>", (out, err)
