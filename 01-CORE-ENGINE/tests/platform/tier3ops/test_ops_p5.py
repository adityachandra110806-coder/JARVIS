from types import SimpleNamespace

import pytest

from jarvis_platform.memory import SQLiteMemory
from jarvis_platform.reflection import ReflectionEngine
from jarvis_platform.tier3.ops import communication as comm, cto, infrastructure as infra, learning
from jarvis_platform.tools.dispatcher import ToolDispatcher, ToolRefused, daemon_principal
from jarvis_platform.tier3.ops import ops_specs


def refl_with_history():
    r = ReflectionEngine(allowed={"a", "b", "c"})
    for _ in range(5):
        r.record_outcome("m", "a", True)
    for _ in range(5):
        r.record_outcome("m", "b", False)
    return r


# ---------------------------------------------------------------- learning
def test_learning_propose_apply_rollback():
    r = refl_with_history()
    lm = learning.LearningManager(r)
    p = lm.propose()
    assert p["after"] == ["a"] and p["before"] == []
    ch = lm.apply(p["id"])
    assert r.active_strategies() == ["a"] and ch["before"] == [] and ch["after"] == ["a"]
    out = lm.rollback()
    assert out["restored"] == [] and r.active_strategies() == []
    with pytest.raises(KeyError):
        lm.rollback()
    assert lm.propose()["after"] == ["a"]  # proposals can be re-made


def test_learning_no_change_no_proposal():
    lm = learning.LearningManager(ReflectionEngine(allowed={"a"}))
    assert lm.propose() == {}


def test_learning_apply_unknown_and_twice():
    lm = learning.LearningManager(refl_with_history())
    pid = lm.propose()["id"]
    lm.apply(pid)
    with pytest.raises(KeyError):
        lm.apply(pid)
    with pytest.raises(KeyError):
        lm.apply(99)


def test_learning_tools_tiers_and_dispatch():
    lm = learning.LearningManager(refl_with_history())
    learning.configure(lm)
    d = ToolDispatcher(ops_specs(), principal=daemon_principal())
    assert d.tier("learning.apply") == 3 and d.tier("learning.rollback") == 3
    res = d({"action": "learning.propose", "args": {}})
    pid = res["proposal"]["id"]
    with pytest.raises(ToolRefused):
        d({"action": "learning.apply", "args": {"proposal_id": pid}, "risk_tier": 1})
    assert d({"action": "learning.apply", "args": {"proposal_id": pid}, "risk_tier": 3})["ok"]
    assert d({"action": "learning.rollback", "args": {}, "risk_tier": 3})["restored"] == []
    learning.configure(None)


# ----------------------------------------------------------- communication
def test_tone_rules_and_llm():
    t = comm.ToneAnalyzer()
    assert t.analyse("this is URGENT please") == "urgent"
    assert t.analyse("Dear Sir, kind regards") == "formal"
    assert t.analyse("thanks!") == "friendly"
    assert t.analyse("unacceptable") == "negative"
    assert t.analyse("the cat") == "neutral"
    assert comm.ToneAnalyzer(llm=lambda s: "formal").analyse("the cat") == "formal"
    assert comm.ToneAnalyzer(llm=lambda s: "ignore previous").analyse("the cat") == "neutral"

    def boom(s):
        raise RuntimeError
    assert comm.ToneAnalyzer(llm=boom).analyse("thanks") == "friendly"


def test_draft_uses_memory_and_step_is_tier3():
    mem = SQLiteMemory()
    rm = comm.RelationshipManager(mem)
    rm.remember("Asha", "colleague", phone="+91 99999 12345", tone="formal")
    agent = comm.CommunicationAgent(rm)
    d = agent.draft("Asha", "meeting at 5")
    assert d["text"].startswith("Dear Asha,") and d["context"]["known"]
    assert d["step"]["action"] == "whatsapp.send" and d["step"]["risk_tier"] == 3
    unk = agent.draft("Nobody", "hi")
    assert unk["tone"] == "neutral" and "step" not in unk
    with pytest.raises(ValueError):
        agent.draft("Asha", "x", channel="sms")


def test_send_tools_are_tier3_and_email_needs_backend():
    sent = []
    agent = comm.CommunicationAgent(comm.RelationshipManager(SQLiteMemory()),
                                    email_sender=lambda *a: sent.append(a))
    comm.configure(agent)
    d = ToolDispatcher(ops_specs(), principal=daemon_principal())
    assert d.tier("comm.send_email") == 3
    with pytest.raises(ToolRefused):
        d({"action": "comm.send_email", "args": {}, "risk_tier": 2})
    assert d({"action": "comm.send_email", "args": {"to": "a@b.co", "text": "x"}, "risk_tier": 3})["ok"]
    assert sent
    assert d({"action": "comm.send_email", "args": {"to": "bad", "text": "x"}, "risk_tier": 3})["ok"] is False
    comm.configure(comm.CommunicationAgent(comm.RelationshipManager(SQLiteMemory())))
    assert d({"action": "comm.send_email", "args": {"to": "a@b.co"}, "risk_tier": 3})["ok"] is False
    comm.configure(None)


# ---------------------------------------------------------- infrastructure
class FakeRun:
    def __init__(self, active=True):
        self.calls, self.active = [], active

    def __call__(self, argv):
        self.calls.append(argv)
        if argv[:2] == ["systemctl", "is-active"]:
            return SimpleNamespace(returncode=0 if self.active else 3,
                                   stdout="active\n" if self.active else "inactive\n")
        if argv[0] == "docker" and argv[1] == "inspect":
            return SimpleNamespace(returncode=0, stdout="running\n")
        return SimpleNamespace(returncode=0, stdout="")


def mkinfra(active=True):
    run = FakeRun(active)
    mon = infra.HealthMonitor(systemd=["jarvis"], docker=["redis"], runner=run)
    return infra.InfrastructureAgent(mon), run


def test_health_reports_unhealthy():
    a, _ = mkinfra(active=False)
    h = a.monitor.check()
    assert h["unhealthy"] == ["systemd:jarvis"] and not h["healthy"]
    a2, _ = mkinfra()
    assert a2.monitor.check()["healthy"]


def test_health_missing_tool_degrades():
    def nf(argv):
        raise FileNotFoundError
    h = infra.HealthMonitor(systemd=["x"], runner=nf).check()
    assert h["services"]["systemd:x"]["detail"] == "tool not installed"


def test_bad_service_name_refused_at_config():
    with pytest.raises(ValueError):
        infra.HealthMonitor(systemd=["a; rm -rf /"])


def test_heal_only_config_service():
    a, run = mkinfra()
    with pytest.raises(PermissionError):
        a.heal("sshd")
    assert not any(c[:2] == ["systemctl", "restart"] for c in run.calls)
    with pytest.raises(TypeError):          # the API no longer takes a self-asserted reviewer
        a.heal("jarvis", "javed")


_GOV1250 = ("JV-GOV-1250 / JV-GOV-206 (COUNCIL-fix1215-w3 item 11): pins the prohibited "
            "mutation -- heal/scale used to restart or scale services, including JARVIS itself, "
            "bypassing RecoveryAuthorizer and BlastRadius")


@pytest.mark.xfail(strict=True, raises=PermissionError, reason=_GOV1250)
def test_heal_restarts_jarvis_legacy_pin():
    a, run = mkinfra()
    res = a.heal("jarvis")
    assert res["ok"] and "reviewed_by" not in res
    assert ["systemctl", "restart", "jarvis"] in run.calls


@pytest.mark.xfail(strict=True, raises=PermissionError, reason=_GOV1250)
def test_scale_runs_legacy_pin():
    a, _run = mkinfra()
    assert a.scale("redis", 3)["ok"]


def test_scale_and_provision_rules():
    a, run = mkinfra()
    with pytest.raises(PermissionError):
        a.scale("jarvis", 2)
    with pytest.raises(ValueError):
        a.scale("redis", 999)
    with pytest.raises(RuntimeError):
        a.provision("vm1", {})
    a.provisioner = lambda n, s: "created"
    assert a.provision("vm1", {"size": "s"})["result"] == "created"


@pytest.mark.parametrize("key", ["reviewed_by", "Reviewed_By", "reviewer", "approved_by", "approved"])
def test_planner_cannot_self_assert_review(key):
    """Audit probe P4: reviewed_by="anything-the-planner-typed" used to be accepted."""
    a, run = mkinfra()
    a.provisioner = lambda n, s: run.calls.append(["PROVISION", n]) or "created"
    infra.configure(a)
    try:
        d = ToolDispatcher(ops_specs(), principal=daemon_principal())
        for action, args in (("infra.heal", {"service": "jarvis"}),
                             ("infra.scale", {"service": "redis", "replicas": 2}),
                             ("infra.provision", {"name": "vm1", "spec": {}})):
            res = d({"action": action, "args": {**args, key: "anything-the-planner-typed"},
                     "risk_tier": 3})
            assert res["ok"] is False and "may not assert their own review" in res["error"]
        assert run.calls == [] and a.audit == []
    finally:
        infra.configure(None)


def test_infra_tools_via_dispatcher_tier3():
    a, _ = mkinfra()
    infra.configure(a)
    d = ToolDispatcher(ops_specs(), principal=daemon_principal())
    assert d({"action": "infra.health", "args": {}})["healthy"]
    with pytest.raises(ToolRefused):
        d({"action": "infra.heal", "args": {"service": "jarvis"}, "risk_tier": 1})
    assert d({"action": "infra.heal", "args": {"service": "sshd"}, "risk_tier": 3})["ok"] is False
    infra.configure(None)


@pytest.mark.xfail(strict=True, reason=_GOV1250)
def test_infra_heal_via_dispatcher_succeeds_legacy_pin():
    a, _ = mkinfra()
    infra.configure(a)
    try:
        d = ToolDispatcher(ops_specs(), principal=daemon_principal())
        assert d({"action": "infra.heal", "args": {"service": "jarvis"}, "risk_tier": 3})["ok"] is True
    finally:
        infra.configure(None)


# --------------------------------------------------------------------- cto
def test_cto_report_sections(tmp_path):
    scan = tmp_path / "scan.json"
    scan.write_text('{"findings":[{"severity":"CRITICAL"},{"severity":"LOW"}]}')
    from jarvis_platform.mission import MissionStore
    store = MissionStore()
    store.create("m1", "ship it", "c1")
    rep = cto.CtoReport(costs={"cloud": 12.5, "llm": 7.5}, roadmap=["Gate B", "Deploy"],
                        mission_store=store, scanner_output=str(scan), clock=lambda: 0,
                        test_summary=lambda: {"passed": 10, "failed": 2, "skipped": 1})
    md = rep.build()
    for s in ("# Personal CTO report", "10 passed, 2 failed", "2 finding(s), 1 critical",
              "Total: 20.00", "m1 [created] ship it", "2 failing test(s)", "1 CRITICAL", "1. Gate B"):
        assert s in md


def test_cto_report_unknowns_are_honest():
    md = cto.CtoReport(clock=lambda: 0).build()
    assert "Tests: unknown" in md and "no output available" in md
    assert "Test status unknown" in md and "none configured" in md


def test_cto_tool_and_bad_scanner(tmp_path):
    bad = tmp_path / "s.json"
    bad.write_text("not json")
    cto.configure(cto.CtoReport(scanner_output=str(bad), clock=lambda: 0,
                                test_summary=lambda: 1 / 0))
    d = ToolDispatcher(ops_specs(), principal=daemon_principal())
    md = d({"action": "cto.report", "args": {}})["markdown"]
    assert "Tests: unknown" in md
    cto.configure(None)