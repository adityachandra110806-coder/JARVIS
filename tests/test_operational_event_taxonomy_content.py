"""CR-014: content-level verification of the FROZEN, version 1.0.0
operational event taxonomy artifact at configs/operational_event_taxonomy.json.

This file verifies CONTENT against the Human Principal's CR-014 decisions
(A-F). It does not modify, extend, or relax core/event_taxonomy_checker.py
or core/event_instance.py -- both remain exactly as merged under CR-013.

The artifact has been through two independent Fablefy content reviews and
one independent review of its resource_kind enforcement module, all findings
resolved and re-verified, and is now presented for Human Principal
merge/freeze disposition -- see the artifact's own top-level "_comment".
"""
from __future__ import annotations

import json
from pathlib import Path

from core.event_taxonomy_checker import (
    CLOSED_PLANNER_OUTCOME_VOCABULARY,
    CLOSED_RESPONSE_VOCABULARY,
    check_submission,
    compute_content_digest,
)

TAXONOMY_PATH = Path(__file__).resolve().parents[1] / "configs" / "operational_event_taxonomy.json"

APPROVED_CLASS_IDS = [
    "service_health_degraded",
    "service_health_recovered",
    "resource_utilization_critical",
    "certificate_expiry_imminent",
]

APPROVED_RESPONSES = {
    "service_health_degraded": {"RECOVER", "NOTIFY", "RECORD"},
    "service_health_recovered": {"NOTIFY", "RECORD"},
    "resource_utilization_critical": {"RECOVER", "NOTIFY", "RECORD"},
    "certificate_expiry_imminent": {"NOTIFY", "RECORD"},
}

EXCLUDED_DOMAIN_KEYWORDS = (
    "authentication", "audit_log", "financial", "payment", "user_behavior",
    "credential", "password", "login",
)


def load_taxonomy() -> dict:
    with open(TAXONOMY_PATH, encoding="utf-8") as handle:
        return json.load(handle)


def classes_by_id(doc: dict) -> dict:
    return {cls["class_id"]: cls for cls in doc["event_classes"]}


def test_artifact_is_valid_json_and_loads():
    doc = load_taxonomy()
    assert isinstance(doc, dict)


def test_exactly_the_four_approved_class_ids_and_no_others():
    doc = load_taxonomy()
    ids = [cls["class_id"] for cls in doc["event_classes"]]
    assert ids == APPROVED_CLASS_IDS, (
        "CR-014 Decision A approved exactly these four classes, in no "
        "particular required order, but with no additions or removals"
    )
    assert sorted(ids) == sorted(APPROVED_CLASS_IDS)


def test_permitted_responses_match_decision_c_exactly():
    doc = load_taxonomy()
    by_id = classes_by_id(doc)
    for class_id, expected in APPROVED_RESPONSES.items():
        actual = set(by_id[class_id]["permitted_responses"])
        assert actual == expected, (
            f"{class_id}: permitted_responses {actual} does not match "
            f"CR-014 Decision C's approved set {expected}"
        )


def test_all_permitted_responses_are_members_of_the_frozen_closed_vocabulary():
    doc = load_taxonomy()
    for cls in doc["event_classes"]:
        for response in cls["permitted_responses"]:
            assert response in CLOSED_RESPONSE_VOCABULARY, (
                f"{cls['class_id']}: {response!r} is not in the frozen "
                "CLOSED_RESPONSE_VOCABULARY"
            )


def test_advisory_planner_outcomes_are_members_of_the_frozen_closed_vocabulary():
    doc = load_taxonomy()
    for cls in doc["event_classes"]:
        outcome = cls["termination_escalation_behavior"].get("author_expected_planner_outcome")
        if outcome is not None:
            assert outcome in CLOSED_PLANNER_OUTCOME_VOCABULARY, (
                f"{cls['class_id']}: author_expected_planner_outcome {outcome!r} "
                "is not in the frozen CLOSED_PLANNER_OUTCOME_VOCABULARY"
            )


def test_no_class_definition_contains_instruction_shaped_or_out_of_scope_language():
    """Decision E: strictly observational. Decision A: no expansion beyond
    the approved domain. This is a coarse lexical sanity check, not a
    substitute for the adversarial review already performed in chat --
    it exists so a future accidental edit that reintroduces excluded-domain
    or instruction-shaped language fails loudly."""
    # Scoped to event_classes only -- operational_domain.description is
    # free text that legitimately names excluded domains to document the
    # boundary (Decision A), so it is deliberately not scanned here.
    doc = load_taxonomy()
    serialized = json.dumps(doc["event_classes"]).lower()
    for keyword in EXCLUDED_DOMAIN_KEYWORDS:
        assert keyword not in serialized, (
            f"found excluded-domain keyword {keyword!r} inside an event class "
            "-- CR-014 Decision A approved only service-health/resource-"
            "utilization/certificate-expiry classes"
        )


def test_operational_domain_is_bounded_and_described():
    doc = load_taxonomy()
    domain = doc["operational_domain"]
    assert domain["bounded"] is True
    assert isinstance(domain["description"], str) and domain["description"]


def test_checker_reports_structural_pass_and_ready_for_the_frozen_artifact():
    """The frozen v1.0.0 artifact carries its real, correctly-computed
    content_digest, so structural_conformance must PASS outright (the only
    always-present finding is the "closure" note, since
    CLOSURE_ALWAYS_UNDECIDABLE means every submission gets it, per
    Decision F -- unchanged, not a defect)."""
    doc = load_taxonomy()
    report = check_submission(doc)

    assert report["closed_vocabulary_references"] == "PASS"
    assert report["internal_reference_integrity"] == "PASS"
    assert report["advisory_field_conformance"] == "PASS"
    assert report["closure"] == "UNDECIDABLE"
    assert report["non_overlap"] == "UNDECIDABLE"

    assert report["structural_conformance"] == "PASS"
    assert report["readiness_recommendation"] == "READY"
    problems = {f["field"] for f in report["findings"]}
    assert problems == {"closure"}, (
        "expected only the always-present closure finding; got "
        f"{report['findings']!r}"
    )


def test_content_digest_matches_a_fresh_recomputation_over_event_classes():
    """The frozen content_digest must be exactly reproducible from the
    current event_classes array -- if this ever fails, either the digest
    or the content has drifted out of sync and both must be reconciled
    (with re-review), never silently patched."""
    doc = load_taxonomy()
    recomputed = compute_content_digest(doc["event_classes"])
    assert doc["content_digest"] == recomputed


def test_resource_kind_enum_is_approved_with_the_exact_five_value_set():
    """CR-014 Decision B follow-up: the Human Principal approved exactly
    this 5-value set, enforced by the separately reviewed
    core.resource_kind_constraint module (not by this document itself)."""
    doc = load_taxonomy()
    by_id = classes_by_id(doc)
    enum_block = by_id["resource_utilization_critical"]["resource_kind_enum"]
    assert enum_block["status"] == "APPROVED"
    assert enum_block["enforcement_module"] == "core.resource_kind_constraint"
    assert set(enum_block["approved_values"]) == {
        "disk_space", "memory", "cpu", "file_descriptors", "connection_pool",
    }
    assert len(enum_block["approved_values"]) == 5


def test_ratification_status_is_ratified_with_recorded_provenance():
    doc = load_taxonomy()
    assert doc["ratification"]["status"] == "RATIFIED"
    assert doc["ratification"]["ratified_by"]
    assert doc["ratification"]["ratified_at"]


def test_taxonomy_version_is_the_frozen_immutable_identifier():
    doc = load_taxonomy()
    assert doc["taxonomy_version"] == "1.0.0"


def test_observable_inputs_are_a_subset_of_the_declared_input_vocabulary():
    """Sanity check that the top-level operational_domain.input_vocabulary
    (a flat list, per the frozen schema) actually covers every field any
    class declares -- catches a copy-paste drift between the two."""
    doc = load_taxonomy()
    declared = set(doc["operational_domain"]["input_vocabulary"])
    for cls in doc["event_classes"]:
        used = set(cls["observable_inputs"])
        missing = used - declared
        assert not missing, (
            f"{cls['class_id']}: observable_inputs {missing} not present in "
            "operational_domain.input_vocabulary"
        )
