"""COUNCIL-fix1215-w6a K1 (owner Decision 68): hermetic regressions for jarvis-safety-enroll and
jarvis-safety-maintenance. The Linux-only legs are in tests/test_cp0708_enroll_w6a_linux.py."""

import json
import subprocess
import sys
import types

import pytest

from tests.test_cp0708_enroll import ENROLL, MAINTENANCE, Host, load_enroll


@pytest.fixture
def host(tmp_path, monkeypatch, capsys):
    instance = Host(tmp_path, monkeypatch, capsys)
    yield instance
    instance.close_leaks()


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


# --------------------------------------------------------------------------- item 9: JV-MNT-700


def _partial(err):
    lines = [ln for ln in err.splitlines() if ln.startswith("{") and '"jarvis-safety-enroll partial"' in ln]
    assert len(lines) == 1, err
    return json.loads(lines[0])


def test_mnt700_stop_after_active_emits_one_partial_evidence_record(host, monkeypatch):
    prep = host.prepared()
    real = host.E._verify_children

    def stop_after_active(ctx):
        raise host.E.Stop("post-commit live verification failed: injected")

    monkeypatch.setattr(host.E, "_verify_children", stop_after_active)
    code, out, err = host.commit(prep)
    assert code == 4 and out == "STOP: post-commit live verification failed: injected\n", out
    record = _partial(err)
    assert record["outcome"] == "STOP: post-commit live verification failed: injected"
    assert record["exit_code"] == 4 and record["command"] == "commit"
    assert record["entry_state"] == "S0"
    steps = [s["step"] for s in record["steps"]]
    assert steps[:4] == ["8 intent", "9 create db", "10 p1", "11 witness"] and "12 active" in steps
    assert "12 active" in record["children"]
    assert record["installation_id"] == prep["installation_id"]
    assert real is not None


def test_mnt700_refusal_before_context_creation_emits_a_partial_record(host, monkeypatch):
    def refuse():
        raise host.E.Refused("helper bytes differ from the reviewed SHA-256: injected")

    monkeypatch.setattr(host.E, "_load_helper", refuse)
    code, out, err = host.prepare()
    assert code == 1 and out == "REFUSED: helper bytes differ from the reviewed SHA-256: injected\n", out
    record = _partial(err)
    assert record["exit_code"] == 1 and record["command"] == "prepare"
    assert record["context"] is False and record["steps"] == [] and record["children"] == {}


def test_mnt700_unexpected_failure_keeps_its_stop_line_and_emits_a_partial_record(host, monkeypatch):
    def boom(ctx):
        raise KeyError("injected")

    monkeypatch.setattr(host.E, "cmd_prepare", boom)
    code, out, err = host.prepare()
    assert code == 4 and out == "STOP: unexpected failure: KeyError: 'injected'\n", out
    assert _partial(err)["context"] is True


def test_mnt700_usage_error_still_emits_a_partial_record(host):
    code, out, err = host.run("bogus")
    assert code == 2 and out.startswith("USAGE: "), out
    assert _partial(err)["exit_code"] == 2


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
