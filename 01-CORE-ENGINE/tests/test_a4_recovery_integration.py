"""A4 integration tests — proves `RecoveryExecutor`/`SystemctlHealthCheck`
(`core/recovery_executor.py`) actually work when driven through the real,
unmodified `MissionRunner` gate chain, not merely in isolation.

Fixture style deliberately mirrors `tests/test_mission_runner.py` (`env`,
`rt`, `ledger`, `mission_id`, `operator_sets`, `authorized_rt`) and
`tests/test_route_entrypoint.py` (`fake_codex_bin`-style shim fixture) so
these tests read as a natural extension of both, not a new pattern.

`core/mission_runner.py`, `core/recovery_authorization.py`, and
`infrastructure/guards.py` are read here, never modified.
"""

from __future__ import annotations

import os
import sys
import textwrap
from types import SimpleNamespace

import pytest

from cp13_test_support import TestExecutableBinding

from core.autonomy import AutonomyLevel
from core.bootstrap import Runtime
from core.idempotency import IdempotencyLedger
from core.identity import EntityType, new_id
from core.mission_runner import MissionRunner, StepStatus, ledger_path
from core.recovery_executor import RecoveryActionError, RecoveryExecutor, SystemctlHealthCheck
from core.safety import SystemHalted
from infrastructure.guards import BreakerState, ProbeOutcome


# ------------------------------------------------------------------ fixtures (mirror test_mission_runner.py)

@pytest.fixture
def env(tmp_path, monkeypatch):
    from tests._cp0708_service_worker import enroll_runtime

    app = tmp_path / "app"
    (app / "core").mkdir(parents=True)
    (app / "core" / "safety.py").write_text("# governance stand-in\n")
    (app / "workspace").mkdir()
    data = tmp_path / "data"
    data.mkdir()
    halt_dir = tmp_path / "halt"
    halt_dir.mkdir()
    halt_file = halt_dir / "HALT"

    enroll_runtime(data / "jarvis_safety.db", halt_file, monkeypatch)

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("JARVIS_APP", str(app))
    monkeypatch.setenv("JARVIS_WORKSPACE", str(app / "workspace"))
    monkeypatch.setenv("JARVIS_DATA", str(data))
    monkeypatch.setenv("JARVIS_HALT_FILE", str(halt_file))
    monkeypatch.setenv("JARVIS_SAFETY_DB", str(data / "jarvis_safety.db"))
    monkeypatch.setenv("JARVIS_AUTONOMY_DB", str(data / "jarvis_autonomy.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(data / "jarvis_audit.db"))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    suffix = ".cmd" if os.name == "nt" else ".sh"
    monkeypatch.setenv("JARVIS_SYSTEMCTL_BIN", str(tmp_path / ("fake_systemctl" + suffix)))
    monkeypatch.setattr("core.bootstrap.ExecutableBinding", TestExecutableBinding)
    return SimpleNamespace(app=app, data=data, halt_file=halt_file)


@pytest.fixture
def rt(env):
    return Runtime()


@pytest.fixture
def authorized_rt(env, monkeypatch):
    """A runtime where `widget-svc` is pre-authorized: authoritative tier 2."""
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "widget-svc")
    rt = Runtime()
    assert rt.recovery.authorize("widget-svc").risk_tier == 2, "fixture assumption"
    return rt


@pytest.fixture
def ledger(rt):
    led = IdempotencyLedger(ledger_path(rt))
    yield led
    led.close()


@pytest.fixture
def authorized_ledger(authorized_rt):
    led = IdempotencyLedger(ledger_path(authorized_rt))
    yield led
    led.close()


@pytest.fixture
def mission_id():
    return new_id(EntityType.MISSION)


def operator_sets(rt, level):
    rt.autonomy.set_level(level, by="test-operator", operator=True)


class CountingDispatcher:
    """Stands in for MissionRunner's `dispatcher` (CodexCliDispatcher), so we
    can assert it is never reached: MissionRunner._dispatch() unconditionally
    routes service-bearing steps to `recovery_dispatcher(action, service)`."""

    def __init__(self):
        self.calls = []

    def __call__(self, step):
        self.calls.append(step)
        return "should-never-run"


_FAKE_SYSTEMCTL_SRC = textwrap.dedent(
    """
    import sys
    argv = sys.argv[1:]
    if not argv:
        sys.exit(1)
    verb = argv[0]
    service = argv[-1]
    if verb == "is-active":
        if "UNHEALTHY" in service:
            sys.stdout.write("inactive\\n")
            sys.exit(3)
        sys.stdout.write("active\\n")
        sys.exit(0)
    if "FAIL" in service:
        sys.stderr.write("synthetic systemctl failure\\n")
        sys.exit(1)
    sys.stdout.write(f"{verb} {service}: done\\n")
    sys.exit(0)
    """
)


@pytest.fixture
def fake_systemctl_bin(tmp_path):
    script = tmp_path / "fake_systemctl.py"
    script.write_text(_FAKE_SYSTEMCTL_SRC, encoding="utf-8")
    if os.name == "nt":
        shim = tmp_path / "fake_systemctl.cmd"
        shim.write_text(f'@echo off\r\n"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        shim = tmp_path / "fake_systemctl.sh"
        shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
        os.chmod(shim, 0o755)
    return str(shim)


def prime_debounce(guard):
    """`RecoveryGuard.may_recover()` denies below
    `policy.consecutive_unhealthy_required` consecutive unhealthy probes
    (default 3) -- the same debounce-satisfaction step
    `test_shared_recovery_reservation_loser_is_blocked_before_gate7`
    (tests/test_mission_runner.py) already performs. Without this, every
    recovery attempt here would be denied by debounce before ever reaching
    RecoveryExecutor, regardless of authorization."""
    for _ in range(guard.policy.consecutive_unhealthy_required):
        guard.observe(ProbeOutcome.UNHEALTHY)


def recovery_step(action, service, risk_tier=2, dependencies_healthy=True, step_id="s1"):
    return {
        "step_id": step_id, "action": action, "risk_tier": risk_tier,
        "service": service, "description": "A4 integration test step",
        "side_effect_free": False, "dependencies_healthy": dependencies_healthy,
    }


# ------------------------------------------------------------------ 1. real dispatch, real success

def test_pre_authorized_restart_dispatches_through_real_gate_chain(
    authorized_rt, authorized_ledger, mission_id, fake_systemctl_bin
):
    """Widget-svc is pre-authorized (Tier 2, unattended). Full autonomy is
    granted. A real `RecoveryExecutor`, driven only through
    `MissionRunner.run_step()`, must actually reach the fake `systemctl` and
    report DISPATCHED with the executor's real result."""
    operator_sets(authorized_rt, AutonomyLevel.ACT_AND_REPORT)
    code = CountingDispatcher()
    executor = RecoveryExecutor(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    health_check = SystemctlHealthCheck(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)

    def dispatcher(step):
        service = step.get("service")
        return executor(step.get("action"), service) if service else code(step)

    runner = MissionRunner(
        authorized_rt, mission_id, dispatcher,
        ledger=authorized_ledger, health_check=health_check, recovery_dispatcher=_recovery_route(dispatcher),
    )
    prime_debounce(runner._guard_for("widget-svc"))
    outcome = runner.run_step(recovery_step("restart", "widget-svc"))

    assert outcome.status is StepStatus.DISPATCHED
    assert outcome.result["action"] == "restart"
    assert outcome.result["service"] == "widget-svc"
    assert outcome.result["returncode"] == 0
    assert code.calls == [], "a recovery step must never reach the code dispatcher"


def test_successful_health_check_closes_guard_as_recovered(
    authorized_rt, authorized_ledger, mission_id, fake_systemctl_bin
):
    operator_sets(authorized_rt, AutonomyLevel.ACT_AND_REPORT)
    executor = RecoveryExecutor(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    health_check = SystemctlHealthCheck(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    runner = MissionRunner(
        authorized_rt, mission_id,
        lambda step: executor(step.get("action"), step["service"]),
        ledger=authorized_ledger, health_check=health_check, recovery_dispatcher=_recovery_route(lambda step: executor(step.get("action"), step["service"])),
    )
    guard = runner._guard_for("widget-svc")
    guard.consecutive_failed_recoveries = 2  # simulate prior trouble
    prime_debounce(guard)

    runner.run_step(recovery_step("restart", "widget-svc"))

    assert guard.consecutive_failed_recoveries == 0, "a witnessed healthy result must reset failure count"


# ------------------------------------------------------------------ 2. forbidden service

def test_forbidden_service_cannot_be_recovered_even_at_full_autonomy(
    rt, ledger, mission_id, fake_systemctl_bin
):
    """`database` is on RecoveryAuthorizer's PERMANENT_DENY list
    (core/recovery_authorization.py) -- not config, code. Full autonomy and
    a real, working executor must not matter."""
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    executor = RecoveryExecutor(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    calls = []

    def spying_executor(action, service):
        calls.append((action, service))
        return executor(action, service)

    runner = MissionRunner(
        rt, mission_id, lambda step: spying_executor(step.get("action"), step["service"]),
        ledger=ledger, health_check=SystemctlHealthCheck(systemctl_bin=fake_systemctl_bin),
        approver=lambda step, reasons: (
            True, "operator says yes to everything", "integration-test-approver"
        ), recovery_dispatcher=_recovery_route(lambda step: spying_executor(step.get("action"), step["service"])),
    )
    outcome = runner.run_step(recovery_step("restart", "database", risk_tier=1))

    assert outcome.status is StepStatus.DENIED
    assert "forbidden" in outcome.reason.lower()
    assert calls == [], "RecoveryExecutor must never be invoked for a forbidden service"


def test_forbidden_service_cannot_be_recovered_via_colon_qualifier(
    rt, ledger, mission_id, fake_systemctl_bin
):
    """A colon-qualified name (e.g. "database:replica") must not fall through
    PERMANENT_DENY to REQUIRES_APPROVAL -- ":" is accepted by the malformed-name
    regex, so the deny-list check must strip it the same way it strips an
    "@instance" suffix, not just check the raw split-on-"@" prefix."""
    operator_sets(rt, AutonomyLevel.ACT_AND_REPORT)
    executor = RecoveryExecutor(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    calls = []

    def spying_executor(action, service):
        calls.append((action, service))
        return executor(action, service)

    runner = MissionRunner(
        rt, mission_id, lambda step: spying_executor(step.get("action"), step["service"]),
        ledger=ledger, health_check=SystemctlHealthCheck(systemctl_bin=fake_systemctl_bin),
        approver=lambda step, reasons: (
            True, "operator says yes to everything", "integration-test-approver"
        ), recovery_dispatcher=_recovery_route(lambda step: spying_executor(step.get("action"), step["service"])),
    )
    outcome = runner.run_step(recovery_step("restart", "database:replica", risk_tier=1))

    assert outcome.status is StepStatus.DENIED
    assert "forbidden" in outcome.reason.lower()
    assert calls == [], "RecoveryExecutor must never be invoked for a forbidden service"


# ------------------------------------------------------------------ 3. closed vocabulary enforced end-to-end

def test_unknown_verb_fails_and_never_reaches_the_code_dispatcher(
    authorized_rt, authorized_ledger, mission_id, fake_systemctl_bin
):
    operator_sets(authorized_rt, AutonomyLevel.ACT_AND_REPORT)
    code = CountingDispatcher()
    executor = RecoveryExecutor(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)

    def dispatcher(step):
        service = step.get("service")
        return executor(step.get("action"), service) if service else code(step)

    runner = MissionRunner(
        authorized_rt, mission_id, dispatcher, ledger=authorized_ledger,
        health_check=SystemctlHealthCheck(systemctl_bin=fake_systemctl_bin), recovery_dispatcher=_recovery_route(dispatcher),
    )
    prime_debounce(runner._guard_for("widget-svc"))
    outcome = runner.run_step(recovery_step("delete_everything", "widget-svc"))

    assert outcome.status is StepStatus.FAILED
    assert "unsupported action" in outcome.error
    assert code.calls == [], "an out-of-vocabulary action must never fall through to the code dispatcher"


# ------------------------------------------------------------------ 4. gate preservation

def test_halted_kill_switch_blocks_recovery_before_any_dispatch(
    authorized_rt, authorized_ledger, mission_id, fake_systemctl_bin, env
):
    env.halt_file.write_text("")
    executor = RecoveryExecutor(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    calls = []

    def dispatcher(step):
        calls.append(step)
        return executor(step.get("action"), step["service"])

    operator_sets(authorized_rt, AutonomyLevel.ACT_AND_REPORT)
    runner = MissionRunner(
        authorized_rt, mission_id, dispatcher, ledger=authorized_ledger,
        health_check=SystemctlHealthCheck(systemctl_bin=fake_systemctl_bin), recovery_dispatcher=_recovery_route(dispatcher),
    )
    with pytest.raises(SystemHalted):
        runner.run_step(recovery_step("restart", "widget-svc"))
    assert calls == [], "a halted system must never reach the recovery executor"


def test_observe_autonomy_blocks_recovery_before_any_dispatch(
    authorized_rt, authorized_ledger, mission_id, fake_systemctl_bin
):
    # AutonomyLevel defaults to OBSERVE; not raised in this test.
    executor = RecoveryExecutor(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    calls = []

    def dispatcher(step):
        calls.append(step)
        return executor(step.get("action"), step["service"])

    runner = MissionRunner(
        authorized_rt, mission_id, dispatcher, ledger=authorized_ledger,
        health_check=SystemctlHealthCheck(systemctl_bin=fake_systemctl_bin), recovery_dispatcher=_recovery_route(dispatcher),
    )
    outcome = runner.run_step(recovery_step("restart", "widget-svc"))

    assert outcome.status is StepStatus.BLOCKED
    assert calls == [], "OBSERVE-level autonomy must never reach the recovery executor"


# ------------------------------------------------------------------ 5. outcome semantics

def test_failed_health_check_records_not_recovered_and_tightens_guard(
    authorized_rt, authorized_ledger, mission_id, fake_systemctl_bin
):
    """systemctl restart succeeds (exit 0), but the service reports inactive
    afterward. Dispatch is still DISPATCHED (the command ran) -- but the
    guard must be told `recovered=False`, never inferred success from the
    command's own exit code."""
    # A separately pre-authorized service whose name contains the fake
    # shim's "UNHEALTHY" marker. RecoveryAuthorizer.authorize() normalizes
    # (lowercases) internally before comparing to pre_authorized, so adding
    # the lowercase form here and dispatching with the raw mixed-case string
    # below both authorizes correctly AND lets the shim's case-sensitive
    # "UNHEALTHY" check fire on the exact string the step declares.
    authorized_rt.recovery.pre_authorized.add("unhealthy-widget-svc")
    operator_sets(authorized_rt, AutonomyLevel.ACT_AND_REPORT)
    executor = RecoveryExecutor(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    health_check = SystemctlHealthCheck(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    runner = MissionRunner(
        authorized_rt, mission_id,
        lambda step: executor(step.get("action"), step["service"]),
        ledger=authorized_ledger, health_check=health_check, recovery_dispatcher=_recovery_route(lambda step: executor(step.get("action"), step["service"])),
    )
    guard = runner._guard_for("UNHEALTHY-widget-svc")
    assert guard.consecutive_failed_recoveries == 0
    prime_debounce(guard)

    outcome = runner.run_step(recovery_step("restart", "UNHEALTHY-widget-svc"))

    assert outcome.status is StepStatus.DISPATCHED, "the systemctl command itself exited 0"
    assert guard.consecutive_failed_recoveries == 1, (
        "a service reporting inactive after restart must count as NOT "
        "recovered, regardless of the dispatch's own success"
    )


def test_action_failure_produces_failed_outcome_and_still_closes_accounting(
    authorized_rt, authorized_ledger, mission_id, fake_systemctl_bin
):
    """systemctl itself exits non-zero. Outcome must be FAILED, and blast-
    radius accounting (`RecoveryAuthorizer.record_recovery`) must still
    close -- a failed restart still consumed blast radius."""
    authorized_rt.recovery.pre_authorized.add("fail-widget-svc")
    operator_sets(authorized_rt, AutonomyLevel.ACT_AND_REPORT)
    executor = RecoveryExecutor(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    runner = MissionRunner(
        authorized_rt, mission_id,
        lambda step: executor(step.get("action"), step["service"]),
        ledger=authorized_ledger,
        health_check=SystemctlHealthCheck(systemctl_bin=fake_systemctl_bin), recovery_dispatcher=_recovery_route(lambda step: executor(step.get("action"), step["service"])),
    )
    prime_debounce(runner._guard_for("FAIL-widget-svc"))
    before = authorized_rt.recovery.state()["recoveries_in_window"]

    outcome = runner.run_step(recovery_step("restart", "FAIL-widget-svc"))

    assert outcome.status is StepStatus.FAILED
    assert isinstance(outcome.error, str) and "exited" in outcome.error
    after = authorized_rt.recovery.state()["recoveries_in_window"]
    assert after == before + 1, "a failed dispatch must still be recorded against blast radius"


def test_unknown_verb_exception_still_closes_recovery_accounting(
    authorized_rt, authorized_ledger, mission_id, fake_systemctl_bin
):
    """RecoveryActionError raised BEFORE any subprocess call (bad verb) must
    still close blast-radius accounting -- proven separately from the
    systemctl-exit-code failure case above, since this exception fires
    earlier, inside RecoveryExecutor's own validation."""
    operator_sets(authorized_rt, AutonomyLevel.ACT_AND_REPORT)
    executor = RecoveryExecutor(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    runner = MissionRunner(
        authorized_rt, mission_id,
        lambda step: executor(step.get("action"), step["service"]),
        ledger=authorized_ledger,
        health_check=SystemctlHealthCheck(systemctl_bin=fake_systemctl_bin), recovery_dispatcher=_recovery_route(lambda step: executor(step.get("action"), step["service"])),
    )
    prime_debounce(runner._guard_for("widget-svc"))
    before = authorized_rt.recovery.state()["recoveries_in_window"]

    outcome = runner.run_step(recovery_step("nuke_everything", "widget-svc"))

    assert outcome.status is StepStatus.FAILED
    after = authorized_rt.recovery.state()["recoveries_in_window"]
    assert after == before + 1


def test_breaker_opens_after_repeated_action_failures(
    authorized_rt, authorized_ledger, mission_id, fake_systemctl_bin
):
    """Reuses the pre-existing RecoveryGuard circuit breaker unmodified --
    repeated failed recoveries must still open it, exactly as it does for
    any other dispatcher."""
    authorized_rt.recovery.pre_authorized.add("fail-widget-svc")
    operator_sets(authorized_rt, AutonomyLevel.ACT_AND_REPORT)
    executor = RecoveryExecutor(executable=TestExecutableBinding(fake_systemctl_bin), timeout_seconds=10.0)
    runner = MissionRunner(
        authorized_rt, mission_id,
        lambda step: executor(step.get("action"), step["service"]),
        ledger=authorized_ledger,
        health_check=SystemctlHealthCheck(systemctl_bin=fake_systemctl_bin), recovery_dispatcher=_recovery_route(lambda step: executor(step.get("action"), step["service"])),
    )
    guard = runner._guard_for("FAIL-widget-svc")
    guard.policy.cooldown_seconds = 0  # isolate the breaker property from the unrelated cooldown gate
    prime_debounce(guard)
    threshold = guard.policy.open_after_consecutive_failures

    last_outcome = None
    for i in range(threshold):
        last_outcome = runner.run_step(
            recovery_step("restart", "FAIL-widget-svc", step_id=f"attempt-{i}"), index=i
        )

    assert last_outcome.status is StepStatus.FAILED
    assert guard.breaker is BreakerState.OPEN


def _recovery_route(dispatcher):
    """CR-3/F-074: `MissionRunner` now routes every `service`-bearing step to
    its injected `recovery_dispatcher(action, service)`, never to
    `dispatcher`. These harnesses predate that and inspect a single
    step-shaped dispatcher, so adapt it to the recovery signature."""
    def recovery(action, service):
        return dispatcher({"action": action, "service": service})
    return recovery
