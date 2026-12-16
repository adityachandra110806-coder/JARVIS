"""fix1215 W6b round 3: JV-MNT-959 decomposer part (COUNCIL-fix1215-w6b-RULING item 43).

The two always-true predicates were removed; representative decompositions are unchanged.
"""
from __future__ import annotations

import inspect

from jarvis_platform.planner import decomposer
from jarvis_platform.planner.decomposer import decompose


def _step(i, action="a", **kw):
    return {"step_id": f"s{i}", "action": action, **kw}


def test_mnt959_no_op_predicates_are_gone():
    src = inspect.getsource(decomposer)
    assert not hasattr(decomposer, "_only_succ")
    assert ">= 0" not in src


def test_mnt959_linear_chain_is_grouped_by_the_cap():
    tasks = decompose({"steps": [_step(i) for i in range(5)]}, max_steps_per_task=2)
    assert [t.step_ids for t in tasks] == [("s0", "s1"), ("s2", "s3"), ("s4",)]
    assert [t.depends_on for t in tasks] == [(), ("task-0",), ("task-1",)]


def test_mnt959_branching_step_ends_its_group():
    steps = [_step(0), _step(1, on_success=3, on_failure=2), _step(2), _step(3)]
    tasks = decompose({"steps": steps}, max_steps_per_task=3)
    assert [t.step_ids for t in tasks] == [("s0", "s1"), ("s2",), ("s3",)]
    assert [t.depends_on for t in tasks] == [(), ("task-0",), ("task-0", "task-1")]
