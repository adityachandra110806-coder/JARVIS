"""RLIMIT_NPROC on Linux counts every task of the real uid (2026-12-11 Linux full-suite finding:
4 containment tests failed with "can't start new thread" / fork EAGAIN once the test process
already ran more threads than max_processes). posix_nproc_limit adds max_processes on top of
the uid's current task count, and falls back to the strict bare value when it cannot count."""
from __future__ import annotations

import os
import sys

import pytest

from jarvis_platform.tools import containment as cm


def _fake_proc(root, rows):
    for pid, uid, threads in rows:
        d = root / str(pid)
        d.mkdir()
        (d / "status").write_text(
            f"Name:\tx\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\nThreads:\t{threads}\n", encoding="ascii")
    (root / "self").mkdir()          # non-numeric entries are ignored
    (root / "meminfo").write_text("x", encoding="ascii")


def test_counts_only_the_real_uid(tmp_path):
    _fake_proc(tmp_path, [(1, 0, 3), (10, 1000, 5), (11, 1000, 7), (12, 1001, 50)])
    assert cm._uid_task_count(1000, str(tmp_path)) == 12
    assert cm._uid_task_count(0, str(tmp_path)) == 3
    assert cm._uid_task_count(4242, str(tmp_path)) == 0


def test_unreadable_status_is_skipped(tmp_path):
    _fake_proc(tmp_path, [(10, 1000, 5)])
    bad = tmp_path / "11"
    bad.mkdir()
    (bad / "status").write_text("garbage\nUid:\tnot-a-number\n", encoding="ascii")
    (tmp_path / "12").mkdir()        # exited between listdir and open: no status file
    assert cm._uid_task_count(1000, str(tmp_path)) == 5


def test_missing_proc_returns_none(tmp_path):
    assert cm._uid_task_count(1000, str(tmp_path / "absent")) is None


def test_limit_is_current_plus_budget_on_linux(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os, "getuid", lambda: 1000, raising=False)
    _fake_proc(tmp_path, [(10, 1000, 40), (11, 0, 99)])
    assert cm.posix_nproc_limit(8, str(tmp_path)) == 48


def test_limit_falls_back_to_strict_value_when_uncountable(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os, "getuid", lambda: 1000, raising=False)
    assert cm.posix_nproc_limit(8, str(tmp_path / "absent")) == 8


def test_limit_is_bare_value_off_linux(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    assert cm.posix_nproc_limit(8, str(tmp_path)) == 8


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="real /proc: Linux only")
def test_real_proc_counts_this_process():
    # Each assertion uses ONE snapshot (Council COUNCIL-nproc-linux-r1 condition 2): no ordering
    # assumption between two live counts.
    n = cm._uid_task_count(os.getuid())
    assert n is not None and n >= 1          # at least this test's own thread
    assert cm.posix_nproc_limit(8) >= 1 + 8  # this process is always counted


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="RLIMIT_NPROC per-uid semantics: Linux only")
@pytest.mark.skipif(hasattr(os, "getuid") and os.getuid() == 0, reason="real uid 0 is exempt from RLIMIT_NPROC")
def test_contained_child_can_thread_and_fork_under_same_uid_task_pressure(tmp_path):
    """Regression for the 2026-12-11 Linux failures, through the normal spawn path: with more
    same-uid tasks alive than max_processes, a contained child must still start a thread and a
    subprocess (the bare-value ceiling made both fail with EAGAIN)."""
    import threading
    stop = threading.Event()
    pressure = [threading.Thread(target=stop.wait, daemon=True) for _ in range(40)]
    for t in pressure:
        t.start()
    try:
        src = ("import subprocess, sys, threading\n"
               "t = threading.Thread(target=lambda: None); t.start(); t.join()\n"
               "r = subprocess.run([sys.executable, '-c', 'pass'])\n"
               "print('OK', r.returncode)\n")
        r = cm.run([sys.executable, "-I", "-c", src], cwd=str(tmp_path), timeout=20, env=None,
                   limits=cm.Limits(), output_cap=4000)
    finally:
        stop.set()
        for t in pressure:
            t.join()
    assert r["ok"] and "OK 0" in r["stdout"], r
