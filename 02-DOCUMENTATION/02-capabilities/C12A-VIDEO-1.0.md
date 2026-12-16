# Certification Contract C12A-VIDEO-1.0

> **SUPERSEDED as a statement of current status (banner added 2026-12-15, JV-MNT-614 stale-document rule).** This document is a historical record of its own date. What it says exists, is open, is verified or is not built may no longer be true. For current status read [`CURRENT-STATUS-2026-12-15.md`](../../CURRENT-STATUS-2026-12-15.md). The scope of this banner is current-status claims only; the text below is unchanged and stays the record of what was written at the time.

**Capability:** #12 — Video understanding, **deterministic sub-claim only**
(doctrine §6: #12A deterministic frame/motion processing vs. #12B
semantic/learned understanding — separate contracts, never conflated)
**Contract ID:** `C12A-VIDEO-1.0`
**Status:** DRAFT CONTRACT — not yet evaluated, not yet certified.
**Author/session:** Claude, 2026-08-22 (Wave 3, second and final contract —
completes Gate 1's originally-scoped 8/8).

---

## 0. What this contract is actually certifying

**`capabilities.video_understanding.analyze_video()`** — real, multi-frame
temporal analysis via OpenCV: per-frame grayscale differencing against the
previous frame, thresholded into a motion mask, centroid of that mask
tracked per frame, and net horizontal travel computed as the difference
between the first and last detected centroid's x-coordinate. Genuine
frame-by-frame algorithmic work over a real, independently re-decoded
`.mp4` file (`synthesize_test_video()` writes it; `analyze_video()` reopens
it cold via `cv2.VideoCapture`, not the in-memory writer object). **Not
learned, not semantic.** `C12B` has zero implementation, same as `C11B`,
and is not scored here.

**Not wired into `LocalDispatcher`/`MissionRunner` anywhere** — same
structural gap as `C6`/`C9`/`C4`/`C11A`.

**Precise contract name:** *deterministic frame-differencing motion-centroid
tracking, sign-correct for one synthesized moving object, exercised only
against self-synthesized single-object fixtures.*

## 1. Dimension-by-dimension evaluation

| # | Dimension | Requirement | Evidence | Level | Citation | Gap |
|---|---|---|---|---|---|---|
| 1 | Contract | Precise, bounded scope | This document | — | this file | First written this session |
| 2 | Real execution | Real multi-frame video synthesis + real decode + real analysis | `test_synthesize_produces_real_decodable_video`, `test_analysis_uses_multiple_frames_not_a_single_one` (explicitly proves this is not a single-frame reduction, per the campaign directive's specific instruction for this capability) | E3 | `test_video_understanding.py:6,13` | Real for synthetic single-object input only — see §2 |
| 3 | Negative testing | Correct behavior on absence-of-motion | `test_static_video_produces_zero_motion_not_hallucinated_travel` — a real, deliberate test that a motionless video reports zero travel, not a false-positive drift | E3 | `test_video_understanding.py:42` | Solid — this is exactly the "silent wrong answer" failure class other capabilities' worst bugs fell into, and here it is positively demonstrated absent |
| 4 | Adversarial testing | Independent reviewer probed sign-correctness | Fable's static/reversed-direction probes (originally one-time observations) landed as permanent regression coverage this session's predecessor: `test_detects_real_left_to_right_motion`, `test_reversed_direction_video_produces_negative_net_travel` — both directions independently exercised via the `direction` parameter added specifically for this adversarial regression | E4 | `test_video_understanding.py:21,50`; `video_understanding.py:42-68` (`direction` param) | Genuinely strong — sign-correctness is not assumed, it is measured in both directions |
| 5 | Failure handling | Defined behavior for malformed/corrupt video | **F-C12-1 CLOSED this session:** a new `VideoUnderstandingError` type now wraps both the writer-open and capture-open failure paths (previously raw `RuntimeError`, no dedicated exception class at all); a negative test covers a corrupt/non-video file | E2 | `video_understanding.py` (`VideoUnderstandingError`); `test_video_understanding.py` (`test_analyze_video_rejects_corrupt_file`) | Closed. |
| 6 | Recovery | — | N/A — stateless single-call analysis | E2 | — | Not a defect |
| 7 | Replay/duplicate semantics | — | Pure function of file content; deterministic given the same video bytes | E2 (by code inspection) | `video_understanding.py:81-119` | Not independently fuzz-tested for determinism |
| 8 | State | — | None owned | E3 | — | — |
| 9 | Authorization | — | **RESOLVED, 2026-08-23 (TRUTH-FIRST CERTIFICATION CAMPAIGN): `analyze_video` wired into `LocalDispatcher` at `risk_tier: 1`** (read-only, no filesystem mutation, `_confine()`-bounded, closing the same local-file-disclosure vector class as C11A) | E3 | `local_dispatcher.py` `analyze_video` block; `test_analyze_video_analyzes_real_synthesized_video`, `test_analyze_video_refuses_path_outside_workdir` | — |
| 10 | Audit | — | **RESOLVED: real INTENT/AUTHORIZATION/OUTCOME rows confirmed via direct `audit_log` query** | E3 | `test_describe_image_and_analyze_video_steps_produce_real_audit_rows` | — |
| 11 | Observability | Can actual behavior be established after the fact | `VideoAnalysis` (frame_count, fps, width, height, per-frame centroids, net travel) is complete and real, computed from the real decoded frames | E3 | `video_understanding.py:71-119` | — |
| 12 | Resource/boundary | Limits on video length/resolution/frame count | **F-C12-2 CLOSED this session:** `analyze_video()` now takes a `max_frames` parameter (default 10,000), checked each loop iteration, raising before an oversized video is processed further | E2 | `video_understanding.py` (`max_frames`); `test_video_understanding.py` (2 new tests) | Closed. No resolution cap exists independently (frame count is the bounded axis, not per-frame pixel count) — narrower remaining gap, not previously distinguished |
| 13 | Independent verification | External check beyond self-report | The `direction` parameter's own construction (Fable-originated) makes the ground truth independently known at test-write time, similar to `C11A`'s shape-classification test — self-referential in the same way, not independent of the codebase | E2 | `test_video_understanding.py:21,42,50` | Same caveat as `C11A` dimension 13 |
| 14 | Mutation testing | Removing a protection breaks the tests meant to catch it | **Formally performed this session, both protections.** (1) `max_frames` check (F-C12-2) mutated to a no-op — `test_analyze_video_rejects_frame_count_exceeding_max_frames` correctly failed, the within-bound test correctly unaffected. (2) The `isOpened()` guard (F-C12-1) mutated to a no-op — `test_analyze_video_rejects_corrupt_file` correctly failed, and **not** with a crash: `cv2.VideoCapture.read()` on an unopened capture returns `(False, None)` gracefully, so without the guard `analyze_video()` would silently return a `VideoAnalysis` with `frame_count=0` instead of erroring — a silent-wrong-success pattern, not a raw-exception leak, confirming the guard's real value | E4 | `test_video_understanding.py` (3 tests total) | Reverted; full `test_video_understanding.py` re-run clean (9 passed) after each |
| 15 | Evidence provenance | — | §3 below | E2 | this file | — |
| 16 | Certification freshness | — | Module untracked, unmodified this session | E2 | `git status` | — |

## 2. The single-object / synthetic-corpus boundary (carried forward, restated)

Already documented (Council): `analyze_video()` has only ever run against
files `synthesize_test_video()` itself produced — one high-contrast blob,
uniform dark field, no camera motion, no compression noise, no occlusion.
Real video violates every one of those assumptions. Separately and more
specifically: `net_horizontal_travel_px` is derived from the
**frame-difference mask's centroid**, which for one moving object contains
both the vacated and newly-occupied region (correctly averaging to a
midpoint that tracks the object for a single-object scene) — but for a
scene with **two objects moving in opposite directions**, this same
mechanism would average their motion to approximately zero net travel,
silently reporting "no net motion" for a scene full of real motion. This is
a mathematically inherent property of the centroid-of-difference-mask
method, not a bug to fix within this contract's scope — restated here
because it directly bounds this contract's dimension-2/3 evidence.

## 3. Evidence provenance

- **Contract ID/version:** `C12A-VIDEO-1.0` (first version)
- **Code revision:** `HEAD=cb6261d`, module untracked/unmodified this session
- **Environment:** Windows dev host, this session; 6 hermetic tests, all
  passing as of this session's 497-passed run
- **Timestamp:** 2026-08-22

## 4. Findings

- **F-C12-1 — FIXED this session.** No module-specific exception type
  existed at all; no test covered a corrupt/truncated/non-video file.
  Closed: added `VideoUnderstandingError`, wrapped both failure paths,
  added a negative test.
- **F-C12-2 — FIXED this session.** No frame-count cap existed. Closed:
  added `max_frames` (default 10,000), raises `VideoUnderstandingError`
  once exceeded, mid-analysis.
- **F-C12-3 (restated, not new): the single-object-only centroid method
  (§2)** is the largest gap between this contract's real evidence and any
  claim of general "video motion understanding."

## 5. Proposed classification (PROPOSAL ONLY)

- **Deterministic single-object motion-centroid tracking on synthetic
  input (C12A, as actually implemented):** evidence now supports
  approximately **E3–E4** — the strongest adversarial sign-correctness
  evidence of the two Wave 3 contracts, F-C12-1/F-C12-2 both closed, now
  gate-sequence-wired with real Authorization/Audit evidence. §2's
  single-object boundary (F-C12-3) remains a real, mathematically-inherent,
  HONESTLY-DISCLOSED scope limit — it does not by itself block
  certification.
- **Semantic/learned understanding (C12B):** no evidence; BLOCKED by the
  absence of any vision-model backend, correctly not scored.
- **Recommended terminal disposition today:** candidate for GREEN for
  C12A (structural gap resolved) — evaluation determination, not made here
  (doctrine §1); **BLOCKED** for C12B, unchanged.
- **Integration/autonomy status:** now integrates the same way C2/C3/C5/C6/
  C9/C11A do — real dispatch through the actual gate sequence,
  hermetically demonstrated.

## 6. Gate 1 contract-writing status: 8/8 written

`C2`, `C3`, `C5`, `C6`, `C9`, `C4`, `C11A`, `C12A` — every capability from
the original 2026-08-22 completion-campaign target list now has a formally
written contract scored against the 16-dimension model. **None reach
GREEN.** Terminal-disposition proposals, consolidated:

| Contract | Proposed disposition |
|---|---|
| C2-CODEEXEC-1.0 | Not GREEN — blocked on F-C2-3 (HUMAN_DECISION_REQUIRED) |
| C3-PROJECTEXEC-1.0 | Not GREEN — inherits F-C2-3 |
| C5-FS-1.0 | Not GREEN — closest to defensible GREEN, no blocking human decision |
| C6-RESEARCH-1.0 | Not GREEN — zero gate-sequence integration (F-C6-1), SSRF gap (F-C6-2) |
| C9-SCHEDULING-1.0 | BLOCKED (firing, external dependency) — wrapper itself not GREEN |
| C4-MESSAGING-1.0 | BLOCKED (no account + no display + no send/receive implementation) |
| C11A-IMAGE-1.0 | Not GREEN — synthetic-only boundary (F-C11-3); C11B BLOCKED (no backend) |
| C12A-VIDEO-1.0 | Not GREEN — single-object boundary (F-C12-3); C12B BLOCKED (no backend) |

**0/8 GREEN, 6/8 "not GREEN" (real evidence, real open gaps), 2/8
predominantly BLOCKED (#9's firing sub-claim, #4 overall) — consistent
with, not a departure from, `SESSION_HANDOFF_2026-08-22.md` §5/§6's own
honest ceiling assessment. This formal contract-writing pass did not change
any capability's classification; it made the classification's basis
explicit, dimension by dimension, for the first time.**

## 7. Next steps (not authorized by this document)

Gate 1's contract-writing is complete. Per campaign order (doctrine §21),
the next gate is deterministic capability composition — but that requires
capabilities to be certified/dispositioned first, which none are (0/8
GREEN). The one HUMAN_DECISION_REQUIRED item (F-C2-3) and the lower-priority
flagged questions (F-C5-2, F-C6-1, F-C9-1, F-C11-1/2, F-C12-1/2, F-C4-1/2)
are all recorded in `CAMPAIGN_STATE_2026-08-22.md`, updated alongside this
contract.
