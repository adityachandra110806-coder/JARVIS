"""CR-014 resource-kind enum enforcement for one event class only.

Authorization
-------------
This additive, standalone layer enforces the approved resource_kind vocabulary
only for known resource_utilization_critical events. It calls the frozen CR-013
event-ingress boundary first and does not modify event_instance.py,
event_ingress.py, event_taxonomy_checker.py, or any other frozen CR-013 file.
It has zero production callers as of this commission and is not wired into any
entry point, A5 module, or H0 safety-gate module.

Scope -- what this module is and is not
---------------------------------------
This module performs only the additional resource_kind value check. It does not
implement AUTHORITY, PLANNER OUTCOME, EXECUTE, or OBSERVE. For the otherwise
unspecified omitted-key case, this implementation deliberately interprets the
approved contract as requiring resource_kind: without that key the enumerated
constraint cannot be evaluated, so a known resource_utilization_critical result
is downgraded to INVALID.
"""

from __future__ import annotations

from typing import FrozenSet

from core.event_ingress import (
    IngressResult,
    IngressVerdict,
    ingest_event,
)


APPROVED_RESOURCE_KINDS: FrozenSet[str] = frozenset(
    {
        "disk_space",
        "memory",
        "cpu",
        "file_descriptors",
        "connection_pool",
    }
)


def _approved_resource_kinds_text() -> str:
    return "{" + ", ".join(repr(kind) for kind in sorted(APPROVED_RESOURCE_KINDS)) + "}"


def classify_event_with_resource_kind_constraint(
    raw_event: dict, taxonomy: dict
) -> IngressResult:
    """Classify an event, then enforce the target class's resource-kind enum."""
    result = ingest_event(raw_event, taxonomy)
    if result.verdict is not IngressVerdict.KNOWN:
        return result

    event_instance = result.event_instance
    if (
        event_instance is None
        or event_instance.class_id != "resource_utilization_critical"
    ):
        return result

    observed_inputs = event_instance.observed_inputs
    if "resource_kind" not in observed_inputs:
        # Deliberate, disclosed interpretation choice: no more specific prior
        # rule covers omission, so the approved contract is treated as requiring
        # this key; otherwise its enumerated constraint cannot be evaluated.
        return IngressResult(
            verdict=IngressVerdict.INVALID,
            event_instance=None,
            class_metadata=None,
            reason=(
                "resource_kind is required to identify a valid "
                "resource_utilization_critical event, but it is absent from "
                "observed_inputs; the enumerated constraint cannot be evaluated "
                "without it; approved resource_kind values are "
                f"{_approved_resource_kinds_text()}"
            ),
        )

    resource_kind = observed_inputs["resource_kind"]
    if type(resource_kind) is str and resource_kind in APPROVED_RESOURCE_KINDS:
        return result

    return IngressResult(
        verdict=IngressVerdict.INVALID,
        event_instance=None,
        class_metadata=None,
        reason=(
            f"resource_kind value {resource_kind!r} (type "
            f"{type(resource_kind).__name__}) was rejected for "
            "resource_utilization_critical; an exact, case-sensitive string "
            "match is required; approved resource_kind values are "
            f"{_approved_resource_kinds_text()}"
        ),
    )
