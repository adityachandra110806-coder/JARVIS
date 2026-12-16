"""fix1215 W6b round 3: workspace/isolation.py rows (COUNCIL-fix1215-w6b-RULING items 1, 34, 39).

Real git repositories in tmp_path; `_git` is wrapped by a spy that counts calls.
"""
from __future__ import annotations

import os
import subprocess

import pytest

from jarvis_platform.workspace import isolation as iso


def plain_git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True,
                          check=True).stdout


def make_repo(path):
    path.mkdir(parents=True)
    plain_git(path, "init", "-q")
    plain_git(path, "config", "user.email", "t@example.invalid")
    plain_git(path, "config", "user.name", "t")
    (path / "a.txt").write_text("hello\n")
    plain_git(path, "add", "-A")
    plain_git(path, "commit", "-q", "-m", "fixture")
    return path


@pytest.fixture
def env(tmp_path, monkeypatch):
    data, home = tmp_path / "data", tmp_path / "jhome"
    data.mkdir()
    home.mkdir()
    monkeypatch.setenv("JARVIS_DATA", str(data))
    monkeypatch.setenv("JARVIS_HOME", str(home))
    monkeypatch.setenv("JARVIS_APPROVED_REPOS", "")
    return tmp_path


@pytest.fixture
def git_spy(monkeypatch):
    calls = []
    real = iso._git

    def spy(args, cwd, **kw):
        calls.append((list(args), cwd))
        return real(args, cwd, **kw)

    monkeypatch.setattr(iso, "_git", spy)
    return calls


def approve(monkeypatch, path):
    monkeypatch.setenv("JARVIS_APPROVED_REPOS", str(path))


# ---------------------------------------------------------------- JV-SEC-105 (item 1)
def test_sec105_refused_repo_makes_zero_git_calls(env, git_spy):
    repo = make_repo(env / "user-repo")                     # NOT approved
    with pytest.raises(iso.IsolationError):
        with iso.task_scope({"task": {"repo": str(repo), "id": "t105"}}):
            pytest.fail("the block must not run")
    assert git_spy == []


def test_sec105_approved_repo_still_gets_a_worktree(env, git_spy, monkeypatch):
    repo = make_repo(env / "user-repo")
    approve(monkeypatch, repo)
    with iso.task_scope({"task": {"repo": str(repo), "id": "t105ok"}}) as ws:
        assert ws is not None and os.path.isfile(os.path.join(ws.path, "a.txt"))
    assert git_spy                                         # git ran only after approval
