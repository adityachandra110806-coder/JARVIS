"""Tests for the standalone CR-014 resource-kind constraint layer."""

from __future__ import annotations

import inspect
import json
from pathlib import Path

import pytest

import core.resource_kind_constraint as resource_kind_constraint
from core.event_ingress import IngressVerdict, ingest_event
from core.resource_kind_constraint import (
    APPROVED_RESOURCE_KINDS,
    classify_event_with_resource_kind_constraint,
)


TAXONOMY_PATH = (
    Path(__file__).resolve().parents[1] / "configs" / "operational_event_taxonomy.json"
)


@pytest.fixture(scope="module")
def taxonomy():
    return json.loads(TAXONOMY_PATH.read_text(encoding="utf-8"))


def resource_event(resource_kind="disk_space"):
    return {
        "class_id": "resource_utilization_critical",
        "observed_inputs": {
            "resource_name": "/var",
            "resource_kind": resource_kind,
            "current_value": 96.0,
            "threshold_value": 95.0,
            "unit": "percent",
        },
        "source": "resource-monitor-1",
        "observed_at": 1788547200.25,
        "correlation_id": "corr-resource-001",
    }


@pytest.mark.parametrize(
    "resource_kind",
    [
        "disk_space",
        "memory",
        "cpu",
        "file_descriptors",
        "connection_pool",
    ],
)
def test_each_approved_resource_kind_stays_known(taxonomy, resource_kind):
    event = resource_event(resource_kind)

    direct_result = ingest_event(event, taxonomy)
    constrained_result = classify_event_with_resource_kind_constraint(event, taxonomy)

    assert direct_result.verdict is IngressVerdict.KNOWN
    assert constrained_result.verdict is IngressVerdict.KNOWN
    assert constrained_result == direct_result


def test_gpu_temperature_totally_made_up_is_rejected(taxonomy):
    result = classify_event_with_resource_kind_constraint(
        resource_event("gpu_temperature_totally_made_up"), taxonomy
    )

    assert result.verdict is IngressVerdict.INVALID
    assert result.event_instance is None
    assert result.class_metadata is None
    assert "gpu_temperature_totally_made_up" in result.reason
    assert "rejected" in result.reason


@pytest.mark.parametrize(
    "resource_kind",
    ["network_bandwidth", "inode_count", "quantum_flux"],
)
def test_other_arbitrary_unknown_strings_are_rejected(taxonomy, resource_kind):
    result = classify_event_with_resource_kind_constraint(
        resource_event(resource_kind), taxonomy
    )

    assert result.verdict is IngressVerdict.INVALID
    assert repr(resource_kind) in result.reason
    assert "approved resource_kind values" in result.reason


def test_omitted_resource_kind_is_invalid_with_distinct_omission_reason(taxonomy):
    event = resource_event()
    del event["observed_inputs"]["resource_kind"]

    result = classify_event_with_resource_kind_constraint(event, taxonomy)

    assert result.verdict is IngressVerdict.INVALID
    assert result.event_instance is None
    assert result.class_metadata is None
    assert "resource_kind is required" in result.reason
    assert "absent from observed_inputs" in result.reason
    assert "cannot be evaluated without it" in result.reason
    assert "resource_kind value " not in result.reason
    assert "was rejected" not in result.reason


@pytest.mark.parametrize(
    "resource_kind",
    [
        pytest.param(7, id="int"),
        pytest.param(7.5, id="float"),
        pytest.param(True, id="bool-true"),
        pytest.param(False, id="bool-false"),
        pytest.param(None, id="none"),
        pytest.param(["disk_space"], id="list"),
        pytest.param({"value": "disk_space"}, id="dict"),
    ],
)
def test_wrong_resource_kind_types_are_rejected_without_coercion(
    taxonomy, resource_kind
):
    result = classify_event_with_resource_kind_constraint(
        resource_event(resource_kind), taxonomy
    )

    assert result.verdict is IngressVerdict.INVALID
    assert result.event_instance is None
    assert result.class_metadata is None
    assert "was rejected" in result.reason
    assert "exact, case-sensitive string match is required" in result.reason


@pytest.mark.parametrize("resource_kind", ["Disk_Space", "DISK_SPACE", "disk_Space"])
def test_case_variants_are_rejected(taxonomy, resource_kind):
    result = classify_event_with_resource_kind_constraint(
        resource_event(resource_kind), taxonomy
    )

    assert result.verdict is IngressVerdict.INVALID
    assert repr(resource_kind) in result.reason


def test_unicode_homoglyph_lookalike_is_rejected(taxonomy):
    lookalike = "d\u0456sk_space"  # U+0456 CYRILLIC SMALL LETTER BYELORUSSIAN-UKRAINIAN I.
    assert lookalike != "disk_space"

    result = classify_event_with_resource_kind_constraint(
        resource_event(lookalike), taxonomy
    )

    assert result.verdict is IngressVerdict.INVALID
    assert repr(lookalike) in result.reason


def test_direct_ingress_bypass_remains_known_for_bad_resource_kind(taxonomy):
    event = resource_event("gpu_temperature_totally_made_up")

    # This passes precisely because frozen core.event_ingress remains untouched:
    # value enforcement exists only in the new wrapper.
    direct_result = ingest_event(event, taxonomy)
    constrained_result = classify_event_with_resource_kind_constraint(event, taxonomy)

    assert direct_result.verdict is IngressVerdict.KNOWN
    assert constrained_result.verdict is IngressVerdict.INVALID


OTHER_CLASS_EVENTS = [
    pytest.param(
        {
            "class_id": "service_health_degraded",
            "observed_inputs": {
                "service_name": "api",
                "probe_type": "http",
                "consecutive_failures": 3,
                "last_probe_at": 1788547199.0,
            },
            "source": "health-monitor-1",
            "observed_at": 1788547200.25,
            "correlation_id": "corr-degraded-001",
        },
        id="service-health-degraded",
    ),
    pytest.param(
        {
            "class_id": "service_health_recovered",
            "observed_inputs": {
                "service_name": "api",
                "probe_type": "http",
                "consecutive_successes": 3,
                "last_probe_at": 1788547199.0,
            },
            "source": "health-monitor-1",
            "observed_at": 1788547200.25,
            "correlation_id": "corr-recovered-001",
        },
        id="service-health-recovered",
    ),
    pytest.param(
        {
            "class_id": "certificate_expiry_imminent",
            "observed_inputs": {
                "certificate_identifier": "api.example.test",
                "expires_at": 1791139200.0,
                "days_remaining": 30,
            },
            "source": "certificate-monitor-1",
            "observed_at": 1788547200.25,
            "correlation_id": "corr-certificate-001",
        },
        id="certificate-expiry-imminent",
    ),
]


@pytest.mark.parametrize("event", OTHER_CLASS_EVENTS)
def test_other_event_classes_are_completely_unaffected(taxonomy, event):
    direct_result = ingest_event(event, taxonomy)
    constrained_result = classify_event_with_resource_kind_constraint(event, taxonomy)

    assert direct_result.verdict is IngressVerdict.KNOWN
    assert constrained_result == direct_result


def test_approved_resource_kinds_is_exact_closed_five_member_frozenset():
    assert isinstance(APPROVED_RESOURCE_KINDS, frozenset)
    assert len(APPROVED_RESOURCE_KINDS) == 5
    assert APPROVED_RESOURCE_KINDS == {
        "disk_space",
        "memory",
        "cpu",
        "file_descriptors",
        "connection_pool",
    }


def test_module_has_no_forbidden_safety_or_production_dependencies():
    source = inspect.getsource(resource_kind_constraint)
    forbidden_modules = {
        "core.safety",
        "core.autonomy",
        "security.scope_guard",
        "core.audit_log",
        "core.recovery_authorization",
        "infrastructure.guards",
        "core.mission_runner",
        "core.route_entrypoint",
        "core.continuous_cycle",
        "core.a5_gate",
    }

    for forbidden_module in forbidden_modules:
        assert forbidden_module not in source
