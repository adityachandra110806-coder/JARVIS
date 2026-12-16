"""Ops Tier-3 tools through the REAL kernel gates (audit P5 issue 14).

Each test sends comm.send_email / infra.heal / learning.apply as a mission step through
core.mission_runner.MissionRunner into ToolDispatcher(ops_specs()).

SIMULATED: the "operator" is a scripted Python callable and every backend is a fake (no email
is sent, no systemctl runs). These tests show that the kernel asks and that a refusal stops
the tool. They are NOT evidence that a real human approval path exists (production wires no
approver; see FIX-P5.md / F-102).
"""
from types import SimpleNamespace

import pytest

from core.autonomy import AutonomyLevel
from core.bootstrap import Runtime
from core.idempotency import IdempotencyLedger
from core.identity import EntityType, new_id
from core.mission_runner import MissionRunner, ledger_path
from jarvis_platform.memory import SQLiteMemory
from jarvis_platform.reflection import ReflectionEngine
from jarvis_platform.tier3.ops import communication as comm, infrastructure as infra, learning
from jarvis_platform.tier3.ops import ops_specs
from jarvis_platform.tools.dispatcher import ToolDispatcher, daemon_principal

SIM_PRINCIPAL = "SIMULATED-operator"


@pytest.fixture
def world(tmp_path, monkeypatch, b6_binding):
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

    sent, restarts = [], []
    comm.configure(comm.CommunicationAgent(comm.RelationshipManager(SQLiteMemory()),
                                           email_sender=lambda *a: sent.append(a)))

    def fake_run(argv):
        restarts.append(argv)
        return SimpleNamespace(returncode=0, stdout="")
    infra.configure(infra.InfrastructureAgent(
        infra.HealthMonitor(systemd=["sim-web"], runner=fake_run)))
    refl = ReflectionEngine(allowed={"a", "b"})
    for _ in range(5):
        refl.record_outcome("m", "a", True)
        refl.record_outcome("m", "b", False)
    lm = learning.LearningManager(refl)
    learning.configure(lm)
    pid = lm.propose()["id"]

    disp = ToolDispatcher(ops_specs(), principal=daemon_principal())
    ledger = IdempotencyLedger(ledger_path(rt))
    n = [0]

    def run(approver, action, args, tier=3):
        n[0] += 1
        step = {"step_id": f"ops-{n[0]}", "action": action, "risk_tier": tier,
                "description": f"SIMULATED {action}", "args": args}
        return MissionRunner(rt, new_id(EntityType.MISSION), disp, ledger=ledger,
                             approver=approver).run_step(step, 0)

    yield SimpleNamespace(run=run, sent=sent, restarts=restarts, refl=refl, pid=pid)
    comm.configure(None)
    infra.configure(None)
    learning.configure(None)


class SimulatedOperator:
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def __call__(self, step, reasons):
        self.asked.append((step["action"], dict(step.get("args") or {}), list(reasons)))
        return self.answer, f"SIMULATED operator {'approved' if self.answer else 'declined'}", SIM_PRINCIPAL


def cases(w):
    return [("comm.send_email", {"to": "a@b.co", "text": "hello"}),
            ("infra.heal", {"service": "sim-web"}),
            ("learning.apply", {"proposal_id": w.pid})]


def nothing_happened(w):
    return w.sent == [] and w.restarts == [] and w.refl.active_strategies() == []


def test_SIMULATED_deny_approver_refuses_every_ops_tier3_tool(world):
    op = SimulatedOperator(False)
    for action, args in cases(world):
        out = world.run(op, action, args)
        assert out.status.value == "denied", (action, out)
        assert "approval refused" in out.reason and "SIMULATED operator declined" in out.reason
    assert [a for a, _, _ in op.asked] == [a for a, _ in cases(world)]   # each one was asked
    assert nothing_happened(world)


def test_SIMULATED_no_approver_refuses_every_ops_tier3_tool(world):
    for action, args in cases(world):
        out = world.run(None, action, args)
        assert out.status.value == "denied" and "no approver configured" in out.reason
    assert nothing_happened(world)


def test_SIMULATED_scripted_approver_lets_ops_tier3_tools_run(world):
    op = SimulatedOperator(True)
    # JV-GOV-206 (COUNCIL-fix1215-w3 item 11): infra.heal is structurally refused even when
    # approved; its old "approved heal restarts" expectation is the strict xfail below.
    allowed = [(a, args) for a, args in cases(world) if a != "infra.heal"]
    for action, args in allowed:
        out = world.run(op, action, args)
        assert out.status.value == "dispatched", (action, out)
        assert out.result["ok"] is True, (action, out.result)
    assert len(op.asked) == 2
    for _action, shown_args, reasons in op.asked:
        assert shown_args and any("tier 3 requires explicit human approval" in r for r in reasons)
    assert len(world.sent) == 1                                   # fake sender, no real email
    assert world.restarts == []
    assert world.refl.active_strategies() == ["a"]


def test_SIMULATED_approved_heal_is_refused_and_restarts_nothing(world):
    out = world.run(SimulatedOperator(True), "infra.heal", {"service": "sim-web"})
    assert out.result["ok"] is False and "service mutation is disabled" in out.result["error"]
    assert world.restarts == []


@pytest.mark.xfail(strict=True, reason=(
    "JV-GOV-1250 / JV-GOV-206 (COUNCIL-fix1215-w3 item 11): pins the prohibited mutation -- an "
    "approved infra.heal restarted the service, bypassing RecoveryAuthorizer and BlastRadius"))
def test_SIMULATED_approved_heal_restarts_legacy_pin(world):
    out = world.run(SimulatedOperator(True), "infra.heal", {"service": "sim-web"})
    assert out.status.value == "dispatched" and out.result["ok"] is True
    assert world.restarts == [["systemctl", "restart", "sim-web"]]


def test_SIMULATED_understated_tier_is_not_dispatched_unattended(world):
    """Planner declares tier 1 for a tier-3 tool: no approval is asked (the kernel has no
    recorded tier for platform tools -- deferred, kernel-owned), but ToolDispatcher refuses
    after the gates, so nothing is sent. This pins the backstop only."""
    op = SimulatedOperator(True)
    out = world.run(op, "comm.send_email", {"to": "a@b.co", "text": "x"}, tier=1)
    assert out.status.value not in ("dispatched", "skipped") and world.sent == []


def test_SIMULATED_self_asserted_review_is_refused_even_when_approved(world):
    op = SimulatedOperator(True)
    out = world.run(op, "infra.heal", {"service": "sim-web",
                                       "reviewed_by": "anything-the-planner-typed"})
    assert world.restarts == []
    assert op.asked[0][1]["reviewed_by"] == "anything-the-planner-typed"   # the human saw it
    assert out.result["ok"] is False and "may not assert their own review" in out.result["error"]
