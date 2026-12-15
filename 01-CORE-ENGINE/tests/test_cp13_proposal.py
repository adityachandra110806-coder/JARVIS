"""Hermetic CP-13 proposal checks; not run during preparation."""
import io
import json
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core import route_entrypoint as route
from core.codex_cli_dispatcher import CodexCliDispatcher, CodexCliDispatchError
from core.recovery_executor import RecoveryActionError, RecoveryExecutor, SystemctlHealthCheck
from security.exec_verify import ExecutableBinding, ExecutableRefusal


@pytest.mark.parametrize("value", [None, "", "codex", "relative/codex", "/tmp/a\x00b", "/tmp/../bin/x"])
def test_invalid_operator_value_has_no_spawn(value, monkeypatch):
    child = Mock(side_effect=AssertionError("child spawned"))
    monkeypatch.setattr("security.exec_verify.subprocess.run", child)
    binding = ExecutableBinding(value)
    with pytest.raises(ExecutableRefusal):
        binding.run(["exec"])
    child.assert_not_called()


@pytest.mark.parametrize("site", ["codex", "action", "probe"])
def test_no_descriptor_never_falls_back(site, tmp_path, monkeypatch):
    child = Mock(side_effect=AssertionError("child spawned"))
    monkeypatch.setattr("security.exec_verify.subprocess.run", child)
    binding = Mock(spec=ExecutableBinding)
    binding.run.side_effect = ExecutableRefusal("FD_EXEC_UNAVAILABLE")
    if site == "codex":
        d = CodexCliDispatcher(executable=binding, workdir=str(tmp_path), app_root=str(tmp_path.parent / "app"))
        with pytest.raises(CodexCliDispatchError, match="FD_EXEC_UNAVAILABLE"):
            d({"action": "hello"})
    elif site == "action":
        with pytest.raises(RecoveryActionError, match="FD_EXEC_UNAVAILABLE"):
            RecoveryExecutor(executable=binding)("restart", "demo.service")
    else:
        assert SystemctlHealthCheck(executable=binding)("demo.service") is False
    child.assert_not_called()


@pytest.mark.parametrize("config,code,fields", [
    ({"dispatcher": {"codex_bin": None}}, "EXECUTABLE_OVERRIDE_FORBIDDEN", ["dispatcher.codex_bin"]),
    ({"recovery": {"systemctl_bin": ""}}, "EXECUTABLE_OVERRIDE_FORBIDDEN", ["recovery.systemctl_bin"]),
    ({"dispatcher": {"codex_bin": "attacker"}, "recovery": {"systemctl_bin": "trusted"}}, "EXECUTABLE_OVERRIDE_FORBIDDEN", ["dispatcher.codex_bin", "recovery.systemctl_bin"]),
    ({"dispatcher": 7}, "INVALID_EXECUTABLE_CONFIG_CONTAINER", ["dispatcher"]),
    ({"recovery": []}, "INVALID_EXECUTABLE_CONFIG_CONTAINER", ["recovery"]),
    ({"dispatcher": [], "recovery": False}, "INVALID_EXECUTABLE_CONFIG_CONTAINER", ["dispatcher", "recovery"]),
    ({"dispatcher": [], "recovery": {"systemctl_bin": "attacker"}}, "INVALID_EXECUTABLE_CONFIG_CONTAINER", ["dispatcher"]),
])
def test_payload_refusal_before_any_construction(config, code, fields, monkeypatch):
    rt = SimpleNamespace(preflight=lambda: {"go": True})
    monkeypatch.setattr(route, "IdempotencyLedger", Mock(side_effect=AssertionError("ledger")))
    monkeypatch.setattr(route, "build_recovery_authorizer", Mock(side_effect=AssertionError("authorizer")))
    monkeypatch.setattr(route, "MissionRunner", Mock(side_effect=AssertionError("runner")))
    with pytest.raises(route.PayloadExecutableConfigError) as err:
        route.run_one_step({"mission_id": "not-even-validated", "step": {"service": "demo.service"}, **config}, rt)
    assert (err.value.code, err.value.fields) == (code, fields)


def test_preflight_no_go_precedes_payload_validation():
    rt = SimpleNamespace(preflight=lambda: {"go": False})
    assert route.run_one_step({"dispatcher": []}, rt) == {"preflight": {"go": False}, "dispatched": False}


def test_main_exit_three_exact_json(monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"mission_id": "x", "step": {}, "dispatcher": {"codex_bin": "attacker"}})))
    monkeypatch.setattr(route, "Runtime", lambda: SimpleNamespace(preflight=lambda: {"go": True}))
    monkeypatch.setattr("core.bootstrap.Runtime", route.Runtime)
    assert route.main() == 3
    assert capsys.readouterr().out == '{"error":{"code":"EXECUTABLE_OVERRIDE_FORBIDDEN","fields":["dispatcher.codex_bin"]},"dispatched":false}\n'


def test_no_go_descriptor_preflight_cli_exit_two_no_child(monkeypatch, capsys):
    from core.bootstrap import Runtime
    from core.autonomy import AutonomyLevel
    rt = object.__new__(Runtime)
    rt._store_blocker = None
    rt.kill_switch = SimpleNamespace(
        binding_report=lambda: {"verified": True, "restart_block": "ABSENT",
                                "service_enforcement": "UNVERIFIED"},
        enforcement_report=lambda: {"os_enforced": True},
        status=lambda: SimpleNamespace(halted=False, detail=""))
    rt.scope_guard = SimpleNamespace(enforcement_report=lambda: {"os_enforced": True})
    rt.audit = SimpleNamespace(verify_chain=lambda: {"intact": True})
    rt.autonomy = SimpleNamespace(current=lambda: AutonomyLevel.OBSERVE)
    rt.app, rt.workspace, rt.data = "/tmp/cp13-app", "/tmp/cp13-app/workspace", "/tmp/cp13-data"
    rt.codex_executable = SimpleNamespace(
        verify=Mock(side_effect=ExecutableRefusal("FD_EXEC_UNAVAILABLE")))
    rt.systemctl_executable = SimpleNamespace(verify=Mock())
    monkeypatch.setattr("core.bootstrap.os.access", lambda path, mode: True)
    child = Mock(side_effect=AssertionError("child spawned"))
    monkeypatch.setattr("security.exec_verify.subprocess.run", child)
    monkeypatch.setattr(route, "Runtime", lambda: rt)
    monkeypatch.setattr("core.bootstrap.Runtime", route.Runtime)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({
        "mission_id": "x", "step": {}, "dispatcher": {"codex_bin": "attacker"}})))
    assert route.main() == 2
    report = json.loads(capsys.readouterr().out)["preflight"]
    assert report["checks"]["executable_identity_bound"] is False
    assert report["executable_security"] == {"mode": "REFUSED", "residual_risk": "NONE_EXECUTED",
                                             "codex": "REFUSED"}
    assert "executable configuration: FD_EXEC_UNAVAILABLE" in report["blockers"]
    child.assert_not_called()
