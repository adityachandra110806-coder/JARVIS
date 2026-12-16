from pathlib import Path

from capabilities.demo_harness import run_project
from tests._demo_runtime import build_throwaway_runtime  # JV-ARCH-2261
from capabilities.reflection import run_reflection_cycle


def test_promoted_reflection_state_does_not_reach_subsequent_execution(tmp_path):
    """A promoted lesson exists, but no production execution API consumes it."""
    rt = build_throwaway_runtime(str(tmp_path / "execution"))
    try:
        steps = [
            {
                "action": "write_file",
                "risk_tier": 1,
                "description": "write deterministic externally observable output",
                "side_effect_free": False,
                "write_paths": ["workspace/outcome.txt"],
                "args": {"path": "outcome.txt", "content": "unchanged\n"},
            }
        ]

        control = run_project(rt, steps)

        rule, lessons, fragment = run_reflection_cycle(
            n_applied=20, n_holdout=15, seed=2, runtime_factory=build_throwaway_runtime)
        assert rule.status == "active"
        assert lessons[0].strategy == "require_execution_verification"
        assert "require_execution_verification" in fragment

        treatment = run_project(rt, steps)

        assert treatment.statuses() == control.statuses() == {"dispatched": 1}
        assert treatment.outcomes[0].result == control.outcomes[0].result
        assert Path(rt.workspace, "outcome.txt").read_text() == "unchanged\n"
    finally:
        # CR-021-DEC-1: deterministic teardown of the throwaway Runtime's
        # WAL-mode AuditLog connection, whose cleanup would otherwise
        # depend on GC timing rather than being guaranteed at test end
        # (see .campaign/decisions/CR-021-DEC-1.md).
        try:
            rt.audit.close()
        except Exception:
            pass
