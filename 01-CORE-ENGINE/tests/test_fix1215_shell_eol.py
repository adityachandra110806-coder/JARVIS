"""fix1215 w6c tail (JV-MNT-1009 follow-up): tracked shell scripts under 01-CORE-ENGINE are LF.

The Ubuntu run of tests/test_audit_sh_gates.py failed with "$'\\r': command not found": audit.sh
had no eol attribute, so a Windows checkout or `git archive` with core.autocrlf=true emitted it
with CRLF although the committed blob is LF. 01-CORE-ENGINE/.gitattributes now marks every *.sh
`text eol=lf`. This test checks the attribute and the bytes `git archive HEAD` produces with
core.autocrlf=true forced, so it means the same on every host.
"""
from __future__ import annotations

import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parent.parent

if shutil.which("git") is None:
    pytest.skip("git not available", allow_module_level=True)


def _git(*args: str, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=False
    )


_top = _git("rev-parse", "--show-toplevel", cwd=ENGINE)
if _top.returncode != 0 or (Path(_top.stdout.strip()) / "01-CORE-ENGINE").resolve() != ENGINE:
    pytest.skip(
        "not a repository checkout (deployed JARVIS_APP layout); the eol check runs only in the repository",
        allow_module_level=True,
    )
ROOT = Path(_top.stdout.strip())


def _tracked_shell_scripts() -> list[str]:
    out = _git("ls-files", "-z", "--", "01-CORE-ENGINE/*.sh", cwd=ROOT)
    assert out.returncode == 0, out.stderr
    return sorted(p for p in out.stdout.split("\0") if p)


def test_audit_sh_is_tracked():
    assert "01-CORE-ENGINE/audit.sh" in _tracked_shell_scripts()


def test_every_tracked_engine_shell_script_has_eol_lf():
    paths = _tracked_shell_scripts()
    out = _git("check-attr", "eol", "--", *paths, cwd=ROOT)
    assert out.returncode == 0, out.stderr
    got = {}
    for line in out.stdout.splitlines():
        path, _, value = line.rpartition(": eol: ")
        got[path] = value
    assert got.get("01-CORE-ENGINE/audit.sh") == "lf", out.stdout
    assert {p: got.get(p) for p in paths} == {p: "lf" for p in paths}, out.stdout


def test_archived_shell_scripts_contain_no_cr(tmp_path):
    paths = _tracked_shell_scripts()
    tar_path = tmp_path / "head.tar"
    out = _git(
        "-c", "core.autocrlf=true", "archive", "--format=tar",
        "-o", str(tar_path), "HEAD", "--", *paths, cwd=ROOT,
    )
    assert out.returncode == 0, out.stderr
    with_cr = []
    with tarfile.open(tar_path) as tar:
        names = set()
        for member in tar.getmembers():
            if not member.isfile():
                continue
            names.add(member.name)
            data = tar.extractfile(member).read()
            if b"\r" in data:
                with_cr.append(member.name)
    assert "01-CORE-ENGINE/audit.sh" in names
    assert with_cr == [], f"CR bytes in archived scripts: {with_cr}"
