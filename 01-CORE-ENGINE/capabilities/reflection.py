"""Reflection-based self-improvement — Capability #16 MMI.

A genuine closed loop, reusing real H0 pieces rather than reimplementing
them: real `core.mission_runner.MissionRunner` executions (via this
campaign's `capabilities.local_dispatcher.LocalDispatcher`) produce real
`StepOutcome`s -> fed as real success/failure observations into
`core.evidence.RuleEvidence` (existing, tested, previously uncalled in
production per HANDOVER.md) -> `core.plan_safety.sanitize_lessons()`
(existing, tested) reduces the resulting rule to an allowlisted strategy id
plus numbers, never free text -> `render_lessons_block()` renders the
injection-safe prompt fragment a real planner call would receive.

The scenario tested: `require_execution_verification` (an existing
allowlisted strategy id in `core.plan_safety.ALLOWED_STRATEGIES` — not
invented here) is hypothesized to make a mission's reported step status
trustworthy. Each simulated mission writes a file whose content is
correct only some of the time (a stand-in for "the planner occasionally
produces a slightly wrong value" — a real failure mode, not a contrived
one). Success, for evidence purposes, is defined as: *did the reported
step status correctly reflect whether the file content was actually
correct* — i.e., is the report trustworthy — NOT "did the write nominally
complete". Without verification, `write_file` always dispatches
successfully regardless of content correctness, so the report is only
right by chance. With the rule applied, an added bounded `read_file` step returns the actual content. The
evidence evaluator compares that returned content to the expected value;
it does not reclassify a successful read as a failed dispatch. This is measured by actually running both arms through the real
gated pipeline many times, not asserted.
"""

from __future__ import annotations

import random
import time
from typing import List, Tuple

from core.evidence import ARM_APPLIED, ARM_HOLDOUT, RuleEvidence
from core.mission_runner import StepStatus
from core.plan_safety import sanitize_lessons, render_lessons_block

from capabilities.demo_harness import DEMO_RUNTIME_NOT_INJECTED, run_project


CORRECT_CONTENT = "the correct mission output\n"
WRONG_CONTENT = "the WRNG mission output\n"  # a plausible "planner typo" failure mode


def _run_one_mission(rt, apply_verification: bool, rng: random.Random) -> bool:
    """Compare the observed mission result (including verification) to ground truth."""
    content_is_correct = rng.random() >= 0.30  # ~30% of missions produce a bad value
    content = CORRECT_CONTENT if content_is_correct else WRONG_CONTENT

    steps = [
        {
            "action": "write_file",
            "risk_tier": 1,
            "description": "write mission output",
            "side_effect_free": False,
            "write_paths": ["workspace/output.txt"],
            "args": {"path": "output.txt", "content": content},
        }
    ]
    if apply_verification:
        steps.append(
            {
                "action": "read_file",
                "risk_tier": 1,
                "description": "read mission output for verification",
                "side_effect_free": True,
                "args": {"path": "output.txt"},
            }
        )

    report = run_project(rt, steps)
    final_status = report.outcomes[-1].status
    reported_success = final_status == StepStatus.DISPATCHED
    if apply_verification and reported_success:
        reported_success = report.outcomes[-1].result["content"] == CORRECT_CONTENT
    return reported_success == content_is_correct


def run_reflection_cycle(
    n_applied: int = 8, n_holdout: int = 6, seed: int = 20260821, *, runtime_factory=None
) -> Tuple[RuleEvidence, List, str]:
    """Runs real missions in both arms, feeds real outcomes into a real
    RuleEvidence ledger, and returns (evidence, sanitized_lessons,
    rendered_prompt_fragment).

    JV-ARCH-2261: the throwaway runtime is built by the injected `runtime_factory(root)`
    (test support, tests/_demo_runtime.py); without one this refuses before creating anything."""
    if runtime_factory is None:
        raise RuntimeError(DEMO_RUNTIME_NOT_INJECTED)
    rng = random.Random(seed)
    rule = RuleEvidence(rule_id="r-require-verification-01", strategy="require_execution_verification")

    import tempfile

    root = tempfile.mkdtemp(prefix="jarvis_reflection_demo_")
    try:
        rt = runtime_factory(root)
        now = time.time()
        for _ in range(n_applied):
            matched = _run_one_mission(rt, apply_verification=True, rng=rng)
            rule.record_outcome(ARM_APPLIED, matched, now)
        for _ in range(n_holdout):
            matched = _run_one_mission(rt, apply_verification=False, rng=rng)
            rule.record_outcome(ARM_HOLDOUT, matched, now)
    finally:
        import shutil

        # CR-021-DEC-1: close the throwaway Runtime's WAL-mode AuditLog
        # connection before rmtree, deterministically rather than relying
        # on GC timing (see .campaign/decisions/CR-021-DEC-1.md).
        # locals().get, not a bare `rt`, since runtime_factory()
        # itself could raise before binding rt -- same guard pattern as
        # demo_harness.py's own prior fix for this identical case.
        rt_ref = locals().get("rt")
        if rt_ref is not None:
            try:
                rt_ref.audit.close()
            except Exception:
                pass
        shutil.rmtree(root, ignore_errors=True)

    lessons = sanitize_lessons([rule], now=now)
    fragment = render_lessons_block(lessons)
    return rule, lessons, fragment
