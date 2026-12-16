"""JV-REL-2243 (COUNCIL-fix1215-w3 item 15, option a) and JV-REL-2263
(COUNCIL-fix1215-w6a item 34): the A5 continuous cycle re-reads the kill
switch after an uncertain, legacy or otherwise non-dispatched F-108 worker
result, returns terminal HALTED when it is tripped or unreadable, and stops
the outer loop on an unresolved (WITHHELD) supervision result even when the
switch is readable and clear. Ordinary completed cycles keep continuing.

`supervise` is replaced by a scripted fake: these tests are about what the
cycle does with each worker result, not about F-108 itself. Full
worker-to-CLI HALTED propagation is tracked under F-093 O2 v3.
"""
from __future__ import annotations

import pytest

import core.continuous_cycle as continuous_cycle
from core.campaign_state import CampaignStateStore
from core.continuous_cycle import CycleOutcome, run_continuous_cycle
from core.decision_ledger import DecisionLedger
from core.identity import EntityType, new_id
from tests.test_continuous_cycle import (  # noqa: F401  (env, rt are pytest fixtures)
    _campaign_state_path, _claim, _decision_ledger_path, _envelope, _objectives_file,
    _seed_low_tier_handoff, env, rt, simulate_hardened_preflight,
)

UNCERTAIN = {"status": "uncertain", "dispatched": False, "attempt_id": "att-1",
             "reason": "attempt evidence unavailable"}
LEGACY_HALTED = {"status": "legacy_exception", "cli_exit": 4,
                 "error": "SystemHalted: JARVIS is halted", "halted": True}
COMPLETED = {"status": "dispatched", "dispatched": True, "next_index": None}


@pytest.fixture
def world(rt, env, tmp_path, monkeypatch):
    simulate_hardened_preflight(rt)   # static: never reflects the later trip
    ledger = DecisionLedger(_decision_ledger_path(env))
    cs = CampaignStateStore(_campaign_state_path(env))
    _seed_low_tier_handoff(cs, "O1", new_id(EntityType.MISSION))
    _claim(ledger, "O1")
    path = _objectives_file(tmp_path, [{"objective_id": "O1", "eligible": True}])
    calls = []

    def script(result, before=None):
        def fake_supervise(payload, runtime):
            calls.append(payload["index"])
            if before is not None:
                before()
            return dict(result)
        monkeypatch.setattr(continuous_cycle, "supervise", fake_supervise)

    def loop(max_cycles=5):
        return run_continuous_cycle(
            rt, ledger, cs, "O1", path, _envelope("O1"), {"hostA": True},
            max_cycles=max_cycles, high_risk_actions=(),
        )

    yield type("World", (), {"script": staticmethod(script), "loop": staticmethod(loop),
                             "calls": calls, "rt": rt})
    ledger.close()
    cs.close()


def _trip(rt):
    assert rt.kill_switch.trip(reason="REL-2243 test halt", by="test").code == "TRIPPED"


@pytest.mark.parametrize("result", [UNCERTAIN, LEGACY_HALTED,
                                    {"status": "escalated", "attempt_id": "att-2"},
                                    {"dispatched": False}])
def test_cycle_stops_on_halt_inside_worker(world, result):
    world.script(result, before=lambda: _trip(world.rt))
    report = world.loop()
    assert [c.outcome for c in report.cycles] == [CycleOutcome.HALTED]
    assert report.stopped is True and "kill switch" in report.stop_reason
    assert world.calls == [0]                        # no successor step, no successor cycle
    assert CycleOutcome.HALTED in continuous_cycle._TERMINAL_OUTCOMES


@pytest.mark.parametrize("result", [UNCERTAIN, LEGACY_HALTED])
def test_cycle_stops_when_kill_switch_unreadable(world, monkeypatch, result):
    def unreadable():
        raise OSError("safety store unreadable")
    world.script(result)
    monkeypatch.setattr(world.rt.kill_switch, "status", unreadable)
    report = world.loop()
    assert [c.outcome for c in report.cycles] == [CycleOutcome.HALTED]
    assert report.stopped is True and "unreadable" in report.cycles[0].reason
    assert world.calls == [0]


def test_uncertain_with_clear_switch_is_withheld_and_stops_outer_loop(world):
    """No durable HALT anywhere: the switch reads clear, supervision is still
    unresolved -- WITHHELD is kept and zero successor cycles start."""
    world.script(UNCERTAIN)
    report = world.loop()
    assert world.rt.kill_switch.status().halted is False
    assert [c.outcome for c in report.cycles] == [CycleOutcome.WITHHELD_AT_EXECUTE_RECHECK]
    assert report.stopped is True
    assert world.calls == [0]
    assert CycleOutcome.WITHHELD_AT_EXECUTE_RECHECK in continuous_cycle._TERMINAL_OUTCOMES


def test_legacy_result_with_clear_switch_stays_terminal_preflight_refused(world):
    world.script(LEGACY_HALTED)
    report = world.loop()
    assert [c.outcome for c in report.cycles] == [CycleOutcome.PREFLIGHT_REFUSED]
    assert report.stopped is True and world.calls == [0]


def test_completed_cycles_still_continue(world):
    world.script(COMPLETED)
    report = world.loop(max_cycles=3)
    assert [c.outcome for c in report.cycles] == [CycleOutcome.CONSUMED] * 3
    assert report.stopped is False and "max_cycles=3" in report.stop_reason
    assert world.calls == [0, 0, 0]
    assert CycleOutcome.CONSUMED not in continuous_cycle._TERMINAL_OUTCOMES
