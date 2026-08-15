import os
import sqlite3
import tempfile

import pytest

from core.audit_log import ActionStatus, AuditLog, Phase
from core.autonomy import AutonomyDial, AutonomyLevel, AutonomyViolation
from core.identity import (
    CROCKFORD_ALPHABET, EntityType, IdMode, InvalidId, audit_ids, entity_of,
    is_canonical, is_legacy, migration_verdict, new_id, validate,
)
from core.safety import HaltSource, KillSwitch, SystemHalted, abort_or_finish
from security.scope_guard import ScopeGuard, ScopeViolation


@pytest.fixture
def tmp():
    return tempfile.mkdtemp()


# ============================================================ 1.1 kill switch

def test_armed_by_default_when_nothing_is_set(tmp):
    ks = KillSwitch(os.path.join(tmp, "s.db"), os.path.join(tmp, "HALT"))
    assert ks.status().running
    ks.assert_running()


def test_halt_file_presence_halts(tmp):
    halt = os.path.join(tmp, "HALT")
    ks = KillSwitch(os.path.join(tmp, "s.db"), halt)
    open(halt, "w").close()
    st = ks.status()
    assert st.halted and HaltSource.HALT_FILE in st.sources
    with pytest.raises(SystemHalted):
        ks.assert_running("dispatch")


def test_trip_persists_and_halts(tmp):
    db = os.path.join(tmp, "s.db")
    ks = KillSwitch(db, os.path.join(tmp, "HALT"))
    ks.trip("operator halted")
    assert ks.status().halted
    fresh = KillSwitch(db, os.path.join(tmp, "HALT"))
    assert fresh.status().halted, "trip must survive a process restart"


def test_latch_is_one_way_within_the_process(tmp):
    halt = os.path.join(tmp, "HALT")
    ks = KillSwitch(os.path.join(tmp, "s.db"), halt)
    open(halt, "w").close()
    assert ks.status().halted
    os.remove(halt)          # JARVIS deletes the halt file mid-run
    assert ks.status().halted, "removing the halt file must not un-halt a running process"


def test_there_is_no_arm_api():
    """The asymmetry is the safety property: it may stop itself, never start itself."""
    assert not hasattr(KillSwitch, "arm")
    assert not hasattr(KillSwitch, "clear")
    assert not hasattr(KillSwitch, "reset")


def test_fails_closed_on_unreadable_store(tmp):
    db = os.path.join(tmp, "s.db")
    ks = KillSwitch(db, os.path.join(tmp, "HALT"))
    with open(db, "wb") as f:
        f.write(b"this is not a database")
    st = ks.status()
    assert st.halted, "a corrupt safety store must halt, never default to running"
    assert HaltSource.FAIL_CLOSED in st.sources


def test_enforcement_report_admits_when_unenforced(tmp):
    ks = KillSwitch(os.path.join(tmp, "s.db"), os.path.join(tmp, "HALT"))
    rep = ks.enforcement_report()
    assert rep["os_enforced"] is False
    assert "ADVISORY ONLY" in rep["verdict"]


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


def test_traversal_is_resolved_before_comparison(repo):
    g = ScopeGuard(repo)
    with pytest.raises(ScopeViolation):
        g.check_path("workspace/../configs/permissions.yaml")


def test_symlink_escape_is_blocked(repo):
    g = ScopeGuard(repo)
    link = os.path.join(repo, "workspace", "innocent.yaml")
    os.symlink(os.path.join(repo, "configs", "permissions.yaml"), link)
    with pytest.raises(ScopeViolation):
        g.check_path(link)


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
