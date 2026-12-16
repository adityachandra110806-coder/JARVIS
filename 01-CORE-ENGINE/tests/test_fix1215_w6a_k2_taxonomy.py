"""fix1215 W6a K2 item 39 (JV-BUG-1003): check_submission() returns findings
for malformed response values and for text that cannot be encoded for the
digest, instead of raising."""

import pytest

from core import event_taxonomy_checker as etc
from tests.test_event_taxonomy_checker import doc_with_class, one_class


def _fields(result):
    return [f.get("field") for f in result["findings"]]


@pytest.mark.parametrize("bad", [["RECORD"], {"a": "b"}, [["x"]]])
def test_bug1003_unhashable_response_gives_findings(bad):
    result = etc.check_submission(doc_with_class(one_class(permitted_responses=[bad])))
    assert result["closed_vocabulary_references"] == "FAIL"
    assert "permitted_responses" in _fields(result)


def test_bug1003_unhashable_advisory_outcome_gives_findings():
    cls = one_class()
    cls["termination_escalation_behavior"]["author_expected_planner_outcome"] = ["x"]
    result = etc.check_submission(doc_with_class(cls))
    assert result["advisory_field_conformance"] == "FAIL"


def test_bug1003_lone_surrogate_gives_digest_finding():
    doc = doc_with_class(one_class())
    doc["event_classes"][0]["eligibility_conditions"] = "text \ud800 here"
    result = etc.check_submission(doc)
    assert "content_digest" in _fields(result)
    assert result["structural_conformance"] == "FAIL"


def test_bug1003_valid_taxonomy_unchanged():
    result = etc.check_submission(doc_with_class(one_class()))
    assert result["structural_conformance"] == "PASS"
    assert result["closed_vocabulary_references"] == "PASS"
    assert result["advisory_field_conformance"] == "PASS"
