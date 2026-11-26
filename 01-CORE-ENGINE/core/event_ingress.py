"""CR-013 event-taxonomy integration boundary -- Decision 1 only.

Authorization
-------------
This module is the event-taxonomy integration boundary authorized by CR-013
Decision 1. It accepts event data and classifies it against the existing closed
event taxonomy. It does not implement AUTHORITY, PLANNER OUTCOME, EXECUTE, or
OBSERVE, and it has zero production callers as of this commission.

Scope -- what this module is and is not
---------------------------------------
This module does not extend or share any logic with ``continuous_cycle.py`` or
``a5_gate.py``; their reviewed contracts explicitly exclude the event-class
taxonomy. Wiring this module into any actual event source or existing entry
point is a separate, not-yet-authorized decision.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional, Set, Tuple

from core.event_instance import EventInstance, classify_event


class IngressVerdict(str, Enum):
    """The exhaustive, non-executing outcomes of event ingress."""

    KNOWN = "known"
    UNKNOWN = "unknown"
    INVALID = "invalid"


@dataclass(frozen=True, slots=True)
class IngressResult:
    """The classification result for one submitted raw event."""

    verdict: IngressVerdict
    event_instance: Optional[EventInstance]
    class_metadata: Optional[dict]
    reason: str


def _taxonomy_class_ids(
    taxonomy: object,
) -> Tuple[Optional[Set[str]], Optional[str]]:
    """Extract only enough taxonomy structure to decide class-id presence."""
    if not isinstance(taxonomy, dict):
        return None, "malformed taxonomy: top-level value must be a dict"
    if "event_classes" not in taxonomy:
        return None, "malformed taxonomy: required field 'event_classes' is missing"

    event_classes = taxonomy["event_classes"]
    if not isinstance(event_classes, list):
        return None, (
            "malformed taxonomy: field 'event_classes' must be a list, got "
            f"{type(event_classes).__name__}"
        )

    class_ids: Set[str] = set()
    for index, event_class in enumerate(event_classes):
        if not isinstance(event_class, dict):
            return None, (
                f"malformed taxonomy: event_classes[{index}] must be a dict, got "
                f"{type(event_class).__name__}"
            )
        if "class_id" not in event_class:
            return None, (
                f"malformed taxonomy: event_classes[{index}] is missing required "
                "field 'class_id'"
            )
        class_id = event_class["class_id"]
        if not isinstance(class_id, str):
            return None, (
                f"malformed taxonomy: event_classes[{index}].class_id must be a "
                f"string, got {type(class_id).__name__}"
            )
        if class_id in class_ids:
            return None, f"malformed taxonomy: duplicate class_id {class_id!r}"
        class_ids.add(class_id)

    return class_ids, None


def _invalid(reason: str) -> IngressResult:
    return IngressResult(
        verdict=IngressVerdict.INVALID,
        event_instance=None,
        class_metadata=None,
        reason=reason,
    )


def ingest_event(raw_event: dict, taxonomy: dict) -> IngressResult:
    """Classify event data without granting authority or selecting a response."""
    if not isinstance(raw_event, dict):
        return _invalid("raw_event is malformed: top-level value must be a dict")
    if "class_id" not in raw_event:
        return _invalid("raw_event class_id is missing")

    class_id = raw_event["class_id"]
    if not isinstance(class_id, str):
        return _invalid(
            f"raw_event class_id must be a string, got {type(class_id).__name__}"
        )

    class_ids, taxonomy_problem = _taxonomy_class_ids(taxonomy)
    if taxonomy_problem is not None:
        return _invalid(taxonomy_problem)
    assert class_ids is not None

    if class_id not in class_ids:
        return IngressResult(
            verdict=IngressVerdict.UNKNOWN,
            event_instance=None,
            class_metadata=None,
            reason=f"class_id {class_id!r} was not found in taxonomy",
        )

    classification = classify_event(raw_event, taxonomy)
    if not classification.matched:
        return _invalid(classification.reason)

    return IngressResult(
        verdict=IngressVerdict.KNOWN,
        event_instance=classification.event_instance,
        class_metadata=classification.class_metadata,
        reason=classification.reason,
    )
