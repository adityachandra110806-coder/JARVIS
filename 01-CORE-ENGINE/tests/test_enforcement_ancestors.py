"""F-006 residual overclaims: ancestor-chain checks in the Layer 1 reports.

Scope and pass criteria: COUNCIL-f002-f006-scope-1209-r1 section 4 (Track 1),
owner decision 35 (2026-12-10). Test names are binding names from that ruling.

Before this change:
  * ``ScopeGuard.enforcement_report()`` checked each protected file and its
    immediate parent only, and ``os.path.isdir(parent)`` swallowed a
    PermissionError so an unexaminable parent was silently not counted;
  * ``KillSwitch.enforcement_report()`` checked only the halt directory, so a
    writable grandparent (which can rename ``/etc/jarvis`` away and put an
    attacker-owned directory in its place) still read ENFORCED;
  * the KillSwitch verdict did not disclose that the safety-DB halt source is
    writable by this process.

All changes are fail-closed: they only add ADVISORY outcomes.
"""

import ntpath
import os
import posixpath
import stat
import tempfile
import types

import pytest

from core.safety import KillSwitch
from security import path_containment
from security.scope_guard import FORBIDDEN_RELATIVE, ScopeGuard


# --------------------------------------------------------------- helpers

_REAL_STAT = os.stat
_REAL_LSTAT = os.lstat
_REAL_ACCESS = os.access

ANCESTOR_SUFFIX = "/ (ancestor writable - parent can be replaced)"


def _real(path):
    return os.path.realpath(str(path))


def _st(mode, uid=0):
    return os.stat_result((mode, 0, 0, 1, uid, 0, 0, 0, 0, 0))


def _make_repo(tmp_path):
    repo = tmp_path / "app"
    repo.mkdir()
    for rel in FORBIDDEN_RELATIVE:
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("x")
    return repo


def _access_true_only_for(monkeypatch, paths):
    allowed = {os.path.normcase(p) for p in paths}
    monkeypatch.setattr(
        os, "access",
        lambda path, mode, *a, **k: os.path.normcase(os.fspath(path)) in allowed,
    )


def _deny_all_access(monkeypatch):
    monkeypatch.setattr(os, "access", lambda path, mode, *a, **k: False)


def _patch_stat(monkeypatch, overrides):
    norm = {os.path.normcase(k): v for k, v in overrides.items()}

    def fake_stat(path, *args, **kwargs):
        if not isinstance(path, int):
            val = norm.get(os.path.normcase(os.fspath(path)))
            if val is not None:
                if isinstance(val, BaseException):
                    raise val
                return val
        return _REAL_STAT(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", fake_stat)


def _patch_lstat(monkeypatch, overrides):
    norm = {os.path.normcase(k): v for k, v in overrides.items()}

    def fake_lstat(path, *args, **kwargs):
        if not isinstance(path, int):
            val = norm.get(os.path.normcase(os.fspath(path)))
            if val is not None:
                if isinstance(val, BaseException):
                    raise val
                return val
        return _REAL_LSTAT(path, *args, **kwargs)

    monkeypatch.setattr(os, "lstat", fake_lstat)


def _ks(tmp_path, halt):
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
    return KillSwitch(db_path=str(data / "safety.db"), halt_file=str(halt))


def _sticky_setup(tmp_path):
    """A sticky ancestor `sticky/` with an existing child dir `child/` that
    holds a protected runtime file, plus a separate fully-denied repo."""
    repo = _make_repo(tmp_path)
    sticky = tmp_path / "sticky"
    child = sticky / "child"
    child.mkdir(parents=True)
    target = child / "x.db"
    target.write_text("x")
    guard = ScopeGuard(str(repo), forbidden_absolute=(str(target),))
    return guard, _real(sticky), _real(child)


# ------------------------------------------------------ ScopeGuard (T2)

def test_sg_parent_stat_permission_error_not_enforced(tmp_path, monkeypatch):
    repo = _make_repo(tmp_path)
    guard = ScopeGuard(str(repo))
    _deny_all_access(monkeypatch)
    assert guard.enforcement_report()["os_enforced"] is True  # control
    parent = _real(repo / "core")
    _patch_stat(monkeypatch, {parent: PermissionError(13, "Permission denied", parent)})
    report = guard.enforcement_report()
    assert report["os_enforced"] is False
    assert report["verdict"].startswith("ADVISORY ONLY")
    findings = report["writable_governance_targets"]
    assert any(
        f.startswith(f"{parent}/ (cannot verify write-protection:") for f in findings
    ), findings


def test_sg_writable_grandparent_not_enforced(tmp_path, monkeypatch):
    repo = _make_repo(tmp_path)
    guard = ScopeGuard(str(repo))
    # tmp_path is an ancestor of every protected file and the parent of none.
    grandparent = _real(tmp_path)
    _access_true_only_for(monkeypatch, [grandparent])
    report = guard.enforcement_report()
    assert set(report) == {"os_enforced", "writable_governance_targets", "verdict"}
    assert report["os_enforced"] is False
    assert report["verdict"].startswith("ADVISORY ONLY")
    assert report["writable_governance_targets"] == [f"{grandparent}{ANCESTOR_SUFFIX}"]


def test_sg_missing_parent_writable_ancestor_not_enforced(tmp_path, monkeypatch):
    repo = _make_repo(tmp_path)
    base = tmp_path / "state"
    base.mkdir()
    # Parent AND grandparent are missing; the first existing ancestor is `base`.
    target = base / "m1" / "m2" / "runtime.db"
    guard = ScopeGuard(str(repo), forbidden_absolute=(str(target),))
    _access_true_only_for(monkeypatch, [_real(base)])
    report = guard.enforcement_report()
    assert report["os_enforced"] is False
    assert f"{_real(base)}{ANCESTOR_SUFFIX}" in report["writable_governance_targets"]


def test_sg_sticky_ancestor_foreign_child_ok(tmp_path, monkeypatch):
    guard, sticky, child = _sticky_setup(tmp_path)
    _access_true_only_for(monkeypatch, [sticky])
    monkeypatch.setattr(os, "geteuid", lambda: 4242, raising=False)
    # Sticky dir owned by root; the child on the chain owned by another user.
    _patch_stat(monkeypatch, {sticky: _st(stat.S_IFDIR | stat.S_ISVTX | 0o777, uid=0)})
    _patch_lstat(monkeypatch, {child: _st(stat.S_IFDIR | 0o755, uid=1001)})
    report = guard.enforcement_report()
    assert report["writable_governance_targets"] == []
    assert report["os_enforced"] is True


@pytest.mark.parametrize("who_is_me", ["child_owner", "sticky_dir_owner"])
def test_sg_sticky_ancestor_own_child_exposed(tmp_path, monkeypatch, who_is_me):
    guard, sticky, child = _sticky_setup(tmp_path)
    _access_true_only_for(monkeypatch, [sticky])
    monkeypatch.setattr(os, "geteuid", lambda: 4242, raising=False)
    dir_uid, child_uid = (0, 4242) if who_is_me == "child_owner" else (4242, 1001)
    _patch_stat(monkeypatch, {sticky: _st(stat.S_IFDIR | stat.S_ISVTX | 0o777, uid=dir_uid)})
    _patch_lstat(monkeypatch, {child: _st(stat.S_IFDIR | 0o755, uid=child_uid)})
    report = guard.enforcement_report()
    assert report["os_enforced"] is False
    assert report["writable_governance_targets"] == [f"{sticky}{ANCESTOR_SUFFIX}"]


# ----------------------------------------------- the primitive (T1, both)

def test_ancestor_stat_error_not_enforced(tmp_path, monkeypatch):
    repo = _make_repo(tmp_path)
    guard = ScopeGuard(str(repo))
    halt_dir = tmp_path / "etcjarvis"
    halt_dir.mkdir()
    ks = _ks(tmp_path, halt_dir / "HALT")
    _deny_all_access(monkeypatch)
    # Controls: with every ancestor examinable and unwritable, both enforce.
    assert guard.enforcement_report()["os_enforced"] is True
    assert ks.enforcement_report()["os_enforced"] is True

    ancestor = _real(tmp_path)  # ancestor of both the repo files and the halt dir
    _patch_stat(monkeypatch, {ancestor: PermissionError(13, "Permission denied", ancestor)})
    assert ancestor in path_containment.ancestor_write_exposure(str(halt_dir / "HALT"))

    sg_report = guard.enforcement_report()
    assert sg_report["os_enforced"] is False
    assert f"{ancestor}{ANCESTOR_SUFFIX}" in sg_report["writable_governance_targets"]

    ks_report = ks.enforcement_report()
    assert ks_report["os_enforced"] is False
    assert ancestor in ks_report["halt_ancestors_writable"]
    assert ks_report["verdict"].startswith("ADVISORY ONLY")


def test_sticky_child_lstat_error_counts_as_exposed(tmp_path, monkeypatch):
    guard, sticky, child = _sticky_setup(tmp_path)
    _access_true_only_for(monkeypatch, [sticky])
    monkeypatch.setattr(os, "geteuid", lambda: 4242, raising=False)
    _patch_stat(monkeypatch, {sticky: _st(stat.S_IFDIR | stat.S_ISVTX | 0o777, uid=0)})
    target = os.path.join(child, "x.db")
    # Resolve first: realpath() itself may lstat the chain on POSIX.
    resolved = os.path.realpath(target)
    monkeypatch.setattr(path_containment.os.path, "realpath", lambda p: resolved)
    _patch_lstat(monkeypatch, {child: PermissionError(13, "Permission denied", child)})
    assert path_containment.ancestor_write_exposure(target) == [sticky]


def test_missing_root_counts_as_exposed(monkeypatch):
    fake_os = types.SimpleNamespace(
        path=types.SimpleNamespace(realpath=lambda p: p, dirname=ntpath.dirname),
        stat=lambda p: (_ for _ in ()).throw(FileNotFoundError(2, "missing", p)),
        access=lambda p, m: False,
        lstat=os.lstat, W_OK=os.W_OK, fspath=os.fspath, PathLike=os.PathLike,
    )
    monkeypatch.setattr(path_containment, "os", fake_os)
    assert path_containment.ancestor_write_exposure("Q:\\a\\b\\HALT") == ["Q:\\"]


# ------------------------------------------------------- KillSwitch (T3)

def test_ks_writable_halt_grandparent_not_enforced(tmp_path, monkeypatch):
    etc = tmp_path / "etc"
    halt_dir = etc / "jarvis"
    halt_dir.mkdir(parents=True)
    ks = _ks(tmp_path, halt_dir / "HALT")
    _access_true_only_for(monkeypatch, [_real(etc)])
    rep = ks.enforcement_report()
    assert rep["halt_dir_exists"] is True
    assert rep["halt_dir_writable_by_this_process"] is False
    assert rep["halt_ancestors_writable"] == [_real(etc)]
    assert rep["os_enforced"] is False
    assert rep["verdict"].startswith("ADVISORY ONLY: an ancestor of the halt directory")
    assert _real(etc) in rep["verdict"]


@pytest.mark.parametrize("writable", ["db_file", "db_dir", "db_ancestor", "db_missing"])
def test_ks_db_source_disclosed_when_db_writable(tmp_path, monkeypatch, writable):
    halt_dir = tmp_path / "etcjarvis"
    halt_dir.mkdir()
    db_parent = tmp_path / "srv" / "data"
    db_parent.mkdir(parents=True)
    db = db_parent / "safety.db"
    ks = KillSwitch(db_path=str(db), halt_file=str(halt_dir / "HALT"))
    if writable == "db_missing":
        os.remove(db)
        _deny_all_access(monkeypatch)
    else:
        target = {
            "db_file": _real(db),
            "db_dir": _real(db_parent),
            "db_ancestor": _real(tmp_path / "srv"),
        }[writable]
        _access_true_only_for(monkeypatch, [target, str(db)] if writable == "db_file" else [target])
    rep = ks.enforcement_report()
    assert rep["os_enforced"] is True  # halt-channel meaning unchanged
    assert rep["halt_ancestors_writable"] == []
    assert rep["safety_db_source_enforced"] is False
    assert rep["verdict"].startswith("ENFORCED (halt file only):")
    assert rep["verdict"].endswith(
        "the safety-DB halt source is writable by this process and is advisory."
    )


# ---------------------------------------------------- positive controls

def test_positive_control_all_unwritable_enforced(tmp_path, monkeypatch):
    repo = _make_repo(tmp_path)
    guard = ScopeGuard(str(repo))
    halt_dir = tmp_path / "etcjarvis"
    halt_dir.mkdir()
    ks = _ks(tmp_path, halt_dir / "HALT")
    _deny_all_access(monkeypatch)

    sg_report = guard.enforcement_report()
    assert sg_report["os_enforced"] is True
    assert sg_report["writable_governance_targets"] == []
    assert sg_report["verdict"].startswith("ENFORCED")

    rep = ks.enforcement_report()
    assert rep["os_enforced"] is True
    assert rep["halt_ancestors_writable"] == []
    assert rep["safety_db_source_enforced"] is True
    assert rep["verdict"] == "ENFORCED: this process cannot create or remove the halt file"
    for key in ("halt_file", "halt_dir_exists", "halt_dir_writable_by_this_process",
                "safety_db_writable_by_this_process"):
        assert key in rep


# ------------------------------------------------------- walk termination

def _fake_os(pathmod, visited, writable):
    def fake_stat(p):
        visited.append(p)
        return _st(stat.S_IFDIR | 0o755)

    return types.SimpleNamespace(
        path=types.SimpleNamespace(realpath=lambda p: p, dirname=pathmod.dirname),
        stat=fake_stat,
        access=lambda p, m: writable,
        lstat=os.lstat, W_OK=os.W_OK, fspath=os.fspath, PathLike=os.PathLike,
    )


@pytest.mark.parametrize("pathmod,path,expected", [
    (posixpath, "/a/b/HALT", ["/a", "/"]),
    (ntpath, "C:\\a\\b\\HALT", ["C:\\a", "C:\\"]),
    (ntpath, "\\\\server\\share\\a\\b\\HALT",
     ["\\\\server\\share\\a", "\\\\server\\share\\"]),
    (ntpath, "\\\\?\\C:\\a\\b\\HALT", ["\\\\?\\C:\\a", "\\\\?\\C:\\"]),
    (ntpath, "\\\\?\\UNC\\server\\share\\a\\b\\HALT",
     ["\\\\?\\UNC\\server\\share\\a", "\\\\?\\UNC\\server\\share\\"]),
], ids=["posix_root", "drive_root", "unc", "extended", "extended_unc"])
def test_walk_terminates_at_roots(monkeypatch, pathmod, path, expected):
    visited = []
    monkeypatch.setattr(path_containment, "os", _fake_os(pathmod, visited, False))
    assert path_containment.ancestor_write_exposure(path) == []
    assert visited == expected
    visited.clear()
    monkeypatch.setattr(path_containment, "os", _fake_os(pathmod, visited, True))
    assert path_containment.ancestor_write_exposure(path) == expected
    assert visited == expected


# --------------------------------------------- real filesystem (Linux)

_posix_non_root = pytest.mark.skipif(
    os.name != "posix" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="real permission semantics need POSIX and a non-root user",
)


@_posix_non_root
def test_real_chmod_grandparent_linux(tmp_path):
    gp = tmp_path / "gp"
    halt_dir = gp / "jarvis"
    halt_dir.mkdir(parents=True)
    data = tmp_path / "data"
    data.mkdir()
    ks = KillSwitch(db_path=str(data / "s.db"), halt_file=str(halt_dir / "HALT"))
    guard_repo = tmp_path / "app"
    guard_repo.mkdir()
    runtime = halt_dir / "runtime.db"
    runtime.write_text("x")
    os.chmod(runtime, 0o444)
    guard = ScopeGuard(str(guard_repo), forbidden_absolute=(str(runtime),))
    os.chmod(halt_dir, 0o555)
    try:
        assert not _REAL_ACCESS(str(halt_dir), os.W_OK)
        assert _REAL_ACCESS(str(gp), os.W_OK)
        rep = ks.enforcement_report()
        assert rep["halt_dir_writable_by_this_process"] is False
        assert _real(gp) in rep["halt_ancestors_writable"]
        assert rep["os_enforced"] is False
        findings = guard.enforcement_report()["writable_governance_targets"]
        assert f"{_real(gp)}{ANCESTOR_SUFFIX}" in findings

        os.chmod(gp, 0o555)
        rep = ks.enforcement_report()
        assert _real(gp) not in rep["halt_ancestors_writable"]
        # tmp_path itself is still writable, so still not enforced.
        assert _real(tmp_path) in rep["halt_ancestors_writable"]
        assert rep["os_enforced"] is False
        findings = guard.enforcement_report()["writable_governance_targets"]
        assert f"{_real(gp)}{ANCESTOR_SUFFIX}" not in findings
    finally:
        os.chmod(gp, 0o755)
        os.chmod(halt_dir, 0o755)


@_posix_non_root
def test_real_sticky_tmp_linux():
    tmp_root = os.path.realpath(tempfile.gettempdir())
    root_st = os.stat(tmp_root)
    assert root_st.st_mode & stat.S_ISVTX, f"{tmp_root} is expected to be sticky"
    assert _REAL_ACCESS(tmp_root, os.W_OK)
    euid = os.geteuid()

    own = tempfile.mkdtemp(dir=tmp_root)
    try:
        # Own child of a sticky dir: we can rename it, so the dir is exposed.
        assert tmp_root in path_containment.ancestor_write_exposure(
            os.path.join(own, "HALT")
        )
        # Missing child of a writable sticky dir: anyone can create it.
        missing = os.path.join(tmp_root, os.path.basename(own) + "-missing")
        assert tmp_root in path_containment.ancestor_write_exposure(
            os.path.join(missing, "HALT")
        )
    finally:
        os.rmdir(own)

    if root_st.st_uid != euid:
        foreign = None
        for entry in os.scandir(tmp_root):
            try:
                if entry.stat(follow_symlinks=False).st_uid != euid and entry.is_dir(
                    follow_symlinks=False
                ):
                    foreign = entry.path
                    break
            except OSError:
                continue
        if foreign is not None:
            # Foreign-owned child of a sticky dir we do not own: not exposed.
            assert tmp_root not in path_containment.ancestor_write_exposure(
                os.path.join(foreign, "HALT")
            )
