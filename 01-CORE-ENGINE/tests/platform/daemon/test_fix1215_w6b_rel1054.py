"""fix1215 W6b round 3: JV-REL-1054 (COUNCIL-fix1215-w6b-RULING item 36).

Ledger write and read failures are real filesystem failures (a directory where a file is
expected). The POSIX hold-before-payload tests run only on POSIX (FIXED-UNVERIFIED-ON-LINUX
until the Ubuntu leg)."""
from __future__ import annotations

import json
import os
import sys

import pytest

from jarvis_platform.daemon import procs
from jarvis_platform.tools import containment as cm


@pytest.fixture
def ledger(monkeypatch):
    monkeypatch.setattr(procs, "_ledger_path", None)
    monkeypatch.setattr(procs, "_ledger_lines", 0)
    yield
    procs.configure_ledger(None)


def test_rel1054_a_ledger_entry_that_cannot_be_written_refuses_the_child(tmp_path, ledger):
    procs.configure_ledger(str(tmp_path / "missing-dir" / "procs.ledger"))   # parent absent
    with pytest.raises(procs.ProcessTrackingUnavailable):
        procs._ledger_add("t1", 4242, 4242, "tok")


def test_rel1054_an_unreadable_ledger_makes_the_reap_unverified(tmp_path, ledger):
    bad = tmp_path / "procs.ledger"
    bad.mkdir()                                      # a directory: open() fails
    procs.configure_ledger(str(bad))
    with pytest.raises(OSError):
        procs.reap_leftovers()


def test_rel1054_entries_that_survive_the_reap_are_kept(tmp_path, ledger, monkeypatch):
    path = tmp_path / "procs.ledger"
    entry = {"task": "t1", "pid": 999_999, "pgid": 999_999, "token": "tok"}
    path.write_text(json.dumps(entry) + "\n", encoding="utf-8")
    procs.configure_ledger(str(path))
    monkeypatch.setattr(procs, "_ledger_live", lambda e: True)        # it never dies
    monkeypatch.setattr(procs, "_kill_posix", lambda tasks, grace: 1)
    monkeypatch.setattr(os, "killpg", lambda pgid, sig: None, raising=False)   # group still there
    with pytest.raises(procs.ProcessTrackingUnavailable, match="survived"):
        procs.reap_leftovers()
    assert [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] == [entry]


def test_rel1054_a_resolved_reap_empties_the_ledger(tmp_path, ledger, monkeypatch):
    path = tmp_path / "procs.ledger"
    path.write_text(json.dumps({"task": "t", "pid": 999_998, "pgid": 999_998, "token": "x"})
                    + "\n", encoding="utf-8")
    procs.configure_ledger(str(path))
    state = {"killed": False}
    monkeypatch.setattr(procs, "_ledger_live", lambda e: not state["killed"])
    monkeypatch.setattr(procs, "_kill_posix", lambda tasks, grace: state.update(killed=True) or 1)
    assert procs.reap_leftovers() == 1
    assert path.read_text(encoding="utf-8") == ""


def test_rel1054_daemon_start_is_refused_when_the_reap_cannot_be_verified(monkeypatch):
    from jarvis_platform.daemon import daemon as dmod

    def boom():
        raise OSError("ledger unreadable")

    monkeypatch.setattr(procs, "reap_leftovers", boom)
    audits = []
    fake = type("D", (), {"_audit": lambda self, *a: audits.append(a) or True})()
    with pytest.raises(dmod.DaemonRefused, match="reap could not be verified"):
        dmod.JarvisDaemon._reap_leftovers(fake)
    assert audits and audits[0][0] == "reap_failed" and audits[0][1] == "deny"


posix_only = pytest.mark.skipif(os.name != "posix", reason="POSIX hold-before-payload gate "
                                "(FIXED-UNVERIFIED-ON-LINUX until the Ubuntu leg)")


@posix_only
def test_rel1054_registration_failure_means_zero_payload_execution(tmp_path, monkeypatch):
    marker = tmp_path / "payload-ran"
    monkeypatch.setattr(cm, "_track", lambda pid: False)
    with pytest.raises(cm.ContainmentUnavailable):
        cm.spawn([sys.executable, "-c", f"open({str(marker)!r}, 'w').close()"], None)
    import time
    time.sleep(0.5)
    assert not marker.exists()


@posix_only
def test_rel1054_registered_child_runs_its_payload(tmp_path, monkeypatch):
    marker = tmp_path / "payload-ran"
    monkeypatch.setattr(cm, "_track", lambda pid: True)
    p, _job = cm.spawn([sys.executable, "-c", f"open({str(marker)!r}, 'w').close()"], None)
    assert p.wait(timeout=30) == 0 and marker.exists()


@posix_only
def test_rel1054_missing_program_still_raises_file_not_found(monkeypatch):
    monkeypatch.setattr(cm, "_track", lambda pid: True)
    with pytest.raises(FileNotFoundError):
        cm.spawn(["jarvis-no-such-program-w6b"], None)
