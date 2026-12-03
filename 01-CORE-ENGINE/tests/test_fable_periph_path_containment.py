"""A3 (fable squad 2026-10-18) -- additional edge cases for the shared
containment primitive `security/path_containment.py` (CR-4 / F-075).

PROPOSAL tests: new file only; no product code changed. Complements
tests/test_path_containment.py (which already covers component-aware
comparison, `..name` children, `\\\\?\\` on either side, drive mismatch, UNC
extended form, case on Windows and the filesystem root).
"""
import os
import sys

import pytest

from security import path_containment as pc

WINDOWS = sys.platform == "win32"


def _real(p):
    return os.path.realpath(str(p))


def _make_junction(target, link):
    """Directory junction (Windows). Needs no symlink privilege."""
    import _winapi

    _winapi.CreateJunction(str(target), str(link))


# ------------------------------------------------------------- strip/compare


def test_strip_extended_prefix_strips_exactly_one_prefix():
    # A doubled prefix is not a valid Win32 path; the primitive must not
    # "helpfully" peel repeated prefixes (that would equate two different
    # strings with one location without the filesystem agreeing).
    doubled = "\\\\?\\\\\\?\\C:\\a"
    assert pc.strip_extended_prefix(doubled) == "\\\\?\\C:\\a"


def test_strip_extended_prefix_requires_unc_separator():
    # "\\?\UNCX\..." is not the UNC form; only the generic prefix is removed.
    assert pc.strip_extended_prefix("\\\\?\\UNCX\\a") == "UNCX\\a"


def test_strict_mode_treats_prefix_spelled_root_as_the_root_itself(tmp_path):
    # strict=True must compare in comparable() form: the same directory
    # spelled with the extended-length prefix is the root, not a descendant.
    root = _real(tmp_path)
    assert pc.is_within("\\\\?\\" + root, root, strict=True) is False
    assert pc.is_within(root, "\\\\?\\" + root, strict=True) is False
    assert pc.same_path("\\\\?\\" + root, root) is True


def test_parent_is_never_within_child(tmp_path):
    root = _real(tmp_path / "a")
    assert pc.is_within(_real(tmp_path), root) is False
    assert pc.is_within(_real(tmp_path), root, strict=True) is False


@pytest.mark.skipif(WINDOWS, reason="POSIX: normcase is identity, so case is significant")
def test_posix_comparison_is_case_sensitive():
    # Deployment target (ext4) is case-sensitive: /Srv and /srv differ.
    assert pc.same_path("/srv/Jarvis", "/srv/jarvis") is False
    assert pc.is_within("/srv/JARVIS/core/x", "/srv/jarvis") is False
    assert pc.is_within("/srv/jarvis/core/x", "/srv/jarvis") is True


@pytest.mark.skipif(not WINDOWS, reason="Windows separator normalisation")
def test_windows_mixed_separators_compare_equal(tmp_path):
    root = _real(tmp_path)
    assert pc.is_within(root.replace("\\", "/") + "/x/y", root) is True
    assert pc.same_path(root.replace("\\", "/"), root) is True


@pytest.mark.skipif(not WINDOWS, reason="UNC semantics are Windows-only")
def test_unc_share_boundary_is_component_aware():
    assert pc.is_within("\\\\srv\\share\\a", "\\\\srv\\share") is True
    assert pc.is_within("\\\\srv\\sharex\\a", "\\\\srv\\share") is False
    assert pc.is_within("\\\\SRV\\SHARE\\a", "\\\\srv\\share") is True


# -------------------------------------------------------------------- resolve


def test_resolve_joins_relative_onto_base_and_ignores_base_for_absolute(tmp_path):
    base = _real(tmp_path)
    assert pc.resolve("a", base) == os.path.join(base, "a")
    other = _real(tmp_path / "elsewhere")
    assert pc.resolve(other, base) == other


def test_resolve_collapses_traversal_before_containment(tmp_path):
    base = _real(tmp_path / "root")
    escaped = pc.resolve(os.path.join("sub", "..", "..", "out"), base)
    assert escaped == os.path.join(_real(tmp_path), "out")
    assert pc.is_within(escaped, base) is False


def test_resolve_follows_symlink_out_of_root(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    link = root / "link"
    try:
        os.symlink(str(outside), str(link), target_is_directory=True)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"host cannot create symlinks (no privilege): {exc}")
    resolved = pc.resolve(os.path.join("link", "f.txt"), _real(root))
    assert resolved == os.path.join(_real(outside), "f.txt")
    assert pc.is_within(resolved, _real(root)) is False


@pytest.mark.skipif(not WINDOWS, reason="directory junctions are Windows-only")
def test_resolve_follows_directory_junction_out_of_root(tmp_path):
    # A junction needs no privilege on Windows, so this is the realistic
    # dev-host escape primitive; resolve() must see through it.
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    link = root / "j"
    _make_junction(outside, link)
    resolved = pc.resolve(os.path.join("j", "f.txt"), _real(root))
    assert pc.same_path(resolved, os.path.join(_real(outside), "f.txt"))
    assert pc.is_within(resolved, _real(root)) is False


def test_resolve_does_not_see_hardlinks_documented_reason_for_identity_check(tmp_path):
    # Characterisation: realpath() cannot collapse a hardlink onto its other
    # name. This is why ScopeGuard/LocalDispatcher add device+inode or
    # st_nlink checks on top of this primitive; if this ever changes the
    # callers' extra checks stay correct, but the premise should be revisited.
    a = tmp_path / "a.txt"
    a.write_text("x")
    b = tmp_path / "b.txt"
    try:
        os.link(str(a), str(b))
    except OSError as exc:
        pytest.skip(f"host cannot create hardlinks: {exc}")
    assert pc.same_path(pc.resolve(str(a)), pc.resolve(str(b))) is False
    assert os.path.samefile(str(a), str(b))
