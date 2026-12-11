from types import SimpleNamespace

import pytest

from core.autonomy import AutonomyLevel
from core.bootstrap import Runtime
from core.mission_runner import StepOutcome, StepStatus


@pytest.fixture
def env(tmp_path, monkeypatch, b6_binding):
    app = tmp_path / "app"
    (app / "core").mkdir(parents=True)
    (app / "core" / "safety.py").write_text("# stand-in\n")
    (app / "workspace").mkdir()
    data = tmp_path / "data"
    data.mkdir()
    halt_dir = tmp_path / "halt"
    halt_dir.mkdir()
    halt_file = halt_dir / "HALT"
    b6_binding(data / "jarvis_safety.db", halt_file)  # TEST-ONLY emulated B6 binding; no-op without B6
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("JARVIS_APP", str(app))
    monkeypatch.setenv("JARVIS_WORKSPACE", str(app / "workspace"))
    monkeypatch.setenv("JARVIS_DATA", str(data))
    monkeypatch.setenv("JARVIS_HALT_FILE", str(halt_file))
    monkeypatch.setenv("JARVIS_SAFETY_DB", str(data / "jarvis_safety.db"))
    monkeypatch.setenv("JARVIS_AUTONOMY_DB", str(data / "jarvis_autonomy.db"))
    monkeypatch.setenv("JARVIS_AUDIT_DB", str(data / "jarvis_audit.db"))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    return SimpleNamespace(tmp=tmp_path, data=data, halt_file=halt_file)


@pytest.fixture
def rt(env):
    r = Runtime()
    r.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    return r


class FakeRt:
    """Kill-switch stand-in for fake-runner tests."""
    def __init__(self):
        self.halted = False
        self.kill_switch = self

    def assert_running(self, ctx=""):
        from core.safety import SystemHalted
        if self.halted:
            raise SystemHalted("halted")


class FakeRunner:
    """Scripted run_step: statuses by call number (default dispatched)."""
    def __init__(self, script=None, on_call=None):
        self.script = script or {}
        self.calls = []
        self.on_call = on_call

    def run_step(self, step, index=0):
        self.calls.append((index, step))
        if self.on_call:
            self.on_call(len(self.calls))
        st = self.script.get(len(self.calls), StepStatus.DISPATCHED)
        return StepOutcome(index, step.get("step_id", f"s{index}"), "cor", st, f"fake-{st.value}")


class FakePlanner:
    def __init__(self, plans):
        self.plans = list(plans)
        self.contexts = []

    def plan(self, goal, context):
        self.contexts.append(context)
        return self.plans.pop(0) if len(self.plans) > 1 else self.plans[0]


def step(action="read_file", **kw):
    s = {"action": action, "risk_tier": 1, "description": "d", "side_effect_free": True}
    s.update(kw)
    return s
