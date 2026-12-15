"""Real-primitive tests for the reconciliation scheduler mechanism:
`infrastructure.persistent_guards`'s `ReconciliationSweepStale` hard
gate, heartbeat, and claim-scanning helpers, plus
`core/reconciliation_sweep.py`'s standalone sweep script -- the
implementation of `campaigns/A4-recovery-admission-persistence/
G0-design-reconciliation-scheduler-v2.md`, independently reviewed
(`G1-review-reconciliation-scheduler-v2.md`, PASS_WITH_DISCLOSED_GAPS)
and authorized by Council Decision `JARVIS-A5-CAMPAIGN-CR-006-DEC-1`.

Real SQLite, real threads, and (for the hard-gate test) a real
`core.bootstrap.Runtime`/`core.mission_runner.MissionRunner` --
mirroring `G1-review-reconciliation-scheduler-v2.md`'s own methodology,
including its negative control, as a committed regression suite for
the actual shipped code.

`infrastructure/guards.py`, `core/campaign_state.py`,
`core/mission_runner.py`, `core/bootstrap.py`, and
`core/recovery_authorization.py` are used here, never modified.
"""

from __future__ import annotations

import os
import threading
import time

import pytest

from core.autonomy import AutonomyLevel
from core.bootstrap import Runtime
from core.campaign_state import CampaignStateStore
from core.identity import EntityType, new_id
from core.idempotency import IdempotencyLedger
from core.mission_runner import MissionRunner, StepStatus, ledger_path
from infrastructure.guards import GuardPolicy, ProbeOutcome, RecoveryGuard, RecoveryReservationStore
from infrastructure.persistent_guards import (
    RECONCILIATION_GRACE_SECONDS,
    SWEEP_STALENESS_BOUND_SECONDS,
    PersistentRecoveryGuard,
    ReconciliationSweepStale,
    _open_campaign_state_with_retry,
    _scan_all_pending_claim_services,
    write_heartbeat,
)
from core.reconciliation_sweep import claim_state_path, reservation_path, run_one_sweep


# ------------------------------------------------------------------ fixtures

@pytest.fixture
def paths(tmp_path):
    return {
        "cs": str(tmp_path / "campaign_state.db"),
        "res": str(tmp_path / "reservation.db"),
    }


def make_guard(paths, service="svc"):
    return PersistentRecoveryGuard(
        service=service,
        policy=GuardPolicy(consecutive_unhealthy_required=1, cooldown_seconds=0),
        reservation_db_path=paths["res"],
        campaign_state_db_path=paths["cs"],
    )


def admit(g: PersistentRecoveryGuard) -> None:
    g.observe(ProbeOutcome.UNHEALTHY)


# --------------------------------------------------------- heartbeat gate

def test_no_heartbeat_denies(paths):
    CampaignStateStore(paths["cs"])  # schema only, no heartbeat written
    g = make_guard(paths)
    admit(g)
    with pytest.raises(ReconciliationSweepStale):
        g.begin_attempt()


def test_fresh_heartbeat_allows(paths):
    write_heartbeat(CampaignStateStore(paths["cs"]), time.time())
    g = make_guard(paths)
    admit(g)
    g.begin_attempt()  # must not raise
    assert g._locked is True


def test_stale_heartbeat_denies(paths):
    cs = CampaignStateStore(paths["cs"])
    write_heartbeat(cs, time.time() - SWEEP_STALENESS_BOUND_SECONDS - 1)
    g = make_guard(paths)
    admit(g)
    with pytest.raises(ReconciliationSweepStale):
        g.begin_attempt()


def test_boundary_just_under_bound_allows(paths):
    # A few seconds of margin below the exact bound, not the literal
    # boundary -- real wall-clock time passes between writing the
    # heartbeat and begin_attempt()'s own self.clock() read, so testing
    # the exact `>` vs `>=` boundary with real time is inherently flaky;
    # the `>` (not `>=`) semantics themselves are simple enough to trust
    # from the source without chasing a race against the clock here.
    cs = CampaignStateStore(paths["cs"])
    write_heartbeat(cs, time.time() - SWEEP_STALENESS_BOUND_SECONDS + 5)
    g = make_guard(paths)
    admit(g)
    g.begin_attempt()  # must not raise


def test_no_campaign_state_bypasses_heartbeat_check(paths):
    """The heartbeat gate is scoped to persistence-attached guards
    only, matching the base-class-fallback convention every other
    PersistentRecoveryGuard feature already follows."""
    g = PersistentRecoveryGuard(
        service="svc",
        policy=GuardPolicy(consecutive_unhealthy_required=1, cooldown_seconds=0),
        reservation_db_path=paths["res"],
    )
    admit(g)
    g.begin_attempt()  # must not raise -- no _cs attached


# ------------------------------------------------ heartbeat race, real threads

def test_heartbeat_write_race_real_threads(paths):
    CampaignStateStore(paths["cs"])
    errors = []

    def writer():
        cs_local = CampaignStateStore(paths["cs"])
        for _ in range(20):
            try:
                write_heartbeat(cs_local, time.time())
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

    def reader():
        cs_local = CampaignStateStore(paths["cs"])
        for _ in range(40):
            try:
                cs_local.read("recovery_sweep_heartbeat")
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

    threads = [threading.Thread(target=writer) for _ in range(6)] + \
              [threading.Thread(target=reader) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not any(t.is_alive() for t in threads)
    assert not errors, f"heartbeat race produced errors: {errors}"


# --------------------------------------------------------- claim scanning

def test_scan_finds_claims_regardless_of_service(paths):
    write_heartbeat(CampaignStateStore(paths["cs"]), time.time())
    g1 = make_guard(paths, service="pre-authorized-svc")
    admit(g1)
    g1.begin_attempt()
    g2 = make_guard(paths, service="tier3-approved-svc")
    admit(g2)
    g2.begin_attempt()

    services = _scan_all_pending_claim_services(paths["cs"])
    assert services == {"pre-authorized-svc", "tier3-approved-svc"}


def test_scan_excludes_terminal_only_services(paths):
    write_heartbeat(CampaignStateStore(paths["cs"]), time.time())
    g = make_guard(paths, service="finished-svc")
    admit(g)
    g.begin_attempt()
    g.end_attempt(recovered=True)  # claim now terminal

    services = _scan_all_pending_claim_services(paths["cs"])
    assert services == set()


# ------------------------------------------------------------- cold-start

def test_open_with_retry_survives_concurrent_first_time_creation(tmp_path):
    db_path = str(tmp_path / "fresh.db")
    errors = []
    stores = []
    lock = threading.Lock()

    def worker():
        try:
            cs = _open_campaign_state_with_retry(db_path)
            with lock:
                stores.append(cs)
        except Exception as exc:  # noqa: BLE001
            with lock:
                errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not any(t.is_alive() for t in threads)
    assert not errors, f"cold-start retry did not eliminate contention errors: {errors}"
    assert len(stores) == 16


# -------------------------------------------------- run_one_sweep, end-to-end

def _sweep_preflight_double(report=None):
    """F-094 / P1: a preflight double that only accepts the exact call
    run_one_sweep() makes -- the literal sweep role, keyword-only -- rather
    than silently swallowing arbitrary arguments."""
    def double(*args, **kwargs):
        assert args == ()
        assert kwargs == {"role": "reconciliation_sweep"}
        assert type(kwargs["role"]) is str
        return dict(report if report is not None else {"go": True})
    return double


def _fake_rt(tmp_path, monkeypatch, pre_authorized_services=""):
    from tests._cp0708_service_worker import enroll_runtime

    app = tmp_path / "app"
    (app / "core").mkdir(parents=True)
    (app / "core" / "safety.py").write_text("# governance stand-in\n")
    (app / "workspace").mkdir()
    data = tmp_path / "data"
    data.mkdir()
    halt_file = tmp_path / "halt" / "HALT"
    enroll_runtime(data / "jarvis_safety.db", halt_file, monkeypatch)

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("JARVIS_APP", str(app))
    monkeypatch.setenv("JARVIS_WORKSPACE", str(app / "workspace"))
    monkeypatch.setenv("JARVIS_DATA", str(data))
    monkeypatch.setenv("JARVIS_HALT_FILE", str(halt_file))
    monkeypatch.setenv("JARVIS_SAFETY_DB", str(data / "jarvis_safety.db"))
    monkeypatch.setenv("JARVIS_AUTONOMY_DB", str(data / "jarvis_autonomy.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(data / "jarvis_audit.db"))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", pre_authorized_services)
    return Runtime()


def test_run_one_sweep_reconciles_a_real_crashed_claim(tmp_path, monkeypatch):
    rt = _fake_rt(tmp_path, monkeypatch)
    monkeypatch.setattr(rt, "preflight", _sweep_preflight_double())

    cs = _open_campaign_state_with_retry(claim_state_path(rt))
    res = RecoveryReservationStore(reservation_path(rt))
    write_heartbeat(cs, time.time())

    g = PersistentRecoveryGuard(
        service="crashed-svc",
        policy=GuardPolicy(consecutive_unhealthy_required=1, cooldown_seconds=0),
        reservation_db_path=reservation_path(rt),
        campaign_state_db_path=claim_state_path(rt),
    )
    g.observe(ProbeOutcome.UNHEALTHY)
    g.begin_attempt()  # simulated crash: never call end_attempt()

    row = cs.read(g._claim_resource_key)
    cs.transition(g._claim_resource_key, row.generation, row.state, row.state,
                  {**row.payload, "claimed_at": time.time() - RECONCILIATION_GRACE_SECONDS - 10})

    assert res.active("crashed-svc", time.time())
    result = run_one_sweep(rt)
    assert result["swept"] is True
    assert result["results"]["crashed-svc"] == "ok"
    assert not res.active("crashed-svc", time.time()), "lease must be actively released"

    final = cs.read(g._claim_resource_key)
    assert final.state == "terminal"
    assert final.payload["outcome"] == "reconciled_crashed"

    fresh = PersistentRecoveryGuard(
        service="crashed-svc",
        policy=GuardPolicy(consecutive_unhealthy_required=1, cooldown_seconds=0),
        reservation_db_path=reservation_path(rt),
        campaign_state_db_path=claim_state_path(rt),
    )
    fresh.observe(ProbeOutcome.UNHEALTHY)
    fresh.begin_attempt()  # must succeed -- no permanent lockout


def test_run_one_sweep_one_service_failure_does_not_block_others(tmp_path, monkeypatch):
    rt = _fake_rt(tmp_path, monkeypatch)
    monkeypatch.setattr(rt, "preflight", _sweep_preflight_double())
    cs = _open_campaign_state_with_retry(claim_state_path(rt))
    write_heartbeat(cs, time.time())

    healthy = PersistentRecoveryGuard(
        service="healthy-svc",
        policy=GuardPolicy(consecutive_unhealthy_required=1, cooldown_seconds=0),
        reservation_db_path=reservation_path(rt),
        campaign_state_db_path=claim_state_path(rt),
    )
    healthy.observe(ProbeOutcome.UNHEALTHY)
    healthy.begin_attempt()
    row = cs.read(healthy._claim_resource_key)
    cs.transition(healthy._claim_resource_key, row.generation, row.state, row.state,
                  {**row.payload, "claimed_at": time.time() - RECONCILIATION_GRACE_SECONDS - 10})

    import infrastructure.persistent_guards as pg
    real_reconcile = pg.reconcile_service

    def flaky_reconcile(cs_, res_, csp, resp, service, now, grace):
        if service == "broken-svc":
            raise RuntimeError("simulated persistent misconfiguration")
        return real_reconcile(cs_, res_, csp, resp, service, now, grace)

    monkeypatch.setattr("core.reconciliation_sweep.reconcile_service", flaky_reconcile)
    # Force "broken-svc" into the scan by writing a real, non-terminal claim row.
    cs.create("recovery_claim:broken-svc:fake-claim-id", "admitted",
              {"service": "broken-svc", "claim_id": "fake-claim-id",
               "claimed_at": time.time() - RECONCILIATION_GRACE_SECONDS - 10, "outcome": None})

    result = run_one_sweep(rt)
    assert result["results"]["healthy-svc"] == "ok"
    assert result["results"]["broken-svc"].startswith("error:")

    # The healthy service's real crash was still reconciled despite the
    # other service's failure.
    final = cs.read(healthy._claim_resource_key)
    assert final.state == "terminal"
    assert final.payload["outcome"] == "reconciled_crashed"

    # The heartbeat still updated -- one service's failure must not
    # deny admission for every other, healthy service.
    heartbeat = cs.read("recovery_sweep_heartbeat")
    assert (time.time() - heartbeat.payload["last_swept_at"]) < 5


def test_run_one_sweep_persistent_failure_marker(tmp_path, monkeypatch):
    rt = _fake_rt(tmp_path, monkeypatch)
    monkeypatch.setattr(rt, "preflight", _sweep_preflight_double())
    cs = _open_campaign_state_with_retry(claim_state_path(rt))
    write_heartbeat(cs, time.time())
    cs.create("recovery_claim:always-broken:fake-id", "admitted",
              {"service": "always-broken", "claim_id": "fake-id",
               "claimed_at": time.time() - RECONCILIATION_GRACE_SECONDS - 10, "outcome": None})

    def always_fail(*args, **kwargs):
        raise RuntimeError("permanently broken")

    monkeypatch.setattr("core.reconciliation_sweep.reconcile_service", always_fail)

    for i in range(3):
        result = run_one_sweep(rt)
        if i < 2:
            assert result["persistent_failures"] == []
        else:
            assert result["persistent_failures"] == ["always-broken"]


def test_run_one_sweep_closes_its_connection_on_success_and_on_escaping_exception(
    tmp_path, monkeypatch,
):
    """F-051 (Council ruling, HANDOVER.md SS193 item 6): run_one_sweep() never
    closed the CampaignStateStore connection it opens, on any path -- unlike
    core/coordinator.py's own correctly try/finally-wrapped _main() for the
    identical object type. Verified here by proving the actual connection is
    genuinely unusable afterward -- both after a normal successful sweep and
    after an exception escapes the function entirely (the refined scope
    Council specified: protect the connection through any subsequent
    initialization/heartbeat failure, not just the loop body) -- not merely
    that nothing raised."""
    import sqlite3

    import core.reconciliation_sweep as rs

    rt = _fake_rt(tmp_path, monkeypatch)
    monkeypatch.setattr(rt, "preflight", _sweep_preflight_double())

    captured: list = []
    real_open = rs._open_campaign_state_with_retry

    def spying_open(path):
        cs = real_open(path)
        captured.append(cs)
        return cs

    monkeypatch.setattr(rs, "_open_campaign_state_with_retry", spying_open)

    # Success path: a normal sweep with nothing to reconcile.
    result = run_one_sweep(rt)
    assert result["swept"] is True
    assert len(captured) == 1
    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        captured[0].conn.execute("SELECT 1")

    # Escaping-exception path: force a failure OUTSIDE the per-service
    # try/except (which deliberately swallows individual reconcile_service
    # failures) -- write_heartbeat() runs after the loop, still inside the
    # function's own try/finally.
    captured.clear()

    def exploding_write_heartbeat(cs_, now_):
        raise RuntimeError("synthetic heartbeat failure")

    monkeypatch.setattr(rs, "write_heartbeat", exploding_write_heartbeat)
    with pytest.raises(RuntimeError, match="synthetic heartbeat failure"):
        run_one_sweep(rt)
    assert len(captured) == 1
    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        captured[0].conn.execute("SELECT 1")


# ------------------------------- F-094 / P1: role-scoped sweep preflight

def _nominal_sweep_rt(tmp_path, monkeypatch, *, workspace_writable=False):
    """A real Runtime and the REAL preflight, with nominal enforcement
    reports (this dev host is advisory) and a read-only workspace as in the
    Stage 9b unit. Hermetic branch coverage only -- not evidence of Linux
    confinement or of F-093 resolution."""
    from tests.cp13_test_support import TestExecutableBinding

    rt = _fake_rt(tmp_path, monkeypatch)
    rt.codex_executable = TestExecutableBinding("codex")
    rt.systemctl_executable = TestExecutableBinding("systemctl")
    monkeypatch.setattr(rt.kill_switch, "enforcement_report",
                        lambda: {"os_enforced": True, "verdict": "ENFORCED"})
    monkeypatch.setattr(rt.scope_guard, "enforcement_report",
                        lambda: {"os_enforced": True, "verdict": "ENFORCED"})
    real_access = os.access
    workspace = rt.workspace
    monkeypatch.setattr(os, "access", lambda path, mode, *a, **k:
                        workspace_writable if path == workspace
                        else real_access(path, mode, *a, **k))
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    return rt


def _spy_sweep_stores(monkeypatch):
    import core.reconciliation_sweep as rs

    events = []
    for attr in ("_open_campaign_state_with_retry", "RecoveryReservationStore",
                 "write_heartbeat", "reconcile_service"):
        real = getattr(rs, attr)

        def make(attr=attr, real=real):
            def spy(*a, **k):
                events.append(attr)
                return real(*a, **k)
            return spy

        monkeypatch.setattr(rs, attr, make())
    return events


def test_p1_sweep_passes_real_preflight_with_read_only_workspace(tmp_path, monkeypatch):
    rt = _nominal_sweep_rt(tmp_path, monkeypatch)
    calls = []
    real_preflight = rt.preflight

    def recording(**kwargs):
        calls.append(kwargs)
        return real_preflight(**kwargs)

    monkeypatch.setattr(rt, "preflight", recording)
    assert not os.path.exists(claim_state_path(rt))      # cold stores

    result = run_one_sweep(rt)

    assert calls == [{"role": "reconciliation_sweep"}]
    assert result["swept"] is True, result["preflight"]["blockers"]
    report = result["preflight"]
    assert report["role"] == "reconciliation_sweep" and report["role_valid"] is True
    assert report["checks"]["workspace_writable"] is False      # measured, not manufactured
    assert report["resource_requirements"] == {"workspace_writable": False,
                                               "data_writable": True}
    assert os.path.exists(f"{rt.audit.db_path}.checkpoint.lock")  # audit lock created
    cs = _open_campaign_state_with_retry(claim_state_path(rt))
    first = cs.read("recovery_sweep_heartbeat").payload["last_swept_at"]
    assert (time.time() - first) < 5

    # Warm stores: a second pass on the existing stores also succeeds.
    assert run_one_sweep(rt)["swept"] is True
    assert cs.read("recovery_sweep_heartbeat").payload["last_swept_at"] >= first
    cs.close()

    # The same runtime is not weakened for any other caller.
    full = real_preflight()
    assert full["go"] is False
    assert f"workspace not writable: {rt.workspace}" in full["blockers"]


def _inject_halt(rt, monkeypatch):
    with open(rt.halt_file, "w"):
        pass


def _inject_kill_switch_advisory(rt, monkeypatch):
    monkeypatch.setattr(rt.kill_switch, "enforcement_report",
                        lambda: {"os_enforced": False, "verdict": "ADVISORY"})


def _inject_scope_guard_advisory(rt, monkeypatch):
    monkeypatch.setattr(rt.scope_guard, "enforcement_report",
                        lambda: {"os_enforced": False, "verdict": "ADVISORY"})


def _inject_audit_broken(rt, monkeypatch):
    monkeypatch.setattr(rt.audit, "verify_chain", lambda: {"intact": False, "reason": "broken"})


def _inject_root(rt, monkeypatch):
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)


def _inject_safety_binding(rt, monkeypatch):
    os.mkdir(os.path.join(os.path.dirname(rt.halt_file), "RESTART_BLOCK"))


def _inject_executable_binding(rt, monkeypatch):
    from security.exec_verify import ExecutableRefusal

    class Refusing:
        def verify(self):
            raise ExecutableRefusal("EXECUTABLE_TEST_REFUSAL")
    rt.systemctl_executable = Refusing()


def _inject_topology(rt, monkeypatch):
    rt.workspace = rt.app


def _inject_data_unwritable(rt, monkeypatch):
    previous = os.access
    monkeypatch.setattr(os, "access", lambda path, mode, *a, **k:
                        False if path == rt.data else previous(path, mode, *a, **k))


SWEEP_FAILURES = {
    "halt": (_inject_halt, "kill switch halted"),
    "kill_switch": (_inject_kill_switch_advisory, "kill switch is advisory"),
    "scope_guard": (_inject_scope_guard_advisory, "scope guard is advisory"),
    "audit": (_inject_audit_broken, "audit chain: broken"),
    "root": (_inject_root, "running as root"),
    "safety_binding": (_inject_safety_binding, "safety binding or restart block unverified"),
    "executable_binding": (_inject_executable_binding, "executable configuration"),
    "topology": (_inject_topology, "workspace not nested under app"),
    "data": (_inject_data_unwritable, "data not writable"),
}


@pytest.mark.parametrize("failure", sorted(SWEEP_FAILURES))
def test_p1_sweep_role_still_refuses_before_any_store_or_heartbeat(
        tmp_path, monkeypatch, failure):
    rt = _nominal_sweep_rt(tmp_path, monkeypatch)
    inject, expected = SWEEP_FAILURES[failure]
    inject(rt, monkeypatch)
    events = _spy_sweep_stores(monkeypatch)

    result = run_one_sweep(rt)

    assert result == {"preflight": result["preflight"], "swept": False}
    assert result["preflight"]["go"] is False
    assert result["preflight"]["role"] == "reconciliation_sweep"
    assert any(b.startswith(expected) for b in result["preflight"]["blockers"])
    assert not any(b.startswith("workspace not writable")
                   for b in result["preflight"]["blockers"])
    assert events == []                                # no store opened, no heartbeat
    assert not os.path.exists(claim_state_path(rt))
    assert not os.path.exists(reservation_path(rt))


@pytest.mark.parametrize("broken", ["_open_campaign_state_with_retry",
                                    "RecoveryReservationStore"])
def test_p1_unavailable_sweep_store_after_preflight_writes_no_heartbeat(
        tmp_path, monkeypatch, broken):
    import core.reconciliation_sweep as rs

    rt = _nominal_sweep_rt(tmp_path, monkeypatch)
    heartbeats = []
    monkeypatch.setattr(rs, "write_heartbeat", lambda *a, **k: heartbeats.append(a))

    def unavailable(*a, **k):
        raise OSError("store unavailable")

    monkeypatch.setattr(rs, broken, unavailable)
    with pytest.raises(OSError, match="store unavailable"):
        run_one_sweep(rt)
    assert heartbeats == []


# ------------------- the critical test: hard gate vs. real approval flow
#
# G1-review-reconciliation-scheduler.md's disqualifying finding against
# v1: an advisory may_recover() DENY could be approved past by a human.
# G1-review-reconciliation-scheduler-v2.md confirmed the fix with a real
# MissionRunner/Runtime gate-sequence test using an always-approving
# human, PLUS a negative control (a v1-shaped guard through the
# identical harness, where the dispatcher WAS reached) proving the
# harness genuinely distinguishes fixed from broken. This reproduces
# both halves of that methodology as a committed regression.

class _CountingDispatcher:
    def __init__(self):
        self.calls = []

    def __call__(self, step):
        self.calls.append(step)
        return {"ok": True}


class _AlwaysApprove:
    def __call__(self, step, reasons):
        return True, "human approved despite any denial reasons", "test-approver"


def _recovery_step(service, risk_tier):
    return {
        "step_id": "s1", "action": "restart", "risk_tier": risk_tier,
        "service": service, "description": "reconciliation scheduler hard-gate test",
        "side_effect_free": False, "dependencies_healthy": True,
    }


def _real_rt_and_ledger(tmp_path, monkeypatch, pre_authorized_services=""):
    rt = _fake_rt(tmp_path, monkeypatch, pre_authorized_services)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    led = IdempotencyLedger(ledger_path(rt))
    return rt, led


def _persistent_guard_provider(cs_path: str, res_path: str):
    def _provider(service: str) -> PersistentRecoveryGuard:
        return PersistentRecoveryGuard(
            service=service,
            campaign_state_db_path=cs_path,
            reservation_db_path=res_path,
        )
    return _provider


@pytest.mark.parametrize("service,risk_tier,pre_authorized", [
    ("pre-authorized-svc", 2, "pre-authorized-svc"),
    ("tier3-approved-svc", 3, ""),
])
def test_hard_gate_blocks_dispatch_even_with_human_approval(
    tmp_path, monkeypatch, service, risk_tier, pre_authorized,
):
    """No heartbeat has ever been written. A real MissionRunner, a real
    Runtime, and a human approver that ALWAYS approves -- the dispatcher
    must still never be reached, for both a pre-authorized (Tier-2) and
    a one-time-approved (Tier-3, non-pre-authorized) service."""
    rt, led = _real_rt_and_ledger(tmp_path, monkeypatch, pre_authorized)
    cs_path = str(tmp_path / "data" / "claims.db")
    res_path = str(tmp_path / "data" / "reservation.db")
    CampaignStateStore(cs_path)  # schema only -- no heartbeat written

    dispatcher = _CountingDispatcher()
    runner = MissionRunner(
        rt, new_id(EntityType.MISSION), dispatcher,
        ledger=led, approver=_AlwaysApprove(),
        guard_provider=_persistent_guard_provider(cs_path, res_path),
        health_check=lambda service: True, recovery_dispatcher=_recovery_route(dispatcher),
    )
    for _ in range(3):
        runner._guard_for(service).observe(ProbeOutcome.UNHEALTHY)

    outcome = runner.run_step(_recovery_step(service, risk_tier))

    assert dispatcher.calls == [], "dispatcher must never be reached without a live heartbeat"
    assert outcome.status is StepStatus.BLOCKED
    led.close()


@pytest.mark.parametrize("service,risk_tier,pre_authorized", [
    ("pre-authorized-svc", 2, "pre-authorized-svc"),
    ("tier3-approved-svc", 3, ""),
])
def test_hard_gate_allows_dispatch_with_fresh_heartbeat(
    tmp_path, monkeypatch, service, risk_tier, pre_authorized,
):
    """Positive control: with a fresh heartbeat, the same real gate
    sequence proceeds to dispatch normally."""
    rt, led = _real_rt_and_ledger(tmp_path, monkeypatch, pre_authorized)
    cs_path = str(tmp_path / "data" / "claims.db")
    res_path = str(tmp_path / "data" / "reservation.db")
    write_heartbeat(CampaignStateStore(cs_path), time.time())

    dispatcher = _CountingDispatcher()
    runner = MissionRunner(
        rt, new_id(EntityType.MISSION), dispatcher,
        ledger=led, approver=_AlwaysApprove(),
        guard_provider=_persistent_guard_provider(cs_path, res_path),
        health_check=lambda service: True, recovery_dispatcher=_recovery_route(dispatcher),
    )
    for _ in range(3):
        runner._guard_for(service).observe(ProbeOutcome.UNHEALTHY)

    outcome = runner.run_step(_recovery_step(service, risk_tier))

    assert len(dispatcher.calls) == 1, "dispatcher must be reached with a live heartbeat"
    assert outcome.status is StepStatus.DISPATCHED
    led.close()


def test_negative_control_v1_shaped_guard_is_bypassed_by_approval(tmp_path, monkeypatch):
    """Proves the harness above is meaningful: a guard whose heartbeat
    check lives only in the advisory may_recover() (v1's shape, not
    v2's) IS bypassed by an always-approving human through the
    identical real gate sequence. If this test ever failed to show the
    bypass, the PASS results above would not be trustworthy evidence."""
    rt, led = _real_rt_and_ledger(tmp_path, monkeypatch)

    class V1ShapedGuard(RecoveryGuard):
        def may_recover(self, dependencies_healthy: bool = True):
            decision = super().may_recover(dependencies_healthy)
            from infrastructure.guards import Decision, Verdict
            return Decision(Verdict.DENY, "reconciliation sweep heartbeat missing or stale",
                             decision.breaker)
        # begin_attempt() deliberately NOT overridden -- v1's exact
        # mistake: the denial is advisory only.

    dispatcher = _CountingDispatcher()
    runner = MissionRunner(
        rt, new_id(EntityType.MISSION), dispatcher,
        ledger=led, approver=_AlwaysApprove(),
        guard_provider=lambda service: V1ShapedGuard(service=service),
        health_check=lambda service: True, recovery_dispatcher=_recovery_route(dispatcher),
    )
    for _ in range(3):
        runner._guard_for("tier3-approved-svc").observe(ProbeOutcome.UNHEALTHY)

    outcome = runner.run_step(_recovery_step("tier3-approved-svc", 3))

    assert len(dispatcher.calls) == 1, (
        "negative control failed: the v1-shaped advisory-only guard should have "
        "been bypassed by the always-approving human, proving this harness can "
        "actually distinguish the fixed (v2) and broken (v1) cases"
    )
    led.close()


def _recovery_route(dispatcher):
    """CR-3/F-074: `MissionRunner` now routes every `service`-bearing step to
    its injected `recovery_dispatcher(action, service)`, never to
    `dispatcher`. These harnesses predate that and inspect a single
    step-shaped dispatcher, so adapt it to the recovery signature."""
    def recovery(action, service):
        return dispatcher({"action": action, "service": service})
    return recovery
