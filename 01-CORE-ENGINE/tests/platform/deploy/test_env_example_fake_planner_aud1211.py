"""AUD-1211-034 (env example): JARVIS_PLANNER_PROVIDER=fake does not end "planning failed".

deploy/env/jarvis-platform.env.example used to say that with `fake` "every mission ends
'planning failed'". The audit (M12-R5b) showed otherwise: the fake provider returns a fixed plan
(one step per tool, first three in name order) that passes planning; the gates then refuse the
tier-3 step because no approver is wired. This pins the documented behaviour to the code.
"""
from pathlib import Path

import pytest

from jarvis_platform import __main__ as M
from jarvis_platform.planner.providers import FakeProvider
from jarvis_platform.tools.outcome import CheckedDispatcher

ROOT = Path(__file__).resolve().parents[4]
EXAMPLE = ROOT / "deploy" / "env" / "jarvis-platform.env.example"


def test_fake_provider_passes_planning_against_the_production_tool_catalog():
    adapter = M._PlannerAdapter(FakeProvider(), CheckedDispatcher(M.production_dispatcher()))
    plan = adapter.plan("investigate the failing test", {})        # no PlanRefused
    steps = plan["steps"]
    assert len(steps) == 3 and all(s.get("args") == {} for s in steps)
    actions = [s["action"] for s in steps]
    assert actions == sorted(actions)                               # fixed, name order
    # at least one step is tier 3: with no approver wired the kernel denies it at the gates
    assert any(s.get("risk_tier", 0) >= 3 for s in steps)


def test_env_example_no_longer_claims_planning_failed():
    if not EXAMPLE.is_file():
        pytest.skip("root deploy/ not in this tree (deployed JARVIS_APP layout)")
    text = EXAMPLE.read_text(encoding="utf-8")
    assert 'so every mission\n#          ends "planning failed"' not in text
    assert 'It does NOT end "planning failed"' in text
    assert "JARVIS_PLANNER_PROVIDER=fake" in text.splitlines()
