"""E-T5 (CONTRACT-B6-R1 WP-E): deploy/state/jarvis-state-tripwire parser and one-way HALT.

Journal lines are fed from files (``--journal-input``); every path is under tmp. Runs on Windows
and Linux (W). Real AppArmor denials are clone A step A23 (UNVERIFIED until then).
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests import _dry_run_guard as guard

ENGINE = Path(__file__).resolve().parents[1]
SCRIPT = ENGINE / "deploy" / "state" / "jarvis-state-tripwire"


def _load():
    loader = importlib.machinery.SourceFileLoader("jarvis_state_tripwire", str(SCRIPT))
    spec = importlib.util.spec_from_loader("jarvis_state_tripwire", loader)
    mod = importlib.util.module_from_spec(spec)
    saved, sys.dont_write_bytecode = sys.dont_write_bytecode, True   # no __pycache__ in deploy/state
    try:
        loader.exec_module(mod)
    finally:
        sys.dont_write_bytecode = saved
    return mod


tw = _load()


# JV-SEC-1207 (COUNCIL-fix1215-w6c item 10): --dry-run and the path options are no longer the only
# barrier. A root run is skipped unless opted in; the script's `os` and `subprocess` are replaced
# by guards that refuse a write outside the test's own directory and refuse to start a program.
class MutationOutsideTestDirectory(AssertionError):
    pass


class _GuardedOs:
    _WRITE = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND

    def __init__(self, base):
        self._base = os.path.realpath(str(base))

    def __getattr__(self, name):
        return getattr(os, name)

    def _require_inside(self, path, what):
        real = os.path.realpath(os.fspath(path))
        try:
            inside = os.path.commonpath([self._base, real]) == self._base
        except ValueError:
            inside = False
        if not inside:
            raise MutationOutsideTestDirectory(f"{what} outside the test directory: {path}")

    def open(self, path, flags, *args, **kwargs):
        if flags & self._WRITE:
            self._require_inside(path, "write")
        return os.open(path, flags, *args, **kwargs)

    def replace(self, src, dst, *args, **kwargs):
        self._require_inside(src, "replace")
        self._require_inside(dst, "replace")
        return os.replace(src, dst, *args, **kwargs)


class _GuardedSubprocess:
    def __getattr__(self, name):
        return getattr(subprocess, name)

    def run(self, cmd, *args, **kwargs):
        raise MutationOutsideTestDirectory(f"the tripwire tried to start a program: {cmd!r}")

    Popen = run


def _skip_root_unless_opted_in():
    refusal = guard.root_run_refusal()
    if refusal:
        pytest.skip(refusal)


@pytest.fixture(autouse=True)
def _sec1207_guard(tmp_path, monkeypatch):
    _skip_root_unless_opted_in()
    monkeypatch.setattr(tw, "os", _GuardedOs(tmp_path))
    monkeypatch.setattr(tw, "subprocess", _GuardedSubprocess())

P = 'apparmor="DENIED" profile="jarvis-state" pid=99 comm="python3"'
SECURITY = {
    "exec": f'audit: type=1400 {P} operation="exec" class="file" name="/bin/true" requested_mask="x" denied_mask="x"',
    "mmap_x": f'audit: type=1400 {P} operation="file_mmap" class="file" name="/tmp/x.so" requested_mask="m" denied_mask="m"',
    "signal": f'audit: type=1400 {P} operation="signal" class="signal" signal=term peer="unconfined" requested_mask="send" denied_mask="send"',
    "ptrace": f'audit: type=1400 {P} operation="ptrace" class="ptrace" peer="unconfined" requested_mask="read" denied_mask="read"',
    "network": f'audit: type=1400 {P} operation="create" class="net" family="inet" sock_type="stream" protocol=6',
    "unix": f'audit: type=1400 {P} operation="connect" class="unix" family="unix" sock_type="stream" addr=none peer_addr="@/x"',
    "write": f'audit: type=1400 {P} operation="open" class="file" name="/etc/passwd" requested_mask="w" denied_mask="w"',
    "child_profile": 'audit: apparmor="DENIED" profile="jarvis-state//null-1" operation="exec" class="file" name="/bin/sh" denied_mask="x"',
}
LOSS = ["audit: audit_lost=3 audit_rate_limit=0 audit_backlog_limit=64",
        "audit: rate limit exceeded", "audit: backlog limit exceeded",
        "audit: kauditd hold queue overflow", "audit_printk_skb: 12 callbacks suppressed"]
ALLOWED = [f'audit: {P} operation="getattr" class="file" info="Failed name lookup - disconnected path" name="dev/null" requested_mask="r" denied_mask="r"',
           f'audit: {P} operation="getattr" class="file" info="Failed name lookup - disconnected path" name="socket:[1234]" requested_mask="r" denied_mask="r"',
           f'audit: {P} operation="getattr" class="file" info="Failed name lookup - disconnected path" name="pipe:[77]" requested_mask="r" denied_mask="r"']
IRRELEVANT = ['audit: apparmor="DENIED" profile="snap.foo" operation="exec" name="/bin/true" denied_mask="x"',
              'audit: apparmor="ALLOWED" profile="jarvis-state" operation="exec" name="/bin/true"',
              "usb 1-1: new high-speed USB device"]


@pytest.fixture
def env(tmp_path):
    aa = tmp_path / "aa"
    aa.write_text("Y\n", encoding="ascii")
    etc = tmp_path / "etc-jarvis"
    etc.mkdir()
    state = tmp_path / "var-lib-tripwire"
    state.mkdir()
    return {"tmp": tmp_path, "aa": aa, "halt": etc / "HALT", "cursor": state / "cursor"}


def _journal(env, messages, name="j.json"):
    path = env["tmp"] / name
    path.write_text("".join(json.dumps({"MESSAGE": m, "__CURSOR": f"s=x;i={i}"}) + "\n"
                            for i, m in enumerate(messages)), encoding="utf-8")
    return path


def _run(env, journal, *extra):
    return tw.main(["--halt-file", str(env["halt"]), "--cursor", str(env["cursor"]),
                    "--apparmor-enabled-file", str(env["aa"]), "--journal-input", str(journal), *extra])


@pytest.mark.parametrize("name", sorted(SECURITY))
def test_each_security_denial_class_alerts_and_creates_halt(env, name, capsys):
    assert _run(env, _journal(env, [SECURITY[name]])) == 1
    out = capsys.readouterr().out
    assert "JARVIS-TRIPWIRE-ALERT" in out
    assert env["halt"].is_file() and env["halt"].read_bytes() == b""
    assert env["cursor"].read_text(encoding="ascii").strip() == "s=x;i=0"


@pytest.mark.parametrize("line", LOSS)
def test_audit_loss_notice_alerts(env, line):
    assert _run(env, _journal(env, [line])) == 1
    assert env["halt"].exists()


@pytest.mark.parametrize("line", ALLOWED + IRRELEVANT)
def test_allowlisted_and_irrelevant_lines_do_not_alert(env, line, capsys):
    assert _run(env, _journal(env, [line])) == 0
    assert "JARVIS-TRIPWIRE-ALERT" not in capsys.readouterr().out
    assert not env["halt"].exists()


def test_plain_read_denial_is_a_note_not_a_halt(env, capsys):
    line = f'audit: {P} operation="open" class="file" name="/etc/shadow" requested_mask="r" denied_mask="r"'
    assert _run(env, _journal(env, [line])) == 0
    assert "JARVIS-TRIPWIRE-NOTE" in capsys.readouterr().out
    assert not env["halt"].exists()


def test_existing_halt_is_untouched(env, capsys):
    env["halt"].write_bytes(b"keep\n")
    assert _run(env, _journal(env, [SECURITY["exec"]])) == 1
    assert env["halt"].read_bytes() == b"keep\n"
    assert "present (untouched)" in capsys.readouterr().out


def test_apparmor_absent_is_not_applicable_never_pass(env, capsys):
    env["aa"].write_text("N\n", encoding="ascii")
    assert _run(env, _journal(env, [SECURITY["exec"]])) == 0
    out = capsys.readouterr().out
    assert out.strip() == "tripwire: NOT APPLICABLE (AppArmor absent)"
    assert "PASS" not in out and not env["halt"].exists()
    env["aa"].unlink()
    assert _run(env, _journal(env, [SECURITY["exec"]])) == 0


def test_dry_run_writes_nothing(env, capsys):
    assert _run(env, _journal(env, [SECURITY["exec"]]), "--dry-run") == 1
    assert f"would create {env['halt']}" in capsys.readouterr().out
    assert not env["halt"].exists() and not env["cursor"].exists()
    assert _run(env, _journal(env, [ALLOWED[0]]), "--dry-run") == 0
    assert not env["cursor"].exists()


def test_dry_run_assume_halt_absent(env, capsys):
    env["halt"].write_bytes(b"")
    assert _run(env, _journal(env, [SECURITY["ptrace"]]), "--dry-run", "--assume-halt-absent") == 1
    assert f"would create {env['halt']}" in capsys.readouterr().out
    assert env["halt"].read_bytes() == b""


def test_assume_halt_absent_without_dry_run_exits_2(env):
    assert _run(env, _journal(env, [SECURITY["exec"]]), "--assume-halt-absent") == 2
    assert not env["halt"].exists() and not env["cursor"].exists()


def test_unparsable_journal_line_fails_closed(env):
    path = env["tmp"] / "bad.json"
    path.write_text("{not json\n", encoding="utf-8")
    assert _run(env, path) == 1
    assert env["halt"].exists()


def test_unreadable_journal_fails_closed(env):
    assert _run(env, env["tmp"] / "missing.json") == 1
    assert env["halt"].exists()


def test_cursor_advances_and_since_boot_ignores_it(env):
    assert _run(env, _journal(env, IRRELEVANT)) == 0
    assert env["cursor"].read_text(encoding="ascii").strip() == f"s=x;i={len(IRRELEVANT) - 1}"
    env["cursor"].write_text("s=keep\n", encoding="ascii")
    assert _run(env, _journal(env, IRRELEVANT), "--since-boot") == 0
    assert env["cursor"].read_text(encoding="ascii").strip() == "s=keep"


def test_script_is_one_way_and_paths_are_parameters():
    text = SCRIPT.read_text(encoding="utf-8")
    assert text.splitlines()[0] == "#!/usr/bin/python3 -I"
    code = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
    for forbidden in ("os.remove", "os.unlink", "rmtree", "shell=True"):
        assert forbidden not in code, forbidden
    for opt in ("--halt-file", "--cursor", "--apparmor-enabled-file", "--journal-input"):
        assert opt in text
    assert b"\r" not in SCRIPT.read_bytes()


# --- REVIEW-E M-1 / M-2 / L-2 -----------------------------------------------------------------
def test_m1_journal_command_reads_kernel_and_audit_transports_without_k():
    with_cursor = tw.journal_command("s=abc")
    assert "-k" not in with_cursor and "-b" not in with_cursor
    assert with_cursor[-2:] == ["--after-cursor", "s=abc"]
    assert ["_TRANSPORT=kernel", "+", "_TRANSPORT=audit"] == with_cursor[5:8]
    fresh = tw.journal_command(None)
    assert "-k" not in fresh and fresh[-1] == "-b"


def test_m1_audit_transport_record_alerts(env):
    avc = ('AVC apparmor="DENIED" operation="exec" class="file" profile="jarvis-state" name="/bin/true" '
           'pid=12 comm="python3" requested_mask="x" denied_mask="x" fsuid=999 ouid=0')
    assert _run(env, _journal(env, [avc])) == 1
    assert env["halt"].exists()


def test_m2_cursor_not_advanced_when_halt_cannot_be_created(env, capsys):
    env["halt"] = env["tmp"] / "missing-dir" / "HALT"          # parent absent: creation fails
    env["cursor"].write_text("s=old\n", encoding="ascii")
    journal = _journal(env, [SECURITY["exec"]])
    assert _run(env, journal) == 1
    assert "COULD NOT CREATE" in capsys.readouterr().out
    assert env["cursor"].read_text(encoding="ascii").strip() == "s=old"
    assert _run(env, journal) == 1                             # alerts again on the next run
    assert "JARVIS-TRIPWIRE-ALERT" in capsys.readouterr().out


def test_l2_unreadable_apparmor_flag_alerts_not_not_applicable(env, capsys):
    env["aa"].unlink()
    env["aa"].mkdir()                                          # reading a directory fails (not FileNotFound)
    assert _run(env, _journal(env, [ALLOWED[0]])) == 1
    out = capsys.readouterr().out
    assert "NOT APPLICABLE" not in out and "apparmor state unreadable" in out
    assert env["halt"].exists()

# --- JV-SEC-1207 ---------------------------------------------------------------------------------
def test_sec1207_root_run_is_skipped_unless_opted_in(env, monkeypatch, capsys):
    monkeypatch.setattr(guard, "effective_uid", lambda: 0)
    monkeypatch.delenv(guard.OPT_IN, raising=False)
    with pytest.raises(pytest.skip.Exception) as exc:
        _skip_root_unless_opted_in()
    assert "JV-SEC-1207" in str(exc.value)
    # Opted in: the dry run goes ahead, against the guards and the test's own paths only.
    monkeypatch.setenv(guard.OPT_IN, "1")
    _skip_root_unless_opted_in()
    assert _run(env, _journal(env, [SECURITY["exec"]]), "--dry-run") == 1
    assert f"would create {env['halt']}" in capsys.readouterr().out
    assert not env["halt"].exists() and not env["cursor"].exists()


def test_sec1207_guard_refuses_a_write_outside_the_test_directory(env, tmp_path_factory):
    outside = tmp_path_factory.mktemp("sec1207-outside")
    env["halt"] = outside / "HALT"
    with pytest.raises(MutationOutsideTestDirectory):
        _run(env, _journal(env, [SECURITY["exec"]]))
    assert list(outside.iterdir()) == []
    env["halt"] = env["tmp"] / "etc-jarvis" / "HALT"
    env["cursor"] = outside / "cursor"
    with pytest.raises(MutationOutsideTestDirectory):
        _run(env, _journal(env, [ALLOWED[0]]))
    assert list(outside.iterdir()) == []


def test_sec1207_guard_refuses_to_start_the_journal_program(env):
    # Without --journal-input the script would run journalctl. The guard stops it first.
    with pytest.raises(MutationOutsideTestDirectory, match="tried to start a program"):
        tw.main(["--halt-file", str(env["halt"]), "--cursor", str(env["cursor"]),
                 "--apparmor-enabled-file", str(env["aa"])])
    assert not env["halt"].exists() and not env["cursor"].exists()
