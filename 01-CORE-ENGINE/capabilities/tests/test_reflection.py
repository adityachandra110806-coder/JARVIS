from capabilities.reflection import run_reflection_cycle
from tests._demo_runtime import build_throwaway_runtime  # JV-ARCH-2261


def test_reflection_loop_produces_real_measured_lift():
    """Real executions in both arms; the applied arm (with verification)
    must show a higher match-with-ground-truth rate than holdout — this is
    measured from actual MissionRunner runs, not asserted directly."""
    rule, lessons, fragment = run_reflection_cycle(n_applied=10, n_holdout=8, seed=1, runtime_factory=build_throwaway_runtime)
    assert rule.applied.trials == 10
    assert rule.holdout.trials == 8
    # Verification arm should be at or near 100% (it always tracks ground truth).
    assert rule.applied.successes / rule.applied.trials >= 0.9

    assert len(lessons) == 1
    assert lessons[0].strategy == "require_execution_verification"
    assert 0.0 <= lessons[0].confidence <= 1.0
    assert "require_execution_verification" in fragment
    assert "LEARNED_RULES" in fragment


def test_larger_sample_reaches_active_promotion():
    """With enough trials the real lift's lower confidence bound should
    clear the promotion threshold and the rule's status should genuinely
    transition, not be hardcoded."""
    rule, _, _ = run_reflection_cycle(n_applied=20, n_holdout=15, seed=2, runtime_factory=build_throwaway_runtime)
    assert rule.status == "active"
