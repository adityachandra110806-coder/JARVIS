"""CR-013 event-instance contract -- data recognition/classification only.

Authorization
-------------
This module implements only the event-instance-contract half of CR-013:
recognizing a runtime occurrence and classifying it against an already
human-authored event-class taxonomy. It does not implement event ingress or
wiring; that is a separate, explicitly not-yet-authorized decision. It has
zero production callers as of this commission.

Scope -- what this module is and is not
---------------------------------------
This module performs pure data classification. It does not implement the
AUTHORITY, PLANNER OUTCOME, EXECUTE, or OBSERVE stages, and it does not act on
permitted responses or termination/escalation metadata. That metadata is
returned only as detached, read-only reference data for a future,
separately-authorized stage. Observed input values are shape-checked, and their
keys must be explicitly declared by the matched taxonomy class.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Dict, Mapping, Optional, Tuple

from core.event_taxonomy_checker import (
    CLOSED_PLANNER_OUTCOME_VOCABULARY,
    CLOSED_RESPONSE_VOCABULARY,
)


_ALLOWED_EVENT_KEYS = frozenset(
    {"class_id", "observed_inputs", "source", "observed_at", "correlation_id"}
)
_SCALAR_INPUT_TYPES = (str, int, float, bool, type(None))
_MISSING = object()


class _ReadOnlyDict(dict):
    """A dict-compatible copy whose ordinary mutation APIs are disabled."""

    @staticmethod
    def _immutable(*args: Any, **kwargs: Any) -> None:
        raise TypeError("class metadata is read-only")

    __setitem__ = _immutable
    __delitem__ = _immutable
    __ior__ = _immutable
    clear = _immutable
    pop = _immutable
    popitem = _immutable
    setdefault = _immutable
    update = _immutable


class _ReadOnlyList(list):
    """A list-compatible copy whose ordinary mutation APIs are disabled."""

    @staticmethod
    def _immutable(*args: Any, **kwargs: Any) -> None:
        raise TypeError("class metadata is read-only")

    __setitem__ = _immutable
    __delitem__ = _immutable
    __iadd__ = _immutable
    __imul__ = _immutable
    append = _immutable
    clear = _immutable
    extend = _immutable
    insert = _immutable
    pop = _immutable
    remove = _immutable
    reverse = _immutable
    sort = _immutable


def _read_only_copy(value: Any, memo: Optional[Dict[int, Any]] = None) -> Any:
    """Copy JSON-style containers recursively into read-only equivalents."""
    if memo is None:
        memo = {}

    if isinstance(value, dict):
        object_id = id(value)
        if object_id in memo:
            return memo[object_id]
        copied = _ReadOnlyDict()
        memo[object_id] = copied
        for key, item in value.items():
            dict.__setitem__(copied, key, _read_only_copy(item, memo))
        return copied

    if isinstance(value, list):
        object_id = id(value)
        if object_id in memo:
            return memo[object_id]
        copied_list = _ReadOnlyList()
        memo[object_id] = copied_list
        for item in value:
            list.append(copied_list, _read_only_copy(item, memo))
        return copied_list

    return value


def _observed_inputs_problem(observed_inputs: Any) -> Optional[str]:
    if not isinstance(observed_inputs, dict):
        return (
            "raw_event field 'observed_inputs' must be a dict, got "
            f"{type(observed_inputs).__name__}"
        )

    for key, value in observed_inputs.items():
        if isinstance(value, dict):
            nested_values = value.values()
        elif isinstance(value, list):
            nested_values = value
        elif isinstance(value, _SCALAR_INPUT_TYPES):
            continue
        else:
            return (
                f"raw_event observed_inputs[{key!r}] has unsupported value type "
                f"{type(value).__name__}; values must be scalar-ish or one-level "
                "dict/list containers"
            )

        for nested_value in nested_values:
            if isinstance(nested_value, (dict, list)):
                return (
                    f"raw_event observed_inputs[{key!r}] exceeds the permitted "
                    "one-level nested depth"
                )
            if not isinstance(nested_value, _SCALAR_INPUT_TYPES):
                return (
                    f"raw_event observed_inputs[{key!r}] contains unsupported "
                    f"nested value type {type(nested_value).__name__}"
                )

    return None


def _freeze_observed_inputs(observed_inputs: Dict[str, Any]) -> Mapping[str, Any]:
    frozen: Dict[str, Any] = {}
    for key, value in observed_inputs.items():
        if isinstance(value, dict):
            frozen[key] = MappingProxyType(dict(value))
        elif isinstance(value, list):
            frozen[key] = tuple(value)
        else:
            frozen[key] = value
    return MappingProxyType(frozen)


@dataclass(frozen=True, slots=True)
class EventInstance:
    """An immutable runtime occurrence of an authorized event class."""

    class_id: str
    observed_inputs: Mapping[str, Any]
    source: str
    observed_at: float
    correlation_id: str

    def __post_init__(self) -> None:
        if not isinstance(self.class_id, str):
            raise TypeError("class_id must be a string")
        if not isinstance(self.source, str):
            raise TypeError("source must be a string")
        if not isinstance(self.observed_at, float):
            raise TypeError("observed_at must be a float")
        if not isinstance(self.correlation_id, str):
            raise TypeError("correlation_id must be a string")

        problem = _observed_inputs_problem(self.observed_inputs)
        if problem is not None:
            raise ValueError(problem)
        object.__setattr__(
            self, "observed_inputs", _freeze_observed_inputs(dict(self.observed_inputs))
        )


@dataclass(frozen=True, slots=True)
class ClassificationResult:
    """The non-executing result of matching one raw event to the taxonomy."""

    matched: bool
    event_instance: Optional[EventInstance]
    class_metadata: Optional[Dict[str, Any]]
    reason: str


def _failure(reason: str) -> ClassificationResult:
    return ClassificationResult(
        matched=False,
        event_instance=None,
        class_metadata=None,
        reason=reason,
    )


def _find_taxonomy_class(
    taxonomy: Any, class_id: str
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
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

    matched_class: Optional[Dict[str, Any]] = None
    seen_ids = set()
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
        taxonomy_class_id = event_class["class_id"]
        if not isinstance(taxonomy_class_id, str):
            return None, (
                f"malformed taxonomy: event_classes[{index}].class_id must be a "
                f"string, got {type(taxonomy_class_id).__name__}"
            )
        if taxonomy_class_id in seen_ids:
            return None, (
                f"malformed taxonomy: duplicate class_id {taxonomy_class_id!r}"
            )
        seen_ids.add(taxonomy_class_id)
        if taxonomy_class_id == class_id:
            matched_class = event_class

    if matched_class is None:
        return None, f"class_id {class_id!r} was not found in taxonomy"
    return matched_class, None


def classify_event(raw_event: dict, taxonomy: dict) -> ClassificationResult:
    """Classify raw event data without selecting or performing any behavior."""
    if not isinstance(raw_event, dict):
        return _failure("raw_event is malformed: top-level value must be a dict")
    if "class_id" not in raw_event:
        return _failure("raw_event class_id is missing")

    class_id = raw_event["class_id"]
    if not isinstance(class_id, str):
        return _failure(
            f"raw_event class_id must be a string, got {type(class_id).__name__}"
        )

    matched_class, taxonomy_problem = _find_taxonomy_class(taxonomy, class_id)
    if taxonomy_problem is not None:
        return _failure(taxonomy_problem)
    assert matched_class is not None

    unexpected_keys = set(raw_event) - _ALLOWED_EVENT_KEYS
    if unexpected_keys:
        names = ", ".join(repr(key) for key in sorted(unexpected_keys, key=repr))
        return _failure(f"raw_event contains unexpected top-level key(s): {names}")

    if "observed_inputs" not in raw_event:
        return _failure("raw_event field 'observed_inputs' is missing")
    observed_inputs = raw_event["observed_inputs"]
    inputs_problem = _observed_inputs_problem(observed_inputs)
    if inputs_problem is not None:
        return _failure(inputs_problem)

    if "observable_inputs" not in matched_class:
        return _failure(
            f"malformed taxonomy: class {class_id!r} is missing field "
            "'observable_inputs'"
        )
    declared_observable_inputs = matched_class["observable_inputs"]
    if not isinstance(declared_observable_inputs, list):
        return _failure(
            f"malformed taxonomy: class {class_id!r} field "
            f"'observable_inputs' must be a list, got "
            f"{type(declared_observable_inputs).__name__}"
        )
    for index, input_name in enumerate(declared_observable_inputs):
        if not isinstance(input_name, str):
            return _failure(
                f"malformed taxonomy: class {class_id!r} field "
                "'observable_inputs' must be a list of strings; item at index "
                f"{index} has type {type(input_name).__name__}"
            )

    undeclared_input_keys = [
        key for key in observed_inputs if key not in declared_observable_inputs
    ]
    if undeclared_input_keys:
        names = ", ".join(
            repr(key) for key in sorted(undeclared_input_keys, key=repr)
        )
        return _failure(
            "raw_event observed_inputs contains key(s) not declared by taxonomy "
            f"class {class_id!r}: {names}"
        )

    for field in ("source", "observed_at", "correlation_id"):
        if field not in raw_event:
            return _failure(f"raw_event field {field!r} is missing")
    if not isinstance(raw_event["source"], str):
        return _failure(
            "raw_event field 'source' must be a string, got "
            f"{type(raw_event['source']).__name__}"
        )
    if not isinstance(raw_event["observed_at"], float):
        return _failure(
            "raw_event field 'observed_at' must be a float, got "
            f"{type(raw_event['observed_at']).__name__}"
        )
    if not isinstance(raw_event["correlation_id"], str):
        return _failure(
            "raw_event field 'correlation_id' must be a string, got "
            f"{type(raw_event['correlation_id']).__name__}"
        )

    if "permitted_responses" not in matched_class:
        return _failure(
            f"malformed taxonomy: class {class_id!r} is missing field "
            "'permitted_responses'"
        )
    permitted_responses = matched_class["permitted_responses"]
    if not isinstance(permitted_responses, list):
        return _failure(
            f"malformed taxonomy: class {class_id!r} field "
            f"'permitted_responses' must be a list, got "
            f"{type(permitted_responses).__name__}"
        )
    for response in permitted_responses:
        if not isinstance(response, str) or response not in CLOSED_RESPONSE_VOCABULARY:
            return _failure(
                f"taxonomy class {class_id!r} has permitted_responses value "
                f"{response!r} outside CLOSED_RESPONSE_VOCABULARY"
            )

    if "termination_escalation_behavior" not in matched_class:
        return _failure(
            f"malformed taxonomy: class {class_id!r} is missing field "
            "'termination_escalation_behavior'"
        )
    termination_behavior = matched_class["termination_escalation_behavior"]
    if not isinstance(termination_behavior, dict):
        return _failure(
            f"malformed taxonomy: class {class_id!r} field "
            "'termination_escalation_behavior' must be a dict, got "
            f"{type(termination_behavior).__name__}"
        )

    advisory_value = termination_behavior.get(
        "author_expected_planner_outcome", _MISSING
    )
    reason = f"matched class_id {class_id!r}"
    if advisory_value is not _MISSING and advisory_value is not None and (
        not isinstance(advisory_value, str)
        or advisory_value not in CLOSED_PLANNER_OUTCOME_VOCABULARY
    ):
        reason += (
            "; advisory-only observation: author_expected_planner_outcome "
            f"{advisory_value!r} is outside CLOSED_PLANNER_OUTCOME_VOCABULARY"
        )

    event_instance = EventInstance(
        class_id=raw_event["class_id"],
        observed_inputs=raw_event["observed_inputs"],
        source=raw_event["source"],
        observed_at=raw_event["observed_at"],
        correlation_id=raw_event["correlation_id"],
    )
    class_metadata = _read_only_copy(
        {
            "permitted_responses": permitted_responses,
            "termination_escalation_behavior": termination_behavior,
        }
    )
    return ClassificationResult(
        matched=True,
        event_instance=event_instance,
        class_metadata=class_metadata,
        reason=reason,
    )
