"""
Event-class taxonomy checker — a content-neutral validator for a
submitted `A5_CONTRACT.md` §7 event-class taxonomy.

Implements `campaigns/A5-event-class-taxonomy/G0-design-checker-contract.md`
exactly, as independently reviewed four times (three internal passes
plus one fresh, uninvolved pass -- see
`campaigns/A5-event-class-taxonomy/G1-review-checker-contract.md`) and
authorized for implementation by Council Decision
`JARVIS-A5-CAMPAIGN-CR-015-DEC-1`. Per that decision: code and tests
only. Does not authorize, and this module does not perform, taxonomy
content creation, ratification, production commitment, operational
integration, deployment, or A5 activation. No event-class content
appears anywhere in this module -- it validates *shape* against
whatever a human supplies; `event_classes` is never populated here.

Why this exists: `A5_CONTRACT.md` §7 requires A5 to operate over a
fixed, closed set of event classes, but authoring that content is
reserved exclusively for a human (an "undelegated value judgment"
under §14) -- no agent, including this module's own author, may invent
it. This checker exists so a human-authored submission can be
mechanically checked against §7's structural requirements without any
agent ever touching its substance.

Council `CR-015-DEC-1`'s required corrections, all implemented here:

1. Every required top-level and nested schema field is validated for
   presence, type, and required non-emptiness -- not just
   `event_classes` entries (the design's own §4.1 was ambiguous about
   this; Council required the ambiguity resolved in code).
2. Document-level findings (e.g. `content_digest` mismatch) are
   represented with `class_id: None` in the findings list, distinct
   from per-class findings, which carry the real `class_id`.
3. Aggregation rule, stated explicitly: `structural_conformance`,
   `closed_vocabulary_references`, and `internal_reference_integrity`
   are each `PASS` only if EVERY entry checked under that pass (every
   `event_classes` item, plus the document-level checks folded into
   `structural_conformance`) passes -- a single failing entry fails the
   whole pass. This is an "implementation convenience" under
   `A5_CONTRACT.md` §14 case 2 (no consequential effect on substance:
   any failure is reported in `findings` regardless of aggregation),
   not a policy choice.
4. **Council-eligibility gate revised, per CR-015-DEC-1 (NOT the
   design's own original proposal):** this checker NEVER blocks,
   refuses, or gates Council's ability to receive, inspect, or
   disposition any submission. The three authoritative passes
   (`structural_conformance`, `closed_vocabulary_references`,
   `internal_reference_integrity`) feed into a `readiness_recommendation`
   field ("READY" only if all three, and `closure`/`non_overlap`, are
   not `FAIL` -- `UNDECIDABLE` does not prevent "READY") -- but this is
   an advisory signal only. Nothing in this module raises, refuses, or
   withholds output based on it. A caller that turns this into an
   actual admission barrier would be reintroducing exactly the
   restriction on Council's own authority `CR-014-DEC-1` and
   `CR-015-DEC-1` both explicitly rejected -- not something this module
   does, and not something any future caller is authorized to do
   without its own separate Council decision.
5. §4.4's closure/non-overlap section is implemented exactly as
   corrected: `bounded: true` is necessary but never yet sufficient for
   decidability, because `operational_domain.input_vocabulary` (a flat
   string list) has no Cartesian-product structure and
   `eligibility_conditions` has no formal sub-language (design §6, open
   question 1, unresolved) -- so `closure`/`non_overlap` are always
   `UNDECIDABLE` today, `bounded: false` or `true` alike. This is not a
   placeholder to be silently strengthened later without its own
   design review -- see the module-level `CLOSURE_ALWAYS_UNDECIDABLE`
   docstring below.

**NOT THREAD-SAFE FOR CONCURRENT USE ACROSS OS THREADS SHARING ONE
INVOCATION'S INTERMEDIATE STATE**: this module has no shared mutable
state between calls (`check_submission()` is a pure function of its
input), so this is stated only for parity with this campaign's other
persistence-adjacent modules' documentation convention -- there is
nothing here that could actually races, since nothing is persisted or
shared.
"""

from __future__ import annotations

import hashlib
import json
import sys
from typing import Any, Dict, List, Optional, Tuple

# A5_CONTRACT.md §10 -- closed response vocabulary. Cited here, updated
# only if §10 itself is amended (never independently), per design §4.2.
CLOSED_RESPONSE_VOCABULARY = frozenset({"RECOVER", "NOTIFY", "RECORD", "ESCALATE"})

# A5_CONTRACT.md §9 -- closed planner-outcome vocabulary. Cited here,
# updated only if §9 itself is amended (never independently).
CLOSED_PLANNER_OUTCOME_VOCABULARY = frozenset(
    {"PROPOSE_ACTION", "NO_ACTION_WARRANTED", "ESCALATE_UNDEFINED"}
)

RATIFICATION_STATUS_VOCABULARY = frozenset({"DRAFT", "SUBMITTED", "RATIFIED"})

# Design §4.4, corrected: closure/non-overlap require BOTH a structured
# (non-flat-string-list) operational_domain.input_vocabulary AND a
# formal sub-language for eligibility_conditions -- design §6 open
# question 1, deliberately left unresolved (a real design choice, not
# this module's to make). Until a future, separately-reviewed design
# resolves that question, this checker reports UNDECIDABLE
# unconditionally -- never PASS, never FAIL, regardless of
# operational_domain.bounded's value. Changing this constant without a
# corresponding design-document revision and independent review would
# be exactly the "manufacture completeness" §1 of the design forbids.
CLOSURE_ALWAYS_UNDECIDABLE = True


class Finding(Dict[str, Any]):
    """A single checker finding. `class_id` is `None` for a
    document-level finding (e.g. a digest mismatch), or the real
    `class_id` string for a per-class finding -- the representation
    Council required (§4.1 correction 2, module docstring)."""


def _finding(class_id: Optional[str], field: str, problem: str) -> Dict[str, Any]:
    return {"class_id": class_id, "field": field, "problem": problem}


# --------------------------------------------------------------- RFC 8785

def _jcs_sort_key(key: str) -> bytes:
    """RFC 8785 §3.2.3: object property names are sorted by UTF-16 code
    unit, not by Python's native (Unicode code point) string ordering --
    these differ only for supplementary-plane characters, but the
    design explicitly cites the UTF-16-code-unit rule, so this
    implements it exactly rather than the close-but-not-identical
    default `sorted()` would give."""
    return key.encode("utf-16-be")


def jcs_canonicalize(value: Any) -> bytes:
    """RFC 8785 (JSON Canonicalization Scheme) over `value`, to the
    extent this schema needs: object keys sorted by UTF-16 code unit
    (§3.2.3), array element order preserved exactly as given (§3.2.3,
    "array element order MUST NOT be changed"), Unicode strings
    preserved exactly as submitted with no normalization applied
    (§3.1 -- not §3.2.3, corrected per the design document's own
    three-pass citation history), no insignificant whitespace, no
    trailing newline. This schema has no numeric fields today (see
    module docstring) -- if one is ever added, RFC 8785 §3.2.2.3's
    number-serialization procedure must be implemented before this
    function can correctly canonicalize it; it is deliberately NOT
    attempted here, and this function raises `TypeError` on any
    `int`/`float` input so that gap is loud, not silent.
    """
    if isinstance(value, bool):
        return b"true" if value else b"false"
    if value is None:
        return b"null"
    if isinstance(value, (int, float)):
        raise TypeError(
            "jcs_canonicalize: numeric values are not yet supported -- "
            "RFC 8785 §3.2.2.3's number-serialization procedure is not "
            "implemented (this schema has no numeric fields today; see "
            "core/event_taxonomy_checker.py's module docstring)"
        )
    if isinstance(value, str):
        # json.dumps with ensure_ascii=False preserves the string
        # exactly (no normalization) -- correct per RFC 8785 §3.1.
        return json.dumps(value, ensure_ascii=False).encode("utf-8")
    if isinstance(value, list):
        parts = [jcs_canonicalize(item) for item in value]  # order preserved
        return b"[" + b",".join(parts) + b"]"
    if isinstance(value, dict):
        sorted_keys = sorted(value.keys(), key=_jcs_sort_key)
        parts = [
            jcs_canonicalize(k) + b":" + jcs_canonicalize(value[k])
            for k in sorted_keys
        ]
        return b"{" + b",".join(parts) + b"}"
    raise TypeError(f"jcs_canonicalize: unsupported type {type(value).__name__}")


def compute_content_digest(event_classes: Any) -> str:
    """SHA-256 hex digest over the JCS-canonicalized `event_classes`
    array -- matches design §2/§4.1: "computed over the canonicalized
    event_classes array", not the whole document."""
    return hashlib.sha256(jcs_canonicalize(event_classes)).hexdigest()


# --------------------------------------------------------- field checks

def _require(
    obj: Any, field: str, expected_types: Tuple[type, ...], *, allow_empty: bool = True
) -> Tuple[Optional[Any], Optional[str]]:
    """Returns (value, problem). `problem` is None if the field is
    present, correctly typed, and (if `allow_empty` is False) non-empty."""
    if not isinstance(obj, dict) or field not in obj:
        return None, f"required field {field!r} is missing"
    value = obj[field]
    if not isinstance(value, expected_types):
        type_names = "/".join(t.__name__ for t in expected_types)
        return value, f"field {field!r} must be one of type {type_names}, got {type(value).__name__}"
    if not allow_empty and hasattr(value, "__len__") and len(value) == 0:
        return value, f"field {field!r} must not be empty"
    return value, None


def _check_top_level_fields(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Council correction 1: every required top-level and nested field,
    not only `event_classes` entries."""
    findings: List[Dict[str, Any]] = []

    _, problem = _require(doc, "taxonomy_version", (str,), allow_empty=False)
    if problem:
        findings.append(_finding(None, "taxonomy_version", problem))

    _, problem = _require(doc, "content_digest", (str,), allow_empty=False)
    if problem:
        findings.append(_finding(None, "content_digest", problem))

    domain, problem = _require(doc, "operational_domain", (dict,))
    if problem:
        findings.append(_finding(None, "operational_domain", problem))
        domain = {}
    _, p = _require(domain, "description", (str,), allow_empty=False)
    if p:
        findings.append(_finding(None, "operational_domain.description", p))
    _, p = _require(domain, "input_vocabulary", (list,))
    if p:
        findings.append(_finding(None, "operational_domain.input_vocabulary", p))
    _, p = _require(domain, "bounded", (bool,))
    if p:
        findings.append(_finding(None, "operational_domain.bounded", p))

    authorship, problem = _require(doc, "authorship", (dict,))
    if problem:
        findings.append(_finding(None, "authorship", problem))
        authorship = {}
    _, p = _require(authorship, "author", (str,), allow_empty=False)
    if p:
        findings.append(_finding(None, "authorship.author", p))
    if "delegation_record" not in authorship:
        findings.append(_finding(None, "authorship.delegation_record", "required field is missing"))
    elif authorship["delegation_record"] is not None and not isinstance(
        authorship["delegation_record"], str
    ):
        findings.append(
            _finding(None, "authorship.delegation_record", "must be a string or null")
        )
    _, p = _require(authorship, "authored_at", (str,), allow_empty=False)
    if p:
        findings.append(_finding(None, "authorship.authored_at", p))

    ratification, problem = _require(doc, "ratification", (dict,))
    if problem:
        findings.append(_finding(None, "ratification", problem))
        ratification = {}
    for opt_field in ("ratified_by", "ratified_at"):
        if opt_field not in ratification:
            findings.append(
                _finding(None, f"ratification.{opt_field}", "required field is missing")
            )
        elif ratification[opt_field] is not None and not isinstance(
            ratification[opt_field], str
        ):
            findings.append(
                _finding(None, f"ratification.{opt_field}", "must be a string or null")
            )
    status, p = _require(ratification, "status", (str,), allow_empty=False)
    if p:
        findings.append(_finding(None, "ratification.status", p))
    elif status not in RATIFICATION_STATUS_VOCABULARY:
        findings.append(
            _finding(
                None, "ratification.status",
                f"{status!r} is not one of {sorted(RATIFICATION_STATUS_VOCABULARY)}",
            )
        )

    _, problem = _require(doc, "event_classes", (list,))
    if problem:
        findings.append(_finding(None, "event_classes", problem))

    return findings


def _check_event_class_fields(cls: Dict[str, Any], class_id: Optional[str]) -> List[Dict[str, Any]]:
    findings: List[Dict[str, Any]] = []

    _, p = _require(cls, "class_id", (str,), allow_empty=False)
    if p:
        findings.append(_finding(class_id, "class_id", p))
    _, p = _require(cls, "stable_identity", (str,), allow_empty=False)
    if p:
        findings.append(_finding(class_id, "stable_identity", p))
    _, p = _require(cls, "observable_inputs", (list,))
    if p:
        findings.append(_finding(class_id, "observable_inputs", p))
    _, p = _require(cls, "eligibility_conditions", (str,), allow_empty=False)
    if p:
        findings.append(_finding(class_id, "eligibility_conditions", p))
    responses, p = _require(cls, "permitted_responses", (list,))
    if p:
        findings.append(_finding(class_id, "permitted_responses", p))
        responses = []

    teb, p = _require(cls, "termination_escalation_behavior", (dict,))
    if p:
        findings.append(_finding(class_id, "termination_escalation_behavior", p))
        teb = {}
    else:
        _, p2 = _require(teb, "on_completion", (str,), allow_empty=False)
        if p2:
            findings.append(
                _finding(class_id, "termination_escalation_behavior.on_completion", p2)
            )
        if "on_escalation" not in teb:
            findings.append(
                _finding(
                    class_id, "termination_escalation_behavior.on_escalation",
                    "required field is missing",
                )
            )
        elif teb["on_escalation"] is not None and not isinstance(teb["on_escalation"], str):
            findings.append(
                _finding(
                    class_id, "termination_escalation_behavior.on_escalation",
                    "must be a string or null",
                )
            )

    return findings


# ---------------------------------------------------------- checker passes

def _pass_structural_conformance(doc: Dict[str, Any]) -> Tuple[str, List[Dict[str, Any]]]:
    """§4.1. Aggregation (Council correction 3): PASS only if every
    top-level field AND every event_classes entry is individually
    conformant AND the content_digest matches -- a single failure
    anywhere fails the whole pass. All individual failures are still
    reported in `findings` regardless."""
    findings = _check_top_level_fields(doc)

    event_classes = doc.get("event_classes")
    seen_ids: Dict[str, int] = {}
    if isinstance(event_classes, list):
        for idx, cls in enumerate(event_classes):
            if not isinstance(cls, dict):
                findings.append(_finding(None, f"event_classes[{idx}]", "must be an object"))
                continue
            cid = cls.get("class_id") if isinstance(cls.get("class_id"), str) else None
            findings.extend(_check_event_class_fields(cls, cid))
            if cid is not None:
                seen_ids[cid] = seen_ids.get(cid, 0) + 1
        for cid, count in seen_ids.items():
            if count > 1:
                findings.append(
                    _finding(cid, "class_id", f"duplicate class_id, appears {count} times")
                )

    # content_digest verification -- document-level, per design §4.1.
    if isinstance(event_classes, list) and isinstance(doc.get("content_digest"), str):
        try:
            expected = compute_content_digest(event_classes)
        except (TypeError, ValueError, UnicodeError) as exc:
            # JV-BUG-1003: text that cannot be encoded for digesting (a lone
            # surrogate raises UnicodeEncodeError) is a finding, never raised.
            findings.append(_finding(None, "content_digest", f"could not compute: {exc}"))
        else:
            if doc["content_digest"] != expected:
                findings.append(
                    _finding(
                        None, "content_digest",
                        f"does not match freshly computed digest (expected {expected})",
                    )
                )

    return ("FAIL" if findings else "PASS"), findings


def _pass_closed_vocabulary_references(doc: Dict[str, Any]) -> Tuple[str, List[Dict[str, Any]]]:
    """§4.2 -- authoritative fields only (`permitted_responses`).
    `author_expected_planner_outcome` is checked separately by
    `_pass_advisory_field_conformance` and never contributes here."""
    findings: List[Dict[str, Any]] = []
    event_classes = doc.get("event_classes")
    if isinstance(event_classes, list):
        for cls in event_classes:
            if not isinstance(cls, dict):
                continue
            cid = cls.get("class_id") if isinstance(cls.get("class_id"), str) else None
            responses = cls.get("permitted_responses")
            if isinstance(responses, list):
                for r in responses:
                    # JV-BUG-1003: a non-string (possibly unhashable) value is
                    # a finding; membership is never tested on it.
                    if type(r) is not str or r not in CLOSED_RESPONSE_VOCABULARY:
                        findings.append(
                            _finding(
                                cid, "permitted_responses",
                                f"{r!r} is not a member of the closed response "
                                f"vocabulary {sorted(CLOSED_RESPONSE_VOCABULARY)}",
                            )
                        )
    return ("FAIL" if findings else "PASS"), findings


def _pass_advisory_field_conformance(doc: Dict[str, Any]) -> Tuple[str, List[Dict[str, Any]]]:
    """§4.2's advisory carve-out. `author_expected_planner_outcome`'s
    vocabulary membership is reported here, kept entirely separate from
    `closed_vocabulary_references` -- this is the field Council found
    was previously (in the design's own review history) folded into
    the authoritative gate by mistake. Its result MUST NEVER be treated
    as gating anything -- see the module docstring's correction 4."""
    findings: List[Dict[str, Any]] = []
    event_classes = doc.get("event_classes")
    if isinstance(event_classes, list):
        for cls in event_classes:
            if not isinstance(cls, dict):
                continue
            cid = cls.get("class_id") if isinstance(cls.get("class_id"), str) else None
            teb = cls.get("termination_escalation_behavior")
            if isinstance(teb, dict) and "author_expected_planner_outcome" in teb:
                value = teb["author_expected_planner_outcome"]
                if value is not None and (type(value) is not str
                                          or value not in CLOSED_PLANNER_OUTCOME_VOCABULARY):
                    findings.append(
                        _finding(
                            cid,
                            "termination_escalation_behavior.author_expected_planner_outcome",
                            f"{value!r} is not a member of the closed planner-outcome "
                            f"vocabulary {sorted(CLOSED_PLANNER_OUTCOME_VOCABULARY)} "
                            f"(advisory only -- does not gate anything)",
                        )
                    )
    return ("FAIL" if findings else "PASS"), findings


def _pass_internal_reference_integrity(doc: Dict[str, Any]) -> Tuple[str, List[Dict[str, Any]]]:
    """§4.3. No field in the current schema names another `class_id`
    (the schema is extensible per design §4.3, but nothing does today)
    -- this pass is vacuously PASS unless/until such a field exists.
    Kept as a real, callable pass rather than omitted, so a future
    schema extension has an obvious place to add the real check."""
    return "PASS", []


def _pass_closure_and_non_overlap(doc: Dict[str, Any]) -> Tuple[str, str, List[Dict[str, Any]]]:
    """§4.4, corrected. Returns (closure, non_overlap, findings).
    Always UNDECIDABLE today -- see CLOSURE_ALWAYS_UNDECIDABLE's own
    docstring for why this must not be changed without a separately
    reviewed design revision."""
    if CLOSURE_ALWAYS_UNDECIDABLE:
        bounded = doc.get("operational_domain", {}).get("bounded") if isinstance(
            doc.get("operational_domain"), dict
        ) else None
        reason = (
            "operational_domain.input_vocabulary has no Cartesian-product "
            "structure and eligibility_conditions has no formal sub-language "
            "(design §6, open question 1, unresolved) -- bounded="
            f"{bounded!r} is necessary but not sufficient for decidability"
        )
        return "UNDECIDABLE", "UNDECIDABLE", [_finding(None, "closure", reason)]
    raise AssertionError("unreachable -- CLOSURE_ALWAYS_UNDECIDABLE must stay True")


# --------------------------------------------------------------- top level

def check_submission(doc: Any) -> Dict[str, Any]:
    """The checker's whole public contract. `doc` should be a parsed
    JSON value (typically a `dict`). Never raises for a malformed
    submission -- a non-dict `doc` is reported as a structural finding,
    not an exception; this function's only job is to report, never to
    gate. Returns the full structured report (design §5, extended per
    Council `CR-015-DEC-1`'s corrections)."""
    if not isinstance(doc, dict):
        findings = [_finding(None, "<document>", "top-level value must be a JSON object")]
        return {
            "structural_conformance": "FAIL",
            "closed_vocabulary_references": "FAIL",
            "internal_reference_integrity": "FAIL",
            "advisory_field_conformance": "FAIL",
            "closure": "UNDECIDABLE",
            "non_overlap": "UNDECIDABLE",
            "readiness_recommendation": "NOT_READY",
            "findings": findings,
        }

    structural, structural_findings = _pass_structural_conformance(doc)
    vocab, vocab_findings = _pass_closed_vocabulary_references(doc)
    advisory, advisory_findings = _pass_advisory_field_conformance(doc)
    refs, refs_findings = _pass_internal_reference_integrity(doc)
    closure, non_overlap, closure_findings = _pass_closure_and_non_overlap(doc)

    all_findings = (
        structural_findings + vocab_findings + advisory_findings + refs_findings + closure_findings
    )

    # readiness_recommendation -- Council CR-015-DEC-1's revision of the
    # design's own original "eligible for Council review" proposal.
    # NON-BINDING. See module docstring correction 4: this must never
    # be used by any caller to withhold, block, or refuse anything.
    # UNDECIDABLE never counts against readiness (per design §1's own
    # rule: undecidable is not a failure); only an actual FAIL does.
    authoritative_results = (structural, vocab, refs, closure, non_overlap)
    readiness = "NOT_READY" if "FAIL" in authoritative_results else "READY"

    return {
        "structural_conformance": structural,
        "closed_vocabulary_references": vocab,
        "internal_reference_integrity": refs,
        "advisory_field_conformance": advisory,
        "closure": closure,
        "non_overlap": non_overlap,
        "readiness_recommendation": readiness,
        "findings": all_findings,
    }


def main(argv: Optional[List[str]] = None) -> int:
    """`python -m core.event_taxonomy_checker < submission.json`.
    Reads one JSON document from stdin, prints the structured report
    (json.dumps) to stdout. Exit code is a scripting convenience only
    -- 0 if readiness_recommendation is READY, 1 if the input wasn't
    valid JSON, 2 if it was valid JSON but readiness_recommendation is
    NOT_READY. No caller is authorized to exist yet (Council
    `CR-013-DEC-1`/`CR-015-DEC-1`); this exit code must never be
    treated as an admission-control decision by any future caller --
    the full structured report on stdout is the actual contract, and
    Council's own inspection of a submission is never conditioned on
    this exit code or on readiness_recommendation."""
    raw = sys.stdin.read()
    try:
        doc = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(json.dumps({"error": f"malformed JSON input: {exc}"}))
        return 1

    report = check_submission(doc)
    print(json.dumps(report, indent=2))
    return 0 if report["readiness_recommendation"] == "READY" else 2


if __name__ == "__main__":
    raise SystemExit(main())
