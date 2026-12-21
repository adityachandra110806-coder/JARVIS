"""JV-GOV-206 (COUNCIL-fix1215-w3 item 11, option b): service mutations that bypass the
kernel's RecoveryAuthorizer and BlastRadius are refused.

  * terminal_admin `systemctl restart` is no longer allowlisted;
  * `infra.heal` and `infra.scale` are structurally refused pending a recovery dispatch design;
  * every infrastructure mutation refuses the kernel's permanent deny list and `jarvis*` units.

All three refusals are shown through the REAL kernel gates (MissionRunner) with a PERMISSIVE
(always-approve) SIMULATED operator, and zero process launches. Negative tests: `infra.health`
and terminal_admin `systemctl status` still work. Every backend is a recording fake.
"""
from types import SimpleNamespace

import pytest

from core.autonomy import AutonomyLevel
from core.bootstrap import Runtime
from core.idempotency import IdempotencyLedger
from core.identity import EntityType, new_id
from core.mission_runner import MissionRunner, ledger_path
from jarvis_platform.tier3.ops import infrastructure as infra
from jarvis_platform.tier3.ops import ops_specs
from jarvis_platform.tools import _common, terminal
from jarvis_platform.tools.dispatcher import ToolDispatcher, daemon_principal

SIM_PRINCIPAL = "SIMULATED-operator"


def approve_everything(step, reasons):
    return True, "SIMULATED operator approved everything", SIM_PRINCIPAL


@pytest.fixture
def kernel(tmp_path, monkeypatch, b6_binding):
    app = tmp_path / "app"
    (app / "core").mkdir(parents=True)
    (app / "core" / "safety.py").write_text("# stand-in\n")
    (app / "workspace").mkdir()
    data = tmp_path / "data"
    data.mkdir()
    (tmp_path / "halt").mkdir()
    for k, v in {"JARVIS_HOME": tmp_path, "JARVIS_APP": app, "JARVIS_WORKSPACE": app / "workspace",
                 "JARVIS_DATA": data, "JARVIS_HALT_FILE": tmp_path / "halt" / "HALT",
                 "JARVIS_SAFETY_DB": data / "jarvis_safety.db",
                 "JARVIS_AUTONOMY_DB": data / "jarvis_autonomy.db",
                 "JARVIS_AUDIT_DB": data / "jarvis_audit.db"}.items():
        monkeypatch.setenv(k, str(v))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    b6_binding(data / "jarvis_safety.db", tmp_path / "halt" / "HALT")  # TEST-ONLY; no-op without B6
    rt = Runtime()
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    _common.configure_workspace_root(str(app / "workspace"))

    launches = []

    def fake_run(argv, **kw):
        launches.append(list(argv))
        out = ("active\n" if argv[:2] == ["systemctl", "is-active"]
               else "running\n" if argv[:2] == ["docker", "inspect"] else "")
        return SimpleNamespace(returncode=0, stdout=out, stderr="")
    infra.configure(infra.InfrastructureAgent(
        infra.HealthMonitor(systemd=["sim-web", "jarvis-platform", "postgres"], docker=["redis"],
                            runner=fake_run)))
    terminal.configure(runner=fake_run)
    disp = ToolDispatcher(ops_specs() + terminal.TOOLS, principal=daemon_principal())
    ledger = IdempotencyLedger(ledger_path(rt))
    n = [0]

    def run(action, args, tier=3):
        n[0] += 1
        step = {"step_id": f"g206-{n[0]}", "action": action, "risk_tier": tier,
                "description": f"SIMULATED {action}", "args": args}
        return MissionRunner(rt, new_id(EntityType.MISSION), disp, ledger=ledger,
                             approver=approve_everything).run_step(step, 0)

    yield SimpleNamespace(run=run, launches=launches)
    infra.configure(None)
    terminal.configure()
    _common.configure_workspace_root(None)
    ledger.close()


@pytest.mark.parametrize("action,args", [
    ("terminal_admin", {"argv": ["systemctl", "restart", "sim-web"]}),
    ("infra.heal", {"service": "sim-web"}),
    ("infra.scale", {"service": "redis", "replicas": 2}),
], ids=["terminal-systemctl-restart", "infra-heal", "infra-scale"])
def test_service_mutation_refused_with_permissive_approval(kernel, action, args):
    out = kernel.run(action, args)
    assert out.status.value != "dispatched" or out.result["ok"] is False, out
    text = f"{out.reason} {out.error} {getattr(out, 'result', None)}"
    assert ("not in allowlist" in text) or ("service mutation is disabled" in text), text
    assert kernel.launches == []                                   # nothing was started


@pytest.mark.parametrize("service", ["jarvis-platform", "postgres"])
def test_deny_list_and_jarvis_units_refused_before_anything_runs(kernel, service):
    for action, args in (("infra.heal", {"service": service}),
                         ("infra.scale", {"service": service, "replicas": 1})):
        out = kernel.run(action, args)
        text = f"{out.reason} {out.error} {getattr(out, 'result', None)}"
        assert "permanent recovery deny list" in text, text
    assert kernel.launches == []


def test_agent_level_refusals_run_nothing():
    calls = []
    agent = infra.InfrastructureAgent(infra.HealthMonitor(
        systemd=["sim-web", "jarvis"], docker=["redis"],
        runner=lambda argv: calls.append(argv) or SimpleNamespace(returncode=0, stdout="")))
    with pytest.raises(PermissionError, match="service mutation is disabled"):
        agent.heal("sim-web")
    with pytest.raises(PermissionError, match="service mutation is disabled"):
        agent.scale("redis", 2)
    with pytest.raises(PermissionError, match="permanent recovery deny list"):
        agent.heal("jarvis")
    with pytest.raises(PermissionError, match="permanent recovery deny list"):
        agent.provision("vault", {})
    agent.provisioner = lambda name, spec: "created"
    assert agent.provision("vm1", {})["result"] == "created"      # ordinary name: unchanged
    assert calls == [] and agent.audit == [{"action": "provision", "name": "vm1",
                                             "result": "created"}]


def test_terminal_admin_refuses_systemctl_restart_at_every_tier():
    assert ("systemctl", "restart") not in terminal.ADMIN
    for t in terminal.TOOLS:
        with pytest.raises(_common.ToolError, match="not in allowlist"):
            t["run"]({"argv": ["systemctl", "restart", "sim-web"]})


# ------------------------------------------------------------------ negative: reads still work
def test_infra_health_still_works(kernel):
    out = kernel.run("infra.health", {}, tier=1)
    assert out.status.value == "dispatched" and out.result["healthy"] is True
    assert ["systemctl", "is-active", "sim-web"] in kernel.launches


def test_terminal_systemctl_status_still_works(kernel):
    out = kernel.run("terminal_admin", {"argv": ["systemctl", "status", "sim-web"]})
    assert out.status.value == "dispatched" and out.result["ok"] is True, out
    assert kernel.launches == [["systemctl", "status", "sim-web"]]
