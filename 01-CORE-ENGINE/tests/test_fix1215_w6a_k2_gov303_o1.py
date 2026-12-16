"""fix1215 W6a K2, COUNCIL-fix1215-w15 item 4 (GOV-303 observation O-1):
ScopeGuard's component-aware ancestor check also covers the registered
absolute HALT and safety-state paths, lexical and resolved. Disposable,
otherwise writable fixtures."""

import os

import pytest

from security.scope_guard import ScopeGuard, ScopeViolation


def _alias(target, link):
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        if os.name != "nt":
            pytest.skip("cannot create a directory alias here")
        import _winapi
        _winapi.CreateJunction(str(target), str(link))


@pytest.fixture
def world(tmp_path):
    app = tmp_path / "app"
    halt_dir = app / "etc" / "jarvis"
    safety_dir = app / "srv" / "jarvis" / "safety"
    halt_dir.mkdir(parents=True)
    safety_dir.mkdir(parents=True)
    halt = halt_dir / "HALT"
    halt.write_text("halt\n")
    db = safety_dir / "jarvis_safety.db"
    db.write_bytes(b"")
    guard = ScopeGuard(str(app), safety_paths=[str(halt), str(db), str(db) + ".witness"])
    return app, guard


@pytest.mark.parametrize("rel", [
    "etc/jarvis",            # HALT's immediate parent
    "etc",                   # a higher ancestor of HALT
    "srv/jarvis/safety",     # the safety store's immediate parent
    "srv/jarvis",            # a higher ancestor
    "srv",
    "etc/jarvis/",
    "srv/./jarvis/../jarvis/safety",
])
def test_o1_write_naming_a_safety_ancestor_is_refused(world, rel):
    app, guard = world
    with pytest.raises(ScopeViolation):
        guard.check_path(rel)
    with pytest.raises(ScopeViolation):
        guard.check_path(str(app / rel))


def test_o1_alias_resolving_to_a_protected_ancestor_is_refused(world):
    app, guard = world
    link = app / "innocent"
    _alias(app / "srv" / "jarvis", link)
    with pytest.raises(ScopeViolation):
        guard.check_path("innocent")


@pytest.mark.parametrize("rel", ["etc/jarvis2", "etc/jarvis2/HALT", "srv/jarvis/safety-old",
                                 "srv/jarvis/safetyx/f.db", "etc/jarvi"])
def test_o1_component_lookalikes_are_not_ancestors(world, rel):
    app, guard = world
    guard.check_path(rel)


def test_o1_ordinary_sibling_file_keeps_its_disposition(world):
    app, guard = world
    guard.check_path("etc/jarvis/notes.txt")
    guard.check_path("srv/jarvis/safety/readme.txt")


@pytest.mark.skipif(os.name == "nt", reason="POSIX resolves a symlink before '..'; Windows "
                    "collapses '..' first, so lexical and resolved never diverge this way")
def test_o1_lexical_candidate_against_resolved_registered_path(tmp_path):
    """The registered HALT path names an alias (app/alias -> app/real), so its
    lexical and resolved forms differ. A candidate whose lexical form is the
    resolved parent (app/real) but which resolves elsewhere inside the app
    was compared only with the lexical registered path before O-1."""
    app = tmp_path / "app"
    (app / "real").mkdir(parents=True)
    (app / "d1" / "d2").mkdir(parents=True)
    (app / "real" / "HALT").write_text("halt\n")
    os.symlink(app / "real", app / "alias", target_is_directory=True)
    os.symlink(app / "d1" / "d2", app / "x", target_is_directory=True)
    guard = ScopeGuard(str(app), safety_paths=[str(app / "alias" / "HALT")])
    with pytest.raises(ScopeViolation):
        guard.check_path("x/../real")
