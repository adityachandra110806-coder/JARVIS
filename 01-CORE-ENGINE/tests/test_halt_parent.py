"""F-146: HALT-parent fail-closed (ported onto the B6 KillSwitch).

Before F-146, ``KillSwitch.status()`` read every FileNotFoundError from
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

B6 merge port (2026-12-10): under B6 the HALT is the fixed protected flag
``ANCHOR/HALT`` read through a pinned anchor directory, and the configured
path must equal the root-owned manifest's. Each scenario is therefore driven
through the emulated enrollment used by B6's own tests
(tests/_cp0708_service_worker.py): "the halt directory" is the anchor. Every
fail-closed scenario still asserts halted + FAIL_CLOSED; the status-detail
text is B6's ("cannot verify protected HALT: <OS error>"), and the report
keeps F-146's ``halt_dir_exists`` key and advisory cause phrases.

Review fixes (2026-12-10, REVIEW-B6-REBASE-1210 A and B):
- Each fail-closed test asserts the cause of the HALT-check refusal itself
  (the ``cannot verify protected HALT: <cause>`` segment), not just that
  segment's presence, so a test cannot pass when the switch fails closed for
  a different reason. The anchor and flag refusal texts are those of the
  emulated pin used on every platform (tests/_cp0708_service_worker.py).
- Owner Decision 13 (Aditya, 2026-12-10; OWNER-DECISIONS-2026-12-10.md):
  a symlinked HALT file or a symlinked HALT anchor directory halts
  FAIL_CLOSED, never armed. B6 supersedes the two Council-ruled F-146
  controls; binding names ``test_halt_symlink_to_file_is_halt_file_source``
  and ``test_symlinked_parent_to_real_dir_is_armed`` were renamed to
  ``test_halt_symlink_to_file_halts_fail_closed`` and
  ``test_symlinked_parent_to_real_dir_halts_fail_closed``.
"""

import os
import stat

import pytest

from core.safety import HaltSource, KillSwitch
from tests._cp0708_service_worker import setup_enrollment


# --------------------------------------------------------------- helpers

@pytest.fixture
def enrolled(tmp_path, monkeypatch):
    """A disposable emulated enrollment: anchor dir (manifest + HALT location)
    and a separate store dir (DB + witness). Returns (anchor, db)."""
    anchor = tmp_path / "etcjarvis"
    db, _ = setup_enrollment(tmp_path / "store" / "jarvis_safety.db", anchor / "HALT",
                             monkeypatch)
    return anchor, db


def _ks(enrolled):
    anchor, db = enrolled
    return KillSwitch(db_path=str(db), halt_file=str(anchor / "HALT"))


def _remove_anchor(anchor):
    """Move the anchor away (the "halt directory" disappears); return where."""
    moved = anchor.with_name(anchor.name + "-moved")
    os.rename(anchor, moved)
    return moved


def _symlink_or_skip(target, link, target_is_directory=False):
    try:
        os.symlink(str(target), str(link), target_is_directory=target_is_directory)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"os.symlink unavailable on this host: {exc}")


_REAL_STAT = os.stat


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


def _names_path(detail, path):
    # OS errors quote the path with repr() (doubled backslashes on Windows).
    return str(path) in detail or repr(str(path)) in detail


def _assert_fail_closed(st):
    assert st.halted is True
    assert HaltSource.FAIL_CLOSED in st.sources
    assert "cannot verify protected HALT" in st.detail


_HALT_PREFIX = "cannot verify protected HALT: "
# Refusal texts of the emulated pin (tests/_cp0708_service_worker.py), which
# setup_enrollment installs on every platform: test_pin refuses a missing,
# non-directory or aliased anchor component; TestDirectory.check_file refuses
# a HALT entry that is not one plain regular file (only verified_flag reaches
# check_file inside the HALT check).
_ANCHOR_ALIAS = "test path contains a directory alias"
_FLAG_NOT_REGULAR = "test path is not a unique regular file"


def _halt_cause(st):
    """Assert fail-closed and return the cause of the HALT check's own
    refusal (the text after ``cannot verify protected HALT: ``)."""
    _assert_fail_closed(st)
    causes = [part[len(_HALT_PREFIX):] for part in st.detail.split("; ")
              if part.startswith(_HALT_PREFIX)]
    assert len(causes) == 1, st.detail
    return causes[0]


# ------------------------------------------------------- 1-7: fail closed

def test_missing_parent_dir_fails_closed(enrolled):
    anchor, _ = enrolled
    ks = _ks(enrolled)
    assert ks.status().running
    _remove_anchor(anchor)
    cause = _halt_cause(ks.status())
    # The anchor directory itself cannot be found (not the HALT entry).
    assert _names_path(cause, anchor)
    assert not _names_path(cause, anchor / "HALT")


def test_mistyped_parent_hides_operator_halt_no_longer(enrolled, tmp_path):
    # The operator halts the intended (protected) location ...
    anchor, db = enrolled
    (anchor / "HALT").write_text("")
    # ... but the daemon was configured with a typo in the directory name.
    configured = tmp_path / "jarvsi" / "HALT"
    st = KillSwitch(db_path=str(db), halt_file=str(configured)).status()
    assert st.halted is True
    assert HaltSource.FAIL_CLOSED in st.sources       # override differs: refused
    assert HaltSource.HALT_FILE in st.sources         # operator's HALT still seen
    assert "differs from the fixed manifest" in st.detail


def test_dangling_halt_symlink_fails_closed(enrolled):
    anchor, _ = enrolled
    ks = _ks(enrolled)
    _symlink_or_skip(anchor / "does-not-exist", anchor / "HALT")
    # The no-follow stat sees the link; the flag check refuses it.
    assert _halt_cause(ks.status()) == _FLAG_NOT_REGULAR


def test_dangling_halt_symlink_fails_closed_monkeypatched(enrolled, monkeypatch):
    # OS-independent variant of test 3 (kills M1 where symlinks are unavailable).
    anchor, _ = enrolled
    ks = _ks(enrolled)
    _patch_stat(monkeypatch, {str(anchor / "HALT"): _stat_result(stat.S_IFLNK | 0o777)})
    assert _halt_cause(ks.status()) == _FLAG_NOT_REGULAR


def test_dangling_parent_symlink_fails_closed(enrolled):
    anchor, _ = enrolled
    ks = _ks(enrolled)
    _remove_anchor(anchor)
    _symlink_or_skip(anchor.with_name("missing-dir"), anchor, target_is_directory=True)
    assert _halt_cause(ks.status()) == _ANCHOR_ALIAS


def test_parent_stat_permission_error_fails_closed(enrolled, monkeypatch):
    anchor, _ = enrolled
    ks = _ks(enrolled)
    _patch_stat(monkeypatch, {
        str(anchor): PermissionError(13, "Permission denied", str(anchor)),
    })
    cause = _halt_cause(ks.status())
    # The anchor's own stat error, not the HALT entry's.
    assert "Permission denied" in cause
    assert _names_path(cause, anchor)
    assert not _names_path(cause, anchor / "HALT")


def test_parent_not_a_directory_fails_closed(enrolled, monkeypatch):
    anchor, _ = enrolled
    ks = _ks(enrolled)
    _patch_stat(monkeypatch, {str(anchor): _stat_result(stat.S_IFREG | 0o644)})
    assert _halt_cause(ks.status()) == _ANCHOR_ALIAS


def test_parent_not_a_directory_fails_closed_real_fs(enrolled):
    # Real filesystem: the anchor "directory" is now a regular file.
    anchor, _ = enrolled
    ks = _ks(enrolled)
    _remove_anchor(anchor)
    anchor.write_text("x")
    assert _halt_cause(ks.status()) == _ANCHOR_ALIAS


def test_lstat_other_error_fails_closed(enrolled, monkeypatch):
    # B6 reads the flag with a no-follow stat; a non-ENOENT error on the
    # entry itself must fail closed, never read as "absent".
    anchor, _ = enrolled
    ks = _ks(enrolled)
    halt = str(anchor / "HALT")
    _patch_stat(monkeypatch, {halt: PermissionError(13, "Permission denied", halt)})
    cause = _halt_cause(ks.status())
    # The HALT entry's own error (the anchor pin succeeded).
    assert "Permission denied" in cause
    assert _names_path(cause, halt)


# ------------------------------------------------------------ 8: controls

def test_existing_parent_absent_halt_is_armed(enrolled):
    st = _ks(enrolled).status()
    assert st.halted is False
    assert st.sources == []
    assert st.detail == "armed"


def test_halt_symlink_to_file_halts_fail_closed(enrolled):
    """Formerly ``test_halt_symlink_to_file_is_halt_file_source`` (F-146
    control: HALT_FILE source). Superseded by owner Decision 13 (Aditya,
    2026-12-10): a symlinked HALT file halts FAIL_CLOSED, never armed. B6
    accepts only a plain regular protected flag, so a HALT symlink, even to a
    real file, is never read as absent or as a verified flag."""
    anchor, _ = enrolled
    ks = _ks(enrolled)
    target = anchor.parent / "real_halt"
    target.write_text("")
    _symlink_or_skip(target, anchor / "HALT")
    st = ks.status()
    assert _halt_cause(st) == _FLAG_NOT_REGULAR
    assert HaltSource.HALT_FILE not in st.sources


def test_symlinked_parent_to_real_dir_halts_fail_closed(enrolled):
    """Formerly ``test_symlinked_parent_to_real_dir_is_armed`` (F-146
    control: armed). Superseded by owner Decision 13 (Aditya, 2026-12-10):
    a symlinked HALT anchor directory (/etc/jarvis) halts FAIL_CLOSED, never
    armed. B6 pins the anchor with no-follow opens, so an anchor that is a
    symlink to a real directory is a directory alias."""
    anchor, _ = enrolled
    ks = _ks(enrolled)
    moved = _remove_anchor(anchor)
    _symlink_or_skip(moved, anchor, target_is_directory=True)
    assert _halt_cause(ks.status()) == _ANCHOR_ALIAS


# ---------------------------------------------------- 9-12: the self-report

def test_report_missing_parent_not_enforced(enrolled):
    anchor, _ = enrolled
    ks = _ks(enrolled)
    _remove_anchor(anchor)
    rep = ks.enforcement_report()
    assert rep["os_enforced"] is False
    assert rep["halt_dir_exists"] is False
    assert rep["verdict"].startswith("ADVISORY ONLY")
    assert "halt directory does not exist or is not a directory" in rep["verdict"]


def test_report_relative_halt_not_enforced(enrolled, tmp_path, monkeypatch):
    # Without a readable manifest the switch keeps the configured path; a
    # relative one must never be reported ENFORCED.
    from core import safety_binding

    anchor, db = enrolled
    (anchor / safety_binding.MANIFEST).unlink()
    _patch_access(monkeypatch, lambda path, mode: False)
    monkeypatch.chdir(tmp_path)
    rep = KillSwitch(db_path=str(db), halt_file="HALT").enforcement_report()
    assert rep["os_enforced"] is False
    assert rep["verdict"].startswith("ADVISORY ONLY")
    assert "halt path not absolute" in rep["verdict"]


def test_report_parent_stat_error_not_enforced(enrolled, monkeypatch):
    anchor, _ = enrolled
    ks = _ks(enrolled)
    _patch_stat(monkeypatch, {
        str(anchor): PermissionError(13, "Permission denied", str(anchor)),
    })
    _patch_access(monkeypatch, lambda path, mode: False)
    rep = ks.enforcement_report()
    assert rep["os_enforced"] is False
    assert rep["halt_dir_exists"] is False
    assert rep["verdict"].startswith("ADVISORY ONLY")


def test_report_parent_not_a_directory_not_enforced(enrolled, monkeypatch):
    # F-146 review A, N1: the parent exists (stat succeeds) but is a regular
    # file. os.access is patched False so only directory checks can stop a
    # false "ENFORCED".
    anchor, _ = enrolled
    ks = _ks(enrolled)
    _patch_stat(monkeypatch, {str(anchor): _stat_result(stat.S_IFREG | 0o644)})
    _patch_access(monkeypatch, lambda path, mode: False)
    rep = ks.enforcement_report()
    assert rep["os_enforced"] is False
    assert rep["halt_dir_exists"] is False
    assert rep["verdict"].startswith("ADVISORY ONLY")


class _SafetyOsProxy:
    """core.safety's view of ``os`` with one stat override; every other
    module (including safety_binding's anchor pin) sees the real os."""

    def __init__(self, overrides):
        self._overrides = overrides

    def stat(self, path, *args, **kwargs):
        if not isinstance(path, int) and os.fspath(path) in self._overrides:
            return self._overrides[os.fspath(path)]
        return os.stat(path, *args, **kwargs)

    def __getattr__(self, name):
        return getattr(os, name)


def test_report_halt_dir_check_alone_blocks_enforced(enrolled, monkeypatch):
    # Merge addition (kills F-146 mutation RA1 on the B6 report): the binding
    # and the anchor pin succeed and the anchor is unwritable, but the
    # report's own S_ISDIR check on the halt directory fails. Not ENFORCED.
    from core import safety

    anchor, _ = enrolled
    ks = _ks(enrolled)
    _patch_access(monkeypatch, lambda path, mode: False if path == str(anchor) else None)
    monkeypatch.setattr(safety, "os",
                        _SafetyOsProxy({str(anchor): _stat_result(stat.S_IFREG | 0o644)}))
    rep = ks.enforcement_report()
    assert rep["os_enforced"] is False
    assert rep["halt_dir_exists"] is False
    assert "halt directory does not exist or is not a directory" in rep["verdict"]


def test_report_enforced_only_for_existing_unwritable_dir(enrolled, monkeypatch):
    anchor, _ = enrolled
    ks = _ks(enrolled)
    _patch_access(
        monkeypatch,
        lambda path, mode: False if path == str(anchor) else None,
    )
    rep = ks.enforcement_report()
    assert rep["os_enforced"] is True
    assert rep["halt_dir_exists"] is True
    assert rep["halt_dir_writable_by_this_process"] is False
    assert rep["verdict"].startswith("ENFORCED")


def test_report_keeps_existing_keys(enrolled):
    rep = _ks(enrolled).enforcement_report()
    for key in ("halt_file", "halt_dir_writable_by_this_process",
                "safety_db_writable_by_this_process", "os_enforced", "verdict",
                "halt_dir_exists"):
        assert key in rep
    # Writable tmp anchor: advisory, with the existing writable text.
    assert rep["os_enforced"] is False
    assert rep["verdict"].startswith(
        "ADVISORY ONLY: this process can modify its own halt file."
    )


# --------------------------------------------------- 13: preflight, 14: latch

def _runtime_env(tmp_path, monkeypatch, halt):
    app = tmp_path / "app"
    app.mkdir()
    workspace = app / "workspace"
    workspace.mkdir()
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("JARVIS_APP", str(app))
    monkeypatch.setenv("JARVIS_WORKSPACE", str(workspace))
    monkeypatch.setenv("JARVIS_DATA", str(data))
    monkeypatch.setenv("JARVIS_HALT_FILE", str(halt))
    monkeypatch.setenv("JARVIS_SAFETY_DB", str(data / "jarvis_safety.db"))
    monkeypatch.setenv("JARVIS_AUTONOMY_DB", str(data / "jarvis_autonomy.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(data / "jarvis_audit.db"))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    return data


def test_preflight_blocks_on_missing_halt_parent(tmp_path, monkeypatch):
    from core.bootstrap import Runtime

    halt = tmp_path / "jarvsi" / "HALT"          # only the HALT parent is missing
    data = _runtime_env(tmp_path, monkeypatch, halt)
    # The protected anchor is enrolled; the configured HALT path is mistyped.
    setup_enrollment(data / "jarvis_safety.db", tmp_path / "etcjarvis" / "HALT", monkeypatch)

    report = Runtime().preflight()
    assert report["go"] is False
    assert any(b.startswith("kill switch halted") for b in report["blockers"])
    assert report["checks"]["kill_switch_os_enforced"] is False


def test_preflight_blocks_when_anchor_dir_disappears(tmp_path, monkeypatch):
    # Merge addition: the B6 form of test 13 with no misconfiguration at all.
    # Startup binds, then the protected anchor directory disappears.
    from core.bootstrap import Runtime

    anchor = tmp_path / "etcjarvis"
    data = _runtime_env(tmp_path, monkeypatch, anchor / "HALT")
    setup_enrollment(data / "jarvis_safety.db", anchor / "HALT", monkeypatch)

    rt = Runtime()
    try:
        _remove_anchor(anchor)
        report = rt.preflight()
        assert report["go"] is False
        assert any(b.startswith("kill switch halted") for b in report["blockers"])
        assert report["checks"]["kill_switch_os_enforced"] is False
        assert report["kill_switch"]["halt_dir_exists"] is False
    finally:
        rt.audit.conn.close()


def test_missing_parent_latches(enrolled):
    anchor, _ = enrolled
    ks = _ks(enrolled)
    moved = _remove_anchor(anchor)
    assert ks.status().halted is True
    os.rename(moved, anchor)           # directory reappears; HALT still absent
    st = ks.status()
    assert st.halted is True
    assert HaltSource.PROCESS_LATCH in st.sources
