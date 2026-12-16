"""Owner Decision 49 (2026-12-11): the reviewed Codex-disabled mode.

`JARVIS_CODEX_BIN=disabled` (exact value, `core.bootstrap.CODEX_DISABLED_VALUE`)
selects `security.exec_verify.DisabledExecutable` for Codex. Preflight then does
not report a Codex binding blocker but labels Codex `DISABLED`; every Codex
dispatch path refuses; `JARVIS_SYSTEMCTL_BIN` keeps the full binding checks;
F-105 payload overrides are still rejected; unset or any other value keeps
today's checks. Test ids X-T1..X-T18 follow CONTRACT-B6-R1 r2.1 WP-X
(X-T16 lives in tests/test_cp13_proposal.py).

Every test runs against a throwaway environment (tmp_path).
"""
from __future__ import annotations

import ast
import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import core.bootstrap as bootstrap
import core.route_entrypoint as route
from core import f108_clock
from core.autonomy import AutonomyLevel
from core.bootstrap import CODEX_DISABLED_VALUE, Runtime, main
from core.codex_cli_dispatcher import CodexCliDispatchError, CodexCliDispatcher
from core.identity import EntityType, new_id
from core.mission_runner import StepOutcome, StepStatus, ledger_path
from security.exec_verify import DisabledExecutable, ExecutableBinding, ExecutableRefusal
from tests.cp13_test_support import TestExecutableBinding

MISSION_ID = new_id(EntityType.MISSION)
REPO_ROOT = Path(__file__).resolve().parents[1]
EXEC_BLOCKER = "executable configuration: "
#: The exact `checks` key set of Runtime.preflight() at base 45430f1 (review F-2).
BASE_CHECK_KEYS = {
    "kill_switch_os_enforced", "scope_guard_os_enforced", "audit_chain_intact",
    "autonomy_is_observe", "workspace_nested_under_app", "workspace_writable",
    "data_writable", "running_as_root", "executable_identity_bound",
    "state_paths_absolute",
}


# ------------------------------------------------------------------ fixtures

@pytest.fixture
def env(tmp_path, monkeypatch):
    """Throwaway environment, same shape as tests/test_route_entrypoint.py's."""
    from tests._cp0708_service_worker import enroll_runtime

    app = tmp_path / "app"
    (app / "core").mkdir(parents=True)
    (app / "core" / "safety.py").write_text("# governance stand-in\n")
    workspace = app / "workspace"
    workspace.mkdir()
    data = tmp_path / "data"
    data.mkdir()
    halt_dir = tmp_path / "halt"
    halt_dir.mkdir()
    halt_file = halt_dir / "HALT"
    enroll_runtime(data / "jarvis_safety.db", halt_file, monkeypatch)
    for name, value in (
        ("JARVIS_HOME", tmp_path), ("JARVIS_APP", app), ("JARVIS_WORKSPACE", workspace),
        ("JARVIS_DATA", data), ("JARVIS_HALT_FILE", halt_file),
        ("JARVIS_SAFETY_DB", data / "jarvis_safety.db"),
        ("JARVIS_AUTONOMY_DB", data / "jarvis_autonomy.db"),
        ("JARVIS_AUDIT_DB", data / "jarvis_audit.db"),
    ):
        monkeypatch.setenv(name, str(value))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    monkeypatch.setenv("JARVIS_CODEX_BIN", CODEX_DISABLED_VALUE)
    monkeypatch.setenv("JARVIS_SYSTEMCTL_BIN", str(tmp_path / "fake_systemctl"))
    return SimpleNamespace(app=str(app), workspace=str(workspace), data=str(data),
                           tmp=tmp_path)


@pytest.fixture
def test_binding(monkeypatch):
    """Explicit test-only binding for every ExecutableBinding the Runtime builds
    (here: systemctl, and Codex only when it is NOT the disabled value)."""
    monkeypatch.setattr("core.bootstrap.ExecutableBinding", TestExecutableBinding)


def nominal(runtime, monkeypatch):
    """Every non-executable gate nominal, so the executable result decides `go`."""
    monkeypatch.setattr(runtime.kill_switch, "enforcement_report",
                        lambda: {"os_enforced": True, "verdict": "ENFORCED"})
    monkeypatch.setattr(runtime.kill_switch, "status",
                        lambda: SimpleNamespace(halted=False, detail="armed"))
    monkeypatch.setattr(runtime.kill_switch, "binding_report",
                        lambda: {"verified": True, "detail": "test", "restart_block": "PRESENT"})
    monkeypatch.setattr(runtime.scope_guard, "enforcement_report",
                        lambda: {"os_enforced": True, "verdict": "ENFORCED"})
    monkeypatch.setattr(runtime.audit, "verify_chain", lambda: {"intact": True})
    monkeypatch.setattr(runtime.autonomy, "current", lambda: AutonomyLevel.OBSERVE)
    monkeypatch.setattr(os, "access", lambda path, mode: True)
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    return runtime


def fake_go(runtime):
    report = {"go": True, "checks": {}, "blockers": [],
              "executable_security": {"codex": "DISABLED"}}
    runtime.preflight = lambda: report
    return report


def payload(step=None, **extra):
    body = {"mission_id": MISSION_ID, "index": 0, "total_steps": 1,
            "step": step if step is not None else {
                "step_id": "s1", "action": "hello", "risk_tier": 0,
                "side_effect_free": True},
            "dispatcher": {"timeout_seconds": 10.0}}
    body.update(extra)
    return body


def forbid_construction(monkeypatch):
    """Spies: any recovery-authorizer, ledger, dispatcher or MissionRunner
    construction during a refusal fails the test."""
    def boom(name):
        def _raise(*args, **kwargs):
            raise AssertionError(f"{name} must not be constructed")
        return _raise
    for name in ("build_dispatcher", "build_recovery_authorizer", "build_recovery_executor",
                 "build_health_check", "build_guard_provider", "MissionRunner",
                 "IdempotencyLedger", "CodexCliDispatcher"):
        monkeypatch.setattr(route, name, boom(name))


def forbid_processes(monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("no process may be started")
    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(subprocess, "Popen", boom)


def audit_row_count(rt):
    return rt.audit._conn().execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]


# ------------------------------------------------------------ preflight

@pytest.mark.skipif(os.name != "posix" or not hasattr(os, "geteuid"),
                    reason="real fd binding needs Linux (X-T1 is an L test)")
def test_x_t1_disabled_preflight_real_systemctl_binding_linux(env, monkeypatch):
    target = next((p for p in ("/usr/bin/systemctl", "/bin/true", "/usr/bin/true")
                   if ExecutableBinding(p).reason is None), None)
    if target is None:
        pytest.skip("no root-owned executable available for a real binding")
    monkeypatch.setenv("JARVIS_SYSTEMCTL_BIN", target)
    runtime = Runtime()
    assert runtime.codex_executable.disabled is True
    assert type(runtime.systemctl_executable) is ExecutableBinding
    report = runtime.preflight()
    assert not any(b.startswith(EXEC_BLOCKER) for b in report["blockers"])
    assert report["checks"]["executable_identity_bound"] is True
    assert report["executable_security"]["codex"] == "DISABLED"


def test_x_t1_hermetic_disabled_codex_lets_preflight_go(env, test_binding, monkeypatch):
    """(1) Disabled mode passes the Codex binding check with a DISABLED label;
    the checks key set is the same as with a bound Codex."""
    runtime = nominal(Runtime(), monkeypatch)
    assert type(runtime.codex_executable) is DisabledExecutable
    report = runtime.preflight()
    assert report["go"] is True, report["blockers"]
    assert report["checks"]["executable_identity_bound"] is True
    assert report["executable_security"]["codex"] == "DISABLED"
    assert report["executable_security"]["mode"] == "FD_BOUND"
    assert set(report["checks"]) == BASE_CHECK_KEYS

    monkeypatch.setenv("JARVIS_CODEX_BIN", str(env.tmp / "fake_codex"))
    bound = nominal(Runtime(), monkeypatch).preflight()
    assert bound["executable_security"]["codex"] == "FD_BOUND"
    assert set(bound["checks"]) == set(report["checks"])


def test_x_t2_disabled_codex_does_not_relax_systemctl(env, monkeypatch):
    """(5) The real ExecutableBinding still checks systemctl in disabled mode."""
    monkeypatch.setenv("JARVIS_SYSTEMCTL_BIN", "/nonexistent-jarvis/systemctl")
    runtime = nominal(Runtime(), monkeypatch)
    assert type(runtime.systemctl_executable) is ExecutableBinding
    report = runtime.preflight()
    assert report["go"] is False
    assert f"{EXEC_BLOCKER}FD_EXEC_UNAVAILABLE" in report["blockers"]
    assert report["checks"]["executable_identity_bound"] is False
    assert report["executable_security"]["codex"] == "DISABLED"
    assert report["executable_security"]["mode"] == "REFUSED"


@pytest.mark.parametrize("value", [
    None, "", "Disabled", "DISABLED", " disabled", "disabled ", "disabled\n",
    "off", "none", "/disabled",
    # (4) garbage and relative paths
    "codex", "./codex", "../codex", "bin/codex", "/usr/../bin/codex", "\x00disabled",
])
def test_x_t3_any_other_value_keeps_full_codex_checks(env, monkeypatch, value):
    """(3)+(4) Unset or any value other than the exact sentinel is an error."""
    if value is None:
        monkeypatch.delenv("JARVIS_CODEX_BIN", raising=False)
    elif "\x00" in value:
        # An environment variable cannot carry NUL; test the selector directly.
        binding = bootstrap._codex_executable(value)
        assert type(binding) is ExecutableBinding and binding.disabled is False
        assert binding.reason in ("INVALID_EXECUTABLE_CONFIG", "FD_EXEC_UNAVAILABLE")
        return
    else:
        monkeypatch.setenv("JARVIS_CODEX_BIN", value)
    runtime = nominal(Runtime(), monkeypatch)
    assert type(runtime.codex_executable) is ExecutableBinding
    assert runtime.codex_executable.disabled is False
    report = runtime.preflight()
    assert report["go"] is False
    codes = [b for b in report["blockers"] if b.startswith(EXEC_BLOCKER)]
    assert codes and codes[0] in (f"{EXEC_BLOCKER}INVALID_EXECUTABLE_CONFIG",
                                  f"{EXEC_BLOCKER}FD_EXEC_UNAVAILABLE")
    assert report["executable_security"]["codex"] == "REFUSED"
    if os.name == "posix" and value in (None, "", "Disabled", "DISABLED", " disabled",
                                        "disabled ", "disabled\n", "off", "none",
                                        "codex", "./codex", "../codex", "bin/codex",
                                        "/usr/../bin/codex"):
        assert codes[0] == f"{EXEC_BLOCKER}INVALID_EXECUTABLE_CONFIG"


def test_x_t3_selector_only_accepts_exact_str():
    class Sneaky(str):
        pass
    assert type(bootstrap._codex_executable(CODEX_DISABLED_VALUE)) is DisabledExecutable
    assert type(bootstrap._codex_executable(Sneaky("disabled"))) is ExecutableBinding
    assert type(bootstrap._codex_executable(b"disabled")) is ExecutableBinding
    assert CODEX_DISABLED_VALUE == "disabled"


def test_x_t4_systemctl_has_no_disabled_form(env, monkeypatch):
    monkeypatch.setenv("JARVIS_SYSTEMCTL_BIN", "disabled")
    runtime = nominal(Runtime(), monkeypatch)
    assert type(runtime.systemctl_executable) is ExecutableBinding
    assert runtime.systemctl_executable.disabled is False
    report = runtime.preflight()
    assert report["go"] is False
    expected = ("INVALID_EXECUTABLE_CONFIG" if os.name == "posix" and hasattr(os, "geteuid")
                else "FD_EXEC_UNAVAILABLE")
    assert f"{EXEC_BLOCKER}{expected}" in report["blockers"]


def test_x_t5_disabled_executable_contract():
    exe = DisabledExecutable()
    assert exe.disabled is True and ExecutableBinding.disabled is False
    assert exe.path is None and exe.identity is None
    assert exe.reason == "EXECUTABLE_DISABLED"
    assert exe.verify() is None
    for call in (exe.open_bound, lambda: exe.run(["exec"])):
        with pytest.raises(ExecutableRefusal) as info:
            call()
        assert info.value.code == "EXECUTABLE_DISABLED"


# ------------------------------------------------------- dispatch paths

def test_x_t6_codex_cli_dispatcher_refuses_without_a_process(tmp_path, monkeypatch):
    app = tmp_path / "app"
    app.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    d = CodexCliDispatcher(executable=DisabledExecutable(), workdir=str(work),
                           app_root=str(app), timeout_seconds=5.0)
    forbid_processes(monkeypatch)
    for worker in (None, "1"):  # direct run and the F-108 managed_run branch
        if worker:
            monkeypatch.setenv("JARVIS_F108_WORKER", worker)
        with pytest.raises(CodexCliDispatchError) as info:
            d({"action": "hello"})
        assert "EXECUTABLE_DISABLED" in str(info.value)


def test_x_t7_managed_run_refuses_without_popen(monkeypatch):
    from core.f108_output import managed_run
    forbid_processes(monkeypatch)
    with pytest.raises(ExecutableRefusal) as info:
        managed_run(DisabledExecutable(), ["exec"], ".", 1)
    assert info.value.code == "EXECUTABLE_DISABLED"


def test_x_t8_run_one_step_refuses_non_service_step(env, test_binding, monkeypatch):
    rt = Runtime()
    fake_go(rt)
    before = audit_row_count(rt)
    forbid_construction(monkeypatch)
    forbid_processes(monkeypatch)
    result = route.run_one_step(payload(), rt=rt)
    assert result["dispatched"] is False
    assert result["refused"] == "CODEX_DISABLED"
    assert not os.path.exists(ledger_path(rt))
    assert audit_row_count(rt) == before


@pytest.mark.parametrize("step", [
    {"step_id": "s1", "action": "hello", "service": ""},
    {"step_id": "s1", "action": "hello", "service": None},
    {"step_id": "s1", "action": "restart"},
    "not-a-dict",
])
def test_x_t8_falsy_or_absent_service_is_refused(env, test_binding, monkeypatch, step):
    rt = Runtime()
    fake_go(rt)
    forbid_construction(monkeypatch)
    result = route.run_one_step(payload(step=step), rt=rt)
    assert result == {"preflight": rt.preflight(), "dispatched": False,
                      "refused": "CODEX_DISABLED"}


def test_x_t8_preflight_still_first(env, test_binding, monkeypatch):
    rt = Runtime()
    refused = {"go": False, "blockers": ["kill switch halted: test"]}
    rt.preflight = lambda: refused
    forbid_construction(monkeypatch)
    assert route.run_one_step(payload(), rt=rt) == {"preflight": refused, "dispatched": False}


def test_x_t9_build_dispatcher_refuses(env, test_binding):
    rt = Runtime()
    with pytest.raises(route.CodexDisabled):
        route.build_dispatcher(rt, {})
    assert not hasattr(route, "_codex_disabled_dispatcher")  # F-6: no stand-in dispatcher


def test_x_t17_refusal_order_is_fixed(env, test_binding, monkeypatch):
    """CONTRACT-B6-R1 r2 N-6: preflight -> F-105 -> validate(mission_id) ->
    CODEX_DISABLED. An invalid mission id in disabled mode gets the ID refusal,
    and F-105 still precedes the ID check."""
    from core.identity import InvalidId
    rt = Runtime()
    assert route.codex_disabled(rt) is True
    fake_go(rt)
    forbid_construction(monkeypatch)
    with pytest.raises(InvalidId):
        route.run_one_step(payload(mission_id="not-a-valid-id"), rt=rt)
    body = payload(mission_id="not-a-valid-id")
    body["dispatcher"]["codex_bin"] = "/usr/bin/codex"
    with pytest.raises(route.PayloadExecutableConfigError) as info:
        route.run_one_step(body, rt=rt)
    assert info.value.code == "EXECUTABLE_OVERRIDE_FORBIDDEN"
    # A valid id reaches the Codex-disabled refusal.
    assert route.run_one_step(payload(), rt=rt)["refused"] == "CODEX_DISABLED"


@pytest.mark.parametrize("disabled", [True, False])
@pytest.mark.parametrize("section,key", [("dispatcher", "codex_bin"),
                                         ("recovery", "systemctl_bin")])
@pytest.mark.parametrize("value", ["disabled", "/usr/bin/codex"])
def test_x_t10_f105_overrides_rejected_in_both_modes(env, test_binding, monkeypatch,
                                                     disabled, section, key, value):
    """(6)+(7) F-105 keeps precedence over the disabled refusal, and the
    sentinel cannot be passed through the payload."""
    if not disabled:
        monkeypatch.setenv("JARVIS_CODEX_BIN", str(env.tmp / "fake_codex"))
    rt = Runtime()
    assert route.codex_disabled(rt) is disabled
    fake_go(rt)
    forbid_construction(monkeypatch)
    body = payload()
    body[section] = dict(body.get(section) or {}, **{key: value})
    with pytest.raises(route.PayloadExecutableConfigError) as info:
        route.run_one_step(body, rt=rt)
    assert info.value.code == "EXECUTABLE_OVERRIDE_FORBIDDEN"
    assert info.value.fields == [f"{section}.{key}"]


def test_x_t10_sentinel_cannot_be_smuggled_through_step_or_payload(env, test_binding,
                                                                   monkeypatch):
    """(7) In enabled mode, `disabled` anywhere in the step or payload changes
    nothing: the mode is fixed by the Runtime's own construction."""
    monkeypatch.setenv("JARVIS_CODEX_BIN", str(env.tmp / "fake_codex"))
    rt = Runtime()
    assert route.codex_disabled(rt) is False
    monkeypatch.setenv("JARVIS_CODEX_BIN", "disabled")  # after construction
    assert route.codex_disabled(rt) is False
    fake_go(rt)
    built = []

    def spy_build(runtime, config):
        built.append(config)
        raise RuntimeError("stop after dispatcher selection")
    monkeypatch.setattr(route, "build_dispatcher", spy_build)
    step = {"step_id": "s1", "action": "hello", "risk_tier": 0, "side_effect_free": True,
            "JARVIS_CODEX_BIN": "disabled", "codex_bin": "disabled", "disabled": True,
            "args": {"codex": "disabled"}}
    body = payload(step=step, codex_mode="disabled", JARVIS_CODEX_BIN="disabled")
    body["dispatcher"]["mode"] = "disabled"
    with pytest.raises(RuntimeError, match="stop after dispatcher selection"):
        route.run_one_step(body, rt=rt)
    assert built and built[0]["mode"] == "disabled"  # carried as config, never as the mode

    # And the reverse: a disabled Runtime cannot be re-enabled by the payload.
    monkeypatch.setenv("JARVIS_CODEX_BIN", "disabled")
    rt2 = Runtime()
    fake_go(rt2)
    forbid_construction(monkeypatch)
    body2 = payload(codex_mode="enabled")
    body2["dispatcher"]["executable"] = "/usr/bin/codex"
    assert route.run_one_step(body2, rt=rt2)["refused"] == "CODEX_DISABLED"


def _t11_captured_wiring(monkeypatch):
    rt = Runtime()
    fake_go(rt)
    captured = {}

    class FakeRunner:
        def __init__(self, runtime, mission_id, dispatcher, **kwargs):
            captured["dispatcher"] = dispatcher
            captured.update(kwargs)

        def run_step(self, step, index):
            return StepOutcome(index, "s1", "c1", StepStatus.DISPATCHED, "fake",
                               risk_tier=1)

        def close(self):
            pass

    monkeypatch.setattr(route, "MissionRunner", FakeRunner)
    monkeypatch.setattr(route, "build_recovery_authorizer", lambda runtime: runtime.recovery)
    step = {"step_id": "s1", "action": "restart", "service": "nginx", "risk_tier": 1}
    result = route.run_one_step(payload(step=step), rt=rt)
    return rt, result, captured


def test_x_t11_service_step_not_refused_and_routes_to_recovery(env, test_binding,
                                                              monkeypatch):
    rt, result, captured = _t11_captured_wiring(monkeypatch)
    assert result["dispatched"] is True and "refused" not in result
    # r2.1 F-6: the ordinary dispatcher exists but is bound to the disabled executable.
    assert isinstance(captured["dispatcher"], CodexCliDispatcher)
    assert captured["dispatcher"].executable is rt.codex_executable
    assert type(rt.codex_executable) is DisabledExecutable
    # JV-GOV-2262 (Council fix1215-w1 item 11): no recovery dispatcher is wired.
    assert captured["recovery_dispatcher"] is None
    assert captured["health_check"].executable is rt.systemctl_executable


@pytest.mark.xfail(strict=True, reason="JV-GOV-2262: pins the pre-fix /route wiring of "
                   "RecoveryExecutor as recovery_dispatcher; /route now passes None (F-132 hold)")
def test_x_t11_pin_route_wires_recovery_executor(env, test_binding, monkeypatch):
    rt, _result, captured = _t11_captured_wiring(monkeypatch)
    assert captured["recovery_dispatcher"].executable is rt.systemctl_executable


def test_x_t18_service_step_ordinary_dispatcher_never_invoked(env, test_binding, monkeypatch):
    """r2.1 X-T18: for a service step in disabled mode the real MissionRunner
    routes only to recovery_dispatcher (CR-3); the ordinary dispatcher object is
    never invoked (spy), and invoked directly it refuses with EXECUTABLE_DISABLED.
    build_dispatcher(rt, {}) for a non-service step still raises CodexDisabled."""
    from core.mission_runner import MissionRunner
    rt = Runtime()
    dispatcher = route.build_dispatcher(rt, {"timeout_seconds": 5.0}, service_step=True)
    assert dispatcher.executable is rt.codex_executable
    with pytest.raises(route.CodexDisabled):
        route.build_dispatcher(rt, {})
    with pytest.raises(route.CodexDisabled):
        route.build_dispatcher(rt, {}, service_step=1)  # only the literal True

    invoked = []
    real_call = CodexCliDispatcher.__call__

    def spy(self, step):
        invoked.append(step)
        return real_call(self, step)
    monkeypatch.setattr(CodexCliDispatcher, "__call__", spy)
    calls = []
    runner = MissionRunner(rt, MISSION_ID, dispatcher,
                           recovery_dispatcher=lambda a, s: calls.append((a, s)) or "ok")
    try:
        assert runner._dispatch({"action": "restart", "service": "nginx"}, "nginx") == "ok"
    finally:
        runner.close()
    assert calls == [("restart", "nginx")]
    assert invoked == []

    forbid_processes(monkeypatch)
    with pytest.raises(CodexCliDispatchError) as info:
        dispatcher({"action": "hello"})
    assert "EXECUTABLE_DISABLED" in str(info.value)


_FAKE_SYSTEMCTL_SRC = (
    "import sys\n"
    "argv = sys.argv[1:]\n"
    "if not argv:\n"
    "    sys.exit(1)\n"
    "if argv[0] == 'is-active':\n"
    "    sys.stdout.write('active\\n')\n"
    "    sys.exit(0)\n"
    "sys.stdout.write(argv[0] + ' ' + argv[-1] + ': done\\n')\n"
    "sys.exit(0)\n"
)


def _t11_end_to_end(env, monkeypatch):
    """Review F-3: a disabled-mode service step through run_one_step with the
    real MissionRunner (stub systemctl binding)."""
    import sys
    import time
    from core.campaign_state import CampaignStateStore
    from core.recovery_executor import RecoveryExecutor
    from infrastructure.guards import ProbeOutcome
    from infrastructure.persistent_guards import RECOVERY_CLAIM_STATE_FILENAME, write_heartbeat

    script = env.tmp / "fake_systemctl.py"
    script.write_text(_FAKE_SYSTEMCTL_SRC, encoding="utf-8")
    if os.name == "nt":
        shim = env.tmp / "fake_systemctl.cmd"
        shim.write_text(f'@echo off\r\n"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        shim = env.tmp / "fake_systemctl.sh"
        shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n',
                        encoding="utf-8")
        os.chmod(shim, 0o755)
    monkeypatch.setenv("JARVIS_SYSTEMCTL_BIN", str(shim))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "widget-svc")
    rt = Runtime()
    assert type(rt.codex_executable) is DisabledExecutable
    assert rt.recovery.authorize("widget-svc").risk_tier == 2
    fake_go(rt)
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    write_heartbeat(CampaignStateStore(os.path.join(rt.data, RECOVERY_CLAIM_STATE_FILENAME)),
                    time.time())

    # Same debounce priming as tests/test_continuous_cycle.py's permitted-dispatch test.
    real_provider = route.build_guard_provider

    def primed(rt_arg):
        provider = real_provider(rt_arg)

        def _primed(service):
            guard = provider(service)
            for _ in range(3):
                guard.observe(ProbeOutcome.UNHEALTHY)
            return guard
        return _primed
    monkeypatch.setattr(route, "build_guard_provider", primed)

    codex_calls, recovery_calls, launched = [], [], []

    def codex_spy(self, step):
        codex_calls.append(step)
        raise AssertionError("CodexCliDispatcher.__call__ must never be entered")
    monkeypatch.setattr(CodexCliDispatcher, "__call__", codex_spy)
    real_recovery_call = RecoveryExecutor.__call__

    def recovery_spy(self, action, service):
        recovery_calls.append((action, service))
        return real_recovery_call(self, action, service)
    monkeypatch.setattr(RecoveryExecutor, "__call__", recovery_spy)
    real_run = subprocess.run

    def guarded_run(argv, *args, **kwargs):
        assert argv[0] == str(shim), f"unexpected process: {argv!r}"
        launched.append(list(argv))
        return real_run(argv, *args, **kwargs)
    monkeypatch.setattr(subprocess, "run", guarded_run)

    step = {"step_id": "s1", "action": "restart", "service": "widget-svc", "risk_tier": 2,
            "dependencies_healthy": True, "side_effect_free": False}
    result = route.run_one_step(
        payload(step=step, recovery={"timeout_seconds": 10.0,
                                     "health_check_timeout_seconds": 10.0}),
        rt=rt)
    return result, recovery_calls, codex_calls, launched, shim


def test_x_t11_end_to_end_service_step_real_runner_never_enters_codex(env, test_binding,
                                                                     monkeypatch):
    """The independent assertions of the former end-to-end test, kept active:
    a disabled-mode service step is not Codex-refused and never enters
    CodexCliDispatcher. Since JV-GOV-2262 (Council fix1215-w1 item 11) the step
    is then denied by MissionRunner's CR-3 refusal: RecoveryExecutor is never
    called and no process (systemctl included) is launched."""
    result, recovery_calls, codex_calls, launched, _shim = _t11_end_to_end(env, monkeypatch)
    assert result["dispatched"] is True and "refused" not in result
    assert codex_calls == []
    assert result["status"] == "denied", (result["reason"], result["error"])
    assert "no recovery dispatcher injected" in result["reason"]
    assert recovery_calls == []
    assert launched == []


@pytest.mark.xfail(strict=True, reason="JV-GOV-2262: pins the pre-fix /route recovery dispatch "
                   "through the real RecoveryExecutor; /route now passes recovery_dispatcher=None")
def test_x_t11_end_to_end_service_step_real_runner_and_recovery_executor(env, test_binding,
                                                                        monkeypatch):
    result, recovery_calls, _codex_calls, launched, shim = _t11_end_to_end(env, monkeypatch)
    assert result["status"] == "dispatched", (result["reason"], result["error"])
    assert result["result"]["action"] == "restart"
    assert result["result"]["service"] == "widget-svc"
    assert recovery_calls == [("restart", "widget-svc")]
    assert launched and all(argv[0] == str(shim) for argv in launched)


def test_x_t12_continuous_cycle_step_is_not_dispatched(env, test_binding, monkeypatch, tmp_path):
    from core.campaign_state import CampaignStateStore
    from core.continuous_cycle import CycleOutcome, run_one_continuous_cycle
    from core.decision_ledger import DecisionLedger
    from core.planner import AuthorityEnvelope

    rt = Runtime()
    real = rt.preflight()
    simulated = dict(real, go=True, blockers=[])
    rt.preflight = lambda: simulated
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    ledger = DecisionLedger(env.data + "/decisions.db")
    cs = CampaignStateStore(env.data + "/campaign.db")
    record = ledger.propose("a1-claim:O1", {"objective_id": "O1"})
    ledger.commit(record.decision_key)
    objectives = tmp_path / "objectives.json"
    objectives.write_text(json.dumps({"objectives": [{"objective_id": "O1", "eligible": True}]}))
    envelope = AuthorityEnvelope(objective_id="O1", allowed_means=frozenset(("recon",)),
                                 allowed_scope=frozenset(("hostA",)), max_steps=10)
    monkeypatch.setattr(route, "build_dispatcher",
                        lambda *a: (_ for _ in ()).throw(AssertionError("no Codex dispatcher")))
    forbid_processes(monkeypatch)
    with f108_clock.seam(f108_clock.FakeClock()):
        result = run_one_continuous_cycle(rt, ledger, cs, "O1", str(objectives), envelope,
                                          {"hostA": True}, high_risk_actions=())
    assert result.outcome is CycleOutcome.PREFLIGHT_REFUSED
    # Disclosed mislabel (CONTRACT-B6-R1 r2 5.2 BF-d (iii)): the frozen A5 cycle
    # reports a CODEX_DISABLED refusal with its preflight wording. Not fixed here.
    assert result.reason == "preflight refused inside run_one_step mid-mission"
    assert len(result.step_results) == 1
    step_result = result.step_results[0]
    assert step_result["dispatched"] is False
    assert step_result["refused"] == "CODEX_DISABLED"
    assert step_result["code"] == "F108_CODEX_DISABLED"


def test_x_t15_f108_supervision_refuses_before_store_open(env, test_binding, monkeypatch):
    import core.f108_supervision as supervision
    rt = Runtime()
    fake_go(rt)

    def no_store(*args, **kwargs):
        raise AssertionError("F-108 store must not be opened")
    monkeypatch.setattr(supervision, "_connect", no_store)
    monkeypatch.setattr(supervision, "admit", no_store)
    with f108_clock.seam(f108_clock.FakeClock()):
        result = supervision.supervise(payload(), rt)
    assert result["dispatched"] is False
    assert result["status"] == "refused"
    assert result["code"] == "F108_CODEX_DISABLED"
    assert result["refused"] == "CODEX_DISABLED"
    assert not (Path(env.data) / supervision.DB_NAME).exists()

    # F-105 keeps precedence in supervision too.
    body = payload()
    body["dispatcher"]["codex_bin"] = "disabled"
    with f108_clock.seam(f108_clock.FakeClock()):
        result = supervision.supervise(body, rt)
    assert result["cli_exit"] == 3
    assert result["error"]["code"] == "EXECUTABLE_OVERRIDE_FORBIDDEN"


def test_x_t15_f108_supervision_lets_service_step_through(env, test_binding, monkeypatch):
    import core.f108_supervision as supervision
    rt = Runtime()
    fake_go(rt)
    opened = []

    def stop(*args, **kwargs):
        opened.append(True)
        raise RuntimeError("reached the F-108 store")
    monkeypatch.setattr(supervision, "_connect", stop)
    step = {"step_id": "s1", "action": "restart", "service": "nginx", "risk_tier": 1}
    with f108_clock.seam(f108_clock.FakeClock()):
        try:
            result = supervision.supervise(payload(step=step), rt)
        except RuntimeError:
            result = None
    assert opened, "a service-bearing step is not a Codex dispatch and is not refused here"
    assert result is None or result.get("code") != "F108_CODEX_DISABLED"


# ---------------------------------------------------------- allowlist, CLI

def _production_files(repo_root):
    for folder in ("core", "security", "infrastructure", "capabilities", "jarvis_platform",
                   "tools"):
        root = repo_root / folder
        if not root.is_dir():
            continue
        for path in root.rglob("*.py"):
            if "tests" in path.relative_to(repo_root).parts:
                continue
            yield path


_EXEC_FUNCS = {"run", "Popen", "call", "check_call", "check_output", "getoutput",
               "getstatusoutput", "system", "popen"}


def _mentions_codex(node):
    return any(isinstance(n, ast.Constant) and isinstance(n.value, str)
               and "codex" in n.value.lower() for n in ast.walk(node))


def _scan(repo_root):
    """AST scan of production code (review F-6). Returns construction sites of
    CodexCliDispatcher (direct, attribute-style `module.CodexCliDispatcher(...)`,
    import alias `... import CodexCliDispatcher as X; X(...)`), the modules
    importing it or its module, ExecutableBinding users, and process launches
    with a literal argument naming `codex`."""
    dispatcher_sites, binding_users, importers, codex_launches = set(), set(), set(), set()
    for path in _production_files(repo_root):
        source = path.read_text(encoding="utf-8")
        rel = path.relative_to(repo_root).as_posix()
        tree = ast.parse(source)
        func_of = {}
        for fn in ast.walk(tree):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for node in ast.walk(fn):
                    func_of.setdefault(id(node), fn.name)
        names = {"CodexCliDispatcher"}
        module_aliases = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if alias.name == "CodexCliDispatcher":
                        names.add(alias.asname or alias.name)
                        importers.add(rel)
                    if alias.name == "codex_cli_dispatcher":
                        module_aliases.add(alias.asname or alias.name)
                        importers.add(rel)
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.endswith("codex_cli_dispatcher"):
                        importers.add(rel)
                        module_aliases.add(alias.asname or alias.name.split(".")[0])
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                if ((isinstance(func, ast.Name) and func.id in names)
                        or (isinstance(func, ast.Attribute)
                            and func.attr == "CodexCliDispatcher")):
                    dispatcher_sites.add((rel, func_of.get(id(node))))
                launcher = func.attr if isinstance(func, ast.Attribute) else (
                    func.id if isinstance(func, ast.Name) else "")
                if ((launcher in _EXEC_FUNCS or launcher.startswith(("exec", "spawn")))
                        and any(_mentions_codex(arg) for arg in
                                [*node.args, *[k.value for k in node.keywords]])):
                    codex_launches.add((rel, node.lineno))
            if isinstance(node, (ast.Name, ast.Attribute)) and (
                    getattr(node, "id", None) == "ExecutableBinding"
                    or getattr(node, "attr", None) == "ExecutableBinding"):
                binding_users.add(rel)
    return {"dispatcher_sites": dispatcher_sites, "importers": importers,
            "codex_launches": codex_launches, "binding_users": binding_users}


def test_x_t13_construction_allowlist():
    found = _scan(REPO_ROOT)
    assert found["dispatcher_sites"] == {("core/route_entrypoint.py", "build_dispatcher")}
    assert found["importers"] == {"core/route_entrypoint.py"}
    assert found["codex_launches"] == set()
    assert found["binding_users"] - {"security/exec_verify.py"} == {
        "core/bootstrap.py", "core/codex_cli_dispatcher.py", "core/f108_output.py",
        "core/recovery_executor.py"}


def test_x_t13_allowlist_scanner_catches_attribute_and_alias_forms(tmp_path):
    """Negative control for the F-6 scanner: each evasive form is detected."""
    samples = {
        "attr.py": "import core.codex_cli_dispatcher as m\ndef f():\n    return m.CodexCliDispatcher()\n",
        "alias.py": ("from core.codex_cli_dispatcher import CodexCliDispatcher as D\n"
                     "def g():\n    return D()\n"),
        "launch.py": "import subprocess\ndef h():\n    subprocess.run(['codex', 'exec'])\n",
    }
    root = tmp_path / "core"
    root.mkdir()
    for name, text in samples.items():
        (root / name).write_text(text, encoding="utf-8")
    found = _scan(tmp_path)
    assert found["dispatcher_sites"] == {("core/attr.py", "f"), ("core/alias.py", "g")}
    assert found["importers"] == {"core/attr.py", "core/alias.py"}
    assert found["codex_launches"] == {("core/launch.py", 3)}


def test_x_t14_main_prints_codex_line(env, test_binding, monkeypatch, capsys):
    real_runtime = Runtime

    def built():
        return nominal(real_runtime(), monkeypatch)
    monkeypatch.setattr(bootstrap, "Runtime", built)
    assert main(["preflight"]) == 0
    out = capsys.readouterr().out
    lines = out.splitlines()
    i = next(n for n, line in enumerate(lines) if line.startswith("restart block:"))
    assert lines[i + 1] == "codex dispatch: DISABLED (every Codex dispatch path refuses)"
    import re
    printed = {m.group(1) for line in lines
               if (m := re.match(r"^  \[(?:ok  |FAIL)\] (\w+) = ", line))}
    assert printed == BASE_CHECK_KEYS  # review F-2: exact base-45430f1 check set


def test_x_t14_main_codex_line_bound_and_refused(env, test_binding, monkeypatch, capsys):
    real_runtime = Runtime
    monkeypatch.setattr(bootstrap, "Runtime", lambda: nominal(real_runtime(), monkeypatch))
    monkeypatch.setenv("JARVIS_CODEX_BIN", str(env.tmp / "fake_codex"))
    main(["preflight"])
    assert "codex dispatch: BOUND" in capsys.readouterr().out.splitlines()
    monkeypatch.setattr("core.bootstrap.ExecutableBinding", ExecutableBinding)
    monkeypatch.setenv("JARVIS_CODEX_BIN", "Disabled")
    assert main(["preflight"]) == 1
    out = capsys.readouterr().out.splitlines()
    assert any(line.startswith("codex dispatch: REFUSED (") for line in out)
