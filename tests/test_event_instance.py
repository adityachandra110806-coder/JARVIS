"""Tests for the standalone CR-013 event-instance contract."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, fields

import pytest

import core.event_instance as event_instance_module
import core.event_taxonomy_checker as taxonomy_checker
from core.event_instance import ClassificationResult, EventInstance, classify_event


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


def test_valid_event_classifies_with_exact_instance_and_metadata():
    event = raw_event()
    taxonomy = taxonomy_with()

    result = classify_event(event, taxonomy)

    assert isinstance(result, ClassificationResult)
    assert result.matched is True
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


def test_event_instance_has_only_the_five_contract_fields_and_is_frozen():
    instance = classify_event(raw_event(), taxonomy_with()).event_instance
    assert instance is not None
    assert [field.name for field in fields(instance)] == [
        "class_id",
        "observed_inputs",
        "source",
        "observed_at",
        "correlation_id",
    ]
    with pytest.raises(FrozenInstanceError):
        instance.source = "replacement"
    with pytest.raises(TypeError):
        instance.observed_inputs["temperature"] = 0.0


def test_class_metadata_is_a_detached_read_only_copy():
    taxonomy = taxonomy_with()
    result = classify_event(raw_event(), taxonomy)
    assert result.class_metadata is not None

    taxonomy["event_classes"][0]["permitted_responses"].append("ESCALATE")
    assert result.class_metadata["permitted_responses"] == ["RECORD", "NOTIFY"]
    with pytest.raises(TypeError):
        result.class_metadata["permitted_responses"].append("ESCALATE")
    with pytest.raises(TypeError):
        result.class_metadata["termination_escalation_behavior"]["on_completion"] = "changed"


def test_missing_class_id_is_distinguished():
    event = raw_event()
    del event["class_id"]

    result = classify_event(event, taxonomy_with())

    assert result.matched is False
    assert result.event_instance is None
    assert result.class_metadata is None
    assert result.reason == "raw_event class_id is missing"


def test_non_string_class_id_is_distinguished():
    result = classify_event(raw_event(class_id=7), taxonomy_with())

    assert result.matched is False
    assert result.reason == "raw_event class_id must be a string, got int"


def test_unknown_class_id_is_distinguished():
    result = classify_event(raw_event(class_id="unknown"), taxonomy_with())

    assert result.matched is False
    assert result.reason == "class_id 'unknown' was not found in taxonomy"


@pytest.mark.parametrize(
    ("taxonomy", "expected_reason"),
    [
        ({}, "malformed taxonomy: required field 'event_classes' is missing"),
        (
            {"event_classes": "not-a-list"},
            "malformed taxonomy: field 'event_classes' must be a list, got str",
        ),
    ],
)
def test_malformed_or_empty_taxonomy_is_distinguished(taxonomy, expected_reason):
    result = classify_event(raw_event(), taxonomy)

    assert result.matched is False
    assert result.reason == expected_reason


def test_empty_event_class_list_reports_unknown_class_not_malformed_taxonomy():
    result = classify_event(raw_event(), {"event_classes": []})

    assert result.matched is False
    assert result.reason == "class_id 'class-a' was not found in taxonomy"


@pytest.mark.parametrize("injected_key", ["response", "action", "unrelated"])
def test_injected_extra_top_level_key_is_rejected(injected_key):
    event = raw_event()
    event[injected_key] = "injected instruction"

    result = classify_event(event, taxonomy_with())

    assert result.matched is False
    assert result.event_instance is None
    assert result.class_metadata is None
    assert "unexpected top-level key(s)" in result.reason
    assert repr(injected_key) in result.reason


def test_observed_inputs_with_only_declared_keys_are_accepted():
    result = classify_event(
        raw_event(observed_inputs={"temperature": 19.0}), taxonomy_with()
    )

    assert result.matched is True
    assert result.event_instance is not None
    assert result.event_instance.observed_inputs == {"temperature": 19.0}


@pytest.mark.parametrize(
    ("undeclared_key", "value"),
    [
        ("response", "RECOVER"),
        ("action", "restart"),
        ("arbitrary_undeclared_name", "data"),
    ],
)
def test_undeclared_observed_input_key_is_rejected(undeclared_key, value):
    result = classify_event(
        raw_event(observed_inputs={undeclared_key: value}), taxonomy_with()
    )

    assert result.matched is False
    assert result.event_instance is None
    assert result.class_metadata is None
    assert result.reason == (
        "raw_event observed_inputs contains key(s) not declared by taxonomy "
        f"class 'class-a': {undeclared_key!r}"
    )


def test_empty_observed_inputs_is_accepted_with_nonempty_declaration():
    result = classify_event(raw_event(observed_inputs={}), taxonomy_with())

    assert result.matched is True
    assert result.event_instance is not None
    assert result.event_instance.observed_inputs == {}


@pytest.mark.parametrize(
    ("malformation", "expected_reason"),
    [
        (
            "missing",
            "malformed taxonomy: class 'class-a' is missing field "
            "'observable_inputs'",
        ),
        (
            "non-list",
            "malformed taxonomy: class 'class-a' field 'observable_inputs' "
            "must be a list, got str",
        ),
        (
            "non-string-item",
            "malformed taxonomy: class 'class-a' field 'observable_inputs' "
            "must be a list of strings; item at index 1 has type int",
        ),
    ],
)
def test_malformed_taxonomy_observable_inputs_is_rejected(
    malformation, expected_reason
):
    event_class = taxonomy_class()
    if malformation == "missing":
        del event_class["observable_inputs"]
    elif malformation == "non-list":
        event_class["observable_inputs"] = "temperature"
    else:
        event_class["observable_inputs"] = ["temperature", 7]

    result = classify_event(raw_event(), taxonomy_with(event_class))

    assert result.matched is False
    assert result.event_instance is None
    assert result.class_metadata is None
    assert result.reason == expected_reason


@pytest.mark.parametrize(
    ("observed_inputs", "reason_fragment"),
    [
        (None, "must be a dict"),
        ({"outer": {"inner": {"too_deep": True}}}, "one-level nested depth"),
        ({"outer": [["too_deep"]]}, "one-level nested depth"),
    ],
)
def test_observed_inputs_wrong_type_or_forbidden_depth_is_rejected(
    observed_inputs, reason_fragment
):
    result = classify_event(
        raw_event(observed_inputs=observed_inputs), taxonomy_with()
    )

    assert result.matched is False
    assert reason_fragment in result.reason


def test_missing_observed_inputs_is_rejected():
    event = raw_event()
    del event["observed_inputs"]

    result = classify_event(event, taxonomy_with())

    assert result.matched is False
    assert result.reason == "raw_event field 'observed_inputs' is missing"


def test_taxonomy_response_outside_closed_vocabulary_is_rejected():
    event_class = taxonomy_class(permitted_responses=["RECORD", "EXECUTE_NOW"])

    result = classify_event(raw_event(), taxonomy_with(event_class))

    assert result.matched is False
    assert "'EXECUTE_NOW'" in result.reason
    assert "CLOSED_RESPONSE_VOCABULARY" in result.reason


def test_advisory_planner_outcome_outside_vocabulary_still_matches():
    event_class = taxonomy_class()
    event_class["termination_escalation_behavior"][
        "author_expected_planner_outcome"
    ] = "AUTHOR_NOTE_OUTSIDE_VOCABULARY"

    result = classify_event(raw_event(), taxonomy_with(event_class))

    assert result.matched is True
    assert result.event_instance is not None
    assert result.class_metadata is not None
    assert (
        result.class_metadata["termination_escalation_behavior"]
        ["author_expected_planner_outcome"]
        == "AUTHOR_NOTE_OUTSIDE_VOCABULARY"
    )
    assert "advisory-only observation" in result.reason
    assert "CLOSED_PLANNER_OUTCOME_VOCABULARY" in result.reason


def test_closed_vocabularies_are_imported_as_the_authoritative_objects():
    assert (
        event_instance_module.CLOSED_RESPONSE_VOCABULARY
        is taxonomy_checker.CLOSED_RESPONSE_VOCABULARY
    )
    assert (
        event_instance_module.CLOSED_PLANNER_OUTCOME_VOCABULARY
        is taxonomy_checker.CLOSED_PLANNER_OUTCOME_VOCABULARY
    )


@pytest.mark.parametrize("observed_at", [5, True], ids=["int", "bool"])
def test_event_instance_rejects_non_float_observed_at(observed_at):
    with pytest.raises(TypeError, match="observed_at must be a float"):
        EventInstance(**raw_event(observed_at=observed_at))
