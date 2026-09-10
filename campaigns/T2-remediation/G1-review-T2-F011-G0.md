# G1 Independent Review — T2-F011 G0 Investigation

**Scope:** `campaigns/T2-remediation/G0-design-F011.md` (final reviewed state: commit
`d6e3b27`) — the G0 investigation/design document for F-011's four named taint-analysis gap
categories in `tools/interpreter_trace.py`. This is a pre-implementation governance gate: no
code was changed, only investigated and documented.

**Reviewer:** Fablefy (Fable 5.1), via the `Agent` tool, `ROLE_SEPARATION = INDEPENDENT`.

**Author:** Claude (Director, direct — investigation/design, not code).

**Date:** 2026-09-10.

## Verdict: PASS (after two correction passes)

The first review pass (against commit `36edf92`) returned **FAIL**. The reproduction work
itself and all four gap classifications held up, but the document contained a flat factual
error in its own scope statement — falsely claiming `capabilities/tests/test_security_
assistant.py` was `tools/interpreter_trace.py`'s only test coverage, missing
`tests/test_steps_2_5.py`'s nine pre-existing, passing, directly relevant unit tests — plus a
downstream gap in the required acceptance-evidence list, and an understated complexity
estimate for the proposed write-then-execute (2a) bounded fix (missing that a new `visit_With`
would be required, since the tracer has no with-statement-binding tracking at all).

Corrections were applied in commit `fe6f128` with visible markers, not a silent rewrite. The
re-review caught one remaining defect: the correction note retracting the false claim was
added, but the original false sentence was left standing, unedited, three paragraphs later in
the same section — an internal self-contradiction. Fixed in commit `d6e3b27`. A final targeted
re-check confirmed the contradiction is gone and nothing else was disturbed.

## What held up without correction across all passes

- All 11 reproduction fixtures in `campaigns/T2-remediation/repro_interpreter_trace_gaps.py`,
  independently re-run by the reviewer: `11/11 fixtures matched their expected outcome`.
- **2a (write-then-execute):** genuine, undisclosed false negative — no mechanism exists to
  propagate taint from written file content onto the file path for a later execute-by-path
  call. Confirmed against source.
- **2b (cross-file propagation):** genuine, undisclosed false negative, confirmed to be a
  compound of two failures (the one-hop mechanism's `sink_functions` key never populates for
  non-taint-named callee parameters, and separately uses the caller's file path rather than
  the callee's) — the reviewer independently verified both against `scan_repo()`'s actual
  lines and confirmed the same-file isolating control behaves as claimed.
- **2c (return-value taint):** the reviewer specifically scrutinized the Director's unusual
  conclusion here (that the common pattern is already accidentally covered, with a new false
  positive found instead of a clean false negative) for signs of downplaying a real gap —
  independently confirmed `visit_Return` is genuinely never implemented, and reproduced all
  three sub-claims (common pattern flagged, ignored-argument variant also flagged confirming
  the false positive, module-global case blind). Confirmed as honest classification, not a
  cover for a missed finding.
- **2d (sanitizer/yaml unsafe suppression):** genuine, undisclosed unsafe suppression via a
  substring-match Loader-name check. The reviewer independently constructed a second
  adversarial instance (`UnsafeLoader`, exploiting "Safe" as a substring of "Unsafe") beyond
  the document's own `NotActuallySafeLoader` example, and independently tried four
  adversarial forms against the SQL-exemption logic (f-strings, `.format()`, `%`-formatting,
  concatenation) to confirm no equivalent bug exists there.
- **Operational significance (§3):** independently re-confirmed via the reviewer's own
  repo-wide search that nothing in this repository gates a runtime decision on this tool's
  output or exit status — including chasing down an unrelated `HANDOVER.md` reference to a
  "pre-commit gate" that turned out to be an internal campaign term for a manual review
  checkpoint, not an actual git hook, before accepting the document's "gates nothing" claim.
- **Bounded-design judgment (§4):** the deferral of 2b/2c implementation (as requiring a
  categorically larger interprocedural-summary rebuild, not a bounded fix) was assessed as
  well-reasoned given the actual one-pass, per-file architecture.
- **Scope discipline:** confirmed via `git show --name-status` that only the G0 document and
  the reproduction script were added — `tools/interpreter_trace.py` itself is untouched, and
  disposition stays `OPEN` throughout.

## Recommendation

**PASS.** `campaigns/T2-remediation/G0-design-F011.md` is ready for Council's design ruling.
This is the second G0 document in this campaign to require a correction cycle before passing
(after F-014's), and the second time this specific error class — a false "no test coverage
exists" claim — has been caught by an independent reviewer/Council rather than by the
Director's own read. Worth carrying forward as a standing discipline note: always run a
repo-wide test-file search before asserting a module has no/limited test coverage, not just a
search for a conventionally-named `test_<module>.py` file.
