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


# ---------------------------------------------------------------- JV-SEC-1060 (item 39)
def _symlink_or_skip(target, link, is_dir=False):
    try:
        os.symlink(target, link, target_is_directory=is_dir)
    except (OSError, NotImplementedError):
        pytest.skip("cannot create a symlink on this host (no privilege)")


def test_sec1060_absolute_in_repo_symlink_is_refused_in_copy_mode(env, monkeypatch):
    src = env / "plain"
    src.mkdir()
    (src / "real.txt").write_text("x")
    _symlink_or_skip(str(src / "real.txt"), str(src / "abs-link"))
    approve(monkeypatch, src)
    with pytest.raises(iso.IsolationError, match="absolute link"):
        iso.prepare_task_worktree(str(src), "t1060a", str(env / "wt"))
    assert not (env / "wt" / "t1060a").exists()


def test_sec1060_relative_symlink_is_copied_and_resolves_inside_the_copy(env, monkeypatch):
    src = env / "plain"
    src.mkdir()
    (src / "real.txt").write_text("x")
    _symlink_or_skip("real.txt", str(src / "rel-link"))
    approve(monkeypatch, src)
    ws = iso.prepare_task_worktree(str(src), "t1060r", str(env / "wt"))
    link = os.path.join(ws.path, "rel-link")
    assert os.path.islink(link)
    assert os.path.realpath(link) == os.path.realpath(os.path.join(ws.path, "real.txt"))


@pytest.mark.skipif(os.name != "nt", reason="junctions are Windows reparse points")
def test_sec1060_junction_back_into_the_repo_is_refused(env, monkeypatch):
    import _winapi
    src = env / "plain"
    (src / "sub").mkdir(parents=True)
    (src / "sub" / "f.txt").write_text("x")
    _winapi.CreateJunction(str(src / "sub"), str(src / "jn"))
    approve(monkeypatch, src)
    with pytest.raises(iso.IsolationError, match="absolute link or reparse"):
        iso.prepare_task_worktree(str(src), "t1060j", str(env / "wt"))
    assert not (env / "wt" / "t1060j").exists()


@pytest.mark.parametrize("target,absolute", [
    ("/etc/passwd", True), ("\\Users\\x", True), ("C:\\repo\\f", True), ("C:f", True),
    ("\\\\server\\share\\f", True), ("\\\\?\\C:\\repo\\f", True),
    ("real.txt", False), ("sub/f.txt", False), ("..\\plain\\f", False),
])
def test_sec1060_symlink_target_forms(monkeypatch, target, absolute):
    import stat as st_mod

    class _St:
        st_mode = st_mod.S_IFLNK | 0o777
        st_file_attributes = 0x400

    monkeypatch.setattr(iso.os, "lstat", lambda p: _St())
    monkeypatch.setattr(iso.os.path, "isjunction", lambda p: False)
    monkeypatch.setattr(iso.os, "readlink", lambda p: target)
    assert iso._absolute_link("x") is absolute


def test_sec1060_plain_directory_without_links_is_still_copied(env, monkeypatch):
    src = env / "plain"
    src.mkdir()
    (src / "real.txt").write_text("x")
    approve(monkeypatch, src)
    ws = iso.prepare_task_worktree(str(src), "t1060p", str(env / "wt"))
    assert (open(os.path.join(ws.path, "real.txt")).read()) == "x"


# ---------------------------------------------------------------- JV-ARCH-615 (item 34)
def _scope_record(env, monkeypatch, tid, during=None, halted=None):
    repo = make_repo(env / ("repo-" + tid))
    approve(monkeypatch, repo)
    with iso.task_scope({"task": {"repo": str(repo), "id": tid}}, halted=halted) as ws:
        if during:
            during(repo)
    return iso.last_result(tid), ws


def test_arch615_matching_pair_is_recorded_and_reaches_the_evidence(env, monkeypatch):
    from jarvis_platform.evidence import store
    rec, ws = _scope_record(env, monkeypatch, "t615m")
    fp = rec["fingerprint"]
    assert fp["match"] is True and fp["verified"] is True
    assert fp["before"]["digest"] == fp["after"]["digest"] and len(fp["before"]["digest"]) == 64
    assert store.isolation_diff(ws)["fingerprint"] == fp


def test_arch615_a_change_to_the_user_repo_is_a_mismatch(env, monkeypatch):
    rec, _ = _scope_record(env, monkeypatch, "t615x",
                           during=lambda repo: (repo / "a.txt").write_text("changed\n"))
    fp = rec["fingerprint"]
    assert fp["match"] is False and fp["verified"] is False


def test_arch615_an_unavailable_capture_is_marked(env, monkeypatch):
    real, calls = iso.original_fingerprint, []

    def second_fails(path):
        calls.append(path)
        if len(calls) > 1:
            raise OSError("disk gone")
        return real(path)

    monkeypatch.setattr(iso, "original_fingerprint", second_fails)
    rec, _ = _scope_record(env, monkeypatch, "t615u")
    fp = rec["fingerprint"]
    assert fp["after"]["status"] == "unavailable" and fp["after"]["digest"] is None
    assert fp["match"] is None and fp["verified"] is False


def test_arch615_an_incomplete_capture_is_not_verified(env, monkeypatch):
    real = iso.original_fingerprint

    def bounded(path):
        fp = dict(real(path))
        fp["not_fully_hashed"] = True
        return fp

    monkeypatch.setattr(iso, "original_fingerprint", bounded)
    rec, _ = _scope_record(env, monkeypatch, "t615i")
    fp = rec["fingerprint"]
    assert fp["match"] is True and fp["verified"] is False
    assert fp["before"]["status"] == fp["after"]["status"] == "incomplete"


def test_arch615_halt_during_cleanup_skips_the_after_capture(env, monkeypatch):
    rec, _ = _scope_record(env, monkeypatch, "t615h", halted=lambda: True)
    fp = rec["fingerprint"]
    assert fp["after"]["status"] == "unavailable"
    assert fp["after"]["detail"] == iso.SCOPE_HALTED_REASON and fp["match"] is None


@pytest.mark.parametrize("fp,want", [
    ({"before": {"status": "complete", "digest": "a" * 64},
      "after": {"status": "complete", "digest": "a" * 64}, "match": True, "verified": True},
     "user repository untouched: fingerprints MATCH"),
    ({"before": {"status": "complete", "digest": "a" * 64},
      "after": {"status": "complete", "digest": "b" * 64}, "match": False, "verified": False},
     "user repository fingerprint MISMATCH"),
    ({"before": {"status": "incomplete", "digest": "a" * 64},
      "after": {"status": "incomplete", "digest": "a" * 64}, "match": True, "verified": False},
     "capture was INCOMPLETE"),
    ({"before": {"status": "complete", "digest": "a" * 64},
      "after": {"status": "unavailable", "digest": None, "detail": "x"}, "match": None,
      "verified": False},
     "fingerprint NOT VERIFIED"),
    (None, "fingerprint: NOT RECORDED"),
])
def test_arch615_morning_report_shows_the_fingerprint_line(fp, want):
    from jarvis_platform.report import morning
    diff = {"captured": False, "reason": "x"}
    if fp is not None:
        diff["fingerprint"] = fp
    lines = []
    morning._s_changes({"ev": {"diff": diff}}, lines)
    assert any(want in ln and morning.is_verified_line(ln) for ln in lines), lines


# ------------------------------------------- JV-SEC-1060 F-1 (REVIEW-w3f1-w6br3, relative climbs)
@pytest.mark.parametrize("link_rel,target,climbs", [
    ("x", "../plain/real.txt", True),
    ("x", "../../../../../../../../home/u/repo/secret", True),
    ("x", "..", True),
    ("x", "a/../../b", True),
    ("sub/x", "../../plain/f", True),
    ("sub/x", "../real.txt", False),
    ("a/b/x", "../../f", False),
    ("x", "real.txt", False),
    ("x", ".", False),
    ("x", "..foo", False),
])
def test_sec1060_relative_target_climbing_above_the_top_is_detected(link_rel, target, climbs):
    # pure and lexical: runs on every host (this Windows host cannot create symlinks)
    assert iso._relative_link_climbs(os.path.normpath(link_rel), target) is climbs


def test_sec1060_relative_link_climbing_back_into_the_repo_is_refused_mocked(env, monkeypatch):
    # the link is simulated (no symlink privilege here): a plain file plays a link whose
    # relative target climbs above the top and comes back in; from the original location it
    # resolves inside, so the outside check and the absolute check both pass
    src = env / "plain"
    src.mkdir()
    (src / "real.txt").write_text("x")
    (src / "lnk").write_text("")
    lnk = str(src / "lnk")
    real_islink, real_readlink = os.path.islink, os.readlink
    monkeypatch.setattr(iso.os.path, "islink",
                        lambda p: os.fspath(p) == lnk or real_islink(p))
    monkeypatch.setattr(iso.os, "readlink",
                        lambda p, *a, **k: "../plain/real.txt" if os.fspath(p) == lnk
                        else real_readlink(p, *a, **k))
    monkeypatch.setattr(iso, "_absolute_link", lambda p: False)
    approve(monkeypatch, src)
    with pytest.raises(iso.IsolationError, match="climbs above it"):
        iso.prepare_task_worktree(str(src), "t1060m", str(env / "wt"))
    assert not (env / "wt" / "t1060m").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlinks (runs on the Ubuntu clone)")
def test_sec1060_relative_symlink_climbing_back_into_the_repo_is_refused(env, monkeypatch):
    src = env / "plain"
    src.mkdir()
    (src / "real.txt").write_text("x")
    os.symlink("../plain/real.txt", str(src / "climb"))
    approve(monkeypatch, src)
    with pytest.raises(iso.IsolationError, match="climbs above it"):
        iso.prepare_task_worktree(str(src), "t1060c", str(env / "wt"))
    assert not (env / "wt" / "t1060c").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlinks (runs on the Ubuntu clone)")
def test_sec1060_dotdot_after_a_linked_directory_is_refused(env, monkeypatch):
    # a/s -> "." makes a/s/s/../.. climb two levels in reality but one on paper: lexically the
    # target stays inside, really it lands on the original real.txt
    src = env / "plain"
    (src / "a").mkdir(parents=True)
    (src / "real.txt").write_text("x")
    os.symlink(".", str(src / "a" / "s"))
    os.symlink("a/s/s/../../plain/real.txt", str(src / "trick"))
    approve(monkeypatch, src)
    with pytest.raises(iso.IsolationError, match="climbs above it"):
        iso.prepare_task_worktree(str(src), "t1060d", str(env / "wt"))
    assert not (env / "wt" / "t1060d").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX symlinks (runs on the Ubuntu clone)")
def test_sec1060_relative_symlinks_that_stay_inside_are_still_copied(env, monkeypatch):
    src = env / "plain"
    (src / "sub").mkdir(parents=True)
    (src / "real.txt").write_text("x")
    os.symlink("../real.txt", str(src / "sub" / "up"))
    os.symlink("sub/up", str(src / "chain"))
    approve(monkeypatch, src)
    ws = iso.prepare_task_worktree(str(src), "t1060s", str(env / "wt"))
    for rel in ("sub/up", "chain"):
        assert os.path.realpath(os.path.join(ws.path, rel)) == \
            os.path.realpath(os.path.join(ws.path, "real.txt"))
