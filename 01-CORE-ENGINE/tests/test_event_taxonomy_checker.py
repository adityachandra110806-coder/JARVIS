"""Tests for core/event_taxonomy_checker.py.

Covers, per Council `JARVIS-A5-CAMPAIGN-CR-015-DEC-1`'s explicit test
requirements: the five required corrections, canonicalization/digest
behavior, schema validation, aggregation, document-level reporting,
advisory-field separation, undecidable outcomes, and failure paths.

No event-class content appears anywhere in this file -- every test
fixture uses deliberately generic, non-domain-specific strings (e.g.
"x", "class-a") never real operational vocabulary, matching this
module's own content-neutral scope.
"""

from __future__ import annotations

import json
import subprocess
import sys
import unicodedata
from copy import deepcopy

import pytest

from core.event_taxonomy_checker import (
    check_submission,
    compute_content_digest,
    jcs_canonicalize,
    main,
)

REPO_ROOT = __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))


def valid_doc(**overrides):
    """A minimal, structurally-valid, empty-taxonomy document. Callers
    mutate this to exercise specific findings."""
    doc = {
        "taxonomy_version": "1",
        "content_digest": compute_content_digest([]),
        "operational_domain": {
            "description": "x",
            "input_vocabulary": [],
            "bounded": False,
        },
        "authorship": {
            "author": "a",
            "delegation_record": None,
            "authored_at": "2026-01-01T00:00:00Z",
        },
        "ratification": {
            "ratified_by": None,
            "ratified_at": None,
            "status": "DRAFT",
        },
        "event_classes": [],
    }
    doc.update(overrides)
    return doc


def one_class(**overrides):
    cls = {
        "class_id": "class-a",
        "stable_identity": "x",
        "observable_inputs": [],
        "eligibility_conditions": "x",
        "permitted_responses": ["RECORD"],
        "termination_escalation_behavior": {
            "on_completion": "x",
            "on_escalation": None,
            "author_expected_planner_outcome": None,
        },
    }
    cls.update(overrides)
    return cls


def doc_with_class(cls, **doc_overrides):
    doc = valid_doc(event_classes=[cls], **doc_overrides)
    doc["content_digest"] = compute_content_digest(doc["event_classes"])
    return doc


# ------------------------------------------------------------------ JCS canonicalization

def test_jcs_canonicalize_sorts_object_keys():
    a = jcs_canonicalize({"b": 1 if False else "x", "a": "y"})
    # keys must appear in sorted order (a before b) regardless of input order
    assert a.index(b'"a"') < a.index(b'"b"')


def test_jcs_canonicalize_same_content_different_key_order_same_bytes():
    a = jcs_canonicalize({"a": "1", "b": "2"})
    b = jcs_canonicalize({"b": "2", "a": "1"})
    assert a == b


def test_jcs_canonicalize_preserves_array_order():
    a = jcs_canonicalize(["z", "a", "m"])
    b = jcs_canonicalize(["a", "m", "z"])
    assert a != b, "array element order must be preserved, never sorted"
    assert a == b'["z","a","m"]'


def test_jcs_canonicalize_sorts_by_utf16_code_unit_not_python_default_order():
    """RFC 8785 §3.2.3 requires UTF-16 code-unit key sorting, which
    diverges from Python's default (code-point) string sort exactly
    for supplementary-plane characters. This schema's own field names
    are fixed ASCII, so this divergence has no effect on any digest
    this module will compute in practice -- but the sort function
    itself must be genuinely correct, independent of whether today's
    schema happens to exercise it, since a design review flagged this
    as the single most scrutinized technical claim in this module's
    whole review history (three rounds of RFC-citation corrections)."""
    # U+10437 (a supplementary-plane character, encodes as a UTF-16
    # surrogate pair, code point 0x10437) vs U+FFFF (a BMP character,
    # code point 0xFFFF). Python's default string comparison sorts by
    # code point: 0x10437 > 0xFFFF, so "\U00010437" > "￿" -- the
    # opposite of UTF-16 code-unit order, where the surrogate pair's
    # leading unit (0xD801) is LESS than 0xFFFF.
    astral = "\U00010437"
    high_bmp = "￿"
    assert astral > high_bmp, "fixture assumption: Python code-point order"

    python_default_order = sorted([high_bmp, astral])
    assert python_default_order == [high_bmp, astral]

    doc = {astral: "1", high_bmp: "2"}
    canonical = jcs_canonicalize(doc)
    # UTF-16-code-unit order must place the astral (surrogate-pair)
    # key BEFORE the high-BMP key -- the reverse of Python's default.
    assert canonical.index(json.dumps(astral, ensure_ascii=False).encode("utf-8")) < canonical.index(
        json.dumps(high_bmp, ensure_ascii=False).encode("utf-8")
    ), "keys must be sorted by UTF-16 code unit, not Python's default code-point order"


def test_jcs_canonicalize_no_insignificant_whitespace():
    out = jcs_canonicalize({"a": ["1", "2"]})
    assert b" " not in out
    assert b"\n" not in out


def test_jcs_canonicalize_preserves_unicode_without_normalization():
    """RFC 8785 §3.1: Unicode strings preserved 'as is', no
    normalization -- a real, load-bearing property this design's own
    review history got wrong twice before landing here correctly."""
    nfc = unicodedata.normalize("NFC", "é")   # e + combining acute -> composed
    nfd = unicodedata.normalize("NFD", "é")   # decomposed form
    assert nfc != nfd, "test fixture assumption: NFC and NFD differ at the code-point level"
    a = jcs_canonicalize(nfc)
    b = jcs_canonicalize(nfd)
    assert a != b, "canonicalization must NOT normalize -- forms must stay distinct"


def test_jcs_canonicalize_rejects_numbers():
    """This schema has no numeric fields; RFC 8785 §3.2.2.3's number
    procedure is deliberately unimplemented -- must fail loudly, not
    silently mis-serialize."""
    with pytest.raises(TypeError):
        jcs_canonicalize(1)
    with pytest.raises(TypeError):
        jcs_canonicalize(1.5)


def test_jcs_canonicalize_booleans_and_null():
    assert jcs_canonicalize(True) == b"true"
    assert jcs_canonicalize(False) == b"false"
    assert jcs_canonicalize(None) == b"null"


# ------------------------------------------------------------------ digest

def test_compute_content_digest_deterministic():
    event_classes = [one_class()]
    assert compute_content_digest(event_classes) == compute_content_digest(deepcopy(event_classes))


def test_compute_content_digest_changes_with_content():
    a = compute_content_digest([one_class(class_id="class-a")])
    b = compute_content_digest([one_class(class_id="class-b")])
    assert a != b


def test_compute_content_digest_is_64_char_hex():
    digest = compute_content_digest([])
    assert len(digest) == 64
    int(digest, 16)  # raises if not valid hex


def test_correct_content_digest_passes():
    doc = doc_with_class(one_class())
    report = check_submission(doc)
    digest_findings = [f for f in report["findings"] if f["field"] == "content_digest"]
    assert digest_findings == []
    assert report["structural_conformance"] == "PASS"


def test_number_nested_inside_event_classes_is_reported_not_raised():
    """`observable_inputs` is only type-checked as `list` (§4.1's
    per-field check doesn't inspect element types), so a number
    smuggled into it flows unhindered into digest computation and must
    hit jcs_canonicalize's TypeError guard there -- caught and reported
    as a content_digest finding, never propagated as an unhandled
    exception out of check_submission()."""
    cls = one_class(observable_inputs=[1, 2])  # numbers, not strings
    doc = valid_doc(event_classes=[cls])
    # content_digest deliberately NOT recomputed here -- the point is
    # that compute_content_digest() itself cannot succeed on this input.
    report = check_submission(doc)  # must not raise
    assert report["structural_conformance"] == "FAIL"
    digest_findings = [f for f in report["findings"] if f["field"] == "content_digest"]
    assert len(digest_findings) == 1
    assert digest_findings[0]["class_id"] is None
    assert "could not compute" in digest_findings[0]["problem"]


def test_wrong_content_digest_fails_as_document_level_finding():
    doc = doc_with_class(one_class())
    doc["content_digest"] = "0" * 64  # deliberately wrong
    report = check_submission(doc)
    assert report["structural_conformance"] == "FAIL"
    digest_findings = [f for f in report["findings"] if f["field"] == "content_digest"]
    assert len(digest_findings) == 1
    assert digest_findings[0]["class_id"] is None, (
        "a digest mismatch is a document-level finding, not scoped to any class"
    )


# ------------------------------------------------------------------ schema validation

def test_valid_minimal_document_passes_all_authoritative_passes():
    report = check_submission(valid_doc())
    assert report["structural_conformance"] == "PASS"
    assert report["closed_vocabulary_references"] == "PASS"
    assert report["internal_reference_integrity"] == "PASS"
    assert report["readiness_recommendation"] == "READY"


@pytest.mark.parametrize(
    "field", ["taxonomy_version", "content_digest", "operational_domain", "authorship", "ratification", "event_classes"]
)
def test_missing_top_level_field_is_reported(field):
    doc = valid_doc()
    del doc[field]
    report = check_submission(doc)
    assert report["structural_conformance"] == "FAIL"
    assert any(f["field"] == field for f in report["findings"])


@pytest.mark.parametrize("field", ["description", "input_vocabulary", "bounded"])
def test_missing_nested_operational_domain_field_is_reported(field):
    doc = valid_doc()
    del doc["operational_domain"][field]
    report = check_submission(doc)
    assert report["structural_conformance"] == "FAIL"
    assert any(f["field"] == f"operational_domain.{field}" for f in report["findings"])


@pytest.mark.parametrize("field", ["author", "delegation_record", "authored_at"])
def test_missing_nested_authorship_field_is_reported(field):
    doc = valid_doc()
    del doc["authorship"][field]
    report = check_submission(doc)
    assert report["structural_conformance"] == "FAIL"
    assert any(f["field"] == f"authorship.{field}" for f in report["findings"])


@pytest.mark.parametrize("field", ["ratified_by", "ratified_at", "status"])
def test_missing_nested_ratification_field_is_reported(field):
    doc = valid_doc()
    del doc["ratification"][field]
    report = check_submission(doc)
    assert report["structural_conformance"] == "FAIL"
    assert any(f["field"] == f"ratification.{field}" for f in report["findings"])


def test_invalid_ratification_status_is_reported():
    doc = valid_doc()
    doc["ratification"]["status"] = "NOT_A_REAL_STATUS"
    report = check_submission(doc)
    assert report["structural_conformance"] == "FAIL"
    assert any(f["field"] == "ratification.status" for f in report["findings"])


def test_empty_required_string_field_fails():
    doc = valid_doc()
    doc["taxonomy_version"] = ""
    report = check_submission(doc)
    assert report["structural_conformance"] == "FAIL"


def test_wrong_type_field_fails():
    doc = valid_doc()
    doc["operational_domain"]["bounded"] = "not-a-boolean"
    report = check_submission(doc)
    assert report["structural_conformance"] == "FAIL"
    assert any(f["field"] == "operational_domain.bounded" for f in report["findings"])


@pytest.mark.parametrize(
    "field", ["class_id", "stable_identity", "observable_inputs", "eligibility_conditions",
              "permitted_responses", "termination_escalation_behavior"]
)
def test_missing_event_class_field_is_reported(field):
    cls = one_class()
    del cls[field]
    doc = doc_with_class(cls)
    report = check_submission(doc)
    assert report["structural_conformance"] == "FAIL"
    assert any(f["field"] == field and f["class_id"] == "class-a" or
               (field == "class_id" and f["field"] == "class_id")
               for f in report["findings"])


def test_missing_termination_escalation_on_completion_is_reported():
    cls = one_class()
    del cls["termination_escalation_behavior"]["on_completion"]
    doc = doc_with_class(cls)
    report = check_submission(doc)
    assert report["structural_conformance"] == "FAIL"
    assert any(
        f["field"] == "termination_escalation_behavior.on_completion" and f["class_id"] == "class-a"
        for f in report["findings"]
    )


# ------------------------------------------------------------------ class_id uniqueness

def test_duplicate_class_id_is_reported():
    doc = valid_doc(event_classes=[one_class(class_id="dup"), one_class(class_id="dup")])
    doc["content_digest"] = compute_content_digest(doc["event_classes"])
    report = check_submission(doc)
    assert report["structural_conformance"] == "FAIL"
    assert any(
        f["field"] == "class_id" and f["class_id"] == "dup" and "duplicate" in f["problem"]
        for f in report["findings"]
    )


def test_distinct_class_ids_do_not_trigger_duplicate_finding():
    doc = valid_doc(event_classes=[one_class(class_id="a"), one_class(class_id="b")])
    doc["content_digest"] = compute_content_digest(doc["event_classes"])
    report = check_submission(doc)
    assert not any("duplicate" in f["problem"] for f in report["findings"])


# ------------------------------------------------------------------ aggregation

def test_one_failing_class_fails_the_whole_structural_pass():
    """Aggregation rule (Council correction 3): a single failing entry
    fails the whole structural_conformance pass, AND across all
    classes."""
    good = one_class(class_id="good")
    bad = one_class(class_id="bad")
    del bad["stable_identity"]
    doc = valid_doc(event_classes=[good, bad])
    doc["content_digest"] = compute_content_digest(doc["event_classes"])
    report = check_submission(doc)
    assert report["structural_conformance"] == "FAIL"
    # the good class's own fields must not be reported as failing
    assert not any(f["class_id"] == "good" for f in report["findings"])
    assert any(f["class_id"] == "bad" and f["field"] == "stable_identity" for f in report["findings"])


# ------------------------------------------------------------------ document-level vs class-level reporting

def test_findings_distinguish_document_level_from_class_level():
    doc = valid_doc()
    del doc["taxonomy_version"]  # document-level
    doc["event_classes"] = [one_class()]
    del doc["event_classes"][0]["stable_identity"]  # class-level
    report = check_submission(doc)
    doc_level = [f for f in report["findings"] if f["class_id"] is None]
    class_level = [f for f in report["findings"] if f["class_id"] == "class-a"]
    assert any(f["field"] == "taxonomy_version" for f in doc_level)
    assert any(f["field"] == "stable_identity" for f in class_level)


# ------------------------------------------------------------------ closed-vocabulary (authoritative)

def test_valid_permitted_response_passes():
    doc = doc_with_class(one_class(permitted_responses=["RECOVER", "NOTIFY", "RECORD", "ESCALATE"]))
    report = check_submission(doc)
    assert report["closed_vocabulary_references"] == "PASS"


def test_invalid_permitted_response_fails_closed_vocabulary_references():
    doc = doc_with_class(one_class(permitted_responses=["NOT_A_REAL_RESPONSE"]))
    report = check_submission(doc)
    assert report["closed_vocabulary_references"] == "FAIL"
    assert any(f["field"] == "permitted_responses" for f in report["findings"])
    assert report["readiness_recommendation"] == "NOT_READY", (
        "an authoritative-field violation must affect readiness"
    )


# ------------------------------------------------------------------ advisory field separation (the core Council concern)

def test_invalid_advisory_field_does_not_fail_closed_vocabulary_references():
    cls = one_class()
    cls["termination_escalation_behavior"]["author_expected_planner_outcome"] = "NOT_A_REAL_OUTCOME"
    doc = doc_with_class(cls)
    report = check_submission(doc)
    assert report["closed_vocabulary_references"] == "PASS", (
        "an invalid advisory-field value must never fail the authoritative "
        "closed_vocabulary_references pass -- this is the exact defect an "
        "earlier design review round found and Council required fixed"
    )


def test_invalid_advisory_field_fails_only_advisory_field_conformance():
    cls = one_class()
    cls["termination_escalation_behavior"]["author_expected_planner_outcome"] = "NOT_A_REAL_OUTCOME"
    doc = doc_with_class(cls)
    report = check_submission(doc)
    assert report["advisory_field_conformance"] == "FAIL"
    assert any(
        f["field"] == "termination_escalation_behavior.author_expected_planner_outcome"
        for f in report["findings"]
    )


def test_invalid_advisory_field_does_not_block_readiness_recommendation():
    """The single most important test in this file: Council's revised
    Council-eligibility-gate disposition requires the advisory field's
    own failure can NEVER prevent readiness (and, at a caller level,
    can never prevent Council from inspecting a submission)."""
    cls = one_class()
    cls["termination_escalation_behavior"]["author_expected_planner_outcome"] = "NOT_A_REAL_OUTCOME"
    doc = doc_with_class(cls)
    report = check_submission(doc)
    assert report["advisory_field_conformance"] == "FAIL"
    assert report["structural_conformance"] == "PASS"
    assert report["closed_vocabulary_references"] == "PASS"
    assert report["readiness_recommendation"] == "READY", (
        "advisory_field_conformance must be excluded from the readiness computation"
    )


def test_null_advisory_field_produces_no_finding():
    cls = one_class()
    cls["termination_escalation_behavior"]["author_expected_planner_outcome"] = None
    doc = doc_with_class(cls)
    report = check_submission(doc)
    assert report["advisory_field_conformance"] == "PASS"
    assert not any(
        f["field"] == "termination_escalation_behavior.author_expected_planner_outcome"
        for f in report["findings"]
    )


def test_valid_advisory_field_value_passes():
    cls = one_class()
    cls["termination_escalation_behavior"]["author_expected_planner_outcome"] = "ESCALATE_UNDEFINED"
    doc = doc_with_class(cls)
    report = check_submission(doc)
    assert report["advisory_field_conformance"] == "PASS"


# ------------------------------------------------------------------ internal reference integrity

def test_internal_reference_integrity_vacuously_passes_today():
    """No field in the current schema names another class_id -- this
    pass has nothing to check yet, and must not fail spuriously."""
    doc = doc_with_class(one_class())
    report = check_submission(doc)
    assert report["internal_reference_integrity"] == "PASS"


# ------------------------------------------------------------------ closure / non-overlap: always undecidable

@pytest.mark.parametrize("bounded", [True, False])
def test_closure_and_non_overlap_always_undecidable(bounded):
    """Council's explicit condition: bounded=True is necessary but not
    sufficient for decidability given this schema's current structure
    -- closure/non_overlap must be UNDECIDABLE either way."""
    doc = valid_doc()
    doc["operational_domain"]["bounded"] = bounded
    report = check_submission(doc)
    assert report["closure"] == "UNDECIDABLE"
    assert report["non_overlap"] == "UNDECIDABLE"


def test_undecidable_does_not_count_against_readiness():
    doc = valid_doc()  # bounded=False by default -> UNDECIDABLE closure/non_overlap
    report = check_submission(doc)
    assert report["closure"] == "UNDECIDABLE"
    assert report["readiness_recommendation"] == "READY", (
        "UNDECIDABLE must never be treated as a failure for readiness purposes"
    )


def test_undecidable_produces_an_explanatory_finding():
    doc = valid_doc()
    report = check_submission(doc)
    closure_findings = [f for f in report["findings"] if f["field"] == "closure"]
    assert len(closure_findings) == 1
    assert closure_findings[0]["class_id"] is None
    assert "input_vocabulary" in closure_findings[0]["problem"]


# ------------------------------------------------------------------ readiness_recommendation gating semantics

def test_readiness_not_ready_when_structural_conformance_fails():
    doc = valid_doc()
    del doc["taxonomy_version"]
    report = check_submission(doc)
    assert report["structural_conformance"] == "FAIL"
    assert report["readiness_recommendation"] == "NOT_READY"


def test_readiness_ready_with_only_advisory_and_undecidable_present():
    cls = one_class()
    cls["termination_escalation_behavior"]["author_expected_planner_outcome"] = "GARBAGE"
    doc = doc_with_class(cls)  # bounded=False -> UNDECIDABLE closure too
    report = check_submission(doc)
    assert report["advisory_field_conformance"] == "FAIL"
    assert report["closure"] == "UNDECIDABLE"
    assert report["readiness_recommendation"] == "READY"


# ------------------------------------------------------------------ failure paths / malformed input

def test_non_dict_top_level_is_reported_not_raised():
    report = check_submission(["not", "an", "object"])
    assert report["structural_conformance"] == "FAIL"
    assert report["readiness_recommendation"] == "NOT_READY"
    assert report["findings"]


def test_none_top_level_is_reported_not_raised():
    report = check_submission(None)
    assert report["structural_conformance"] == "FAIL"


def test_check_submission_never_raises_on_deeply_malformed_input():
    garbage_inputs = [
        {},
        {"event_classes": "not-a-list"},
        {"event_classes": [None, 42, "x", []]},
        {"operational_domain": "not-a-dict"},
        {"authorship": None},
        {"ratification": []},
        {"event_classes": [{"termination_escalation_behavior": "not-a-dict"}]},
    ]
    for doc in garbage_inputs:
        report = check_submission(doc)  # must not raise
        assert "findings" in report


# ------------------------------------------------------------------ main() / CLI

def _run_main(stdin_text: str):
    proc = subprocess.run(
        [sys.executable, "-m", "core.event_taxonomy_checker"],
        input=stdin_text, capture_output=True, text=True,
        cwd=REPO_ROOT, timeout=30, shell=False,
    )
    return proc


def test_main_exits_1_on_malformed_json():
    proc = _run_main("not json")
    assert proc.returncode == 1
    payload = json.loads(proc.stdout)
    assert "error" in payload


def test_main_exits_0_and_prints_full_report_when_ready():
    proc = _run_main(json.dumps(valid_doc()))
    assert proc.returncode == 0
    payload = json.loads(proc.stdout)
    assert payload["readiness_recommendation"] == "READY"
    assert "findings" in payload


def test_main_exits_2_but_still_prints_full_report_when_not_ready():
    """The core non-gating property, exercised at the CLI boundary:
    even a NOT_READY submission gets its full report printed --
    nothing is withheld."""
    doc = valid_doc()
    del doc["taxonomy_version"]
    proc = _run_main(json.dumps(doc))
    assert proc.returncode == 2
    payload = json.loads(proc.stdout)
    assert payload["readiness_recommendation"] == "NOT_READY"
    assert payload["findings"], "the report must still be fully printed, never withheld"


def test_main_in_process_matches_check_submission():
    """in-process equivalent of the subprocess tests above, for speed
    and to directly exercise main()'s own code path."""
    import io

    doc = valid_doc()
    stdin = io.StringIO(json.dumps(doc))
    real_stdin = sys.stdin
    sys.stdin = stdin
    try:
        import contextlib

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = main()
    finally:
        sys.stdin = real_stdin
    assert code == 0
    payload = json.loads(buf.getvalue())
    assert payload["readiness_recommendation"] == "READY"
