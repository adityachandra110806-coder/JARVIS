"""Tests for security/protected_state_registry.py (Tranche 1, F-001/F-004/F-005).

Two concerns are tested separately, per the Council ruling this module's
design (campaigns/T1-remediation/G0-design.md) was built against:

1. The registry's own content is internally consistent (matches
   security.scope_guard.FORBIDDEN_RELATIVE exactly, resolves the runtime
   paths each owning module actually opens).
2. An INDEPENDENT scanner -- one that does not consult this registry to
   decide what to look for -- can still discover persistent-state literals
   in source text and flag any the registry does not account for. This is
   the drift-detection mechanism Council required: a test that only checks
   the registry against itself cannot catch an omission from the registry.
"""

import os


from core.mission_runner import LEDGER_FILENAME, RECOVERY_GUARD_FILENAME
from core.persistent_recovery_authorizer import RECOVERY_AUTHORIZER_STATE_FILENAME
from infrastructure.persistent_guards import RECOVERY_CLAIM_STATE_FILENAME
from security.protected_state_registry import (
    Classification,
    KNOWN_FILENAMES,
    audit_checkpoint_paths,
    discover_undeclared_persistent_state_literals,
    resolve_runtime_protected_paths,
    safety_protected_paths,
    source_protected_relative_paths,
    unresolved_artifacts,
)
from security.scope_guard import FORBIDDEN_RELATIVE

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_safety_registry_uses_manifest_paths_and_all_sqlite_sidecars(tmp_path, monkeypatch):
    from core import safety_binding
    from tests._cp0708_service_worker import setup_enrollment

    db, halt = setup_enrollment(tmp_path / "custom/state.sqlite3", tmp_path / "anchor/HALT",
                               monkeypatch)
    paths = set(safety_protected_paths(safety_binding.load_binding()))
    assert {str(db), str(halt), str(halt.parent / safety_binding.MANIFEST),
            f"{db}.witness", f"{db}-wal", f"{db}-shm", f"{db}-journal"} <= paths
    assert str(halt.parent / "RESTART_BLOCK") in paths
    assert str(halt.parent / "INSTALLED") in paths


# --------------------------------------------- registry / scope_guard lockstep

def test_source_artifacts_match_forbidden_relative_exactly():
    """The classification record and the enforcement list must never drift
    apart -- see the module docstrings on why they are two separate lists
    rather than one importing the other (avoiding a mission_runner <->
    scope_guard import cycle)."""
    assert set(source_protected_relative_paths()) == set(FORBIDDEN_RELATIVE)


def test_stale_tools_registry_path_is_gone_and_real_registry_is_protected():
    assert "tools/registry.py" not in FORBIDDEN_RELATIVE, (
        "F-001: this path does not exist in the repository; protecting it "
        "protects nothing"
    )
    assert "core/tool_registry.py" in FORBIDDEN_RELATIVE
    assert "core/mission_runner.py" in FORBIDDEN_RELATIVE
    assert "security/protected_state_registry.py" in FORBIDDEN_RELATIVE


# ------------------------------------------------------- runtime resolution

def test_resolve_runtime_protected_paths_covers_every_protected_artifact(tmp_path):
    data_dir = str(tmp_path)
    resolved = set(resolve_runtime_protected_paths(data_dir))
    expected = {
        os.path.join(data_dir, LEDGER_FILENAME),
        os.path.join(data_dir, RECOVERY_GUARD_FILENAME),
        os.path.join(data_dir, RECOVERY_CLAIM_STATE_FILENAME),
        os.path.join(data_dir, RECOVERY_AUTHORIZER_STATE_FILENAME),
        os.path.join(data_dir, "f108_attempts.sqlite3"),
        os.path.join(data_dir, "f108_attempts.sqlite3-journal"),
        os.path.join(data_dir, "f108_secrets"),
        # F-002 Track 2B (fix1215 C2): ObjectionLog's store under JARVIS_DATA/objections.
        *(os.path.join(data_dir, "objections", name) for name in (
            "objections.checkpoint", "objections.checkpoint.lock",
            "objections.sqlite3", "objections.sqlite3-wal", "objections.sqlite3-shm",
            "objection_state.sqlite3", "objection_state.sqlite3-wal",
            "objection_state.sqlite3-shm", "objections.pending",
            "objections.pending.tmp")),
    }
    assert resolved == expected


def test_unresolved_artifacts_are_explicit_not_silently_dropped():
    ids = {a.artifact_id for a in unresolved_artifacts()}
    assert ids == {
        "decision_ledger",
        "campaign_state_cli_admin_db",
    }
    for artifact in unresolved_artifacts():
        assert artifact.classification is Classification.UNRESOLVED
        assert artifact.resolve is None
        assert artifact.rationale, "every UNRESOLVED entry must explain why"


def test_audit_checkpoint_paths_mirror_audit_log_derivation():
    """Must match core.audit_log.AuditLog's own f"{db_path}.checkpoint" /
    f"{checkpoint_path}.lock" derivation exactly -- these are two different
    modules computing the same path, and only a test pins them together."""
    audit_db = os.path.join("some", "dir", "jarvis_audit.db")
    paths = audit_checkpoint_paths(audit_db)
    assert paths == [
        os.path.join("some", "dir", "jarvis_audit.db.checkpoint"),
        os.path.join("some", "dir", "jarvis_audit.db.checkpoint.lock"),
    ]


# --------------------------------------------------- independent discovery

def test_no_undeclared_persistent_state_literals_in_repo():
    """The scanner does not read this registry to decide what counts as a
    candidate -- it pattern-matches source text directly. If this fails,
    either classify the newly-discovered artifact in protected_state_registry
    or extend KNOWN_FILENAMES with a documented rationale; do not silence it
    by narrowing the scanner's pattern."""
    undeclared = discover_undeclared_persistent_state_literals([
        os.path.join(REPO_ROOT, "core"),
        os.path.join(REPO_ROOT, "infrastructure"),
        os.path.join(REPO_ROOT, "security"),
    ])
    assert not undeclared, f"unclassified persistent-state literals found: {sorted(undeclared)}"


def test_scanner_flags_a_newly_introduced_unregistered_artifact(tmp_path):
    """Proves the mechanism actually fails on drift, not merely passes today.
    A synthetic module with an unregistered jarvis_*.db-style constant must
    be caught by the same scanner used above."""
    fixture_dir = tmp_path / "fake_pkg"
    fixture_dir.mkdir()
    (fixture_dir / "new_store.py").write_text(
        'STATE_FILENAME = "jarvis_test_unregistered.db"\n',
        encoding="utf-8",
    )

    undeclared = discover_undeclared_persistent_state_literals([str(fixture_dir)])

    literals = {literal for _path, literal in undeclared}
    assert "jarvis_test_unregistered.db" in literals


def test_scanner_flags_a_newly_introduced_unregistered_sqlite3_artifact(tmp_path):
    """Proves the scanner discovers unregistered .sqlite3 filename literals."""
    assert "some_unregistered_store.sqlite3" not in KNOWN_FILENAMES
    fixture_dir = tmp_path / "fake_sqlite3_pkg"
    fixture_dir.mkdir()
    fixture_file = fixture_dir / "new_store.py"
    fixture_file.write_text(
        'DB_FILENAME = "some_unregistered_store.sqlite3"\n',
        encoding="utf-8",
    )

    undeclared = discover_undeclared_persistent_state_literals([str(fixture_dir)])

    assert (str(fixture_file), "some_unregistered_store.sqlite3") in undeclared


def test_scanner_ignores_a_registered_filename(tmp_path):
    """Sanity check on the scanner itself: a filename already in
    KNOWN_FILENAMES must not be flagged, so the drift test above isn't
    trivially passing because the scanner flags everything."""
    fixture_dir = tmp_path / "fake_pkg2"
    fixture_dir.mkdir()
    (fixture_dir / "existing_store.py").write_text(
        f'FILENAME = "{LEDGER_FILENAME}"\n',
        encoding="utf-8",
    )

    undeclared = discover_undeclared_persistent_state_literals([str(fixture_dir)])

    assert not undeclared


def test_scanner_ignores_registered_objection_database_filenames(tmp_path):
    """Both ObjectionLog databases are accounted for in the registry."""
    assert {"objections.sqlite3", "objection_state.sqlite3"} <= KNOWN_FILENAMES
    fixture_dir = tmp_path / "fake_objection_pkg"
    fixture_dir.mkdir()
    (fixture_dir / "existing_store.py").write_text(
        'DB_FILENAME = "objections.sqlite3"\n'
        'STATE_FILENAME = "objection_state.sqlite3"\n',
        encoding="utf-8",
    )

    undeclared = discover_undeclared_persistent_state_literals([str(fixture_dir)])

    assert not undeclared
