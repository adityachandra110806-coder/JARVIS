"""Test-hygiene and record-script checks for fix1215 wave W6c (Council COUNCIL-fix1215-w6c)."""
from __future__ import annotations

import os
import re
import runpy
import shutil
import socket
import subprocess
import sys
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
