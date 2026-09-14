"""Deterministic selection within an operator-owned objective boundary.

The selector may choose only among objectives made eligible by the authority
source. Ambiguity parks the cycle rather than silently manufacturing policy,
and durable claim markers keep a restarted loop from forgetting prior work.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from enum import Enum
from typing import List, Optional, Set, Tuple

from core.decision_ledger import DecisionLedger, DecisionState


@dataclass(frozen=True)
class Objective:
    objective_id: str
    eligible: bool
    priority: Optional[int] = None

    def __post_init__(self) -> None:
        if not isinstance(self.objective_id, str) or not self.objective_id.strip():
            raise ValueError("objective_id must be a non-empty string")
        if type(self.eligible) is not bool:
            raise ValueError("eligible must be a JSON boolean")
        if self.priority is not None and type(self.priority) is not int:
            raise ValueError("priority must be an integer or null")


class SelectionOutcome(str, Enum):
    SELECT = "select"
    PARK = "park"
    NO_DECISION = "no_decision"


@dataclass(frozen=True)
class Selection:
    outcome: SelectionOutcome
    objective_id: Optional[str]
    reason: str


def load_objectives(path: str) -> List[Objective]:
    """Read the Director-owned authority source without treating it as mutable state."""
    with open(path, encoding="utf-8") as stream:
        document = json.load(stream)
    if not isinstance(document, dict) or not isinstance(document.get("objectives"), list):
        raise ValueError("objectives must be a list")
    objectives = [Objective(**entry) for entry in document["objectives"]]
    if len({obj.objective_id for obj in objectives}) != len(objectives):
        raise ValueError("duplicate objective_id in authority source")
    return objectives


def select_candidate(objectives: List[Objective], already_claimed: Set[str]) -> Selection:
    """Choose deterministically, parking whenever authority does not define an order."""
    candidates = [
        objective
        for objective in objectives
        if objective.eligible and objective.objective_id not in already_claimed
    ]
    if not candidates:
        return Selection(
            SelectionOutcome.NO_DECISION,
            None,
            "nothing eligible remains unclaimed",
        )
    if len(candidates) == 1:
        return Selection(
            SelectionOutcome.SELECT,
            candidates[0].objective_id,
            "single eligible unclaimed candidate",
        )
    if any(objective.priority is None for objective in candidates):
        return Selection(
            SelectionOutcome.PARK,
            None,
            "multiple eligible candidates without a complete priority ordering",
        )

    highest_priority = max(objective.priority for objective in candidates)
    winners = [
        objective for objective in candidates if objective.priority == highest_priority
    ]
    if len(winners) > 1:
        return Selection(
            SelectionOutcome.PARK,
            None,
            "multiple eligible candidates tied at the highest priority",
        )
    return Selection(
        SelectionOutcome.SELECT,
        winners[0].objective_id,
        f"unique eligible candidate at winning priority {highest_priority}",
    )


def run_cycle(
    ledger: DecisionLedger,
    objectives_path: str,
    cycle_id: str,
) -> Tuple[Selection, bool]:
    """Persist one bounded selection so process death cannot erase the decision."""
    objectives = load_objectives(objectives_path)
    claim_prefix = "a1-claim:"
    already_claimed = {
        record.decision_id[len(claim_prefix):]
        for record in ledger.reconstruct()
        if record.state is DecisionState.COMMITTED
        and record.decision_id.startswith(claim_prefix)
    }
    selection = select_candidate(objectives, already_claimed)

    if selection.outcome is SelectionOutcome.SELECT:
        claim = ledger.propose(
            f"a1-claim:{selection.objective_id}",
            {"objective_id": selection.objective_id},
        )
        won = ledger.commit(claim.decision_key)
        if not won:
            return (
                Selection(
                    SelectionOutcome.NO_DECISION,
                    None,
                    "candidate was already durably claimed by another call",
                ),
                False,
            )
        cycle_decision_id = (
            f"a1-cycle:{cycle_id}:select:{selection.objective_id}"
        )
    elif selection.outcome is SelectionOutcome.PARK:
        cycle_decision_id = f"a1-cycle:{cycle_id}:park"
    else:
        cycle_decision_id = f"a1-cycle:{cycle_id}:no_decision"

    objectives_snapshot = sorted(
        (asdict(objective) for objective in objectives),
        key=lambda objective: objective["objective_id"],
    )
    payload = {
        "cycle_id": cycle_id,
        "outcome": selection.outcome.value,
        "objective_id": selection.objective_id,
        "objectives_snapshot": objectives_snapshot,
    }
    record = ledger.propose(cycle_decision_id, payload)
    if selection.outcome is SelectionOutcome.SELECT:
        if record.state is not DecisionState.COMMITTED:
            ledger.commit(record.decision_key)
        return selection, won

    if record.state is DecisionState.COMMITTED:
        return selection, False

    newly_committed = ledger.commit(record.decision_key)
    return selection, newly_committed
