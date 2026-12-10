"""CR-4 / F-075: the shared containment primitive and its four call sites."""
import os
import sys

import pytest

from security import path_containment as pc
from security.scope_guard import FORBIDDEN_RELATIVE, ScopeGuard, ScopeViolation


def _real(p):
    return os.path.realpath(str(p))


def test_safety_paths_deny_parent_replacement_and_report_missing_parent(tmp_path):
    parent = tmp_path / "anchor"
    halt = parent / "HALT"
    guard = ScopeGuard(str(tmp_path), safety_paths=(str(halt),))
    with pytest.raises(ScopeViolation, match="protected runtime state"):
        guard.check_path(str(parent), operation="rename")
    report = guard.enforcement_report()
    assert not report["os_enforced"]
    assert any(str(parent) in entry and "unverified safety parent" in entry
               for entry in report["writable_governance_targets"])


def test_missing_anchor_parent_latches_after_original_is_restored(tmp_path, monkeypatch):
    from core.safety import HaltSource, KillSwitch
    from tests._cp0708_service_worker import setup_enrollment

    db, halt = setup_enrollment(tmp_path / "data/s.db", tmp_path / "anchor/HALT", monkeypatch)
    switch = KillSwitch(db, halt)
    assert switch.status().running
    relocated = tmp_path / "relocated"
    halt.parent.rename(relocated)
    assert HaltSource.FAIL_CLOSED in switch.status().sources
    relocated.rename(halt.parent)
    assert HaltSource.PROCESS_LATCH in switch.status().sources
    # Prior expectation: "assert KillSwitch(db, halt).status().running".
    assert KillSwitch(db, halt).status().sources == [HaltSource.PROCESS_LATCH]


def test_hardlinked_halt_refuses_instead_of_reading_absent(tmp_path, monkeypatch):
    from core.safety import HaltSource, KillSwitch
    from tests._cp0708_service_worker import setup_enrollment

    db, halt = setup_enrollment(tmp_path / "data/s.db", tmp_path / "anchor/HALT", monkeypatch)
    other = tmp_path / "other"
    other.touch()
    try:
        os.link(other, halt)
    except OSError as exc:
        pytest.skip(f"hardlinks unavailable: {exc}")
    assert HaltSource.FAIL_CLOSED in KillSwitch(db, halt).status().sources


def test_sqlite_open_rejects_replacement_after_path_inventory(tmp_path, monkeypatch):
    import shutil
    import sqlite3

    from core.safety import HaltSource, KillSwitch
    from tests._cp0708_service_worker import setup_enrollment

    db, halt = setup_enrollment(tmp_path / "data/s.db", tmp_path / "anchor/HALT", monkeypatch)
    switch = KillSwitch(db, halt)
    replacement = db.with_name("replacement")
    shutil.copyfile(db, replacement)
    connect = sqlite3.connect

    def replace_at_open(database, **kwargs):
        if replacement.exists():
            os.replace(replacement, db)
        return connect(database, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", replace_at_open)
    status = switch.status()
    assert status.sources == [HaltSource.FAIL_CLOSED]
    assert "safety DB replaced at SQLite open boundary" in status.detail


@pytest.mark.skipif(sys.platform != "linux", reason="Linux /proc SQLite descriptor evidence")
def test_sqlite_open_rejects_replacement_even_if_path_is_restored(tmp_path, monkeypatch):
    import shutil
    import sqlite3
    from contextlib import contextmanager

    from core import safety, safety_binding as binding
    from tests._cp0708_service_worker import setup_enrollment, test_pin

    descriptor_identities = safety._sqlite_descriptor_identities
    verify_descriptor = safety.verify_sqlite_descriptor
    db, halt = setup_enrollment(tmp_path / "data/s.db", tmp_path / "anchor/HALT", monkeypatch)

    @contextmanager
    def pin_with_mount(path, **policy):
        with test_pin(path, **policy) as directory:
            fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
            try:
                directory.mount = binding.mount_id(fd)
                yield directory
            finally:
                os.close(fd)

    monkeypatch.setattr(binding, "pin_directory", pin_with_mount)
    monkeypatch.setattr(safety, "_sqlite_descriptor_identities", descriptor_identities)
    monkeypatch.setattr(safety, "verify_sqlite_descriptor", verify_descriptor)
    switch = safety.KillSwitch(db, halt)
    assert switch.status().running
    replacement = db.with_name("replacement")
    original = db.with_name("original")
    shutil.copyfile(db, replacement)
    connect = sqlite3.connect
    initial = db.stat()

    def swap_and_restore(database, **kwargs):
        db.rename(original)
        replacement.rename(db)
        try:
            return connect(database, **kwargs)
        finally:
            db.rename(replacement)
            original.rename(db)

    monkeypatch.setattr(sqlite3, "connect", swap_and_restore)
    # A pre-existing matching descriptor must not vouch for SQLite's open.
    with db.open("rb"):
        status = switch.status()
    assert db.stat().st_ino == initial.st_ino
    assert status.sources == [safety.HaltSource.FAIL_CLOSED]
    assert "no newly observed matching SQLite file descriptor" in status.detail


# ------------------------------------------------------------- primitive


def test_is_within_accepts_root_and_descendants(tmp_path):
    root = _real(tmp_path)
    child = _real(tmp_path / "a" / "b")
    assert pc.is_within(root, root) is True
    assert pc.is_within(child, root) is True


def test_is_within_strict_excludes_the_root_itself(tmp_path):
    root = _real(tmp_path)
    assert pc.is_within(root, root, strict=True) is False
    assert pc.is_within(_real(tmp_path / "a"), root, strict=True) is True


def test_is_within_compares_whole_components_not_string_prefix(tmp_path):
    a = _real(tmp_path / "ab")
    assert pc.is_within(_real(tmp_path / "abc" / "x"), a) is False
    assert pc.is_within(_real(tmp_path), a) is False


def test_is_within_handles_dotdot_prefixed_child_names(tmp_path):
    # The F-089 failure mode, now covered at the shared primitive.
    root = _real(tmp_path)
    assert pc.is_within(_real(tmp_path / "..secrets" / "x"), root, strict=True) is True


def test_is_within_ignores_extended_length_prefix_on_either_side(tmp_path):
    root = _real(tmp_path)
    child = _real(tmp_path / "a")
    assert pc.is_within("\\\\?\\" + child, root) is True
    assert pc.is_within(child, "\\\\?\\" + root) is True


def test_is_within_filesystem_root(tmp_path):
    # Use the root of tmp_path's own drive (or "/" on POSIX). os.path.abspath(os.sep)
    # is the root of the *current working directory's* drive on Windows, so this test
    # used to fail whenever --basetemp was on a different drive than the cwd; the
    # cross-drive case itself is pinned by test_is_within_different_drives_is_never_within.
    real = _real(tmp_path)
    fs_root = os.path.splitdrive(real)[0] + os.sep
    assert pc.is_within(real, fs_root) is True


@pytest.mark.skipif(sys.platform != "win32", reason="Windows drive semantics")
def test_is_within_different_drives_is_never_within():
    assert pc.is_within("D:\\x", "C:\\") is False
    assert pc.is_within("C:\\x", "D:\\x") is False


@pytest.mark.skipif(sys.platform != "win32", reason="normcase is identity on POSIX")
def test_comparisons_are_case_insensitive_on_windows(tmp_path):
    root = _real(tmp_path)
    assert pc.is_within(root.upper() + "\\x", root.lower()) is True
    assert pc.same_path(root.upper(), root.lower()) is True


def test_strip_extended_prefix_maps_drive_and_unc_forms():
    assert pc.strip_extended_prefix("\\\\?\\C:\\a") == "C:\\a"
    assert pc.strip_extended_prefix("\\\\?\\UNC\\srv\\share\\a") == "\\\\srv\\share\\a"
    assert pc.strip_extended_prefix("\\\\?\\unc\\srv\\share") == "\\\\srv\\share"
    assert pc.strip_extended_prefix("/plain/path") == "/plain/path"


@pytest.mark.skipif(sys.platform != "win32", reason="UNC semantics are Windows-only")
def test_extended_unc_form_is_the_same_location_as_plain_unc():
    # Fixed pre-review Windows nit: "\\?\UNC\srv\share" was not equated with
    # "\\srv\share", so containment wrongly rejected a legitimate path.
    ext = "\\\\?\\UNC\\srv\\share\\a\\b"
    assert pc.is_within(ext, "\\\\srv\\share\\a") is True
    assert pc.is_within("\\\\srv\\share\\a\\b", "\\\\?\\UNC\\srv\\share\\a") is True
    assert pc.is_within(ext, "\\\\srv\\share\\ab") is False
    assert pc.same_path("\\\\?\\UNC\\srv\\share", "\\\\srv\\share") is True


def test_comparable_is_identity_on_posix_paths():
    if os.name != "nt":
        assert pc.comparable("/A/b") == "/A/b"


# ------------------------------------------------------------ protection


def test_path_containment_is_protected_governance_state(tmp_path):
    assert "security/path_containment.py" in FORBIDDEN_RELATIVE
    guard = ScopeGuard(str(tmp_path))
    with pytest.raises(ScopeViolation):
        guard.check_path("security/path_containment.py")


def test_path_containment_imports_only_os():
    import ast
    import pathlib

    src = pathlib.Path(pc.__file__).read_text(encoding="utf-8")
    mods = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Import):
            mods |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module.split(".")[0])
    assert mods <= {"__future__", "os", "typing"}, mods


# ---------------------------------------------------------- call sites


@pytest.mark.skipif(sys.platform != "win32", reason="extended-length prefix is Windows-only")
def test_scope_guard_extended_prefix_cannot_dodge_the_governance_exclusion(tmp_path):
    # Deliberate CR-4 upgrade: exclusion membership now compares the same
    # comparable() form containment does.
    target = tmp_path / "core" / "safety.py"
    target.parent.mkdir(parents=True)
    target.write_text("x")
    guard = ScopeGuard(str(tmp_path))
    with pytest.raises(ScopeViolation):
        guard.check_path("\\\\?\\" + _real(target))


@pytest.mark.skipif(sys.platform != "win32", reason="extended-length prefix is Windows-only")
def test_scope_guard_allows_extended_prefix_path_inside_repo(tmp_path):
    # Fixed pre-review Windows nit: the pattern check's relpath() raised
    # ValueError ("\\?\C:" vs "C:" mounts) for a legitimate in-repo path.
    (tmp_path / "work").mkdir()
    guard = ScopeGuard(str(tmp_path))
    guard.check_path("\\\\?\\" + _real(tmp_path / "work" / "ok.txt"))


@pytest.mark.skipif(sys.platform != "win32", reason="extended-length prefix is Windows-only")
def test_scope_guard_extended_prefix_still_hits_protected_patterns(tmp_path):
    guard = ScopeGuard(str(tmp_path))
    with pytest.raises(ScopeViolation, match="protected pattern"):
        guard.check_path("\\\\?\\" + _real(tmp_path / "notes" / "autonomy_plan.txt"))
    with pytest.raises(ScopeViolation, match="escapes the workspace"):
        guard.check_path("\\\\?\\" + _real(tmp_path.parent / "elsewhere.txt"))


def test_scope_guard_sibling_with_shared_prefix_escapes(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    sibling = tmp_path / "repo-evil" / "f"
    guard = ScopeGuard(str(repo))
    with pytest.raises(ScopeViolation, match="escapes the workspace"):
        guard.check_path(str(sibling))


def test_executor_sandbox_rejects_escape_and_accepts_inside(tmp_path):
    from core.executor import _resolve_sandbox_target

    root = tmp_path / "sandbox"
    root.mkdir()
    inside = _resolve_sandbox_target(str(root), "ok.txt", _bypass_layer1_for_test=True)
    assert inside == _real(root / "ok.txt")
    assert _resolve_sandbox_target(
        str(root), os.path.join("..", "sandbox-evil", "x"), _bypass_layer1_for_test=True
    ) is None


@pytest.mark.skipif(sys.platform != "win32", reason="extended-length prefix is Windows-only")
def test_codex_dispatcher_rejects_workdir_equal_to_app_root_via_prefix_spelling(tmp_path):
    # SS208 reviewer observation: raw == missed the same location spelled once
    # with and once without the extended-length prefix.
    from core.codex_cli_dispatcher import CodexCliDispatcher

    root = _real(tmp_path)
    with pytest.raises(ValueError, match="app_root"):
        CodexCliDispatcher(workdir="\\\\?\\" + root, app_root=root, timeout_seconds=5.0)


@pytest.mark.skipif(sys.platform != "win32", reason="extended-length prefix is Windows-only")
def test_local_dispatcher_rejects_workdir_equal_to_app_root_via_prefix_spelling(tmp_path):
    from capabilities.local_dispatcher import LocalDispatcher

    root = _real(tmp_path)
    with pytest.raises(ValueError):
        LocalDispatcher(
            workdir="\\\\?\\" + root,
            app_root=root,
            db_path=str(tmp_path / "product_memory.db"),
            memory_namespace="mission-a",
        )


def test_local_dispatcher_is_ancestor_uses_components(tmp_path):
    from capabilities.local_dispatcher import _is_ancestor

    a = _real(tmp_path / "ab")
    assert _is_ancestor(a, _real(tmp_path / "abc")) is False
    assert _is_ancestor(a, a) is False
    assert _is_ancestor(_real(tmp_path), a) is True
