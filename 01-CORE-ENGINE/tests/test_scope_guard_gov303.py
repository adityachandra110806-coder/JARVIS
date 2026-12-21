"""JV-GOV-303 (COUNCIL-fix1215-w3 item 5 (a)): ScopeGuard Layer 2 protects the
remaining gate chokepoint files, the deploy/ tree as a component-aware
prefix, and every ancestor directory of a protected file or prefix.

(c), a separate write root, is deferred by the ruling; the guard is still
rooted at the app tree here.
"""

import os

import pytest

from security.scope_guard import FORBIDDEN_RELATIVE, ScopeGuard, ScopeViolation

NEW_CHOKEPOINT_FILES = (
    "core/plan_safety.py",
    "core/route_entrypoint.py",
    "core/recovery_executor.py",
    "core/codex_cli_dispatcher.py",
    "core/f108_clock.py",
    "core/f108_errors.py",
    "core/f108_launcher.py",
    "core/f108_output.py",
    "core/f108_supervision.py",
    "core/f108_worker.py",
    "infrastructure/guards.py",
    "infrastructure/persistent_guards.py",
)


@pytest.fixture
def app(tmp_path):
    root = tmp_path / "app"
    root.mkdir()
    return root


@pytest.mark.parametrize("rel", NEW_CHOKEPOINT_FILES)
def test_scope_refuses_chokepoint_files(app, rel):
    assert rel in FORBIDDEN_RELATIVE
    with pytest.raises(ScopeViolation):
        ScopeGuard(str(app)).check_path(rel)


@pytest.mark.parametrize("rel", [
    "core", "core/", "security", "configs", "infrastructure", "agents",
    "jarvis_platform", "jarvis_platform/approval", ".",
])
def test_scope_refuses_protected_ancestor_dirs(app, rel):
    with pytest.raises(ScopeViolation):
        ScopeGuard(str(app)).check_path(rel)


def test_scope_refuses_protected_ancestor_dir_by_absolute_and_dotted_path(app):
    guard = ScopeGuard(str(app))
    with pytest.raises(ScopeViolation):
        guard.check_path(str(app / "core"))
    with pytest.raises(ScopeViolation):
        guard.check_path("workspace/../core")
    with pytest.raises(ScopeViolation):
        guard.check_path(str(app))


@pytest.mark.parametrize("rel", [
    "deploy",
    "deploy/",
    "deploy/state/jarvis-state-tripwire",
    "deploy/nightshift/jarvis-rootless-docker.service",
    "deploy/new/dir/file.sh",
])
def test_scope_refuses_deploy_tree(app, rel):
    with pytest.raises(ScopeViolation):
        ScopeGuard(str(app)).check_path(rel)


def test_scope_covers_both_deployment_roots(tmp_path):
    """01-CORE-ENGINE/deploy is deploy/ under the app root; the repository-root
    deploy/ is outside the app root (refused as an escape) and is deploy/ under
    a guard rooted at the repository root."""
    repo = tmp_path / "repo"
    app = repo / "01-CORE-ENGINE"
    app.mkdir(parents=True)
    app_guard = ScopeGuard(str(app))
    with pytest.raises(ScopeViolation):
        app_guard.check_path("deploy/state/jarvis-state-tripwire")
    with pytest.raises(ScopeViolation):
        app_guard.check_path("../deploy/nightshift/x.service")
    with pytest.raises(ScopeViolation):
        ScopeGuard(str(repo)).check_path("deploy/nightshift/x.service")


# FORBIDDEN_PATTERNS (autonomy, scope_guard, ...) still match by name; the
# lookalikes below avoid those words so they exercise only the prefix and
# ancestor comparison.
@pytest.mark.parametrize("rel", [
    "deploy2/x.sh",
    "deployment/x.sh",
    "deploy.txt",
    "core2/identity.py",
    "corex/plan_safety.py",
    "core/plan_safety.py.new",
    "core/route_entrypoint_notes.md",
    "configs2/permissions.yaml",
    "securityx/path_containment_notes.txt",
])
def test_scope_permits_prefix_lookalikes(app, rel):
    ScopeGuard(str(app)).check_path(rel)


@pytest.mark.parametrize("rel", ["workspace/x.py", "notes/a.txt", "workspace"])
def test_scope_permits_ordinary_path(app, rel):
    ScopeGuard(str(app)).check_path(rel)


def test_forbidden_prefixes_in_lockstep_with_registry():
    from security import protected_state_registry as registry
    from security import scope_guard

    assert set(scope_guard.FORBIDDEN_PREFIXES) == set(registry.source_protected_prefixes())
    assert "deploy/" in scope_guard.FORBIDDEN_PREFIXES
