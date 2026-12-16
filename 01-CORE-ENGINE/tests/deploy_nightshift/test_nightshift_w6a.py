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
