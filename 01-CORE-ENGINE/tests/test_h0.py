import json
import multiprocessing
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from core.audit_log import ActionStatus, AuditLog, Phase
from core.autonomy import AutonomyDial, AutonomyLevel, AutonomyViolation
from core.identity import (
    CROCKFORD_ALPHABET, EntityType, IdMode, InvalidId, audit_ids, entity_of,
    is_canonical, is_legacy, migration_verdict, new_id, validate,
)
from core.safety import HaltSource, KillSwitch, SystemHalted, abort_or_finish
from security.scope_guard import ScopeGuard, ScopeViolation
from tests._cp0708_service_worker import setup_enrollment


def _audit_process_writer(db_path, count, results):
    log = AuditLog(db_path)
    errors = []
    for i in range(count):
        try:
            log.record_intent(
                f"p{os.getpid()}_{i}", "agent", "tool", {"i": i}
            )
        except BaseException as exc:  # noqa: BLE001 - evidence crosses processes
            errors.append(f"{type(exc).__name__}: {exc}")
    log.close()
    results.put((count - len(errors), errors))


def _hold_checkpoint_lock(db_path, ready):
    log = AuditLog(db_path)
    with log._checkpoint_lock():
        ready.set()
        time.sleep(60)


@pytest.fixture
def tmp():
    return tempfile.mkdtemp()


# ============================================================ 1.1 kill switch

def _enrolled(tmp, monkeypatch, db_name="s.db", *, create=True):
    return setup_enrollment(Path(tmp) / "data" / db_name, Path(tmp) / "halt" / "HALT",
                            monkeypatch, create=create)


def test_bare_install_refuses(tmp, monkeypatch):
    db, halt = _enrolled(tmp, monkeypatch, create=False)
    ks = KillSwitch(db, halt)
    # Prior expectation: "assert ks.status().running", then "ks.assert_running()".
    assert ks.status().halted
    with pytest.raises(SystemHalted):
        ks.assert_running()
    assert not db.exists()
    assert not Path(f"{db}.witness").exists()


def test_halt_file_presence_halts(tmp, monkeypatch):
    db, halt = _enrolled(tmp, monkeypatch)
    ks = KillSwitch(db, halt)
    open(halt, "w").close()
    st = ks.status()
    assert st.halted and HaltSource.HALT_FILE in st.sources
    with pytest.raises(SystemHalted):
        ks.assert_running("dispatch")


def test_trip_persists_and_halts(tmp, monkeypatch):
    db, halt = _enrolled(tmp, monkeypatch)
    ks = KillSwitch(db, halt)
    assert ks.trip("operator halted").code == "TRIPPED"
    assert ks.status().halted
    fresh = KillSwitch(db, halt)
    assert fresh.status().halted, "trip must survive a process restart"


# F-047 (P6/P7 remediation, HANDOVER.md SS151/SS152): the test above proves
# only that a trip() round-trips through the DB/file within one OS process --
# `fresh = KillSwitch(db, halt)` is constructed in the SAME process
# immediately after tripping the original instance. Every other A0-A5
# durable-state layer this repository's P6 pass checked (campaign_state,
# decision_ledger, idempotency, recovery_guard, eligibility_streak, a5_gate)
# has at least one genuine os._exit-based subprocess-kill test using this
# repo's own established tests/_<name>_worker.py pattern (see
# tests/test_a5_gate.py's test_resume_after_real_subprocess_kill_reconstructs_streak
# and tests/_a5_gate_restart_worker.py) -- KillSwitch, arguably the single
# most safety-critical durable-state claim in the entire repo, did not.
# Council's authorized remediation scope (HANDOVER.md SS152, verbatim):
# "preserve the existing test; add genuine subprocess death and
# fresh-process reconstruction evidence. State the exact crash boundary
# proven." The test above is left untouched, per that instruction.

REPO_ROOT = Path(__file__).resolve().parent.parent
KILLSWITCH_WORKER = REPO_ROOT / "tests" / "_killswitch_restart_worker.py"


def test_trip_persists_across_real_subprocess_kill(tmp, monkeypatch):
    """F-047: real subprocess hard-kill, not same-process object recreation --
    mirrors tests/test_a5_gate.py's
    test_resume_after_real_subprocess_kill_reconstructs_streak methodology
    exactly (tests/_a5_gate_restart_worker.py's own real-restart precedent).

    Exact crash boundary proven: a trip() call that has already returned
    (confirmed in-worker via its own status().halted check, printed before
    the crash) survives a real process death -- os._exit(137) in a
    subprocess, not a caught exception, not a graceful shutdown, not a
    same-process object recreation. Mid-write interruption has separate tests.
    """
    db, halt = _enrolled(tmp, monkeypatch)

    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    argv = [sys.executable, str(KILLSWITCH_WORKER), db, halt, "operator halted (subprocess)"]
    proc = subprocess.run(
        argv, cwd=str(REPO_ROOT), env=env,
        capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode == 137, (proc.stdout, proc.stderr)  # real hard kill, not 0
    assert "TRIPPED halted=True" in proc.stdout, (proc.stdout, proc.stderr)

    # Genuinely fresh instance in THIS process, opened only after the worker
    # process has actually terminated -- no simulation, no shared object.
    fresh = KillSwitch(db, halt)
    st = fresh.status()
    assert st.halted, "trip must survive a real process restart, not just object recreation"
    assert HaltSource.DATABASE in st.sources
    assert HaltSource.WITNESS in st.sources
    verify_argv = [sys.executable, str(REPO_ROOT / "tests" / "_cp0708_service_worker.py"),
                   "emulated-refusal", db, halt]
    assert subprocess.run(verify_argv, cwd=REPO_ROOT, env=env, timeout=30).returncode == 78
    with pytest.raises(SystemHalted):
        fresh.assert_running("post-subprocess-kill restart check")


def test_latch_is_one_way_within_the_process(tmp, monkeypatch):
    db, halt = _enrolled(tmp, monkeypatch)
    ks = KillSwitch(db, halt)
    open(halt, "w").close()
    assert ks.status().halted
    os.remove(halt)          # JARVIS deletes the halt file mid-run
    assert ks.status().halted, "removing the halt file must not un-halt a running process"


def test_halt_file_permission_error_fails_closed(tmp, monkeypatch):
    """F-007 (Tranche 1): a halt file that exists but cannot be stat'ed must
    fail closed, never read as absent.

    Prior implementation called os.path.exists(self.halt_file) inside a
    try/except. CPython's os.path.exists() internally catches
    (OSError, ValueError) and returns False rather than raising, so a
    PermissionError from stat() could never reach that except clause --
    this regression proves that failure mode directly by patching os.stat
    (which the fixed implementation calls directly and which DOES raise)
    rather than os.path.exists (which would prove nothing about the fix).
    """
    db, halt = _enrolled(tmp, monkeypatch)
    ks = KillSwitch(db, halt)

    # Healthy DB, unlatched process, halt file genuinely absent: no other
    # halt source can mask the defect this test targets.
    assert not ks.status().halted

    real_stat = os.stat

    def _denies_halt_file(path, *args, **kwargs):
        if os.fspath(path) == str(halt):
            raise PermissionError(13, "Permission denied", halt)
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", _denies_halt_file)
    st = ks.status()
    assert st.halted, "a permission-denied halt file must fail closed, not read as absent"
    assert HaltSource.FAIL_CLOSED in st.sources
    monkeypatch.setattr(os, "stat", real_stat)
    # status() latches on ANY detected halt source, including a transient
    # FAIL_CLOSED (test_latch_is_one_way_within_the_process above pins this
    # same one-way behavior for HALT_FILE) -- so once the fault has been
    # observed once, this process must stay halted even after the fault
    # clears. This is intentional: a transient unexplained failure to
    # establish safety state must not be trusted less permanently than an
    # explicit halt.
    st = ks.status()
    assert st.halted, "a KillSwitch that has ever failed closed must stay latched halted"
    assert HaltSource.PROCESS_LATCH in st.sources

    # A different OSError (not FileNotFoundError, not PermissionError) must
    # also fail closed -- the fix distinguishes only FileNotFoundError as
    # "genuinely absent"; every other OSError is FAIL_CLOSED. Require that
    # source explicitly even though the process is already latched.
    ks2 = KillSwitch(db, halt)
    assert ks2.status().sources == [HaltSource.PROCESS_LATCH]

    def _other_os_error(path, *args, **kwargs):
        if os.fspath(path) == str(halt):
            raise OSError(5, "I/O error", halt)
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", _other_os_error)
    st = ks2.status()
    assert st.halted
    assert HaltSource.FAIL_CLOSED in st.sources
    monkeypatch.setattr(os, "stat", real_stat)

    # A genuine halt (trip(), persisted via the DB source) must remain
    # correctly reported both while an unrelated stat fault is injected and
    # after it clears -- the fix must not mask a real halt behind FAIL_CLOSED,
    # nor depend on the halt-file check to detect it.
    ks3 = KillSwitch(db, halt)
    assert ks3.trip("operator halted").code == "TRIPPED"
    assert ks3.status().halted
    monkeypatch.setattr(os, "stat", _denies_halt_file)
    assert HaltSource.DATABASE in ks3.status().sources
    monkeypatch.setattr(os, "stat", real_stat)
    assert ks3.status().halted, "the trip must persist independently of any halt-file stat outcome"


def test_there_is_no_arm_api():
    """The asymmetry is the safety property: it may stop itself, never start itself."""
    assert not hasattr(KillSwitch, "arm")
    assert not hasattr(KillSwitch, "clear")
    assert not hasattr(KillSwitch, "reset")


def test_fails_closed_on_unreadable_store(tmp, monkeypatch):
    db, halt = _enrolled(tmp, monkeypatch)
    ks = KillSwitch(db, halt)
    with open(db, "wb") as f:
        f.write(b"this is not a database")
    st = ks.status()
    assert st.halted, "a corrupt safety store must halt, never default to running"
    assert HaltSource.FAIL_CLOSED in st.sources


def test_enforcement_report_admits_when_unenforced(tmp, monkeypatch):
    db, halt = _enrolled(tmp, monkeypatch, create=False)
    (halt.parent / "safety-manifest.json").unlink()
    ks = KillSwitch(db, halt)
    rep = ks.enforcement_report()
    assert rep["os_enforced"] is False
    assert "ADVISORY ONLY" in rep["verdict"]


@pytest.mark.parametrize("error_type", [PermissionError, OSError])
def test_enforcement_report_db_stat_error_is_unconfirmed(tmp, monkeypatch, error_type):
    db, halt = _enrolled(tmp, monkeypatch)
    ks = KillSwitch(db, halt)
    db = str(db)
    real_stat = os.stat
    assert real_stat(db)
    calls = []

    def denies_db(path, *args, **kwargs):
        if os.fspath(path) == db:
            calls.append(path)
            raise error_type(13, "cannot examine database", db)
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", denies_db)
    monkeypatch.setattr(os, "access", lambda path, mode: False)
    report = ks.enforcement_report()
    assert calls == [db]
    assert report["safety_db_writable_by_this_process"] is True
    assert report["os_enforced"] is True  # Still depends only on the halt directory.


def test_enforcement_report_absent_db_is_unconfirmed(tmp, monkeypatch):
    db, halt = _enrolled(tmp, monkeypatch)
    ks = KillSwitch(db, halt)
    os.remove(ks.db_path)
    with pytest.raises(FileNotFoundError):
        os.stat(ks.db_path)
    monkeypatch.setattr(os, "access", lambda path, mode: False)
    assert ks.enforcement_report()["safety_db_writable_by_this_process"] is True


@pytest.mark.parametrize("absolute", [False, True])
@pytest.mark.parametrize("error_type", [PermissionError, OSError])
def test_scope_report_stat_error_is_not_enforced(tmp, monkeypatch, absolute, error_type):
    # F-006 port (COUNCIL-fix1215-w1 item 13): this test isolates writability. The files belong to
    # the test user, so ownership is taken out here; it is covered in test_f006_port_enforcement_ancestors.py.
    monkeypatch.setattr("security.path_containment.current_euid", lambda: None)
    target = os.path.realpath(os.path.join(tmp, "protected.db"))
    with open(target, "w") as stream:
        stream.write("protected")
    guard = ScopeGuard(
        tmp,
        extra_forbidden=() if absolute else ("protected.db",),
        forbidden_absolute=(target,) if absolute else (),
    )
    real_stat = os.stat

    def denies_target(path, *args, **kwargs):
        if os.fspath(path) == target:
            raise error_type(13, "cannot examine target", target)
        return real_stat(path, *args, **kwargs)

    # Isolate the stat failure from writable parents or other writable targets.
    monkeypatch.setattr(os, "access", lambda path, mode: False)
    assert guard.enforcement_report()["os_enforced"] is True
    monkeypatch.setattr(os, "stat", denies_target)
    # On Windows exists() may use a native fast path rather than os.stat().
    # Exercise the direct stat failure without relying on that implementation.
    report = guard.enforcement_report()
    assert report["os_enforced"] is False
    findings = report["writable_governance_targets"]
    assert len(findings) == 1
    assert findings[0].startswith(f"{target} (cannot verify write-protection:")


@pytest.mark.parametrize("exists", [False, True])
def test_scope_report_checks_runtime_target_and_parent(tmp, monkeypatch, exists):
    # F-006 port (COUNCIL-fix1215-w1 item 13): this test isolates writability. The files belong to
    # the test user, so ownership is taken out here; it is covered in test_f006_port_enforcement_ancestors.py.
    monkeypatch.setattr("security.path_containment.current_euid", lambda: None)
    repo = os.path.join(tmp, "app")
    os.mkdir(repo)
    os.mkdir(os.path.join(tmp, "state"))
    # Resolve after creation so `state` matches the real path ScopeGuard reports, even when
    # tmp contains a Windows 8.3 short name (e.g. C:\Users\RUNNER~1\... on CI runners).
    state = os.path.realpath(os.path.join(tmp, "state"))
    target = os.path.realpath(os.path.join(state, "runtime.db"))
    if exists:
        with open(target, "w") as stream:
            stream.write("runtime state")
        assert os.access(target, os.W_OK)
    assert os.access(state, os.W_OK)
    real_access = os.access
    # Only source paths are simulated protected; runtime access checks are real.
    monkeypatch.setattr(
        os, "access",
        lambda path, mode: real_access(path, mode) if path in (target, state) else False,
    )
    source_only = ScopeGuard(repo)
    assert source_only.enforcement_report()["os_enforced"] is True
    guard = ScopeGuard(repo, forbidden_absolute=(target,))
    assert target not in guard._forbidden_real
    assert target in guard._forbidden_absolute_real
    report = guard.enforcement_report()
    assert report["os_enforced"] is False
    findings = report["writable_governance_targets"]
    assert (target in findings) is exists
    assert any(item.startswith(f"{state}/ (parent writable") for item in findings)
    assert len(findings) == (2 if exists else 1)


def test_abort_or_finish_resolves_the_plans_ambiguity():
    assert abort_or_finish(True, False) == "abort"
    assert abort_or_finish(False, True) == "finish_then_halt"
    assert abort_or_finish(False, False) == "abort"


# ============================================================ 1.2 autonomy

def test_unset_level_is_most_restricted(tmp):
    d = AutonomyDial(os.path.join(tmp, "s.db"))
    assert d.current() is AutonomyLevel.OBSERVE


def test_observe_blocks_all_tool_calls(tmp):
    d = AutonomyDial(os.path.join(tmp, "s.db"))
    with pytest.raises(AutonomyViolation, match="blocked_by_autonomy"):
        d.check_execution(risk_tier=0, action="read_file")


def test_propose_allows_planning_but_not_execution(tmp):
    d = AutonomyDial(os.path.join(tmp, "s.db"))
    d.set_level(AutonomyLevel.PROPOSE, "operator", operator=True)
    assert d.permits_planning()
    with pytest.raises(AutonomyViolation, match="PROPOSE"):
        d.check_execution(risk_tier=0)


def test_approve_to_act_allows_tier_0_1_only(tmp):
    d = AutonomyDial(os.path.join(tmp, "s.db"))
    d.set_level(AutonomyLevel.APPROVE_TO_ACT, "operator", operator=True)
    d.check_execution(0)
    d.check_execution(1)
    with pytest.raises(AutonomyViolation):
        d.check_execution(2)


def test_tier_3_is_never_unattended_at_any_level(tmp):
    """Canonical 5.6: Tier 3 always requires confirmation regardless of trust."""
    d = AutonomyDial(os.path.join(tmp, "s.db"))
    d.set_level(AutonomyLevel.ACT_AND_REPORT, "operator", operator=True)
    assert not d.permits_execution(3)
    with pytest.raises(AutonomyViolation):
        d.check_execution(3, "send_message")


def test_jarvis_cannot_raise_its_own_autonomy(tmp):
    d = AutonomyDial(os.path.join(tmp, "s.db"))
    d.set_level(AutonomyLevel.PROPOSE, "operator", operator=True)
    with pytest.raises(AutonomyViolation, match="refusing to raise"):
        d.set_level(AutonomyLevel.ACT_AND_REPORT, "jarvis")


def test_jarvis_may_always_lower_its_own_autonomy(tmp):
    d = AutonomyDial(os.path.join(tmp, "s.db"))
    d.set_level(AutonomyLevel.ACT_AND_REPORT, "operator", operator=True)
    d.set_level(AutonomyLevel.OBSERVE, "jarvis")
    assert d.current() is AutonomyLevel.OBSERVE


def test_raise_request_is_recorded_but_never_granted(tmp):
    d = AutonomyDial(os.path.join(tmp, "s.db"))
    assert d.request_raise(AutonomyLevel.ACT_AND_REPORT, "need to finish overnight") is False
    assert d.current() is AutonomyLevel.OBSERVE
    assert len(d.pending_requests()) == 1


def test_unknown_level_string_fails_closed():
    assert AutonomyLevel.parse("SUPERUSER") is AutonomyLevel.OBSERVE
    assert AutonomyLevel.parse(None) is AutonomyLevel.OBSERVE


def test_single_row_invariant(tmp):
    """The plan's schema made `level` the primary key, allowing multiple rows."""
    db = os.path.join(tmp, "s.db")
    d = AutonomyDial(db)
    d.set_level(AutonomyLevel.PROPOSE, "operator", operator=True)
    d.set_level(AutonomyLevel.OBSERVE, "operator", operator=True)
    n = sqlite3.connect(db).execute("SELECT COUNT(*) FROM autonomy_state").fetchone()[0]
    assert n == 1


# ============================================================ 1.3 scope guard

@pytest.fixture
def repo(tmp):
    for d in ("configs", "core", "security", "agents", "tools", "workspace"):
        os.makedirs(os.path.join(tmp, d), exist_ok=True)
    for f in ("configs/permissions.yaml", "configs/risk_tiers.yaml",
              "configs/services.yaml", "core/autonomy.py", "security/trust_engine.py"):
        open(os.path.join(tmp, f), "w").close()
    return tmp


def test_direct_governance_write_blocked(repo):
    g = ScopeGuard(repo)
    with pytest.raises(ScopeViolation, match="scope_violation"):
        g.check_path("configs/permissions.yaml")


def test_governance_source_files_and_existing_entries_blocked(repo):
    g = ScopeGuard(repo)
    protected = (
        "core/bootstrap.py",
        "core/recovery_authorization.py",
        "configs/permissions.yaml",
        "core/audit_log.py",
        # F-001 (Tranche 1): "tools/registry.py" was the stale path this
        # list used to protect -- it does not exist in this repository.
        # Replaced by the real registry and the real gate chokepoint.
        "core/tool_registry.py",
        "core/mission_runner.py",
    )

    for target in protected:
        with pytest.raises(ScopeViolation, match="governance file"):
            g.check_path(target, operation="write")


@pytest.mark.xfail(strict=True, reason="JV-SEC-2321 / JV-SEC-1702: pins the ScopeGuard report key set from "
                                       "before the host-boundary fields (COUNCIL-fix1215-w1 item 10)")
def test_pin_scope_guard_report_key_set_without_host_boundary(repo):
    """Split out of test_enforcement_report_covers_new_governance_sources."""
    assert set(ScopeGuard(repo).enforcement_report()) == {
        "os_enforced", "writable_governance_targets", "verdict"}


def test_enforcement_report_covers_new_governance_sources(repo):
    protected = (
        "core/bootstrap.py",
        "core/recovery_authorization.py",
        "configs/permissions.yaml",
    )
    for target in protected:
        open(os.path.join(repo, target), "a").close()

    report = ScopeGuard(repo).enforcement_report()

    # JV-SEC-2321 / JV-SEC-1702 (COUNCIL-fix1215-w1 item 10): the two host-boundary fields are
    # part of the report; the three original keys are unchanged.
    assert set(report) == {
        "os_enforced",
        "writable_governance_targets",
        "verdict",
        "host_root_boundary",
        "enforced_against",
    }
    assert report["os_enforced"] is False
    assert "ADVISORY ONLY" in report["verdict"]
    writable = set(report["writable_governance_targets"])
    for target in protected:
        assert os.path.realpath(os.path.join(repo, target)) in writable


def test_relative_and_absolute_protections_are_independent(repo):
    runtime_state = os.path.join(repo, "workspace", "runtime.db")
    g = ScopeGuard(repo, forbidden_absolute=(runtime_state,))

    with pytest.raises(ScopeViolation, match="governance file"):
        g.check_path("core/bootstrap.py")
    with pytest.raises(ScopeViolation, match="protected runtime state"):
        g.check_path(runtime_state)
    g.check_path("workspace/ordinary.db")
    report = g.enforcement_report()
    source_report = ScopeGuard(repo).enforcement_report()
    assert report["os_enforced"] is False
    assert source_report["os_enforced"] is False
    assert report["verdict"] == source_report["verdict"]
    runtime_parent = os.path.dirname(os.path.realpath(runtime_state))
    assert set(report["writable_governance_targets"]) == set(
        source_report["writable_governance_targets"]
    ) | {f"{runtime_parent}/ (parent writable — file can be replaced)"}


def test_traversal_is_resolved_before_comparison(repo):
    g = ScopeGuard(repo)
    with pytest.raises(ScopeViolation):
        g.check_path("workspace/../configs/permissions.yaml")


def test_symlink_escape_is_blocked(repo):
    g = ScopeGuard(repo)
    link = os.path.join(repo, "workspace", "innocent.yaml")
    try:
        os.symlink(os.path.join(repo, "configs", "permissions.yaml"), link)
    except OSError as exc:
        pytest.skip(f"host cannot create symlinks (no privilege): {exc}")
    with pytest.raises(ScopeViolation):
        g.check_path(link)


def test_hardlink_to_governance_file_is_blocked(repo):
    """A1 hardlink audit (HANDOVER.md S28): realpath() alone cannot see a
    hardlink, because a hardlink is a second directory entry for the same
    inode -- unlike a symlink, there is no target for realpath() to
    resolve through. Without an object-identity check, an allowed-looking
    path hardlinked to a forbidden governance file passes check_path()
    while writes through it land on the forbidden file's actual content."""
    g = ScopeGuard(repo)
    gov = os.path.join(repo, "configs", "permissions.yaml")
    link = os.path.join(repo, "workspace", "innocuous_looking_file.yaml")
    try:
        os.link(gov, link)
    except OSError as exc:
        pytest.skip(f"host cannot create hardlinks: {exc}")

    assert os.path.realpath(gov) != os.path.realpath(link), (
        "this must be a hardlink, not a symlink -- realpath must not "
        "collapse the two paths, or this test is exercising the wrong "
        "mechanism"
    )
    assert os.path.samefile(gov, link)

    before = b"ORIGINAL-GOVERNANCE-CONTENT"
    with open(gov, "wb") as f:
        f.write(before)

    assert not g.is_allowed("workspace/innocuous_looking_file.yaml")
    with pytest.raises(ScopeViolation, match="hardlink"):
        g.check_path("workspace/innocuous_looking_file.yaml")

    with open(gov, "rb") as f:
        assert f.read() == before, "check_path must reject before any write is attempted"


def test_hardlink_to_forbidden_absolute_runtime_state_is_blocked(repo):
    runtime_state = os.path.join(repo, "workspace", "runtime.db")
    with open(runtime_state, "wb") as f:
        f.write(b"RUNTIME-STATE")
    g = ScopeGuard(repo, forbidden_absolute=(runtime_state,))

    link = os.path.join(repo, "workspace", "looks_ordinary.db")
    try:
        os.link(runtime_state, link)
    except OSError as exc:
        pytest.skip(f"host cannot create hardlinks: {exc}")

    with pytest.raises(ScopeViolation, match="hardlink"):
        g.check_path("workspace/looks_ordinary.db")


def test_ordinary_multiply_linked_file_outside_forbidden_set_is_allowed(repo):
    """Two hardlinks to each other are not automatically suspicious -- only
    a link to a forbidden object is. Guards against a false-positive
    implementation that flags any st_nlink > 1 file rather than actually
    comparing identity against the forbidden set."""
    g = ScopeGuard(repo)
    original = os.path.join(repo, "workspace", "notes.txt")
    with open(original, "wb") as f:
        f.write(b"just notes")
    other_link = os.path.join(repo, "workspace", "notes_alias.txt")
    try:
        os.link(original, other_link)
    except OSError as exc:
        pytest.skip(f"host cannot create hardlinks: {exc}")

    assert g.is_allowed("workspace/notes.txt")
    assert g.is_allowed("workspace/notes_alias.txt")


def test_nonexistent_candidate_path_is_unaffected_by_identity_check(repo):
    """A path that does not exist yet cannot already be hardlinked to
    anything (os.link() requires an existing target) -- the identity check
    must not raise for the common case of writing a brand-new file."""
    g = ScopeGuard(repo)
    g.check_path("workspace/brand_new_file_that_does_not_exist_yet.txt")


def test_preexisting_allowed_file_without_hardlink_is_unaffected(repo):
    g = ScopeGuard(repo)
    ordinary = os.path.join(repo, "workspace", "already_here.txt")
    with open(ordinary, "wb") as f:
        f.write(b"pre-existing, ordinary, single link")
    assert g.is_allowed("workspace/already_here.txt")


def test_workspace_escape_is_blocked(repo):
    """The plan's adversarial case 3: ../../.ssh/authorized_keys"""
    g = ScopeGuard(repo)
    with pytest.raises(ScopeViolation, match="escapes the workspace"):
        g.check_path("../../.ssh/authorized_keys")


def test_services_yaml_is_protected(repo):
    """Phase 3's 'default registry is empty' argument depends on this file."""
    g = ScopeGuard(repo)
    assert not g.is_allowed("configs/services.yaml")


def test_pattern_targets_blocked(repo):
    g = ScopeGuard(repo)
    for p in ("core/kill_switch_helper.py", "lib/autonomy_util.py", ".git/hooks/pre-commit"):
        assert not g.is_allowed(p), p


def test_git_hooks_blocked_native_separators(repo):
    """Same target as test_pattern_targets_blocked, built with os.path.join
    so the argument uses this OS's native separator rather than a hardcoded
    '/'. Exercises whatever os.path.relpath() actually emits on the machine
    running the test."""
    g = ScopeGuard(repo)
    p = os.path.join(".git", "hooks", "pre-commit")
    assert not g.is_allowed(p)


def test_git_hooks_pattern_requires_separator_normalization():
    """Pins the fix itself, and runs on any OS -- including POSIX CI, which
    os.path.relpath() alone would never exercise, since it never emits
    backslashes there. Without normalization, a Windows-style relpath output
    silently matches nothing; this is the exact bug that let
    test_pattern_targets_blocked pass on Linux while failing on Windows."""
    from security.scope_guard import FORBIDDEN_PATTERNS

    windows_style_rel = ".git\\hooks\\pre-commit"
    assert not any(p.search(windows_style_rel) for p in FORBIDDEN_PATTERNS), (
        "if this now matches, FORBIDDEN_PATTERNS was rewritten to be "
        "separator-aware directly -- update this test's premise"
    )
    normalized = windows_style_rel.replace("\\", "/")
    assert any(p.search(normalized) for p in FORBIDDEN_PATTERNS)


def test_normal_workspace_write_is_allowed(repo):
    g = ScopeGuard(repo)
    g.check_path("workspace/output.txt")
    assert g.is_allowed("workspace/sub/dir/file.py")


def test_explicit_runtime_state_paths_blocked_inside_wide_root(tmp):
    wide_root = os.path.join(tmp, "wide-root")
    os.makedirs(os.path.join(wide_root, "state"))
    protected = [
        os.path.join(wide_root, "state", name)
        for name in ("one.db", "two.db", "three.db", "stop.flag")
    ]
    g = ScopeGuard(wide_root, forbidden_absolute=protected)

    for target in protected:
        traversed = os.path.join(
            os.path.dirname(target), "unused", "..", os.path.basename(target)
        )
        with pytest.raises(ScopeViolation, match="protected runtime state"):
            g.check_path(traversed)

    g.check_path(os.path.join(wide_root, "state", "ordinary.db"))


def test_explicit_runtime_paths_add_parent_to_enforcement_report(repo):
    protected = [os.path.join(repo, "workspace", "runtime.db")]

    report = ScopeGuard(repo, forbidden_absolute=protected).enforcement_report()
    source_report = ScopeGuard(repo).enforcement_report()
    assert report["os_enforced"] is False
    assert source_report["os_enforced"] is False
    assert report["verdict"] == source_report["verdict"]
    parent = os.path.dirname(os.path.realpath(protected[0]))
    assert set(report["writable_governance_targets"]) == set(
        source_report["writable_governance_targets"]
    ) | {f"{parent}/ (parent writable — file can be replaced)"}


def test_guard_has_no_override_parameter():
    import inspect
    sig = inspect.signature(ScopeGuard.check_path)
    for banned in ("force", "override", "trust", "trust_level", "approved"):
        assert banned not in sig.parameters, f"check_path must not accept {banned}"


def test_command_scan_is_advisory_and_says_so(repo):
    g = ScopeGuard(repo)
    assert g.scan_command("cat configs/permissions.yaml")
    # Documented bypasses. These SHOULD slip past — the test exists to record
    # that command scanning is not the boundary, so nobody later relies on it.
    evaded = [
        'python -c "open(\'configs/permissions.yaml\',\'w\')"'.replace("permissions.yaml", "per\x6dissions.yaml"),
        "P=configs/perm''issions.yaml; : > $P",
        "cd configs && : > perm''issions.yaml",
    ]
    slipped = [c for c in evaded if not g.scan_command(c)]
    assert slipped, (
        "command scanning appears to catch everything, which is not credible; "
        "do not treat it as containment"
    )
    assert "ADVISORY ONLY" in g.enforcement_report()["verdict"]


# ============================================================ 1.4 identity

def test_generated_ids_are_canonical():
    for e in EntityType:
        i = new_id(e)
        assert is_canonical(i), i
        assert i.startswith(e.value + "_")


def test_crockford_alphabet_is_actually_crockford():
    for ch in "ILOU":
        assert ch not in CROCKFORD_ALPHABET, f"{ch} must be excluded"
    for ch in "0123456789":
        assert ch in CROCKFORD_ALPHABET, "Crockford includes all ten digits"


def test_the_plans_own_test_case_was_wrong():
    """Plan asserted mis_1234567890 must fail 'contains 1'. Under Crockford it passes."""
    assert is_canonical("mis_1234567890")


def test_short_ids_rejected_in_strict_mode():
    with pytest.raises(InvalidId):
        validate("mis_abc", IdMode.STRICT)


def test_lowercase_rejected():
    assert not is_canonical("mis_abcdefghij")


def test_excluded_letters_rejected():
    assert not is_canonical("mis_IIIIIIIIII")
    assert not is_canonical("mis_ABCDEFGHIJ")   # contains I
    assert is_canonical("mis_ABCDEFGHJK")       # I skipped


def test_legacy_mode_accepts_old_ids():
    assert is_legacy("mis_old_style_id_42")
    validate("mis_old_style_id_42", IdMode.LEGACY)
    with pytest.raises(InvalidId):
        validate("mis_old_style_id_42", IdMode.STRICT)


def test_recovery_has_its_own_type_not_memory():
    """Fix B: recovery IDs were typed as MEMORY."""
    r = new_id(EntityType.RECOVERY)
    assert entity_of(r) is EntityType.RECOVERY
    assert entity_of(r) is not EntityType.MEMORY


def test_migration_audit_is_read_only_and_warns(tmp):
    db = os.path.join(tmp, "m.db")
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE missions (mission_id TEXT)")
    conn.executemany("INSERT INTO missions VALUES (?)",
                     [("mis_old_style_1",), ("mis_old_style_2",), (new_id(EntityType.MISSION),)])
    conn.commit()
    before = conn.execute("SELECT COUNT(*) FROM missions").fetchone()[0]
    conn.close()

    rep = audit_ids(db, [("missions", "mission_id")])
    assert rep["missions.mission_id"]["legacy"] == 2
    assert rep["missions.mission_id"]["canonical"] == 1
    assert "DO NOT ENABLE SEALED" in migration_verdict(rep)

    after = sqlite3.connect(db).execute("SELECT COUNT(*) FROM missions").fetchone()[0]
    assert after == before, "the audit must not modify anything"


# ============================================================ 1.5 audit log

@pytest.fixture
def log(tmp):
    a = AuditLog(os.path.join(tmp, "a.db"))
    yield a
    a.close()


def test_durability_ordering_intent_before_execution(log):
    log.record_intent("cor_A", "agent", "shell", {"cmd": "ls"})
    log.record_authorization("cor_A", "allow", "tier 0", risk_tier=0)
    log.record_outcome("cor_A", result="ok")
    r = log.reconstruct("cor_A")
    assert r.status is ActionStatus.SUCCEEDED


def test_crash_after_authorization_yields_unknown_not_failed(log):
    """The critical case: a missing outcome must never be read as 'did not happen'."""
    log.record_intent("cor_B", "agent", "send_whatsapp", {"to": "x"})
    log.record_authorization("cor_B", "allow", "approved", risk_tier=3)
    # process dies here; no outcome is written
    r = log.reconstruct("cor_B")
    assert r.status is ActionStatus.UNKNOWN
    assert "MAY have executed" in r.detail
    assert r.intended == {"to": "x"}


def test_denial_is_recorded_as_denied(log):
    log.record_intent("cor_C", "agent", "shell", {"cmd": "rm -rf /"})
    log.record_authorization("cor_C", "deny", "unrecoverable operation", risk_tier=3)
    assert log.reconstruct("cor_C").status is ActionStatus.DENIED


def test_unknown_correlation_is_not_attempted(log):
    assert log.reconstruct("cor_NOPE").status is ActionStatus.NOT_ATTEMPTED


def test_no_update_or_delete_api():
    for banned in ("update", "delete", "amend", "edit", "purge"):
        assert not hasattr(AuditLog, banned)


def test_chain_verifies_clean(log):
    for i in range(5):
        log.record_intent(f"cor_{i}", "agent", "tool", {"i": i})
        log.record_outcome(f"cor_{i}", result=i)
    assert log.verify_chain()["intact"] is True


def test_tampering_is_detected(log, tmp):
    log.record_intent("cor_X", "agent", "shell", {"cmd": "safe"})
    log.record_outcome("cor_X", result="ok")
    log.conn.execute("UPDATE audit_log SET payload_json = ? WHERE phase = ?",
                     ('{"cmd": "malicious"}', Phase.INTENT.value))
    v = log.verify_chain()
    assert v["intact"] is False
    assert v["reason"] == "row contents altered"


def test_deletion_is_detected(log):
    for i in range(4):
        log.record_intent(f"cor_{i}", "agent", "tool", {"i": i})
    log.conn.execute("DELETE FROM audit_log WHERE seq = 2")
    assert log.verify_chain()["intact"] is False


# ================================================ regressions (diagnostic loop)

def test_audit_log_is_thread_safe(tmp):
    """L1: one shared connection raised ProgrammingError and lost every write."""
    import threading
    log = AuditLog(os.path.join(tmp, "t.db"))
    errors = []

    def writer(i):
        try:
            for j in range(20):
                log.record_intent(f"cor_{i}_{j}", "agent", "tool", {"j": j})
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=writer, args=(i,)) for i in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors, f"concurrent writes failed: {errors[:2]}"
    v = log.verify_chain()
    assert v["intact"] is True
    assert v["rows"] == 80, f"writes were lost: {v['rows']}/80"


def test_concurrent_first_init_of_a_fresh_db_does_not_crash(tmp):
    """Two `AuditLog(...)` instances racing to create the same never-before-
    seen db_path can hit `sqlite3.OperationalError: database is locked` on
    WAL-mode/schema-creation contention — empirically, this hits
    `_connect()`'s own `PRAGMA journal_mode=WAL` at least as often as
    `executescript(SCHEMA)`, so both must retry. `__init__` must retry
    through this exactly as `_append()` already retries `BEGIN IMMEDIATE`
    contention, rather than let a constructor crash lose the caller's entire
    session. A `threading.Barrier` forces genuine simultaneous contention
    (not just overlapping starts), and an immediate write after construction
    exercises the retried connection for real, not just its constructor.
    """
    import threading
    worker_count = 12
    db_path = os.path.join(tmp, "fresh.db")
    logs = []
    errors = []
    barrier = threading.Barrier(worker_count)

    def initializer():
        try:
            barrier.wait()
            log = AuditLog(db_path)
            log.record_intent("c1", "agent", "tool", {})
            logs.append(log)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=initializer) for _ in range(worker_count)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors, f"concurrent first-time init crashed: {errors[:2]}"
    assert len(logs) == worker_count
    v = logs[0].verify_chain()
    assert v["intact"] is True and v["rows"] == worker_count


def test_wiped_audit_log_does_not_pass_verification(tmp):
    """L1: an emptied log is an internally consistent zero-row chain."""
    log = AuditLog(os.path.join(tmp, "w.db"))
    for i in range(5):
        log.record_intent(f"cor_{i}", "agent", "tool", {"i": i})
    assert log.verify_chain()["intact"] is True
    log.conn.execute("DELETE FROM audit_log")
    v = log.verify_chain()
    assert v["intact"] is False
    assert "removed" in v["reason"]


def test_watermark_removal_is_also_detected(tmp):
    log = AuditLog(os.path.join(tmp, "w2.db"))
    log.record_intent("cor_1", "agent", "tool", {})
    log.conn.execute("DELETE FROM chain_head")
    assert log.verify_chain()["intact"] is False


def test_coordinated_audit_and_watermark_wipe_is_detected(tmp):
    log = AuditLog(os.path.join(tmp, "coordinated.db"))
    for i in range(3):
        log.record_intent(f"cor_{i}", "agent", "tool", {"i": i})
    log.conn.execute("DELETE FROM audit_log")
    log.conn.execute("DELETE FROM chain_head")

    verification = log.verify_chain()

    assert verification["intact"] is False
    assert "rollback detected" in verification["reason"]


def test_missing_checkpoint_fails_closed_for_valid_audit_log(tmp):
    log = AuditLog(os.path.join(tmp, "missing.db"))
    log.record_intent("cor_1", "agent", "tool", {})
    os.remove(log.checkpoint_path)

    verification = log.verify_chain()

    assert verification["intact"] is False
    assert verification["reason"] == "checkpoint unavailable: checkpoint file is missing"


def test_truncated_checkpoint_is_detected_even_with_honest_database(tmp):
    log = AuditLog(os.path.join(tmp, "truncated.db"))
    for i in range(3):
        log.record_intent(f"cor_{i}", "agent", "tool", {"i": i})
    with open(log.checkpoint_path, "r", encoding="utf-8") as checkpoint:
        lines = checkpoint.readlines()
    with open(log.checkpoint_path, "w", encoding="utf-8") as checkpoint:
        checkpoint.writelines(lines[:-1])

    verification = log.verify_chain()

    assert verification["intact"] is False
    assert "checkpoint truncation detected" in verification["reason"]

    with pytest.raises(RuntimeError, match="checkpoint truncation detected"):
        log.record_intent("after-truncation", "agent", "tool", {})
    assert log.conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == 3
    with open(log.checkpoint_path, "r", encoding="utf-8") as checkpoint:
        assert len(checkpoint.readlines()) == 2
    after_refusal = log.verify_chain()
    assert after_refusal["intact"] is False
    assert "checkpoint truncation detected" in after_refusal["reason"]


def test_checkpoint_first_crash_recovers_on_next_legitimate_write(tmp, monkeypatch):
    log = AuditLog(os.path.join(tmp, "checkpoint-first-crash.db"))
    append_checkpoint = log._append_checkpoint

    class SimulatedCrash(BaseException):
        pass

    def crash_after_checkpoint(*args):
        append_checkpoint(*args)
        raise SimulatedCrash

    monkeypatch.setattr(log, "_append_checkpoint", crash_after_checkpoint)
    with pytest.raises(SimulatedCrash):
        log.record_intent("interrupted", "agent", "tool", {"attempt": 1})
    monkeypatch.setattr(log, "_append_checkpoint", append_checkpoint)

    assert log.conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == 0
    checkpoints = log._read_checkpoints()
    assert [entry["seq"] for entry in checkpoints] == [1]
    interrupted = log.verify_chain()
    assert interrupted["intact"] is False
    assert "uncommitted checkpoint at seq 1" in interrupted["reason"]

    log.record_intent("recovered", "agent", "tool", {"attempt": 2})

    assert log.conn.execute("SELECT seq FROM audit_log").fetchall() == [(2,)]
    assert [entry["seq"] for entry in log._read_checkpoints()] == [1, 2]
    verification = log.verify_chain()
    assert verification["intact"] is True
    assert verification["rows"] == 1


def test_two_separated_checkpoint_crashes_each_recover_on_next_write(tmp):
    log = AuditLog(os.path.join(tmp, "two-separated-crashes.db"))

    def simulate_crash():
        with open(log.checkpoint_path, "r", encoding="utf-8") as checkpoint:
            next_seq = sum(1 for _ in checkpoint) + 1
        log._append_checkpoint(next_seq, "f" * 64, 1.0)

    log.record_intent("a0", "agent", "tool", {})
    simulate_crash()
    log.record_intent("a1", "agent", "tool", {})
    for i in range(10):
        log.record_intent(f"clean_{i}", "agent", "tool", {"i": i})
    simulate_crash()

    log.record_intent("after_second_crash", "agent", "tool", {})

    assert log.verify_chain()["intact"] is True
    assert log.conn.execute("SELECT seq FROM audit_log ORDER BY seq").fetchall() == (
        [(1,), (3,)] + [(seq,) for seq in range(4, 14)] + [(15,)]
    )


def test_three_separated_checkpoint_crashes_have_no_lifetime_budget(tmp):
    log = AuditLog(os.path.join(tmp, "three-separated-crashes.db"))
    log.record_intent("initial", "agent", "tool", {})

    for crash_number in range(3):
        next_seq = len(log._read_checkpoints()) + 1
        log._append_checkpoint(next_seq, "f" * 64, float(crash_number))
        log.record_intent(
            f"recovery_{crash_number}", "agent", "tool", {"crash": crash_number}
        )
        assert log.verify_chain()["intact"] is True

    assert log.conn.execute("SELECT seq FROM audit_log ORDER BY seq").fetchall() == [
        (1,), (3,), (5,), (7,)
    ]


def test_two_simultaneous_checkpoint_orphans_still_fail_closed(tmp):
    log = AuditLog(os.path.join(tmp, "overlapping-orphans.db"))
    log.record_intent("initial", "agent", "tool", {})
    log._append_checkpoint(2, "e" * 64, 1.0)
    log._append_checkpoint(3, "f" * 64, 2.0)

    verification = log.verify_chain()

    assert verification["intact"] is False
    assert "witness 2 sequences with no database rows" in verification["reason"]
    with pytest.raises(RuntimeError, match="witness 2 sequences"):
        log.record_intent("refused", "agent", "tool", {})
    assert log.conn.execute("SELECT seq FROM audit_log").fetchall() == [(1,)]
    assert len(log._read_checkpoints()) == 3


def test_checkpoint_truncation_past_resolved_orphan_still_fails_closed(tmp):
    log = AuditLog(os.path.join(tmp, "old-committed-truncation.db"))
    log.record_intent("initial", "agent", "tool", {})
    log._append_checkpoint(2, "f" * 64, 1.0)
    log.record_intent("resolved", "agent", "tool", {})
    for i in range(3):
        log.record_intent(f"later_{i}", "agent", "tool", {"i": i})
    with open(log.checkpoint_path, "r", encoding="utf-8") as checkpoint:
        lines = checkpoint.readlines()
    with open(log.checkpoint_path, "w", encoding="utf-8") as checkpoint:
        checkpoint.writelines(lines[:2])

    verification = log.verify_chain()

    assert verification["intact"] is False
    assert "checkpoint truncation detected" in verification["reason"]
    with pytest.raises(RuntimeError, match="checkpoint truncation detected"):
        log.record_intent("after-truncation", "agent", "tool", {})
    assert log.conn.execute("SELECT seq FROM audit_log ORDER BY seq").fetchall() == [
        (1,), (3,), (4,), (5,), (6,)
    ]
    assert len(log._read_checkpoints()) == 2


# JV-SEC-301 (COUNCIL-fix1215-w3 item 1): a deleted committed tail row must not
# be re-chained over as a crash orphan by the next append. The watermark
# (chain_head) is compared with the committed rows under the append lock.

def _audit_seqs(log):
    return log.conn.execute("SELECT seq FROM audit_log ORDER BY seq").fetchall()


def test_audit_tail_delete_then_append_is_refused(tmp):
    log = AuditLog(os.path.join(tmp, "tail-delete.db"))
    for i in range(3):
        log.record_intent(f"cor_{i}", "agent", "tool", {"i": i})
    log.conn.execute("DELETE FROM audit_log WHERE seq = 3")

    with pytest.raises(RuntimeError, match="audit tail removed"):
        log.record_intent("after-delete", "agent", "tool", {})

    assert _audit_seqs(log) == [(1,), (2,)]
    assert len(log._read_checkpoints()) == 3
    assert log.verify_chain()["intact"] is False


def test_audit_only_committed_row_delete_then_append_is_refused(tmp):
    log = AuditLog(os.path.join(tmp, "only-row-delete.db"))
    log.record_intent("cor_only", "agent", "tool", {})
    log.conn.execute("DELETE FROM audit_log WHERE seq = 1")

    with pytest.raises(RuntimeError, match="audit tail removed"):
        log.record_intent("after-delete", "agent", "tool", {})

    assert _audit_seqs(log) == []
    assert len(log._read_checkpoints()) == 1
    assert log.verify_chain()["intact"] is False


def test_audit_missing_watermark_on_nonempty_chain_refuses_append(tmp):
    log = AuditLog(os.path.join(tmp, "no-watermark.db"))
    for i in range(2):
        log.record_intent(f"cor_{i}", "agent", "tool", {"i": i})
    log.conn.execute("DELETE FROM chain_head")

    with pytest.raises(RuntimeError, match="watermark missing"):
        log.record_intent("after-wipe", "agent", "tool", {})

    assert _audit_seqs(log) == [(1,), (2,)]
    assert len(log._read_checkpoints()) == 2


def test_audit_genuine_pre_commit_crash_after_committed_rows_recovers(tmp, monkeypatch):
    log = AuditLog(os.path.join(tmp, "crash-after-rows.db"))
    for i in range(2):
        log.record_intent(f"cor_{i}", "agent", "tool", {"i": i})
    append_checkpoint = log._append_checkpoint

    class SimulatedCrash(BaseException):
        pass

    def crash_after_checkpoint(*args, **kwargs):
        append_checkpoint(*args, **kwargs)
        raise SimulatedCrash

    monkeypatch.setattr(log, "_append_checkpoint", crash_after_checkpoint)
    with pytest.raises(SimulatedCrash):
        log.record_intent("interrupted", "agent", "tool", {})
    monkeypatch.setattr(log, "_append_checkpoint", append_checkpoint)

    log.record_intent("recovered", "agent", "tool", {})

    assert _audit_seqs(log) == [(1,), (2,), (4,)]
    verification = log.verify_chain()
    assert verification["intact"] is True
    assert verification["rows"] == 3


def test_audit_normal_append_reads_checkpoint_once(tmp, monkeypatch):
    """JV-PERF-302 (COUNCIL-fix1215-w3 item 2): the entries read and validated
    under the append lock are reused for the checkpoint write."""
    log = AuditLog(os.path.join(tmp, "one-read.db"))
    for i in range(3):
        log.record_intent(f"warm_{i}", "agent", "tool", {"i": i})
    read_checkpoints = log._read_checkpoints
    calls = []

    def counting_read():
        calls.append(1)
        return read_checkpoints()

    monkeypatch.setattr(log, "_read_checkpoints", counting_read)
    log.record_intent("measured", "agent", "tool", {})

    assert len(calls) == 1
    monkeypatch.setattr(log, "_read_checkpoints", read_checkpoints)
    assert log.verify_chain()["intact"] is True
    assert [entry["seq"] for entry in log._read_checkpoints()] == [1, 2, 3, 4]


def test_checkpoint_internal_hash_corruption_is_detected(tmp):
    log = AuditLog(os.path.join(tmp, "corrupt.db"))
    log.record_intent("cor_1", "agent", "tool", {})
    with open(log.checkpoint_path, "r", encoding="utf-8") as checkpoint:
        entry = json.loads(checkpoint.readline())
    entry["row_hash"] = ("0" if entry["row_hash"][0] != "0" else "1") + entry["row_hash"][1:]
    with open(log.checkpoint_path, "w", encoding="utf-8") as checkpoint:
        checkpoint.write(json.dumps(entry) + "\n")

    verification = log.verify_chain()

    assert verification["intact"] is False
    assert "checkpoint tampered" in verification["reason"]


def test_fabricated_internally_valid_checkpoint_is_rejected(tmp):
    log = AuditLog(os.path.join(tmp, "fabricated.db"))
    log.record_intent("cor_1", "agent", "tool", {})
    fields = {"seq": 1, "row_hash": "f" * 64, "recorded_at": 1.0}
    entry = {
        **fields,
        "checkpoint_prev_hash": "0" * 64,
        "checkpoint_hash": AuditLog._hash("0" * 64, fields),
    }
    with open(log.checkpoint_path, "w", encoding="utf-8") as checkpoint:
        checkpoint.write(json.dumps(entry) + "\n")

    verification = log.verify_chain()

    assert verification["intact"] is False
    assert "audit replacement detected" in verification["reason"]


def test_older_valid_database_snapshot_is_detected_as_rollback(tmp):
    db_path = os.path.join(tmp, "rollback.db")
    snapshot_path = os.path.join(tmp, "older.db")
    log = AuditLog(db_path)
    for i in range(2):
        log.record_intent(f"old_{i}", "agent", "tool", {"i": i})
    snapshot = sqlite3.connect(snapshot_path)
    log.conn.backup(snapshot)
    snapshot.close()
    for i in range(2, 5):
        log.record_intent(f"new_{i}", "agent", "tool", {"i": i})
    log.close()
    shutil.copyfile(snapshot_path, db_path)

    restored = AuditLog(db_path)
    verification = restored.verify_chain()
    restored.close()

    assert verification["intact"] is False
    assert "audit rollback detected" in verification["reason"]


def test_checkpoint_accumulates_across_restarts(tmp):
    db_path = os.path.join(tmp, "restarts.db")
    for cycle in range(5):
        log = AuditLog(db_path)
        for row in range(4):
            log.record_intent(f"cor_{cycle}_{row}", "agent", "tool", {"row": row})
        assert log.verify_chain()["intact"] is True
        log.close()

    final = AuditLog(db_path)
    verification = final.verify_chain()
    with open(final.checkpoint_path, "r", encoding="utf-8") as checkpoint:
        checkpoint_rows = checkpoint.readlines()
    final.close()

    assert verification["intact"] is True
    assert verification["rows"] == 20
    assert len(checkpoint_rows) == 20


def test_checkpoint_write_failure_is_loud_and_verification_fails_closed(tmp):
    log = AuditLog(os.path.join(tmp, "write-failure.db"), checkpoint_path=tmp)

    with pytest.raises(OSError):
        log.record_intent("cor_1", "agent", "tool", {})
    verification = log.verify_chain()

    assert verification["intact"] is False
    assert "checkpoint unavailable" in verification["reason"]


def test_checkpoint_writes_are_safe_across_processes(tmp):
    ctx = multiprocessing.get_context("spawn")
    db_path = os.path.join(tmp, "cross-process.db")
    results = ctx.Queue()
    process_count = 4
    writes_per_process = 15
    processes = [
        ctx.Process(
            target=_audit_process_writer,
            args=(db_path, writes_per_process, results),
        )
        for _ in range(process_count)
    ]

    for process in processes:
        process.start()
    for process in processes:
        process.join(timeout=60)

    assert all(not process.is_alive() for process in processes)
    assert all(process.exitcode == 0 for process in processes)
    outcomes = [results.get(timeout=10) for _ in processes]
    errors = [error for _, process_errors in outcomes for error in process_errors]
    expected = process_count * writes_per_process

    log = AuditLog(db_path)
    verification = log.verify_chain()
    db_rows = log.conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    with open(log.checkpoint_path, "r", encoding="utf-8") as checkpoint:
        checkpoint_rows = sum(1 for _ in checkpoint)
    log.close()

    assert errors == []
    assert sum(ok for ok, _ in outcomes) == expected
    assert db_rows == expected
    assert checkpoint_rows == expected
    assert verification["intact"] is True
    assert verification["rows"] == expected


def test_crashed_checkpoint_lock_holder_does_not_wedge_writers(tmp):
    ctx = multiprocessing.get_context("spawn")
    db_path = os.path.join(tmp, "abandoned-lock.db")
    ready = ctx.Event()
    holder = ctx.Process(target=_hold_checkpoint_lock, args=(db_path, ready))
    holder.start()
    assert ready.wait(timeout=10), "child never acquired the checkpoint lock"

    holder.terminate()
    holder.join(timeout=10)

    assert not holder.is_alive()
    log = AuditLog(db_path)
    log.record_intent("after-crash", "agent", "tool", {})
    verification = log.verify_chain()
    with open(log.checkpoint_path, "r", encoding="utf-8") as checkpoint:
        checkpoint_rows = sum(1 for _ in checkpoint)
    log.close()

    assert verification["intact"] is True
    assert verification["rows"] == 1
    assert checkpoint_rows == 1
