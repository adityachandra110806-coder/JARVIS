"""F-146: HALT-parent fail-closed.

Before this fix, ``KillSwitch.status()`` read every FileNotFoundError from
``os.stat(halt_file)`` as "halt file absent", i.e. armed. ``os.stat`` raises
FileNotFoundError in two cases that are NOT "the operator has not halted":

  (a) the halt file's parent directory does not exist (a mistyped
      ``/etc/jarvsi/HALT``: the operator's ``touch /etc/jarvis/HALT`` is never
      seen);
  (b) the halt path is a dangling symlink.

``enforcement_report()`` then called ``os.access()`` on the missing directory,
got False, and claimed ``os_enforced`` True ("ENFORCED"), clearing preflight's
``kill_switch_os_enforced`` blocker.

Scope and pass criteria: COUNCIL-halt-parent-fix-scope-1209-r1 (sections 4/5).
Test names 1-14 below are binding names from that ruling.
"""

import os
import stat

import pytest

from core.safety import HaltSource, KillSwitch


# --------------------------------------------------------------- helpers

def _ks(tmp_path, halt_file):
    return KillSwitch(db_path=str(tmp_path / "safety.db"), halt_file=str(halt_file))


def _symlink_or_skip(target, link, target_is_directory=False):
    try:
        os.symlink(str(target), str(link), target_is_directory=target_is_directory)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"os.symlink unavailable on this host: {exc}")


_REAL_STAT = os.stat
_REAL_LSTAT = os.lstat


def _patch_stat(monkeypatch, overrides):
    """Patch os.stat; ``overrides`` maps a path string to an exception instance
    (raised) or an os.stat_result (returned). Other paths use the real stat."""

    def fake_stat(path, *args, **kwargs):
        key = os.fspath(path) if not isinstance(path, int) else path
        if key in overrides:
            val = overrides[key]
            if isinstance(val, BaseException):
                raise val
            return val
        return _REAL_STAT(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", fake_stat)


def _patch_lstat(monkeypatch, overrides):
    def fake_lstat(path, *args, **kwargs):
        key = os.fspath(path) if not isinstance(path, int) else path
        if key in overrides:
            val = overrides[key]
            if isinstance(val, BaseException):
                raise val
            return val
        return _REAL_LSTAT(path, *args, **kwargs)

    monkeypatch.setattr(os, "lstat", fake_lstat)


def _stat_result(mode):
    return os.stat_result((mode, 0, 0, 1, 0, 0, 0, 0, 0, 0))


def _patch_access(monkeypatch, result_for):
    real_access = os.access

    def fake_access(path, mode, *args, **kwargs):
        res = result_for(os.fspath(path), mode)
        if res is None:
            return real_access(path, mode, *args, **kwargs)
        return res

    monkeypatch.setattr(os, "access", fake_access)


def _enoent(path):
    return FileNotFoundError(2, "No such file or directory", path)


# ------------------------------------------------------- 1-7: fail closed

def test_missing_parent_dir_fails_closed(tmp_path):
    parent = tmp_path / "nope"
    halt = parent / "HALT"
    st = _ks(tmp_path, halt).status()
    assert st.halted is True
    assert HaltSource.FAIL_CLOSED in st.sources
    assert "halt directory missing or unreadable" in st.detail
    assert str(parent) in st.detail


def test_mistyped_parent_hides_operator_halt_no_longer(tmp_path):
    # The operator halts the intended location ...
    real_dir = tmp_path / "jarvis"
    real_dir.mkdir()
    (real_dir / "HALT").write_text("")
    # ... but the daemon was configured with a typo in the directory name.
    configured = tmp_path / "jarvsi" / "HALT"
    st = _ks(tmp_path, configured).status()
    assert st.halted is True
    assert HaltSource.FAIL_CLOSED in st.sources


def test_dangling_halt_symlink_fails_closed(tmp_path):
    halt = tmp_path / "HALT"
    _symlink_or_skip(tmp_path / "does-not-exist", halt)
    st = _ks(tmp_path, halt).status()
    assert st.halted is True
    assert HaltSource.FAIL_CLOSED in st.sources
    assert "halt path exists but does not resolve (dangling symlink?)" in st.detail
    assert str(halt) in st.detail


def test_dangling_halt_symlink_fails_closed_monkeypatched(tmp_path, monkeypatch):
    # OS-independent variant of test 3 (kills M1 where symlinks are unavailable).
    halt = str(tmp_path / "HALT")
    ks = _ks(tmp_path, halt)
    _patch_stat(monkeypatch, {halt: _enoent(halt)})
    _patch_lstat(monkeypatch, {halt: _stat_result(stat.S_IFLNK | 0o777)})
    st = ks.status()
    assert st.halted is True
    assert HaltSource.FAIL_CLOSED in st.sources
    assert "dangling symlink" in st.detail


def test_dangling_parent_symlink_fails_closed(tmp_path):
    link = tmp_path / "linkdir"
    _symlink_or_skip(tmp_path / "missing-dir", link, target_is_directory=True)
    halt = link / "HALT"
    st = _ks(tmp_path, halt).status()
    assert st.halted is True
    assert HaltSource.FAIL_CLOSED in st.sources


def test_parent_stat_permission_error_fails_closed(tmp_path, monkeypatch):
    parent = str(tmp_path / "locked")
    halt = os.path.join(parent, "HALT")
    ks = _ks(tmp_path, halt)
    _patch_stat(monkeypatch, {
        halt: _enoent(halt),
        parent: PermissionError(13, "Permission denied", parent),
    })
    _patch_lstat(monkeypatch, {halt: _enoent(halt)})
    st = ks.status()
    assert st.halted is True
    assert HaltSource.FAIL_CLOSED in st.sources
    assert "halt directory missing or unreadable" in st.detail
    assert parent in st.detail


def test_parent_not_a_directory_fails_closed(tmp_path, monkeypatch):
    parent = str(tmp_path / "notadir")
    halt = os.path.join(parent, "HALT")
    ks = _ks(tmp_path, halt)
    _patch_stat(monkeypatch, {
        halt: _enoent(halt),
        parent: _stat_result(stat.S_IFREG | 0o644),
    })
    _patch_lstat(monkeypatch, {halt: _enoent(halt)})
    st = ks.status()
    assert st.halted is True
    assert HaltSource.FAIL_CLOSED in st.sources
    assert f"halt directory is not a directory: {parent}" in st.detail


def test_parent_not_a_directory_fails_closed_real_fs(tmp_path):
    # Real filesystem: the "directory" is a regular file. POSIX raises
    # NotADirectoryError on the first stat (already fail closed); Windows
    # raises FileNotFoundError and reaches the new S_ISDIR check.
    parent = tmp_path / "plainfile"
    parent.write_text("x")
    st = _ks(tmp_path, parent / "HALT").status()
    assert st.halted is True
    assert HaltSource.FAIL_CLOSED in st.sources


def test_lstat_other_error_fails_closed(tmp_path, monkeypatch):
    halt = str(tmp_path / "HALT")
    ks = _ks(tmp_path, halt)
    _patch_stat(monkeypatch, {halt: _enoent(halt)})
    _patch_lstat(monkeypatch, {halt: PermissionError(13, "Permission denied", halt)})
    st = ks.status()
    assert st.halted is True
    assert HaltSource.FAIL_CLOSED in st.sources


# ------------------------------------------------------------ 8: controls

def test_existing_parent_absent_halt_is_armed(tmp_path):
    st = _ks(tmp_path, tmp_path / "HALT").status()
    assert st.halted is False
    assert st.sources == []
    assert st.detail == "armed"


def test_halt_symlink_to_file_is_halt_file_source(tmp_path):
    target = tmp_path / "real_halt"
    target.write_text("")
    halt = tmp_path / "HALT"
    _symlink_or_skip(target, halt)
    st = _ks(tmp_path, halt).status()
    assert st.halted is True
    assert st.sources == [HaltSource.HALT_FILE]


def test_symlinked_parent_to_real_dir_is_armed(tmp_path):
    real_dir = tmp_path / "realdir"
    real_dir.mkdir()
    link = tmp_path / "linkdir"
    _symlink_or_skip(real_dir, link, target_is_directory=True)
    st = _ks(tmp_path, link / "HALT").status()
    assert st.halted is False
    assert st.detail == "armed"


# ---------------------------------------------------- 9-12: the self-report

def test_report_missing_parent_not_enforced(tmp_path):
    halt = tmp_path / "nope" / "HALT"
    rep = _ks(tmp_path, halt).enforcement_report()
    assert rep["os_enforced"] is False
    assert rep["halt_dir_exists"] is False
    assert rep["verdict"].startswith("ADVISORY ONLY")
    assert "halt directory does not exist or is not a directory" in rep["verdict"]


def test_report_relative_halt_not_enforced(tmp_path, monkeypatch):
    _patch_access(monkeypatch, lambda path, mode: False)
    monkeypatch.chdir(tmp_path)
    rep = _ks(tmp_path, "HALT").enforcement_report()
    assert rep["os_enforced"] is False
    assert rep["verdict"].startswith("ADVISORY ONLY")
    assert "halt path not absolute" in rep["verdict"]


def test_report_parent_stat_error_not_enforced(tmp_path, monkeypatch):
    parent = str(tmp_path / "locked")
    halt = os.path.join(parent, "HALT")
    ks = _ks(tmp_path, halt)
    _patch_stat(monkeypatch, {parent: PermissionError(13, "Permission denied", parent)})
    _patch_access(monkeypatch, lambda path, mode: False)
    rep = ks.enforcement_report()
    assert rep["os_enforced"] is False
    assert rep["halt_dir_exists"] is False
    assert rep["verdict"].startswith("ADVISORY ONLY")


def test_report_parent_not_a_directory_not_enforced(tmp_path, monkeypatch):
    # F-146 review A, N1: the parent exists (stat succeeds) but is a regular
    # file. os.access is patched False so only the S_ISDIR check can stop
    # a false "ENFORCED" (kills mutation RA1).
    parent = str(tmp_path / "notadir")
    halt = os.path.join(parent, "HALT")
    ks = _ks(tmp_path, halt)
    _patch_stat(monkeypatch, {parent: _stat_result(stat.S_IFREG | 0o644)})
    _patch_access(monkeypatch, lambda path, mode: False)
    rep = ks.enforcement_report()
    assert rep["os_enforced"] is False
    assert rep["halt_dir_exists"] is False
    assert rep["verdict"].startswith("ADVISORY ONLY")

def test_report_enforced_only_for_existing_unwritable_dir(tmp_path, monkeypatch):
    halt_dir = tmp_path / "etcjarvis"
    halt_dir.mkdir()
    halt = halt_dir / "HALT"
    ks = _ks(tmp_path, halt)
    # F-006 (scope 1209-r1, fixture-only): the report now also walks the
    # ancestors of the halt directory, so the simulated root-owned layout
    # must cover them too. The assertions below are unchanged.
    protected = {str(halt_dir)}
    cur = os.path.realpath(str(halt_dir))
    while True:
        protected.add(cur)
        nxt = os.path.dirname(cur)
        if nxt == cur:
            break
        cur = nxt
    _patch_access(
        monkeypatch,
        lambda path, mode: False if path in protected else None,
    )
    rep = ks.enforcement_report()
    assert rep["os_enforced"] is True
    assert rep["halt_dir_exists"] is True
    assert rep["halt_dir_writable_by_this_process"] is False
    assert rep["verdict"].startswith("ENFORCED")


def test_report_keeps_existing_keys(tmp_path):
    rep = _ks(tmp_path, tmp_path / "HALT").enforcement_report()
    for key in ("halt_file", "halt_dir_writable_by_this_process",
                "safety_db_writable_by_this_process", "os_enforced", "verdict",
                "halt_dir_exists"):
        assert key in rep
    # Writable tmp dir: advisory, with the existing writable text.
    assert rep["os_enforced"] is False
    assert rep["verdict"].startswith(
        "ADVISORY ONLY: this process can modify its own halt file."
    )


# --------------------------------------------------- 13: preflight, 14: latch

def test_preflight_blocks_on_missing_halt_parent(tmp_path, monkeypatch):
    from core.bootstrap import Runtime

    app = tmp_path / "app"
    app.mkdir()
    workspace = app / "workspace"
    workspace.mkdir()
    data = tmp_path / "data"
    data.mkdir()
    halt = tmp_path / "jarvsi" / "HALT"          # only the HALT parent is missing

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("JARVIS_APP", str(app))
    monkeypatch.setenv("JARVIS_WORKSPACE", str(workspace))
    monkeypatch.setenv("JARVIS_DATA", str(data))
    monkeypatch.setenv("JARVIS_HALT_FILE", str(halt))
    monkeypatch.setenv("JARVIS_SAFETY_DB", str(data / "jarvis_safety.db"))
    monkeypatch.setenv("JARVIS_AUTONOMY_DB", str(data / "jarvis_autonomy.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(data / "jarvis_audit.db"))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")

    report = Runtime().preflight()
    assert report["go"] is False
    assert any(b.startswith("kill switch halted") for b in report["blockers"])
    assert report["checks"]["kill_switch_os_enforced"] is False


def test_missing_parent_latches(tmp_path):
    parent = tmp_path / "late"
    halt = parent / "HALT"
    ks = _ks(tmp_path, halt)
    assert ks.status().halted is True
    parent.mkdir()                     # directory appears; HALT still absent
    st = ks.status()
    assert st.halted is True
    assert HaltSource.PROCESS_LATCH in st.sources
