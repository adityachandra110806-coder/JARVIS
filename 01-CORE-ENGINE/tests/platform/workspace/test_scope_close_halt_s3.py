"""Council COUNCIL-m1-safety-r1 S3 (AMEND): the task-scope close is HALT-aware.

The mission engine's fail-closed HALT check is read before the diff capture, before the release
and at every scope-close git launch; each launched git is registered with the process registry
(daemon.procs) so the halt watcher can stop it. After a HALT the worktree is KEPT for the operator.
Real git, real worktrees; no daemon.
"""
import json
import os
import subprocess

import pytest

from jarvis_platform.daemon import procs
from jarvis_platform.workspace import isolation as iso
from tests._hermetic_git import hermetic_git_env


def git(cwd, *args):
    p = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True,
                       env=hermetic_git_env())
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("JARVIS_DATA", str(data))
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path / "jhome"))
    r = tmp_path / "user_repo"
    r.mkdir()
    monkeypatch.setenv("JARVIS_APPROVED_REPOS", str(r))
    git(r, "init", "-q", "-b", "master")
    git(r, "config", "user.email", "user@example.invalid")
    git(r, "config", "user.name", "user")
    (r / "a.txt").write_text("one\n")
    git(r, "add", "a.txt")
    git(r, "commit", "-q", "-m", "fixture")
    return r


@pytest.fixture
def launches(monkeypatch):
    """Records every process the isolation module starts, with the HALT flag at that moment."""
    state = {"halted": False, "seen": []}
    real_popen, real_run = subprocess.Popen, subprocess.run

    class SpyPopen(real_popen):
        def __init__(self, argv, *a, **k):
            state["seen"].append(("Popen", state["halted"]))
            super().__init__(argv, *a, **k)

    def spy_run(argv, *a, **k):
        state["seen"].append(("run", state["halted"]))
        return real_run(argv, *a, **k)
    monkeypatch.setattr(iso.subprocess, "Popen", SpyPopen)
    monkeypatch.setattr(iso.subprocess, "run", spy_run)
    return state


def record_of(ws):
    with open(os.path.join(os.path.dirname(ws.path), iso.PATCH_DIR, ws.task_id + ".json"),
              encoding="utf-8") as f:
        return json.load(f)


def test_halt_on_entry_starts_no_git_and_keeps_the_worktree(repo, launches):
    with iso.task_scope({"task": {"id": "h1", "repo": str(repo)}}, halted=lambda: launches["halted"]) as ws:
        (open(os.path.join(ws.path, "a.txt"), "a")).write("two\n")
        launches["halted"] = True                         # the operator trips HALT mid-task
    assert [s for s in launches["seen"] if s[1]] == []    # nothing started after the HALT
    rec = record_of(ws)
    assert rec["captured"] is False and rec["reason"] == "not captured: system halted"
    assert rec["released"] is False and rec["kept_for_operator"] is True
    assert "patch_path" not in rec
    assert os.path.isdir(ws.path)                         # kept for operator cleanup
    from jarvis_platform.evidence.store import isolation_diff
    d = isolation_diff(ws)
    assert d["captured"] is False and d["reason"] == "not captured: system halted"
    assert d["released"] is False


def test_unreadable_halt_check_is_a_halt(repo, launches):
    def broken():
        if launches.get("closing"):
            raise RuntimeError("kill switch unreadable")
        return False
    with iso.task_scope({"task": {"id": "h2", "repo": str(repo)}}, halted=broken) as ws:
        launches["closing"] = launches["halted"] = True
    rec = record_of(ws)
    assert rec["captured"] is False and rec["reason"] == "not captured: system halted"
    assert rec["released"] is False and os.path.isdir(ws.path)
    assert [s for s in launches["seen"] if s[1]] == []


def test_halt_between_capture_and_release_keeps_the_evidence_and_the_worktree(repo, launches, monkeypatch):
    real_capture = iso.capture_diff

    def capture_then_halt(ws):
        out = real_capture(ws)
        launches["halted"] = True                         # HALT lands right after the capture
        return out
    monkeypatch.setattr(iso, "capture_diff", capture_then_halt)
    with iso.task_scope({"task": {"id": "h3", "repo": str(repo)}}, halted=lambda: launches["halted"]) as ws:
        with open(os.path.join(ws.path, "a.txt"), "a") as f:
            f.write("two\n")
    assert [s for s in launches["seen"] if s[1]] == []    # no release git after the HALT
    rec = record_of(ws)
    assert rec["captured"] is True and "a.txt" in rec["stat"] and os.path.isfile(rec["patch_path"])
    assert rec["released"] is False and rec["release_skipped"].startswith("release skipped: system halted")
    assert rec["kept_for_operator"] is True and os.path.isdir(ws.path)
    from jarvis_platform.evidence.store import isolation_diff
    d = isolation_diff(ws)
    assert d["captured"] is True and d["released"] is False and "a.txt" in d["stat"]


def test_each_guarded_git_launch_checks_halt_first(repo, launches):
    with iso.task_scope({"task": {"id": "h4", "repo": str(repo)}}) as ws:
        token = iso._CLEANUP.set((lambda: True, ws.task_id))
        try:
            with pytest.raises(iso.ScopeHalted):
                iso._git(["status"], ws.path)
        finally:
            iso._CLEANUP.reset(token)
        n = len(launches["seen"])
        token = iso._CLEANUP.set((lambda: True, ws.task_id))
        try:
            with pytest.raises(iso.ScopeHalted):
                iso.release(ws)                           # the release's first git is refused
        finally:
            iso._CLEANUP.reset(token)
        assert len(launches["seen"]) == n and os.path.isdir(ws.path)


def _scope_registrations(repo, monkeypatch, task_id):
    seen = []
    real_register = procs.register

    def spy(task_id, **kw):
        seen.append((task_id, kw.get("pid")))
        return real_register(task_id, **kw)
    monkeypatch.setattr(procs, "register", spy)
    with iso.task_scope({"task": {"id": task_id, "repo": str(repo)}}, halted=lambda: False) as ws:
        with open(os.path.join(ws.path, "b.txt"), "w") as f:
            f.write("new\n")
    return seen, ws


def test_not_halted_close_registers_every_git_with_the_process_registry(repo, monkeypatch):
    seen, ws = _scope_registrations(repo, monkeypatch, "h5")
    rec = record_of(ws)
    assert rec["captured"] is True and rec["released"] is True and not os.path.exists(ws.path)
    close = [(t, p) for t, p in seen if t == "h5.scope-close"]
    assert close and all(isinstance(p, int) and p > 0 for _t, p in close)
    # JV-REL-205 (fix1215 W3 item 17): the git launches outside the close are registered too
    # (procs.run, current task); every launch is tracked
    assert all(isinstance(p, int) and p > 0 for _t, p in seen)
    assert len(seen) > len(close)
    assert "b.txt" in rec["stat"]


@pytest.mark.xfail(strict=True, reason=(
    "JV-REL-205: pins the old defect -- only the scope-close git was registered; every other "
    "isolation git ran untracked (HALT and kill_task could not reach it)"))
def test_only_scope_close_git_was_registered_legacy_pin(repo, monkeypatch):
    seen, _ws = _scope_registrations(repo, monkeypatch, "h6")
    assert all(t == "h6.scope-close" for t, _p in seen)


def test_a_git_registered_while_halted_is_killed_and_the_record_says_halted(repo, monkeypatch):
    """A HALT that arrives after the check but while git runs: the registry kills the tracked
    process (procs.register kills at once while the watcher mirror reads HALTED) and the close
    records the HALT instead of a plain failure."""
    flag = {"h": False}
    monkeypatch.setattr(procs, "_halted", type("E", (), {"is_set": lambda self: flag["h"]})())
    killed = []
    monkeypatch.setattr(procs, "kill_task", lambda tid: (killed.append(tid), 1)[1])
    real_capture = iso.capture_diff

    def capture_with_late_halt(ws):
        flag["h"] = True                                  # the watcher saw HALT ...
        return real_capture(ws)
    monkeypatch.setattr(iso, "capture_diff", capture_with_late_halt)
    def halted():                                         # ... the engine's check reads it only
        return flag["h"] and bool(killed)                 # after the first git was launched
    with iso.task_scope({"task": {"id": "h6", "repo": str(repo)}}, halted=halted) as ws:
        pass
    assert "h6.scope-close" in killed                                 # the in-flight git was killed by key
    rec = record_of(ws)
    assert rec["captured"] is False and rec["reason"] == "not captured: system halted"
    assert rec["released"] is False and os.path.isdir(ws.path)


def test_engine_passes_its_fail_closed_halt_check(monkeypatch):
    import inspect
    from jarvis_platform.mission import engine
    src = inspect.getsource(engine.MissionEngine._run_scoped)
    assert "task_scope(context, mid, halted=self._halted)" in src
