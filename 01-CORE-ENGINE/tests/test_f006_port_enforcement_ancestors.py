"""F-006 port (COUNCIL-fix1215-w1 item 13, narrowed scope): the ScopeGuard ownership and
ancestor write-exposure check, and the safety-DB disclosure.

Ownership and writability are simulated through two seams, so the same cases run on Windows and
on Linux: `os.access` (what this process may write) and `path_containment.current_euid` (who this
process is, compared with each object's real `st_uid`). Nothing here is evidence about a real
host: the result on a root-owned /srv/jarvis layout is UNVERIFIED-ON-HOST.

The safety-DB disclosure is added at bootstrap's reporting boundary (core.bootstrap.
disclose_safety_db_source): core/safety.py is byte-identical, because its hash is the D-T19
re-review trigger for jarvis-safety-enroll. The existing HALT binding regressions are in
tests/test_halt_parent.py and are unchanged."""
import os
import stat

import pytest

from core import bootstrap
from security import path_containment as pc
from security.scope_guard import FORBIDDEN_RELATIVE, ScopeGuard

ANCESTOR_NOTE = "(ancestor writable, owned by this process's account or unverifiable"


def _real(path):
    return os.path.realpath(str(path))


def _norm(path):
    return os.path.normcase(_real(path))


def _foreign(monkeypatch, sample):
    """This process is NOT the owner of anything created by the test."""
    monkeypatch.setattr(pc, "current_euid", lambda: os.stat(sample).st_uid + 1)


def _owner(monkeypatch, sample):
    """This process owns everything created by the test (as on a host where the governance
    files were never chowned away from the daemon account)."""
    monkeypatch.setattr(pc, "current_euid", lambda: os.stat(sample).st_uid)


def _writable_only(monkeypatch, *paths):
    allowed = {_norm(p) for p in paths}
    monkeypatch.setattr(os, "access",
                        lambda path, mode, **kw: os.path.normcase(os.fspath(path)) in allowed)


@pytest.fixture
def chain(tmp_path):
    """tmp/a/b/c/file: a protected file with three directories above it inside the sandbox."""
    leaf = tmp_path / "a" / "b" / "c"
    leaf.mkdir(parents=True)
    target = leaf / "file"
    target.write_text("x")
    return tmp_path, target


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "host" / "srv" / "app"
    for rel in FORBIDDEN_RELATIVE:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
    return root


# ------------------------------------------------------------------ path_containment.ancestor_write_exposure
def test_replacement_capable_ancestor_is_reported(chain, monkeypatch):
    tmp, target = chain
    _foreign(monkeypatch, target)
    _writable_only(monkeypatch, tmp / "a")            # the great-grandparent of the file
    assert [os.path.normcase(p) for p in pc.ancestor_write_exposure(str(target))] == [_norm(tmp / "a")]


def test_protected_ancestor_chain_reports_nothing(chain, monkeypatch):
    _, target = chain
    _foreign(monkeypatch, target)
    _writable_only(monkeypatch)                        # nothing is writable
    assert pc.ancestor_write_exposure(str(target)) == []


def test_immediate_parent_is_the_callers_job_not_an_ancestor(chain, monkeypatch):
    tmp, target = chain
    _foreign(monkeypatch, target)
    _writable_only(monkeypatch, tmp / "a" / "b" / "c")
    assert pc.ancestor_write_exposure(str(target)) == []


def test_ancestor_owned_by_this_account_is_exposed_even_when_not_writable(chain, monkeypatch):
    """The ownership gap: os.access() is False (mode 0555, say) but the owner can chmod it back."""
    tmp, target = chain
    _owner(monkeypatch, target)
    _writable_only(monkeypatch)
    exposed = [os.path.normcase(p) for p in pc.ancestor_write_exposure(str(target))]
    assert exposed[:2] == [_norm(tmp / "a" / "b"), _norm(tmp / "a")]


def test_unverifiable_ancestor_is_exposed(chain, monkeypatch):
    tmp, target = chain
    _foreign(monkeypatch, target)
    _writable_only(monkeypatch)
    blocked = _norm(tmp / "a")
    real_stat = os.stat

    def stat_with_denial(path, *args, **kwargs):
        if not isinstance(path, int) and os.path.normcase(os.fspath(path)) == blocked:
            raise PermissionError(13, "cannot examine", os.fspath(path))
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", stat_with_denial)
    assert [os.path.normcase(p) for p in pc.ancestor_write_exposure(str(target))] == [blocked]


def test_missing_bottom_directories_are_skipped_up_to_the_first_existing_ancestor(chain, monkeypatch):
    tmp, target = chain
    _foreign(monkeypatch, target)
    ghost = tmp / "a" / "missing1" / "missing2" / "file"
    _writable_only(monkeypatch)
    assert pc.ancestor_write_exposure(str(ghost)) == []
    _writable_only(monkeypatch, tmp / "a")
    assert [os.path.normcase(p) for p in pc.ancestor_write_exposure(str(ghost))] == [_norm(tmp / "a")]


def test_access_error_on_an_ancestor_is_exposed(chain, monkeypatch):
    tmp, target = chain
    _foreign(monkeypatch, target)

    def broken_access(path, mode, **kw):
        raise OSError("access check failed")

    monkeypatch.setattr(os, "access", broken_access)
    assert _norm(tmp / "a" / "b") in [os.path.normcase(p) for p in pc.ancestor_write_exposure(str(target))]


@pytest.mark.skipif(os.name == "nt", reason="needs a POSIX sticky directory (FIXED-UNVERIFIED-ON-LINUX)")
def test_sticky_ancestor_not_owned_with_foreign_child_is_not_exposed(chain, monkeypatch):
    """/tmp-style: writable and sticky, owned by someone else, and the child on the chain is not
    ours either, so this process cannot rename it. Without the sticky bit it is exposed."""
    tmp, target = chain
    sticky = tmp / "a"
    _foreign(monkeypatch, target)
    _writable_only(monkeypatch, sticky)
    os.chmod(sticky, 0o1777)
    assert pc.ancestor_write_exposure(str(target)) == []
    os.chmod(sticky, 0o777)
    assert pc.ancestor_write_exposure(str(target)) == [_real(sticky)]


def test_current_euid_is_none_without_geteuid(monkeypatch):
    monkeypatch.delattr(os, "geteuid", raising=False)
    assert pc.current_euid() is None
    assert pc.owned_by_this_process(os.stat(os.getcwd())) is False


# ------------------------------------------------------------------ ScopeGuard.enforcement_report
def test_scope_guard_protected_chain_is_enforced(repo, monkeypatch):
    _foreign(monkeypatch, repo)
    _writable_only(monkeypatch)
    report = ScopeGuard(str(repo)).enforcement_report()
    assert report["writable_governance_targets"] == []
    assert report["os_enforced"] is True and report["verdict"].startswith("ENFORCED")


def test_scope_guard_reports_a_replacement_capable_ancestor(repo, monkeypatch):
    """Every governance file and its directory are unwritable, but a directory two levels above
    the repository is writable: the repository can be renamed away and replaced."""
    _foreign(monkeypatch, repo)
    grandparent = repo.parent.parent                   # .../host
    _writable_only(monkeypatch, grandparent)
    report = ScopeGuard(str(repo)).enforcement_report()
    assert report["os_enforced"] is False and report["verdict"].startswith("ADVISORY ONLY")
    assert report["writable_governance_targets"] == [f"{_real(grandparent)}/ {ANCESTOR_NOTE} — parent can be replaced)"]


def test_scope_guard_reports_files_owned_by_this_account(repo, monkeypatch):
    """os.access() says not writable for everything, but this account owns the files."""
    _owner(monkeypatch, repo)
    _writable_only(monkeypatch)
    report = ScopeGuard(str(repo)).enforcement_report()
    assert report["os_enforced"] is False
    findings = report["writable_governance_targets"]
    target = _real(repo / "core" / "safety.py")
    assert f"{target} (owned by this process's account — it can make the file writable)" in findings
    assert f"{_real(repo / 'core')}/ (parent owned by this process's account — file can be replaced)" in findings
    assert any(item.startswith(f"{_real(repo)}/ {ANCESTOR_NOTE}") for item in findings)


def test_scope_guard_reports_a_parent_it_cannot_examine(repo, monkeypatch):
    """os.path.isdir() used to swallow the error and the parent was silently not counted."""
    _foreign(monkeypatch, repo)
    _writable_only(monkeypatch)
    blocked = os.path.normcase(_real(repo / "security"))
    real_stat = os.stat

    def stat_with_denial(path, *args, **kwargs):
        if not isinstance(path, int) and os.path.normcase(os.fspath(path)) == blocked:
            raise PermissionError(13, "cannot examine", os.fspath(path))
        return real_stat(path, *args, **kwargs)

    guard = ScopeGuard(str(repo))
    monkeypatch.setattr(os, "stat", stat_with_denial)
    report = guard.enforcement_report()
    assert report["os_enforced"] is False
    assert any(item.startswith(f"{_real(repo / 'security')}/ (cannot verify write-protection:")
               for item in report["writable_governance_targets"])


def test_scope_guard_reports_a_safety_parent_owned_by_this_account(repo, tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir()
    db = state / "jarvis_safety.db"
    db.write_text("x")
    _owner(monkeypatch, repo)
    _writable_only(monkeypatch)
    report = ScopeGuard(str(repo), safety_paths=[str(db)]).enforcement_report()
    assert report["os_enforced"] is False
    assert f"{os.path.abspath(str(state))}/ (safety parent owned by this process's account)" in \
        report["writable_governance_targets"]


# ------------------------------------------------------------------ safety-DB disclosure
@pytest.fixture
def db(tmp_path):
    store = tmp_path / "host" / "store"
    store.mkdir(parents=True)
    path = store / "jarvis_safety.db"
    path.write_text("x")
    return path


def test_safety_db_source_enforced_for_a_protected_chain(db, monkeypatch):
    _foreign(monkeypatch, db)
    _writable_only(monkeypatch)
    assert pc.write_protected_from_this_process(str(db)) is True


@pytest.mark.parametrize("writable", ["db", "store", "host"])
def test_safety_db_source_not_enforced_when_the_db_or_a_directory_above_is_writable(db, monkeypatch, writable):
    _foreign(monkeypatch, db)
    _writable_only(monkeypatch, {"db": db, "store": db.parent, "host": db.parent.parent}[writable])
    assert pc.write_protected_from_this_process(str(db)) is False


def test_safety_db_source_not_enforced_when_owned_by_this_account(db, monkeypatch):
    _owner(monkeypatch, db)
    _writable_only(monkeypatch)
    assert pc.write_protected_from_this_process(str(db)) is False


def test_safety_db_source_not_enforced_when_absent_or_unverifiable(db, monkeypatch):
    _foreign(monkeypatch, db)
    _writable_only(monkeypatch)
    assert pc.write_protected_from_this_process(str(db.parent / "absent.db")) is False
    assert pc.write_protected_from_this_process(None) is False
    real_stat = os.stat

    def denied(path, *args, **kwargs):
        if not isinstance(path, int) and os.path.normcase(os.fspath(path)) == _norm(db.parent):
            raise PermissionError(13, "cannot examine", os.fspath(path))
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", denied)
    assert pc.write_protected_from_this_process(str(db)) is False


def test_store_directory_that_is_not_a_directory_is_not_enforced(db, monkeypatch):
    _foreign(monkeypatch, db)
    _writable_only(monkeypatch)
    real_stat = os.stat
    fake = os.stat_result((stat.S_IFREG | 0o644, 0, 0, 1, real_stat(str(db)).st_uid, 0, 0, 0, 0, 0))

    def not_a_dir(path, *args, **kwargs):
        if not isinstance(path, int) and os.path.normcase(os.fspath(path)) == _norm(db.parent):
            return fake
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", not_a_dir)
    assert pc.write_protected_from_this_process(str(db)) is False


# ------------------------------------------------------------------ bootstrap's reporting boundary
ENFORCED = {"halt_file": "/etc/jarvis/HALT", "os_enforced": True,
            "verdict": "ENFORCED: protected HALT passed local identity and writability checks"}


def test_disclosure_qualifies_an_enforced_halt_when_the_safety_db_is_writable(db, monkeypatch):
    _foreign(monkeypatch, db)
    _writable_only(monkeypatch, db)
    report = bootstrap.disclose_safety_db_source(ENFORCED, str(db))
    assert report["safety_db_source_enforced"] is False
    assert report["os_enforced"] is True                                 # HALT meaning unchanged
    assert report["verdict"] == ENFORCED["verdict"] + " | " + bootstrap.SAFETY_DB_SOURCE_NOTE
    assert report["verdict"].startswith("ENFORCED") and "advisory" in report["verdict"]
    assert ENFORCED["verdict"].endswith("writability checks")            # the input is not mutated
    assert "safety_db_source_enforced" not in ENFORCED


def test_disclosure_leaves_the_verdict_alone_for_a_protected_safety_db(db, monkeypatch):
    _foreign(monkeypatch, db)
    _writable_only(monkeypatch)
    report = bootstrap.disclose_safety_db_source(ENFORCED, str(db))
    assert report == {**ENFORCED, "safety_db_source_enforced": True}


@pytest.mark.parametrize("db_path", [None, "relative-and-absent.db"])
def test_disclosure_never_raises_and_never_changes_an_advisory_report(db_path, monkeypatch):
    advisory = {"os_enforced": False, "verdict": "ADVISORY ONLY: this process can modify its own halt file."}
    report = bootstrap.disclose_safety_db_source(advisory, db_path)
    assert report == {**advisory, "safety_db_source_enforced": False}


def test_preflight_carries_the_disclosure_and_keeps_its_blockers(tmp_path, monkeypatch):
    """The real Runtime.preflight(): the kill-switch section carries the new key, and the
    check values and blockers are exactly what the switch's own report gives."""
    from tests._cp0708_service_worker import setup_enrollment

    app, data, halt_dir = tmp_path / "app", tmp_path / "data", tmp_path / "halt"
    (app / "workspace").mkdir(parents=True)
    data.mkdir()
    halt_dir.mkdir()
    for key, value in {"JARVIS_HOME": tmp_path, "JARVIS_APP": app, "JARVIS_WORKSPACE": app / "workspace",
                       "JARVIS_DATA": data, "JARVIS_HALT_FILE": halt_dir / "HALT",
                       "JARVIS_SAFETY_DB": data / "jarvis_safety.db",
                       "JARVIS_AUTONOMY_DB": data / "jarvis_autonomy.db",
                       "JARVIS_AUDIT_DB": data / "jarvis_audit.db"}.items():
        monkeypatch.setenv(key, str(value))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    setup_enrollment(data / "jarvis_safety.db", halt_dir / "HALT", monkeypatch)
    rt = bootstrap.Runtime()
    own = rt.kill_switch.enforcement_report()
    report = rt.preflight()
    assert report["kill_switch"]["safety_db_source_enforced"] is False   # a test store this process can write
    assert report["checks"]["kill_switch_os_enforced"] is own["os_enforced"]
    added = {"safety_db_source_enforced", "host_root_boundary", "enforced_against"}   # the last two: item 10
    assert {k: v for k, v in report["kill_switch"].items() if k not in added} == own
    assert f"kill switch is advisory: {own['verdict']}" in report["blockers"]
    assert report["go"] is False