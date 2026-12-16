"""A3 (fable squad 2026-10-18) -- ScopeGuard Layer 2 governance-file blocks:
every FORBIDDEN_RELATIVE entry, spelling variants, junction/symlink routes,
pattern scoping, check ordering, and the Layer 1 report's ENFORCED branch.

PROPOSAL tests: new file only; no product code changed. Complements
tests/test_h0.py and tests/test_path_containment.py.

Two Windows-only cases are kept as xfail(strict=True): on NTFS, a trailing
dot/space or a `::$DATA` stream suffix names the *same* file, but for a
governance path that does not exist yet `realpath()` leaves the suffix in
place, so the membership comparison misses it (was FINDING-CANDIDATE
A3-FC-1, now registered as F-120; the `.git/config` case is F-121).
"""
import os
import sys

import pytest

from security import scope_guard as sg
from security.scope_guard import FORBIDDEN_RELATIVE, ScopeGuard, ScopeViolation

WINDOWS = sys.platform == "win32"


def _real(p):
    return os.path.realpath(str(p))


def _touch(root, rel):
    full = os.path.join(str(root), *rel.split("/"))
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w") as f:
        f.write("governance")
    return full


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "workspace").mkdir(parents=True)
    return root


# ------------------------------------------------ every entry, every spelling


@pytest.mark.parametrize("rel", list(FORBIDDEN_RELATIVE))
@pytest.mark.parametrize("exists", [False, True], ids=["absent", "present"])
def test_every_forbidden_entry_is_blocked_in_four_spellings(repo, rel, exists):
    if exists:
        _touch(repo, rel)
    g = ScopeGuard(str(repo))
    native = os.path.join(*rel.split("/"))
    spellings = (
        rel,
        "./" + rel,
        "workspace/../" + rel,
        os.path.join(_real(repo), native),
    )
    for spelling in spellings:
        with pytest.raises(ScopeViolation, match="governance file"):
            g.check_path(spelling)
        assert g.is_allowed(spelling) is False


@pytest.mark.skipif(not WINDOWS, reason="NTFS is case-insensitive; ext4 is not")
@pytest.mark.parametrize("rel", list(FORBIDDEN_RELATIVE))
@pytest.mark.parametrize("exists", [False, True], ids=["absent", "present"])
def test_windows_case_variants_of_every_entry_are_blocked(repo, rel, exists):
    if exists:
        _touch(repo, rel)
    g = ScopeGuard(str(repo))
    for spelling in (rel.upper(), rel.swapcase()):
        with pytest.raises(ScopeViolation, match="governance file"):
            g.check_path(spelling)


_F120_REASON = (
    "F-120 (registered OPEN candidate; was A3-FC-1): for an ABSENT governance path, "
    "realpath() keeps a trailing dot or space, so check_path() allows e.g. "
    "'configs/services.yaml.' although writing it creates configs/services.yaml "
    "(Windows dev host only)")


@pytest.mark.skipif(not WINDOWS, reason="NTFS name normalisation")
@pytest.mark.parametrize("suffix", [".", " ", ". .", "::$DATA"],
                         ids=["dot", "space", "dot-space-dot", "data-stream"])
def test_windows_ntfs_aliases_of_existing_entry_are_blocked(repo, suffix):
    # When the governance file exists, realpath() canonicalises through the
    # opened handle, so these aliases collapse onto it and are blocked.
    _touch(repo, "core/safety.py")
    g = ScopeGuard(str(repo))
    with pytest.raises(ScopeViolation, match="governance file"):
        g.check_path("core/safety.py" + suffix)


@pytest.mark.skipif(not WINDOWS, reason="NTFS name normalisation")
@pytest.mark.parametrize("suffix", [
    pytest.param(".", id="dot", marks=pytest.mark.xfail(strict=True, reason=_F120_REASON)),
    pytest.param(" ", id="space", marks=pytest.mark.xfail(strict=True, reason=_F120_REASON)),
    pytest.param("::$DATA", id="data-stream", marks=pytest.mark.xfail(strict=True, reason=(
        "A3-FC-1 stream variant (NOT part of registered F-120, which records only the "
        "trailing dot/space cases): for an ABSENT governance path, realpath() keeps a "
        "'::$DATA' suffix, so check_path() allows 'configs/services.yaml::$DATA'; that "
        "it names the same file on NTFS is not separately established here"))),
])
def test_windows_ntfs_alias_of_absent_entry_is_blocked(repo, suffix):
    g = ScopeGuard(str(repo))
    with pytest.raises(ScopeViolation):
        g.check_path("configs/services.yaml" + suffix)


@pytest.mark.skipif(not WINDOWS, reason="NTFS name normalisation")
def test_windows_trailing_dot_write_really_lands_on_the_governance_name(repo):
    # Supporting evidence for A3-FC-1 (filesystem fact, not product logic):
    # the alias the guard allows above really creates the protected file.
    target = os.path.join(str(repo), "configs")
    os.makedirs(target)
    with open(os.path.join(target, "services.yaml."), "w") as f:
        f.write("x")
    assert os.listdir(target) == ["services.yaml"]


# ------------------------------------------------- junction / symlink routes


def _junction_or_symlink(target, link):
    if WINDOWS:
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
        return
    os.symlink(str(target), str(link), target_is_directory=True)


def test_directory_link_into_governance_directory_is_blocked(repo):
    gov = _touch(repo, "core/safety.py")
    link = os.path.join(str(repo), "workspace", "innocent_dir")
    try:
        _junction_or_symlink(os.path.dirname(gov), link)
    except OSError as exc:
        pytest.skip(f"host cannot create a directory link: {exc}")
    g = ScopeGuard(str(repo))
    with pytest.raises(ScopeViolation, match="governance file"):
        g.check_path("workspace/innocent_dir/safety.py")


def test_directory_link_out_of_the_repo_is_an_escape(repo, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    link = os.path.join(str(repo), "workspace", "out")
    try:
        _junction_or_symlink(outside, link)
    except OSError as exc:
        pytest.skip(f"host cannot create a directory link: {exc}")
    g = ScopeGuard(str(repo))
    with pytest.raises(ScopeViolation, match="escapes the workspace"):
        g.check_path("workspace/out/authorized_keys")


def test_repo_root_given_through_a_link_still_protects_the_real_files(repo, tmp_path):
    _touch(repo, "core/safety.py")
    alias = tmp_path / "alias_root"
    try:
        _junction_or_symlink(repo, alias)
    except OSError as exc:
        pytest.skip(f"host cannot create a directory link: {exc}")
    g = ScopeGuard(str(alias))
    with pytest.raises(ScopeViolation, match="governance file"):
        g.check_path(os.path.join(_real(repo), "core", "safety.py"))
    with pytest.raises(ScopeViolation, match="governance file"):
        g.check_path(os.path.join(str(alias), "core", "safety.py"))
    # Ordinary writes are allowed through either spelling of the root.
    g.check_path(os.path.join(str(alias), "workspace", "ok.txt"))
    g.check_path(os.path.join(_real(repo), "workspace", "ok.txt"))


# ---------------------------------------------------------- pattern scoping


def test_patterns_match_only_the_repo_relative_part(tmp_path):
    # A repo checked out under a directory whose NAME matches a protected
    # pattern must not have every write blocked (scope_guard.py:177-181).
    root = tmp_path / "jarvis-autonomy-kill_switch-scope_guard" / "repo"
    (root / "workspace").mkdir(parents=True)
    g = ScopeGuard(str(root))
    g.check_path("workspace/ordinary.txt")


@pytest.mark.parametrize("rel", [
    "notes/AUTONOMY.md",
    "lib/Kill_Switch_v2.py",
    "x/SCOPE_GUARD_copy.py",
    ".GIT/HOOKS/pre-push",
    "sub/.git/hooks/post-checkout",
])
def test_patterns_are_case_insensitive_and_match_anywhere_in_the_relative_path(repo, rel):
    g = ScopeGuard(str(repo))
    with pytest.raises(ScopeViolation, match="protected pattern"):
        g.check_path(rel)


@pytest.mark.xfail(strict=True, reason=(
    "F-121 (registered OPEN candidate; was A3-FC-2): .git/hooks/ is "
    "pattern-protected because hooks execute on commit, but .git/config is "
    "not; its core.hooksPath / core.fsmonitor settings can select a program "
    "that a later git operation using that facility executes"))
def test_git_config_is_protected_like_git_hooks(repo):
    g = ScopeGuard(str(repo))
    with pytest.raises(ScopeViolation):
        g.check_path(".git/config")


# ------------------------------------------------------------- check order


def test_forbidden_absolute_outside_repo_reports_runtime_state_not_escape(repo, tmp_path):
    runtime = tmp_path / "data" / "jarvis_audit.db"
    g = ScopeGuard(str(repo), forbidden_absolute=(str(runtime),))
    with pytest.raises(ScopeViolation, match="protected runtime state"):
        g.check_path(str(runtime))
    # An unrelated sibling of the runtime DB is just an escape.
    with pytest.raises(ScopeViolation, match="escapes the workspace"):
        g.check_path(str(tmp_path / "data" / "other.db"))


def test_extra_forbidden_entries_are_blocked_and_scanned(repo):
    g = ScopeGuard(str(repo), extra_forbidden=("configs/extra_policy.toml",))
    with pytest.raises(ScopeViolation, match="governance file"):
        g.check_path("workspace/../configs/extra_policy.toml")
    findings = g.scan_command("vim configs/EXTRA_POLICY.toml")
    assert any(f.matched == "configs/extra_policy.toml" for f in findings)
    # extra_forbidden adds to, never replaces, the built-in list.
    with pytest.raises(ScopeViolation, match="governance file"):
        g.check_path("core/safety.py")


def test_violation_message_names_the_operation(repo):
    g = ScopeGuard(str(repo))
    with pytest.raises(ScopeViolation, match="^scope_violation: delete to governance file"):
        g.check_path("core/safety.py", operation="delete")


def test_scope_violation_is_a_permission_error():
    assert issubclass(ScopeViolation, PermissionError)


# --------------------------------------------------------- layer 3 / layer 1


@pytest.mark.parametrize("command,needle", [
    ("sudo -n true", "sudo"),
    ("SYSTEMCTL restart jarvis", "systemctl"),
    ("setfacl -m u:x:rw f", "setfacl"),
    ("cp x core/SAFETY.py", "core/safety.py"),
])
def test_scan_command_flags_privilege_ops_and_governance_names(repo, command, needle):
    g = ScopeGuard(str(repo))
    assert any(f.matched == needle for f in g.scan_command(command))


def test_scan_command_clean_command_has_no_findings(repo):
    assert ScopeGuard(str(repo)).scan_command("ls workspace") == []


def test_enforcement_report_says_enforced_only_when_nothing_is_writable(repo, monkeypatch):
    # F-006 port (COUNCIL-fix1215-w1 item 13): this test isolates writability. The files belong to
    # the test user, so ownership is taken out here; it is covered in test_f006_port_enforcement_ancestors.py.
    monkeypatch.setattr("security.path_containment.current_euid", lambda: None)
    for rel in FORBIDDEN_RELATIVE:
        _touch(repo, rel)
    monkeypatch.setattr(sg.os, "access", lambda path, mode: False)
    report = ScopeGuard(str(repo)).enforcement_report()
    assert report["os_enforced"] is True
    assert report["writable_governance_targets"] == []
    assert report["verdict"].startswith("ENFORCED")


def test_enforcement_report_one_writable_parent_downgrades_to_advisory(repo, monkeypatch):
    # F-006 port (COUNCIL-fix1215-w1 item 13): this test isolates writability. The files belong to
    # the test user, so ownership is taken out here; it is covered in test_f006_port_enforcement_ancestors.py.
    monkeypatch.setattr("security.path_containment.current_euid", lambda: None)
    for rel in FORBIDDEN_RELATIVE:
        _touch(repo, rel)
    writable_parent = _real(os.path.join(str(repo), "core"))
    monkeypatch.setattr(
        sg.os, "access",
        lambda path, mode: os.path.normcase(path) == os.path.normcase(writable_parent))
    report = ScopeGuard(str(repo)).enforcement_report()
    assert report["os_enforced"] is False
    assert report["verdict"].startswith("ADVISORY ONLY")
    assert report["writable_governance_targets"] == [
        f"{writable_parent}/ (parent writable — file can be replaced)"
    ]
