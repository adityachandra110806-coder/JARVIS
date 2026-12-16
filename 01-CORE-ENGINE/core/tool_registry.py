"""B-2 tool registry -- independently recorded action tiers, as lookup data.

Scope -- what this module is and is not
---------------------------------------
This frozen lookup table makes "what action, at what independently recorded
tier, if known" queryable in one place. It is not an authorization gate and
grants no permission; AutonomyDial, ScopeGuard, and RecoveryAuthorizer remain
the actual enforcement points.

No new risk-tier content is invented here. Every numeric tier below comes
from the already-merged DECISION_RECORD in capabilities/local_dispatcher.py:
F-C2-3 for run_python and F-C9-6 for the three scheduling actions -- except
delete_file and move_file, recorded at tier 3 by Council ruling
COUNCIL-fix1215-w6a item 38 (JV-GOV-1059; a widening only). All other
entries explicitly leave the tier undeclared. Unknown actions and undeclared
tiers both yield None; neither is a lookup error or an implied Tier 0.
"""

from types import MappingProxyType
from typing import Mapping, NamedTuple, Optional


class ToolEntry(NamedTuple):
    """Immutable declaration; None means no independently recorded tier."""

    risk_tier: Optional[int]


TOOL_REGISTRY: Mapping[str, ToolEntry] = MappingProxyType({
    # capabilities/local_dispatcher.py DECISION_RECORD, Decision (F-C2-3).
    "run_python": ToolEntry(risk_tier=3),
    "write_file": ToolEntry(risk_tier=None),
    "read_file": ToolEntry(risk_tier=None),
    "list_dir": ToolEntry(risk_tier=None),
    # COUNCIL-fix1215-w6a-RULING item 38 (JV-GOV-1059).
    "delete_file": ToolEntry(risk_tier=3),
    # COUNCIL-fix1215-w6a-RULING item 38 (JV-GOV-1059).
    "move_file": ToolEntry(risk_tier=3),
    "memory_write": ToolEntry(risk_tier=None),
    "memory_read": ToolEntry(risk_tier=None),
    "generate_document": ToolEntry(risk_tier=None),
    "web_fetch": ToolEntry(risk_tier=None),
    # capabilities/local_dispatcher.py DECISION_RECORD, Decision (F-C9-6).
    "schedule_task": ToolEntry(risk_tier=3),
    # capabilities/local_dispatcher.py DECISION_RECORD, Decision (F-C9-6).
    "unschedule_task": ToolEntry(risk_tier=1),
    # capabilities/local_dispatcher.py DECISION_RECORD, Decision (F-C9-6).
    "check_task_exists": ToolEntry(risk_tier=1),
    "describe_image": ToolEntry(risk_tier=None),
    "analyze_video": ToolEntry(risk_tier=None),
})


def known_risk_tier(action: str) -> Optional[int]:
    """Return a declared tier, or None for an unknown or undeclared action."""
    entry = TOOL_REGISTRY.get(action)
    return entry.risk_tier if entry is not None else None
