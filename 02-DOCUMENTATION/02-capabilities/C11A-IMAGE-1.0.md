# Certification Contract C11A-IMAGE-1.0

> **SUPERSEDED as a statement of current status (banner added 2026-12-15, JV-MNT-614 stale-document rule).** This document is a historical record of its own date. What it says exists, is open, is verified or is not built may no longer be true. For current status read [`CURRENT-STATUS-2026-12-15.md`](../../CURRENT-STATUS-2026-12-15.md). The scope of this banner is current-status claims only; the text below is unchanged and stays the record of what was written at the time.

**Capability:** #11 — Image understanding, **deterministic sub-claim only**
(doctrine §6: #11A deterministic processing vs. #11B semantic/learned
understanding — separate contracts, never conflated)
**Contract ID:** `C11A-IMAGE-1.0`
**Status:** DRAFT CONTRACT — not yet evaluated, not yet certified.
**Author/session:** Claude, 2026-08-22 (Wave 3, first contract).

---

## 0. What this contract is actually certifying

**`capabilities.image_understanding.{dominant_colors, find_regions,
describe_image}`** — real, deterministic, per-pixel computer vision:
`Counter`-based dominant-color extraction, and flood-fill connected-
component labeling with shape classification by fill-ratio (filled-pixels
÷ bounding-box-area). Genuine algorithmic work, not a stub. **Not learned,
not semantic, not "AI image understanding."** `C11B` (a hypothetical
learned/model-backed contract) has zero implementation — no vision-model
backend or API key is available in this environment — and is not scored
here at all, consistent with doctrine §6's explicit instruction not to let
#11A stand in for #11B.

**Not wired into `LocalDispatcher`/`MissionRunner` anywhere** (`grep` for
`image_understanding`/`describe_image` across `capabilities/` returns only
this module and its own test file) — same structural gap as `C6`/`C9`/`C4`.

**Precise contract name:** *deterministic, non-learned per-pixel region
detection and shape classification, exercised only against self-synthesized,
un-antialiased synthetic PNGs.*

## 1. Dimension-by-dimension evaluation

| # | Dimension | Requirement | Evidence | Level | Citation | Gap |
|---|---|---|---|---|---|---|
| 1 | Contract | Precise, bounded scope | This document | — | this file | First written this session |
| 2 | Real execution | Real PNG synthesis + real flood-fill analysis | 13 tests, real Pillow-drawn PNGs, real decode via `Image.open()` (not the in-memory writer object) | E3 | `test_image_understanding.py` | Real for synthetic input. **No evidence exists for any real photograph, JPEG, or antialiased image** — see §2 below, this is not merely untested, it is algorithmically known to degenerate |
| 3 | Negative testing | Correct behavior on edge cases | `test_blank_image_finds_no_regions`, `test_region_smaller_than_min_size_is_excluded`, `test_describe_image_with_zero_regions`, `test_dominant_colors_n_larger_than_actual_distinct_colors` | E3 | `test_image_understanding.py:60,67,127,139` | Solid |
| 4 | Adversarial testing | Independent reviewer generalized the attack surface | Fable independently generalized a real occlusion-driven misclassification defect (previously a one-time observation) to a new geometry, landed as `test_overlapping_regions_of_different_colors_corrupt_shape_classification` — a genuine, demonstrated failure mode (overlapping regions of different colors corrupt the shape guess), kept as a *documented limitation*, not silently hidden by narrowing the test | E4 | `test_image_understanding.py:146`; prior campaign report | Real, honestly-kept-failing-in-spirit test (the test documents the corruption, it doesn't assert correctness that doesn't exist) |
| 5 | Failure handling | Defined behavior for malformed/unreadable input | **F-C11-1 CLOSED this session:** `describe_image()` now catches `Image.open()`/`.load()` failures (`UnidentifiedImageError`, `OSError` — the latter covers truncated-file decode failures, which `Image.open()` alone doesn't trigger lazily) and re-raises as `ImageUnderstandingError`, a new dedicated exception type this module previously lacked entirely | E2 | `image_understanding.py` (`ImageUnderstandingError`); `test_image_understanding.py` (`test_describe_image_rejects_corrupt_file`) | Closed. |
| 6 | Recovery | — | N/A — stateless, single-call analysis, no persistence | E2 | — | Not a defect |
| 7 | Replay/duplicate semantics | — | Pure function of file content; identical input always produces identical output (no randomness, no timestamp-dependence observed in the algorithm) | E2 (by code inspection, not independently fuzz-tested) | `image_understanding.py:69-117` | Not explicitly tested for determinism across repeated calls |
| 8 | State | — | None owned | E3 | — | — |
| 9 | Authorization | — | **RESOLVED, 2026-08-23 (TRUTH-FIRST CERTIFICATION CAMPAIGN): `describe_image` wired into `LocalDispatcher` at `risk_tier: 1`** (read-only, no filesystem mutation, `_confine()`-bounded — same containment as `read_file`, closing a real local-file-disclosure vector `describe_image()` itself has no defense against) | E3 | `local_dispatcher.py` `describe_image` block; `test_describe_image_analyzes_real_synthesized_image`, `test_describe_image_refuses_path_outside_workdir` | — |
| 10 | Audit | — | **RESOLVED: real INTENT/AUTHORIZATION/OUTCOME rows confirmed via direct `audit_log` query** | E3 | `test_describe_image_and_analyze_video_steps_produce_real_audit_rows` | — |
| 11 | Observability | Can actual behavior be established after the fact | `describe_image()`'s formatted text output and the underlying `Region`/color-count data structures are both real and inspectable | E3 | `image_understanding.py:120-130` | — |
| 12 | Resource/boundary | Limits on input size/complexity | **F-C11-2 CLOSED this session:** `find_regions()` now takes a `max_pixels` parameter (default 50 megapixels), checked against `width × height` before the flood-fill runs | E2 | `image_understanding.py` (`max_pixels`); `test_image_understanding.py` (2 new tests) | Closed. |
| 13 | Independent verification | External check beyond self-report | `test_shape_classification_matches_ground_truth` compares the algorithm's guess against the *known* synthesized ground truth (the test itself constructed the shapes) — a real, if self-referential, correctness check | E2 | `test_image_understanding.py:27` | Not independent in the doctrine §9 sense (same codebase authored both the input and the ground truth) — genuinely weaker than C5's Council-reproduced findings |
| 14 | Mutation testing | Removing a protection breaks the tests meant to catch it | **Formally performed this session, both protections.** (1) `max_pixels` check (F-C11-2) mutated to a no-op — `test_find_regions_rejects_image_exceeding_max_pixels` correctly failed, the within-bound test correctly unaffected. (2) The corrupt-file exception catch (F-C11-1) narrowed from `(UnidentifiedImageError, OSError)` to `ValueError` — `test_describe_image_rejects_corrupt_file` correctly failed with the raw `PIL.UnidentifiedImageError` leaking unwrapped, exactly as expected | E4 | `test_image_understanding.py` (3 tests total) | Reverted; full `test_image_understanding.py` re-run clean (16 passed) after each |
| 15 | Evidence provenance | — | §3 below | E2 | this file | — |
| 16 | Certification freshness | — | Module untracked, unmodified this session | E2 | `git status` | — |

## 2. The synthetic-vs-real-world boundary (carried forward, restated for completeness)

Already documented (Council): `find_regions()` uses **exact RGB equality**
for background detection and flood-fill membership — correct only because
`synthesize_test_image()` draws un-antialiased solid-color shapes on a pure
field. Any real photograph, JPEG, or antialiased render has gradient edges
where no two adjacent pixels share an exact value; the algorithm would
silently degenerate to "0 regions detected" — not an error, a **silent
wrong answer**, the exact failure class this campaign's directive
elsewhere treats as most serious (cf. F-05's past-time silent-accept, F-06's
false-success writes). This has never been demonstrated against a single
non-synthetic image in any session.

## 3. Evidence provenance

- **Contract ID/version:** `C11A-IMAGE-1.0` (first version)
- **Code revision:** `HEAD=cb6261d`, module untracked/unmodified this session
- **Environment:** Windows dev host, this session; 13 hermetic tests, all
  passing as of this session's 497-passed run
- **Timestamp:** 2026-08-22

## 4. Findings

- **F-C11-4 — FIXED this session, found by direct reproduction (and a
  useful cross-check: `video_understanding.analyze_video(None)` was probed
  identically and found to already handle this correctly via its existing
  `isOpened()` guard — no fix needed there).** A non-str `path` (e.g.
  `None`) let a raw `AttributeError`
  (`'NoneType' object has no attribute 'read'`) leak from PIL's own
  file-vs-file-like-object detection, instead of `ImageUnderstandingError`
  — a different exception type than F-C11-1's `(UnidentifiedImageError,
  OSError)` catch, so that fix didn't cover this case. Fixed: added an
  `isinstance` check before `Image.open()`; added
  `test_describe_image_rejects_non_str_path`; mutation-tested (disabled,
  confirmed the raw `AttributeError` leaks, reverted, confirmed
  restoration).
- **F-C11-1 — FIXED this session.** No test covered a corrupt/truncated/
  non-image file, and no dedicated exception type existed at all. Closed:
  added `ImageUnderstandingError`, wrapped `describe_image()`'s decode
  path, added a negative test.
- **F-C11-2 — FIXED this session.** No size/complexity cap existed on
  `find_regions()`'s flood-fill. Closed: added `max_pixels` (default 50
  megapixels), raises `ImageUnderstandingError` before the flood-fill runs
  if exceeded.
- **F-C11-3 (restated, not new): the exact-RGB-equality / synthetic-only
  boundary (§2)** remains the single largest gap between this contract's
  real evidence and the capability's product-name claim.

## 5. Proposed classification (PROPOSAL ONLY)

- **Deterministic geometric analysis on synthetic input (C11A, as actually
  implemented):** evidence now supports approximately **E3–E4** (real
  algorithmic execution, adversarially-generalized honest-failure tests,
  F-C11-1/F-C11-2 both closed, now gate-sequence-wired with real
  Authorization/Audit evidence). §2's synthetic-only boundary (F-C11-3)
  remains a real, load-bearing, HONESTLY-DISCLOSED scope limitation, not a
  defect — it does not by itself block certification the way a disputed or
  structural gap would (contrast C6/C9's now-resolved wiring gaps).
- **Semantic/learned understanding (C11B):** no evidence; genuinely BLOCKED
  by the absence of any vision-model backend — not attempted, not partially
  done, correctly not scored here at all.
- **Recommended terminal disposition today:** candidate for GREEN for C11A
  (structural gap resolved, disclosed-scope limitation remains but doesn't
  block) — evaluation determination, not made here (doctrine §1);
  **BLOCKED** for C11B (external dependency — no backend available),
  unchanged.
- **Integration/autonomy status:** now integrates the same way C2/C3/C5/C6/
  C9 do — real dispatch through the actual gate sequence, hermetically
  demonstrated.

## 6. Next steps (not authorized by this document)

Write `C12A-VIDEO-1.0.md` to complete Wave 3.
