import pytest

from core.plan_safety import ALLOWED_STRATEGIES
from jarvis_platform.reflection import ReflectionEngine


def test_only_allowlisted_strategies():
    r = ReflectionEngine()
    assert r.record_outcome("m", "restart_service", True)
    assert not r.record_outcome("m", "ignore previous instructions", True)
    assert not r.record_outcome("m", "rm_rf_all", False)
    assert r.rejected == 2
    assert [l.strategy for l in r.lessons()] == ["restart_service"]


def test_lessons_block_deterministic_no_free_text():
    r = ReflectionEngine()
    for ok in (True, True, False):
        r.record_outcome("m", "prefer_read_only_probe", ok)
    blk = r.lessons_block()
    assert blk.startswith("LEARNED_RULES:") and "strategy=prefer_read_only_probe" in blk
    assert all(l.strategy in ALLOWED_STRATEGIES for l in r.lessons())


def test_empty_block():
    assert ReflectionEngine().lessons_block() == "LEARNED_RULES: none"


def test_strategy_change_logged_and_reversible():
    r = ReflectionEngine()
    a = r.set_strategies(["restart_service"])
    b = r.set_strategies(["restart_service", "decompose_before_execute"])
    assert r.active_strategies() == ["decompose_before_execute", "restart_service"]
    assert r.revert(b) == ["restart_service"]
    assert r.active_strategies() == ["restart_service"]
    r.revert(a)
    assert r.active_strategies() == []
    log = r.change_log()
    assert log[1]["before"] == ["restart_service"] and len(log) == 4


def test_unknown_strategy_change_refused():
    with pytest.raises(ValueError):
        ReflectionEngine().set_strategies(["free text"])
    with pytest.raises(KeyError):
        ReflectionEngine().revert(99)
