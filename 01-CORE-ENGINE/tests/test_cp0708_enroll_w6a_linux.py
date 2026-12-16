"""COUNCIL-fix1215-w6a K1, Linux legs (FIXED-UNVERIFIED-ON-LINUX until run on the Ubuntu host).

Any uid; no root. The hermetic legs are in tests/test_cp0708_enroll_w6a.py."""

import json
import subprocess
import sys

import pytest

if sys.platform != "linux":
    pytest.skip("Linux-only W6a K1 tests (lead's Ubuntu run)", allow_module_level=True)

from tests.test_cp0708_enroll import ENGINE, ENROLL, MAINTENANCE  # noqa: E402

# --------------------------------------------------------------------------- item 7: JV-SEC-700

LOAD_PROBE = r"""
import json, sys, types
from pathlib import Path
engine, enroll = sys.argv[1], sys.argv[2]
sys.path.insert(0, engine)          # -I -S: neither the script dir nor site-packages is on sys.path
E = types.ModuleType("enroll_under_test")
E.__file__ = enroll
exec(compile(open(enroll, "rb").read(), enroll, "exec"), E.__dict__)
# The checkout is not root-owned: only the custody checks are stubbed; the flag check, the
# script-path check, the no-follow read and the reviewed-hash comparison are the real ones.
E._require_protected = lambda *a, **k: None
E._cp0708 = lambda: Path(enroll).parent
E._check_load_paths()
raw = E._read_helper(E._cp0708() / E.HELPER_NAME)
ok = E._sha256(raw) == E.HELPER_SHA256
ns = {"__name__": "_cp0708_helper_under_test", "__file__": str(E._cp0708() / E.HELPER_NAME)}
exec(compile(raw, ns["__file__"], "exec"), ns)
print(json.dumps({"hash_ok": ok, "isolated": sys.flags.isolated, "no_site": sys.flags.no_site,
                  "loaded": callable(ns.get("assert_flag")) and callable(ns.get("record_intent"))}))
"""


def test_sec700_reviewed_helper_loads_under_isolated_no_site_python():
    done = subprocess.run([sys.executable, "-I", "-S", "-c", LOAD_PROBE, str(ENGINE), str(ENROLL)],
                          capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout.strip().splitlines()[-1])
    assert result == {"hash_ok": True, "isolated": 1, "no_site": 1, "loaded": True}, result


def test_sec700_enroll_refuses_under_isolated_python_with_site():
    done = subprocess.run([sys.executable, "-I", "-c", LOAD_PROBE, str(ENGINE), str(ENROLL)],
                          capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    assert done.returncode != 0
    assert "must run as /usr/bin/python3 -IS" in done.stderr, done.stderr


def test_sec700_maintenance_shebang_runs_under_both_flags():
    assert MAINTENANCE.read_bytes().startswith(b"#!/usr/bin/python3 -IS\n")


# --------------------------------------------------------------------------- item 8: JV-REL-700
# The parent's deadline logic runs for real (real fork, pipe, waitpid, SIGKILL). Only the child
# body is replaced (the privilege drop needs root); SIGALRM bounds the test so the unfixed code
# (which blocks forever) fails instead of hanging.

import os  # noqa: E402
import signal  # noqa: E402
import time  # noqa: E402
import types  # noqa: E402

from tests.test_cp0708_enroll import load_enroll  # noqa: E402

DEADLINE = 2.0


class _Hung(Exception):
    pass


def _bounded(seconds):
    def alarm(signum, frame):
        raise _Hung(f"no result within {seconds} s (the parent blocks)")
    signal.signal(signal.SIGALRM, alarm)
    signal.alarm(int(seconds))


def _enroll_with_child(monkeypatch, child_body, detect=None):
    E = load_enroll()
    monkeypatch.setattr(E, "CHILD_DEADLINE_SECONDS", DEADLINE, raising=False)
    pids = []

    def child_main(ctx, role, ids, fn, write_fd):
        pids.append(os.getpid())
        try:
            child_body(write_fd)
        finally:
            os._exit(0)

    monkeypatch.setattr(E, "_child_main", child_main)
    calls = []

    def fake_detect(ctx):
        calls.append(1)
        if detect is None:
            raise RuntimeError("state detection failed")
        return detect

    monkeypatch.setattr(E, "_detect", fake_detect)
    ctx = types.SimpleNamespace(accounts={"daemon_uid": os.getuid(), "store_gid": os.getgid(),
                                          "reader_uid": os.getuid(), "reader_gid": os.getgid(),
                                          "stateread_gid": os.getgid()}, current=None)
    return E, ctx, calls


def _assert_reaped():
    try:
        pid, _ = os.waitpid(-1, os.WNOHANG)
    except ChildProcessError:
        return
    assert pid == 0, "a child was left unreaped"


def test_rel700_stalled_child_gives_stop_within_the_deadline(monkeypatch):
    E, ctx, calls = _enroll_with_child(monkeypatch, lambda fd: time.sleep(60))
    _bounded(DEADLINE + 8)
    start = time.monotonic()
    try:
        with pytest.raises(E.Stop) as caught:
            E._as_daemon(ctx, "daemon", lambda stage: {}, "stall probe")
    finally:
        signal.alarm(0)
    assert time.monotonic() - start < DEADLINE + 5
    assert "stall probe" in str(caught.value) and "deadline" in str(caught.value)
    assert calls == [1]                     # the state was rechecked; its failure is still STOP
    assert not E._CHILDREN
    _assert_reaped()


def test_rel700_child_that_closes_the_pipe_and_stays_alive_gives_stop(monkeypatch):
    def body(fd):
        os.close(fd)
        time.sleep(60)

    E, ctx, calls = _enroll_with_child(monkeypatch, body, detect=("S2", "empty DB"))
    _bounded(DEADLINE + 8)
    start = time.monotonic()
    try:
        with pytest.raises(E.Stop) as caught:
            E._as_daemon(ctx, "daemon", lambda stage: {}, "silent probe")
    finally:
        signal.alarm(0)
    assert time.monotonic() - start < DEADLINE + 5
    assert "state after the timeout: S2" in str(caught.value)
    assert calls == [1] and not E._CHILDREN
    _assert_reaped()


def test_rel700_normal_child_result_is_returned(monkeypatch):
    def body(fd):
        os.write(fd, b'{"ok":true,"result":{"ran":true}}\n')

    E, ctx, calls = _enroll_with_child(monkeypatch, body)
    _bounded(DEADLINE + 8)
    try:
        assert E._as_daemon(ctx, "daemon", lambda stage: {}, "normal probe") == {"ran": True}
    finally:
        signal.alarm(0)
    assert calls == [] and not E._CHILDREN
    _assert_reaped()
