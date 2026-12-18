"""
Plan-graph and prompt-boundary safety for the JARVIS Phase 4 LLM planner.

Two problems the Phase 4 report does not address.

A. Branch-index validation is not graph validation.
   Checking that every branch index is in range does not stop step 5 from
   branching to step 2, which branches back to 5. The mission engine will
   happily run that until something else stops it. Plans need to be proven
   acyclic and bounded before they enter the runtime.

B. Learned lessons are laundered attacker input.
   The loop is: web page -> mission output -> reflection -> lesson text ->
   planner prompt. Anything JARVIS reads on the internet can therefore end
   up as instruction-shaped text inside the next planning prompt. The plan
   schema does not help here, because the injection happens before the
   model produces the plan.

   The fix is that lessons must never reach the prompt as free text. They
   are rendered from an allowlisted strategy enum plus numbers. If a
   strategy id is not in the allowlist, the lesson is dropped, not escaped.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Sequence, Set, Tuple

# --------------------------------------------------------------------------
# A. Plan graph validation
# --------------------------------------------------------------------------


class PlanRejected(ValueError):
    """Raised when a model-produced plan must not enter the mission runtime."""


@dataclass
class PlanBudget:
    max_steps: int = 25
    max_depth: int = 15
    max_high_risk_steps: int = 3
    allow_backward_edges: bool = False
    # Does a step with only `on_failure` set fall through to the next step on
    # success? This depends on the mission engine's branch semantics, which
    # differ between designs and are not documented in the Phase 4 report.
    # Default False = strict: any branch key suppresses fallthrough, so such a
    # plan is REJECTED as containing unreachable steps. Rejecting a valid plan
    # is recoverable; accepting one whose orphaned steps never run is not.
    fallthrough_on_unhandled_branch: bool = False
    branch_keys: Tuple[str, ...] = ("on_success", "on_failure", "next")


def validate_plan_graph(
    steps: Sequence[Dict[str, Any]],
    budget: Optional[PlanBudget] = None,
    high_risk_actions: Iterable[str] = (),
) -> None:
    """Raise PlanRejected unless the plan is a bounded, acyclic, reachable DAG."""
    budget = budget or PlanBudget()
    high_risk = set(high_risk_actions)

    if not steps:
        raise PlanRejected("empty plan")
    if len(steps) > budget.max_steps:
        raise PlanRejected(f"plan has {len(steps)} steps, budget is {budget.max_steps}")

    # AUD-1211-019: a non-object step is a rejected plan, not an AttributeError.
    for i, step in enumerate(steps):
        if not isinstance(step, Mapping):
            raise PlanRejected(f"step {i}: must be an object, got {type(step).__name__}")

    n = len(steps)
    edges: Dict[int, List[int]] = {i: [] for i in range(n)}

    for i, step in enumerate(steps):
        for key in budget.branch_keys:
            if key not in step or step[key] is None:
                continue
            target = step[key]
            if not isinstance(target, int) or isinstance(target, bool):
                raise PlanRejected(f"step {i}: {key} must be an integer index, got {target!r}")
            if not (0 <= target < n):
                raise PlanRejected(f"step {i}: {key}={target} out of range 0..{n - 1}")
            if target == i:
                raise PlanRejected(f"step {i}: {key} points at itself")
            if not budget.allow_backward_edges and target <= i:
                raise PlanRejected(f"step {i}: backward edge {key}={target} not permitted")
            edges[i].append(target)

        if i + 1 < n:
            if budget.fallthrough_on_unhandled_branch:
                falls_through = step.get("next") is None
            else:
                falls_through = not edges[i]
            if falls_through and i + 1 not in edges[i]:
                edges[i].append(i + 1)

    risky = [i for i, s in enumerate(steps) if s.get("action") in high_risk]
    if len(risky) > budget.max_high_risk_steps:
        raise PlanRejected(
            f"plan contains {len(risky)} high-risk steps, budget is {budget.max_high_risk_steps}"
        )

    _assert_acyclic_and_bounded(edges, n, budget.max_depth)
    _assert_reachable(edges, n, steps, budget.fallthrough_on_unhandled_branch)


def _assert_acyclic_and_bounded(edges: Dict[int, List[int]], n: int, max_depth: int) -> None:
    WHITE, GREY, BLACK = 0, 1, 2
    colour = [WHITE] * n
    depth_cache: Dict[int, int] = {}

    # F-125: keep DFS frames off the Python call stack when budgets are raised.
    for root in range(n):
        if colour[root] != WHITE:
            continue
        colour[root] = GREY
        stack: List[Tuple[int, Iterator[int]]] = [(root, iter(edges[root]))]
        while stack:
            node, successors = stack[-1]
            nxt = next(successors, None)
            if nxt is None:
                # All successors have a cached depth, including shared successors.
                depth = 1 + max((depth_cache[child] for child in edges[node]), default=0)
                if depth > max_depth:
                    raise PlanRejected(f"plan depth {depth} exceeds budget {max_depth}")
                depth_cache[node] = depth
                colour[node] = BLACK
                stack.pop()
            elif colour[nxt] == GREY:
                path = [ancestor for ancestor, _ in stack]
                cycle = " -> ".join(str(x) for x in path[path.index(nxt):] + [nxt])
                raise PlanRejected(f"plan contains a cycle: {cycle}")
            elif colour[nxt] == WHITE:
                colour[nxt] = GREY
                stack.append((nxt, iter(edges[nxt])))


def _assert_reachable(edges: Dict[int, List[int]], n: int,
                      steps: Sequence[Dict[str, Any]] = (),
                      permissive: bool = False) -> None:
    """Every step must be reachable from step 0 or be a fallthrough successor.

    Unreachable steps are dead weight the model invented; they usually
    indicate the model misunderstood the branching semantics.
    """
    reachable: Set[int] = set()
    frontier = [0]
    while frontier:
        node = frontier.pop()
        if node in reachable:
            continue
        reachable.add(node)
        frontier.extend(edges[node])
        if node + 1 < n:
            if permissive:
                if steps[node].get("next") is None:
                    frontier.append(node + 1)
            elif not edges[node]:
                frontier.append(node + 1)
    orphans = sorted(set(range(n)) - reachable)
    if orphans:
        raise PlanRejected(f"unreachable steps: {orphans}")


# --------------------------------------------------------------------------
# B. Lesson rendering — the prompt-injection boundary
# --------------------------------------------------------------------------

# Extend deliberately. A strategy id reaching the prompt is a capability
# decision, so it belongs in code review, not in whatever the reflection
# engine happened to extract from a web page.
ALLOWED_STRATEGIES: Set[str] = {
    "require_execution_verification",
    "ensure_previous_output_context",
    "restart_service",
    "prefer_read_only_probe",
    "decompose_before_execute",
    "confirm_before_side_effect",
}

_STRATEGY_ID = re.compile(r"^[a-z][a-z0-9_]{2,63}$")


@dataclass(frozen=True)
class RenderedLesson:
    strategy: str
    confidence: float
    observations: int

    def __post_init__(self) -> None:
        if not isinstance(self.strategy, str) or not _STRATEGY_ID.fullmatch(self.strategy):
            raise ValueError("strategy must be a valid strategy ID")
        if (
            isinstance(self.confidence, bool)
            or not isinstance(self.confidence, (int, float))
            or not math.isfinite(self.confidence)
        ):
            raise ValueError("confidence must be a finite number")
        if not isinstance(self.observations, int) or isinstance(self.observations, bool):
            raise ValueError("observations must be an integer")


def sanitize_lessons(
    rules: Iterable[Any],
    now: Optional[float] = None,
    allowed: Optional[Set[str]] = None,
    limit: int = 5,
) -> List[RenderedLesson]:
    """Reduce rule objects to allowlisted strategy ids plus numbers.

    Accepts anything with .strategy and either .confidence(now) or
    .confidence. No free-text field is ever read.
    """
    now = now if now is not None else time.time()
    allowed = allowed if allowed is not None else ALLOWED_STRATEGIES
    out: List[RenderedLesson] = []
    for rule in rules:
        try:
            strategy = getattr(rule, "strategy", None)
            if not isinstance(strategy, str) or not _STRATEGY_ID.fullmatch(strategy):
                continue
            if strategy not in allowed:
                continue
            conf = getattr(rule, "confidence", 0.0)
            conf = conf(now) if callable(conf) else conf
            applied = getattr(rule, "applied", None)
            obs = 0
            if applied is not None and hasattr(applied, "view"):
                obs = round(applied.view(now)[1])
            lesson = RenderedLesson(strategy, round(float(conf), 2), obs)
        except Exception:
            # F-025: a malformed rule must not prevent valid peers from rendering.
            continue
        out.append(lesson)
        if len(out) >= limit:
            break
    return out


def render_lessons_block(lessons: Sequence[RenderedLesson]) -> str:
    """Deterministic, injection-free prompt fragment."""
    if not lessons:
        return "LEARNED_RULES: none"
    lines = ["LEARNED_RULES:"]
    for l in lessons:
        lines.append(f"- strategy={l.strategy} confidence={l.confidence:.2f} observations={l.observations}")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Provenance and planner fallback
# --------------------------------------------------------------------------


def prompt_fingerprint(
    provider: str, model: str, prompt: str, schema_version: str
) -> str:
    """Provider name alone cannot reproduce a plan. Hash what actually varies."""
    payload = json.dumps(
        {"provider": provider, "model": model, "schema": schema_version, "prompt": prompt},
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


@dataclass
class PlannerBreaker:
    """Falls back to the deterministic planner when a model misbehaves."""

    max_consecutive_rejects: int = 3
    cooldown_seconds: float = 900.0
    clock: Callable[[], float] = time.time
    consecutive_rejects: int = 0
    opened_at: float = 0.0

    @property
    def open(self) -> bool:
        if self.opened_at == 0.0:
            return False
        if (self.clock() - self.opened_at) >= self.cooldown_seconds:
            self.consecutive_rejects = 0
            self.opened_at = 0.0
            return False
        return True

    def record_reject(self, reason: str = "") -> None:
        self.consecutive_rejects += 1
        if self.consecutive_rejects >= self.max_consecutive_rejects:
            self.opened_at = self.clock()

    def record_accept(self) -> None:
        self.consecutive_rejects = 0
        self.opened_at = 0.0

    def provider_for(self, configured: str, deterministic: str = "deterministic") -> str:
        return deterministic if self.open else configured
