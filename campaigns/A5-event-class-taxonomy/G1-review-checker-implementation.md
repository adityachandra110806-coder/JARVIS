# G1 Review — Event-Class Taxonomy Checker Implementation (commit `1d3f7d1`)

**Verdict: PASS_WITH_DISCLOSED_GAPS.**

Independent review of the actual, committed implementation (not a
design document) — fresh instance, no recommendation supplied,
commissioned per Council decision `JARVIS-A5-CAMPAIGN-CR-015-DEC-1`'s
requirement of a fresh independent implementation review before
production commitment. The reviewer ran the real test suite themselves
and independently re-verified the RFC 8785 canonicalization's
correctness (including empirically demonstrating the UTF-16-vs-codepoint
divergence the design's own review history flagged as its most
scrutinized technical claim), rather than trusting the commit message.

Reproduced in full below, exactly as returned by the reviewer.

---

# Independent Review: `core/event_taxonomy_checker.py` (commit `1d3f7d1`)

## Verdict: **PASS_WITH_DISCLOSED_GAPS**

No HIGH or CRITICAL findings. All required corrections from `CR-015-DEC-1` are genuinely present and correctly wired. The single most safety-critical property — that `readiness_recommendation` never gates, blocks, or withholds anything — holds under full trace. Several LOW/LOW-MEDIUM gaps are disclosed below, none touching authority boundaries or content-authoring boundaries.

---

## 1. Test results (actually run, not trusted from commit message)

**New test file, verbose:**
```
python -m pytest -q tests/test_event_taxonomy_checker.py -v
============================= 63 passed in 0.26s ==============================
```
Matches the commit message's claim of "63 new tests" exactly.

**Full suite:**
```
python -m pytest -q
1 failed, 930 passed, 2 skipped, 5 deselected, 2 warnings in 148.70s
FAILED tests/test_a3_bounded_execution.py::test_directory_escape_scope_values_are_rejected_by_layer_one[sandbox-root]
```

**Isolation re-run of the one failure** — passes cleanly alone:
```
python -m pytest -q "tests/test_a3_bounded_execution.py::test_directory_escape_scope_values_are_rejected_by_layer_one[sandbox-root]" -v
1 passed in 0.13s
```

**Full suite with the new file deselected:**
```
python -m pytest -q --deselect tests/test_event_taxonomy_checker.py
1 failed, 867 passed, 2 skipped, 68 deselected, 2 warnings in 148.64s
FAILED tests/test_a3_bounded_execution.py::test_directory_escape_scope_values_are_rejected_by_layer_one[sandbox-root]
```
867 + 63 = 930 — consistent with the full-suite count, and the same failure reproduces with the new file completely removed from the run. The failure is a pre-existing, order-dependent test in an unrelated module (`test_a3_bounded_execution.py`, sandboxed-execution/blast-radius tests) — the assertion compares "files outside the sandbox" before/after and finds leftover `jarvis_audit.db-shm`/`-wal` files, a Windows SQLite-WAL timing/pollution artifact from test ordering, not anything touched by `event_taxonomy_checker.py`. **The commit message's test claim is accurate and independently verified.**

## 2. RFC 8785 (JCS) canonicalization — `core/event_taxonomy_checker.py:123–173`

- **UTF-16 code-unit key sorting** (`_jcs_sort_key`, lines 123–130) is not merely asserted — I verified it empirically diverges from Python's default `sorted()`:
  ```
  astral = '\U00010437'; high_bmp = '￿'
  python default sorted():  ['0xffff', '0x10437']
  utf16-code-unit sorted(): ['0x10437', '0xffff']   # differ: True
  ```
  This is correct per RFC 8785 §3.2.3. However, given it. **This divergence is currently inert**: every object whose keys get sorted in this schema (`event_classes` entries and their nested dicts) uses fixed, ASCII, English field names (`class_id`, `stable_identity`, etc.) — never author-supplied keys. So the UTF-16-vs-codepoint distinction, while correctly implemented, has no observable effect on any digest this module will ever compute today. Correct, but currently decorative.
- **Array order preserved, never reordered** — confirmed at lines 163–165 (`parts = [jcs_canonicalize(item) for item in value]`) and by `test_jcs_canonicalize_preserves_array_order`.
- **Unicode preserved with no normalization** — confirmed at lines 159–162 (`json.dumps(value, ensure_ascii=False)`) and empirically by `test_jcs_canonicalize_preserves_unicode_without_normalization` (NFC vs NFD produce different canonical bytes).
- **Numbers loudly rejected, not silently mis-serialized** — lines 152–158 raise `TypeError` for `int`/`float`. I manually verified this is *caught*, not fatal, when it occurs inside `event_classes` during digest computation (`_pass_structural_conformance`, lines 356–360): it surfaces as a document-level finding (`class_id: null, field: "content_digest", problem: "could not compute: ..."`) rather than crashing `check_submission`. **This exact path has no test in the shipped suite** — flagged below (§10).

## 3. `compute_content_digest` scope — `core/event_taxonomy_checker.py:176–180`

Confirmed: operates over exactly `event_classes` (`jcs_canonicalize(event_classes)`), never the whole document, matching design §2/§4.1 precisely. Call site (`_pass_structural_conformance:356–358`) passes `doc.get("event_classes")`, not `doc`.

## 4. `readiness_recommendation` non-bindingness — full trace

Computed once, at `check_submission:488–495`. Consumed in exactly two places:
1. Returned as a report field (`check_submission:504`) — never inspected by any other code in this module to alter behavior.
2. `main():530` — `return 0 if report["readiness_recommendation"] == "READY" else 2` — only affects the process **exit code**, after the full report is already printed unconditionally at `main():529` (`print(json.dumps(report, indent=2))`).

No `raise`, `return` (early exit), `sys.exit()`, or conditional print gates on it anywhere. `test_main_exits_2_but_still_prints_full_report_when_not_ready` (test file line 526) and `test_invalid_advisory_field_does_not_block_readiness_recommendation` (line 372) both exercise this directly. **The Council-rejected "gate Council eligibility" pattern is genuinely absent.**

One nuance worth Council's attention, not a defect: `authoritative_results` at line 494 is `(structural, vocab, refs, closure, non_overlap)` — five values, not the three CR-015-DEC-1 names ("the three authoritative conformance results"). Since `closure`/`non_overlap` can currently only be `UNDECIDABLE` (never `FAIL`, per `CLOSURE_ALWAYS_UNDECIDABLE`), this has zero behavioral effect today, and it's transparently disclosed in the module docstring (lines 48–50: "`READY` only if all three, and `closure`/`non_overlap`, are not `FAIL`"). But it is a broadening beyond CR-015-DEC-1's literal text that would only start mattering if a future change ever allowed closure/non_overlap to resolve `FAIL` — at which point that future change already independently requires its own design review per the code's own `CLOSURE_ALWAYS_UNDECIDABLE` comment (lines 97–106). **LOW** — disclose to Council explicitly rather than treat as self-evidently authorized.

## 5. `author_expected_planner_outcome` isolation — `core/event_taxonomy_checker.py:373–425`

`_pass_closed_vocabulary_references` (373–395) checks only `permitted_responses`. `_pass_advisory_field_conformance` (398–425) checks only `author_expected_planner_outcome`, in complete isolation — no shared state, no cross-reference. `test_invalid_advisory_field_does_not_fail_closed_vocabulary_references` and `test_invalid_advisory_field_fails_only_advisory_field_conformance` both directly test this. **Confirmed clean — the exact defect Council's review history found twice in the design is not present in the code.**

## 6. The five required corrections (`CR-015-DEC-1` `FIVE_GAPS_DISPOSITION`)

| # | Requirement | Status | Evidence |
|---|---|---|---|
| a | Every required top-level/nested field validated | **Present** | `_check_top_level_fields`, lines 201–277: covers `taxonomy_version`, `content_digest`, `operational_domain.{description,input_vocabulary,bounded}`, `authorship.{author,delegation_record,authored_at}`, `ratification.{ratified_by,ratified_at,status}`, `event_classes` |
| b | Unambiguous document-level vs per-class finding representation | **Present** | `_finding(class_id, field, problem)`, lines 117–118; `None` used consistently for document-level (verified by `test_findings_distinguish_document_level_from_class_level`) |
| c | Stated + implemented aggregation rule | **Present** | Docstring lines 34–42 states "AND across all"; implemented uniformly as `"FAIL" if findings else "PASS"` at lines 370, 395, 425 |
| d | Revised Council-eligibility (non-gating) | **Present** | See §4 above |
| e | Closure/non-overlap heading correction (bounded necessary, not sufficient) | **Present** | `CLOSURE_ALWAYS_UNDECIDABLE=True` (line 107) is unconditional; `bounded` only feeds the finding's explanatory text (line 450), never a branch decision |

All five are covered by tests (parametrized field-presence tests, `test_wrong_content_digest_fails_as_document_level_finding`, `test_one_failing_class_fails_the_whole_structural_pass`, the advisory-isolation tests, `test_closure_and_non_overlap_always_undecidable[True/False]`).

## 7. Closure/non-overlap unconditional `UNDECIDABLE` — `core/event_taxonomy_checker.py:437–453`

I read `_pass_closure_and_non_overlap` looking specifically for any path to `PASS`/`FAIL`. There is exactly one live branch: `if CLOSURE_ALWAYS_UNDECIDABLE: return "UNDECIDABLE", "UNDECIDABLE", [...]`. The `else` branch (line 453) `raise AssertionError("unreachable...")` is genuinely unreachable given the module-level constant is hardcoded `True` and never reassigned anywhere in the file. `bounded` (line 443) is read only to interpolate into the finding's explanatory string — it never participates in the return value. **No code path exists to produce anything but `UNDECIDABLE`, for any input, confirmed by direct reading and by the parametrized `bounded=True/False` test both asserting `UNDECIDABLE`.**

## 8. Content leakage — grep audit, clean

Searched both files against a domain-vocabulary wordlist (disk/cpu/memory/timeout/crash/outage/latency/deadlock/oom/http/database/certificate/reboot/incident/failover/pod/container/heartbeat/5xx/etc.). Two substring hits, both false positives on inspection: `"ping"` matched inside `Optional`/`typing` import (line 83), `"timeout"` matched `subprocess.run(..., timeout=30, ...)` (test file line 506) — an unrelated test-harness parameter. Test fixtures throughout use deliberately generic placeholders (`"x"`, `"a"`, `"class-a"`, `"good"`, `"bad"`, `"dup"`). **No event-class content anywhere in either file.**

## 9. `main()` CLI contract — `core/event_taxonomy_checker.py:509–530`

- Exit codes (0/1/2) affect nothing beyond the process's own return code — no internal branching keys off them. Docstring explicitly disclaims any admission-control meaning (lines 515–520).
- **Nuance**: on malformed JSON input (not parseable at all), `main()` prints `{"error": "..."}`  (line 525) — not the five-field structured report shape. This is defensible (there's no parsed document to validate), and is distinct from a *validation* failure, where the full report is always printed (confirmed by `test_main_exits_2_but_still_prints_full_report_when_not_ready`). But it means "always prints a full JSON report" is true only once input is valid JSON, not unconditionally at the CLI boundary. **LOW**, informational — not a gating concern since the JSON-parse failure is honestly reported, not silently swallowed.

## 10. Other findings

- **MEDIUM (test-coverage gap)**: No test exercises `_jcs_sort_key`'s UTF-16-vs-codepoint divergence for supplementary-plane characters — despite this being the single most scrutinized technical claim across all four design reviews (three rounds of RFC-citation corrections). All key-sorting tests use ASCII-only keys (`"a"`, `"b"`). I verified correctness manually (§2 above), but the shipped suite doesn't. Given the schema's fixed-ASCII-key structure means this will likely never matter in practice, this is a completeness gap worth closing before wider reliance on the canonicalization module, not a correctness bug.
- **LOW (test-coverage gap)**: No test exercises the `TypeError`-caught-into-a-finding path for a number appearing nested inside `event_classes` (only direct calls to `jcs_canonicalize(1)`/`jcs_canonicalize(1.5)` are tested). I manually confirmed this path works correctly and doesn't crash `check_submission` (see §2), but it's untested.
- **LOW (representation ambiguity, not a stated requirement)**: If two or more `event_classes` entries both have a missing/invalid `class_id`, all of their per-field findings collapse to `class_id: null`, indistinguishable from genuine document-level findings and from each other. Not a violation of any CR-015-DEC-1 requirement (which only required document-level vs per-class distinction, not per-malformed-class distinction), but worth noting for a human triaging findings on a badly malformed submission.
- **LOW (code-quality nitpick)**: `Finding(Dict[str, Any])` (lines 110–114) is defined but never instantiated — `_finding()` returns a plain `dict` literal, not `Finding(...)`. Vestigial/decorative, no functional effect.
- **LOW (schema laxity, matches design as written)**: `permitted_responses` and `observable_inputs` are validated for type but not for non-emptiness (`_check_event_class_fields:289,295` omit `allow_empty=False`). An event class with zero permitted responses passes both `structural_conformance` and `closed_vocabulary_references`. This matches the design's own schema markup (§2 doesn't mark these "required, non-empty" the way it marks `class_id`/`stable_identity`/`eligibility_conditions`), so it is not an implementation defect — flagging only as something a human content-author reviewer, not this checker, should catch.
- No thread-safety, no mutable module state, no hidden globals mutated at runtime — the "not thread-safe" docstring note (lines 69–75) is honestly self-effacing boilerplate that the module itself demonstrates is moot (pure function, verified by reading).

## Summary

The implementation faithfully realizes the reviewed design and every correction `CR-015-DEC-1` required, including the single highest-stakes property (non-binding, non-gating `readiness_recommendation`, traced end-to-end with no exceptions). The RFC 8785 canonicalization is genuinely, verifiably correct (not merely asserted) on every axis the task asked about — including a property (UTF-16 vs. codepoint key sort) that I confirmed empirically produces different output than naive `sorted()`, though that divergence has no observable effect given this schema's fixed ASCII keys. No event-class content leaks anywhere. Closure/non-overlap is unconditionally `UNDECIDABLE` with no reachable alternate path. The one full-suite test failure is confirmed pre-existing and unrelated by both isolation and deselection re-runs, matching the commit message's own characterization exactly.

Gaps are all LOW or MEDIUM, concentrated in test coverage (UTF-16 sort divergence, nested-number TypeError path) and one disclosed scope question for Council (readiness computation folding in `closure`/`non_overlap`, currently inert). None constitute a "material design divergence, invented semantics, authority-boundary regression, [or] failure to implement a required correction" under `CR-015-DEC-1`'s own return-to-Council trigger.

This review's outcome is **not** a recommendation to proceed to production commitment — per `CR-015-DEC-1`'s own terms, that remains a separate governance decision requiring its own fresh independent review, which this review can serve as evidence toward but does not itself constitute.

---

## Disposition

Both test-coverage gaps (§10, the UTF-16 sort divergence and the
nested-number TypeError path) were closed the same day (commit
`ef33864`) with two new tests, bringing the suite to 65 tests. The
disclosed scope question (§4, `authoritative_results` including
`closure`/`non_overlap` alongside the three named passes) is currently
behaviorally inert (those two can only ever be `UNDECIDABLE` today)
and is presented to Council explicitly, not silently resolved, in the
production-commitment request this review supports
(`JARVIS-A5-CAMPAIGN-CR-016`).
