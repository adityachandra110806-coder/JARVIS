"""DEPRECATED (owner decision 8, Aditya 2026-12-10): use jarvis_platform.tools.batch2.vision instead.

This old capabilities/ module is kept only for reference and its existing tests;
production code (jarvis_platform) must not import it. Importing it emits a
DeprecationWarning. Deletion is a separate, later owner decision.

Video understanding — Capability #12 MMI.

Honest scope, same as image understanding: no vision-model backend or API
key is available in this environment. This is real, deterministic,
MULTI-FRAME temporal analysis via OpenCV (installed this campaign;
opencv-python-headless bundles its own decoders on Windows, so no separate
ffmpeg binary install was needed) — deliberately not reduced to a single
extracted frame, per the campaign directive's explicit instruction for this
capability.

`synthesize_test_video()` writes a real, independently-decodable .mp4 with
a shape that moves across frames. `analyze_video()` then reopens it as a
cold file (real decode, not the in-memory writer object) and computes a
genuine temporal signal: per-frame dominant motion-blob centroid via
frame-differencing, so the trajectory is measured, not asserted.

Additional honest scope note (independent Council architectural review,
COUNCIL_REVIEW_2026-08-22.md): `analyze_video()` has only ever been run
against files `synthesize_test_video()` itself produced — a single
high-contrast blob on a uniform dark field, no camera motion, no
compression noise, no occlusion, one moving object. Real video violates
every one of those assumptions. Also: `net_horizontal_travel_px` is
derived from the centroid of the frame-difference MASK, which for a moving
object contains both the vacated and the newly-occupied region (the
midpoint of the two, not the object's own centroid). It moves
monotonically for this single-object fixture, so the sign is correct here,
but with two objects moving in opposite directions this method would
report their average — approximately zero net travel for a scene full of
real motion. Honest for what it measures; "measures motion in video" is a
broader claim than this implementation supports.
"""

from __future__ import annotations

import warnings as _warnings

_warnings.warn(
    "capabilities.video_understanding is DEPRECATED (owner decision 8, 2026-12-10); "
    "use jarvis_platform.tools.batch2.vision instead",
    DeprecationWarning, stacklevel=2)

from dataclasses import dataclass
from typing import List, Tuple

class VideoUnderstandingError(RuntimeError):
    """Landed from C12A-VIDEO-1.0 contract review (F-C12-1): this module
    had no dedicated exception type at all, unlike every other capability
    module in this campaign, and no negative test for a corrupt/non-video
    file."""


def _cv():
    """AUD-1211-023: opencv/numpy are OPTIONAL dependencies, imported lazily
    so that importing this module (and capabilities.local_dispatcher, which
    imports it) works on a host without them. A missing dependency is
    reported as this module's own typed error at call time (the action
    fails; nothing is simulated)."""
    try:
        import cv2
        import numpy as np
    except ImportError as exc:
        raise VideoUnderstandingError(
            f"opencv/numpy is not installed; video understanding is unavailable: {exc}"
        ) from exc
    return cv2, np


def synthesize_test_video(path: str, n_frames: int = 30, size=(160, 120), direction: str = "right") -> None:
    """`direction`: "right" (default, left-to-right motion), "left"
    (right-to-left motion — for adversarial sign-correctness testing), or
    "static" (circle does not move at all — for adversarial
    absence-of-motion testing). Both non-default modes exist so
    `analyze_video()`'s direction-sensitivity can be regression-tested
    without relying on a single always-rightward fixture."""
    if direction not in ("right", "left", "static"):
        raise ValueError(f"unknown direction: {direction!r}")
    w, h = size
    cv2, np = _cv()
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(path, fourcc, 15.0, (w, h))
    if not writer.isOpened():
        raise VideoUnderstandingError(f"cv2.VideoWriter failed to open for writing: {path}")
    for i in range(n_frames):
        frame = np.full((h, w, 3), 20, dtype=np.uint8)
        if direction == "static":
            cx = w // 2
        else:
            t = i / max(n_frames - 1, 1)
            if direction == "left":
                t = 1.0 - t
            cx = int(10 + (w - 40) * t)
        cy = h // 2
        cv2.circle(frame, (cx, cy), 12, (30, 30, 220), -1)
        writer.write(frame)
    writer.release()


@dataclass
class VideoAnalysis:
    frame_count: int
    fps: float
    width: int
    height: int
    centroids: List[Tuple[int, int, int]]  # (frame_index, x, y) for frames with detected motion
    net_horizontal_travel_px: int


_DEFAULT_MAX_FRAMES = 10_000


def analyze_video(
    path: str, diff_threshold: int = 25, max_frames: int = _DEFAULT_MAX_FRAMES
) -> VideoAnalysis:
    """Landed from C12A-VIDEO-1.0 contract review (F-C12-2): every frame was
    read with no cap at all — an arbitrarily long/high-resolution video
    would be processed in full, unbounded time/memory."""
    cv2, np = _cv()
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise VideoUnderstandingError(f"cv2.VideoCapture failed to open: {path}")

    fps = cap.get(cv2.CAP_PROP_FPS)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    prev_gray = None
    centroids: List[Tuple[int, int, int]] = []
    frame_index = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if frame_index >= max_frames:
            cap.release()
            raise VideoUnderstandingError(
                f"video exceeded max_frames={max_frames} — aborting analysis"
            )
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        if prev_gray is not None:
            diff = cv2.absdiff(gray, prev_gray)
            _, mask = cv2.threshold(diff, diff_threshold, 255, cv2.THRESH_BINARY)
            ys, xs = np.nonzero(mask)
            if len(xs) > 0:
                centroids.append((frame_index, int(xs.mean()), int(ys.mean())))
        prev_gray = gray
        frame_index += 1
    cap.release()

    net_travel = 0
    if len(centroids) >= 2:
        net_travel = centroids[-1][1] - centroids[0][1]

    return VideoAnalysis(
        frame_count=frame_index,
        fps=fps,
        width=width,
        height=height,
        centroids=centroids,
        net_horizontal_travel_px=net_travel,
    )
