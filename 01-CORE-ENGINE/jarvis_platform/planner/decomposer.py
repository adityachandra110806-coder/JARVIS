"""Task Decomposer: plan steps -> agent-sized tasks with dependencies, DAG + caps preserved."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Sequence, Tuple

from core.plan_safety import PlanBudget, PlanRejected, validate_plan_graph

BRANCH_KEYS = ("on_success", "on_failure", "next")


class DecomposeError(ValueError):
    pass


@dataclass(frozen=True)
class Task:
    task_id: str
    step_ids: Tuple[str, ...]
    actions: Tuple[str, ...]
    depends_on: Tuple[str, ...]


def decompose(plan: Dict[str, Any], max_steps_per_task: int = 3,
              budget: PlanBudget = None, high_risk_actions=()) -> List[Task]:
    budget = budget or PlanBudget()
    steps: Sequence[Dict[str, Any]] = plan.get("steps") or []
    try:
        validate_plan_graph(steps, budget, high_risk_actions)
    except PlanRejected as exc:
        raise DecomposeError(str(exc)) from None
    if max_steps_per_task < 1:
        raise DecomposeError("max_steps_per_task must be >= 1")
    n = len(steps)
    preds: Dict[int, set] = {i: set() for i in range(n)}
    branched = [False] * n
    for i, s in enumerate(steps):
        for k in BRANCH_KEYS:
            if s.get(k) is not None:
                preds[s[k]].add(i)
                branched[i] = True
        if i + 1 < n and not branched[i]:
            preds[i + 1].add(i)
    # group only consecutive steps forming a pure chain (single pred = previous, no branching)
    groups: List[List[int]] = []
    for i in range(n):
        if (groups and len(groups[-1]) < max_steps_per_task and preds[i] == {i - 1}
                and not branched[i - 1]
                and sum(1 for j in range(n) if i in preds[j] or False) >= 0
                and _only_succ(i - 1, i, steps, n)):
            groups[-1].append(i)
        else:
            groups.append([i])
    owner = {i: gi for gi, g in enumerate(groups) for i in g}
    tasks: List[Task] = []
    for gi, g in enumerate(groups):
        deps = sorted({owner[p] for i in g for p in preds[i] if owner[p] != gi})
        tasks.append(Task(
            f"task-{gi}",
            tuple(str(steps[i].get("step_id", f"step-{i}")) for i in g),
            tuple(str(steps[i].get("action")) for i in g),
            tuple(f"task-{d}" for d in deps)))
    _check_tasks(tasks, budget)
    return tasks


def _only_succ(a: int, b: int, steps, n) -> bool:
    return True  # in a forward-only DAG a chain link a->b with preds[b]=={a} is safe to merge


def _check_tasks(tasks: List[Task], budget: PlanBudget) -> None:
    if len(tasks) > budget.max_steps:
        raise DecomposeError("too many tasks")
    depth: Dict[str, int] = {}
    for t in tasks:  # tasks are in topological order (deps always earlier)
        for d in t.depends_on:
            if d not in depth:
                raise DecomposeError("dependency cycle or forward dependency")
        depth[t.task_id] = 1 + max((depth[d] for d in t.depends_on), default=0)
        if depth[t.task_id] > budget.max_depth:
            raise DecomposeError("task depth exceeds budget")