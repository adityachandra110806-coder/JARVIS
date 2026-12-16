"""COUNCIL-fix1215-w6a K1 (owner Decision 68): hermetic regressions for jarvis-safety-enroll and
jarvis-safety-maintenance. The Linux-only legs are in tests/test_cp0708_enroll_w6a_linux.py."""

import subprocess
import sys
import types

import pytest

from tests.test_cp0708_enroll import ENROLL, MAINTENANCE, load_enroll


# --------------------------------------------------------------------------- item 7: JV-SEC-700


@pytest.mark.parametrize("path", [ENROLL, MAINTENANCE], ids=["enroll", "maintenance"])
def test_sec700_shebang_is_isolated_and_no_site(path):
    first = path.read_bytes().split(b"\n", 1)[0]
    assert first == b"#!/usr/bin/python3 -IS"


@pytest.mark.parametrize("isolated,no_site", [(1, 0), (0, 1), (0, 0)])
def test_sec700_enroll_refuses_without_isolation_and_no_site(monkeypatch, isolated, no_site):
    E = load_enroll()
    fake = types.SimpleNamespace(flags=types.SimpleNamespace(isolated=isolated, no_site=no_site),
                                 executable=sys.executable, platform=sys.platform)
    monkeypatch.setattr(E, "sys", fake)
    with pytest.raises(E.Refused, match=r"must run as /usr/bin/python3 -IS"):
        E._check_load_paths()


def test_sec700_enroll_flag_check_passes_with_both_flags(monkeypatch):
    """With isolation and no_site the flag check passes and the path checks run next."""
    E = load_enroll()
    fake = types.SimpleNamespace(flags=types.SimpleNamespace(isolated=1, no_site=1),
                                 executable=sys.executable, platform=sys.platform)
    monkeypatch.setattr(E, "sys", fake)
    seen = []

    def protected(info, path, **kwargs):
        seen.append(path)
        raise E.Refused("path check reached")

    monkeypatch.setattr(E, "_require_protected", protected)
    with pytest.raises(E.Refused, match="path check reached"):
        E._check_load_paths()
    assert seen


def _run_helper_main(*flags):
    return subprocess.run([sys.executable, *flags, str(MAINTENANCE), "prepublication", "/x", "1", "2"],
                          capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)


def test_sec700_maintenance_main_refuses_without_no_site():
    done = _run_helper_main("-I")
    assert done.returncode != 0
    assert "must run as /usr/bin/python3 -IS" in done.stderr, done.stderr


def test_sec700_maintenance_main_with_both_flags_passes_the_flag_check():
    done = _run_helper_main("-I", "-S")
    assert "must run as /usr/bin/python3 -IS" not in done.stderr, done.stderr


# --------------------------------------------------------------------------- item 24: JV-SEC-308


def test_sec308_readme_calls_the_injection_checks_detection_after_process_startup():
    readme = " ".join((ENROLL.parent / "README.md").read_text(encoding="utf-8").split())
    part = readme.split("JV-SEC-308 (COUNCIL-fix1215-w6a item 24)", 1)[1][:700]
    for name in ("jarvis-death-check", "jarvis-restart-block-check", "INJECTION_PREFIXES", "LD_*",
                 "PYTHON*", "MALLOC_*", "INJECTION_NAMES"):
        assert name in part, name
    assert "is DETECTION AFTER PROCESS STARTUP" in part
    assert "cannot prevent what startup already did" in part
    # the README names the same checks the two helpers carry (the interlock files are unchanged)
    for helper in ("jarvis-death-check", "jarvis-restart-block-check"):
        text = (ENROLL.parent / helper).read_text(encoding="utf-8")
        assert 'INJECTION_PREFIXES = ("LD_", "PYTHON", "MALLOC_")' in text, helper
