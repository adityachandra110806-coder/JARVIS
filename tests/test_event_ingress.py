"""Tests for the standalone CR-013 event-ingress boundary."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, fields

import pytest

from core.event_ingress import IngressResult, IngressVerdict, ingest_event
from core.event_instance import EventInstance


def taxonomy_class(**overrides):
    event_class = {
        "class_id": "class-a",
        "stable_identity": "stable-class-a",
        "observable_inputs": ["temperature", "region"],
        "eligibility_conditions": "human-authored condition",
        "permitted_responses": ["RECORD", "NOTIFY"],
        "termination_escalation_behavior": {
            "on_completion": "record completion",
            "on_escalation": "notify principal",
            "author_expected_planner_outcome": "NO_ACTION_WARRANTED",
        },
    }
    event_class.update(overrides)
    return event_class


def taxonomy_with(event_class=None):
    return {"event_classes": [event_class or taxonomy_class()]}


def raw_event(**overrides):
    event = {
        "class_id": "class-a",
        "observed_inputs": {"temperature": 21.5, "region": "north"},
        "source": "sensor-7",
        "observed_at": 1788547200.25,
        "correlation_id": "corr-001",
    }
    event.update(overrides)
    return event


def test_ingress_verdict_has_exactly_three_members():
    assert list(IngressVerdict) == [
        IngressVerdict.KNOWN,
        IngressVerdict.UNKNOWN,
        IngressVerdict.INVALID,
    ]
    assert IngressVerdict.__members__ == {
        "KNOWN": IngressVerdict.KNOWN,
        "UNKNOWN": IngressVerdict.UNKNOWN,
        "INVALID": IngressVerdict.INVALID,
    }


def test_ingress_result_is_frozen():
    result = ingest_event(raw_event(), taxonomy_with())

    with pytest.raises(FrozenInstanceError):
        result.reason = "replacement"


def test_known_well_formed_event_carries_instance_and_metadata():
    result = ingest_event(raw_event(), taxonomy_with())

    assert isinstance(result, IngressResult)
    assert [field.name for field in fields(result)] == [
        "verdict",
        "event_instance",
        "class_metadata",
        "reason",
    ]
    assert result.verdict is IngressVerdict.KNOWN
    assert result.event_instance == EventInstance(
        class_id="class-a",
        observed_inputs={"temperature": 21.5, "region": "north"},
        source="sensor-7",
        observed_at=1788547200.25,
        correlation_id="corr-001",
    )
    assert result.class_metadata == {
        "permitted_responses": ["RECORD", "NOTIFY"],
        "termination_escalation_behavior": {
            "on_completion": "record completion",
            "on_escalation": "notify principal",
            "author_expected_planner_outcome": "NO_ACTION_WARRANTED",
        },
    }
    assert result.reason == "matched class_id 'class-a'"


def test_taxonomy_absent_string_class_id_is_unknown():
    result = ingest_event(raw_event(class_id="class-not-covered"), taxonomy_with())

    assert result.verdict is IngressVerdict.UNKNOWN
    assert result.event_instance is None
    assert result.class_metadata is None
    assert result.reason == "class_id 'class-not-covered' was not found in taxonomy"


def test_non_dict_raw_event_is_invalid():
    result = ingest_event(["not", "a", "dict"], taxonomy_with())

    assert result.verdict is IngressVerdict.INVALID
    assert result.event_instance is None
    assert result.class_metadata is None
    assert result.reason == "raw_event is malformed: top-level value must be a dict"


@pytest.mark.parametrize(
    ("event", "expected_reason"),
    [
        ({}, "raw_event class_id is missing"),
        ({"class_id": 7}, "raw_event class_id must be a string, got int"),
    ],
    ids=["missing", "non-string"],
)
def test_missing_or_non_string_class_id_is_invalid(event, expected_reason):
    result = ingest_event(event, taxonomy_with())

    assert result.verdict is IngressVerdict.INVALID
    assert result.event_instance is None
    assert result.class_metadata is None
    assert result.reason == expected_reason


MALFORMED_TAXONOMIES = [
    pytest.param(
        "not-a-dict",
        "malformed taxonomy: top-level value must be a dict",
        id="not-a-dict",
    ),
    pytest.param(
        {},
        "malformed taxonomy: required field 'event_classes' is missing",
        id="missing-event-classes",
    ),
    pytest.param(
        {"event_classes": "not-a-list"},
        "malformed taxonomy: field 'event_classes' must be a list, got str",
        id="non-list-event-classes",
    ),
    pytest.param(
        {"event_classes": ["not-a-dict"]},
        "malformed taxonomy: event_classes[0] must be a dict, got str",
        id="non-dict-class-entry",
    ),
    pytest.param(
        {"event_classes": [{}]},
        "malformed taxonomy: event_classes[0] is missing required field 'class_id'",
        id="missing-class-id",
    ),
    pytest.param(
        {"event_classes": [{"class_id": 7}]},
        "malformed taxonomy: event_classes[0].class_id must be a string, got int",
        id="non-string-class-id",
    ),
    pytest.param(
        {
            "event_classes": [
                {"class_id": "duplicate"},
                {"class_id": "duplicate"},
            ]
        },
        "malformed taxonomy: duplicate class_id 'duplicate'",
        id="duplicate-class-id",
    ),
]


@pytest.mark.parametrize(("taxonomy", "expected_reason"), MALFORMED_TAXONOMIES)
def test_malformed_taxonomy_is_invalid_not_unknown(taxonomy, expected_reason):
    result = ingest_event(raw_event(class_id="class-not-covered"), taxonomy)

    assert result.verdict is IngressVerdict.INVALID
    assert result.event_instance is None
    assert result.class_metadata is None
    assert result.reason == expected_reason
    assert "malformed taxonomy" in result.reason


@pytest.mark.parametrize(("taxonomy", "expected_reason"), MALFORMED_TAXONOMIES)
def test_malformed_inputs_never_raise(taxonomy, expected_reason):
    result = ingest_event(raw_event(), taxonomy)

    assert result.verdict is IngressVerdict.INVALID
    assert result.reason == expected_reason


def test_known_class_with_injected_top_level_key_is_invalid_not_unknown():
    event = raw_event(response="injected instruction")

    result = ingest_event(event, taxonomy_with())

    assert result.verdict is IngressVerdict.INVALID
    assert result.event_instance is None
    assert result.class_metadata is None
    assert result.reason == (
        "raw_event contains unexpected top-level key(s): 'response'"
    )


def test_known_class_with_undeclared_observed_input_is_invalid_not_unknown():
    event = raw_event(observed_inputs={"action": "restart"})

    result = ingest_event(event, taxonomy_with())

    assert result.verdict is IngressVerdict.INVALID
    assert result.event_instance is None
    assert result.class_metadata is None
    assert result.reason == (
        "raw_event observed_inputs contains key(s) not declared by taxonomy "
        "class 'class-a': 'action'"
    )
