import os

import pytest

# AUD-1211-023: opencv/numpy are optional; skip (with a reason) on a host without them.
pytest.importorskip("cv2", reason="requires opencv-python-headless (optional; capabilities/requirements.txt)")
pytest.importorskip("numpy", reason="requires numpy (optional; capabilities/requirements.txt)")

from capabilities.video_understanding import (
    VideoUnderstandingError,
    analyze_video,
    synthesize_test_video,
)


def test_synthesize_produces_real_decodable_video(tmp_path):
    path = str(tmp_path / "test.mp4")
    synthesize_test_video(path, n_frames=20)
    assert os.path.exists(path)
    assert os.path.getsize(path) > 0


def test_analysis_uses_multiple_frames_not_a_single_one(tmp_path):
    path = str(tmp_path / "test.mp4")
    synthesize_test_video(path, n_frames=20)
    result = analyze_video(path)
    assert result.frame_count >= 15  # allow for encoder frame-count slack
    assert len(result.centroids) >= 5, "temporal signal must span multiple frames"


def test_detects_real_left_to_right_motion(tmp_path):
    path = str(tmp_path / "test.mp4")
    synthesize_test_video(path, n_frames=25, size=(200, 120))
    result = analyze_video(path)
    assert result.net_horizontal_travel_px > 50, (
        f"expected clear left-to-right motion, got net travel "
        f"{result.net_horizontal_travel_px}px from centroids {result.centroids}"
    )


# ---------------------------------------------------------------------------
# Adversarial regressions — landed from FABLE_ADVERSARIAL_REPORT_2026-08-21.md
# (#12 section, item 5/6): Fable manually constructed a static (no-motion)
# video and a reversed-direction video during its review and found
# sign-correct real output (0 travel / negative travel respectively) — one
# of the strongest results in that audit. That review was a one-time manual
# probe and was never landed as permanent regression coverage; these two
# tests close that gap so a future change can't silently regress a
# previously Fable-confirmed property.
# ---------------------------------------------------------------------------

def test_static_video_produces_zero_motion_not_hallucinated_travel(tmp_path):
    path = str(tmp_path / "static.mp4")
    synthesize_test_video(path, n_frames=25, size=(200, 120), direction="static")
    result = analyze_video(path)
    assert result.centroids == []
    assert result.net_horizontal_travel_px == 0


def test_reversed_direction_video_produces_negative_net_travel(tmp_path):
    path = str(tmp_path / "reversed.mp4")
    synthesize_test_video(path, n_frames=25, size=(200, 120), direction="left")
    result = analyze_video(path)
    assert result.net_horizontal_travel_px < -50, (
        f"expected clear right-to-left (negative) motion, got net travel "
        f"{result.net_horizontal_travel_px}px from centroids {result.centroids}"
    )


def test_rejects_unknown_direction():
    import pytest
    with pytest.raises(ValueError):
        synthesize_test_video("unused.mp4", direction="sideways")


# ---------------------------------------------------------------------------
# C12A-VIDEO-1.0 contract review, F-C12-1: this module had no dedicated
# exception type at all (raw RuntimeError), unlike every other capability
# module in this campaign, and no negative test for a corrupt/non-video
# file.
# ---------------------------------------------------------------------------


def test_analyze_video_rejects_corrupt_file(tmp_path):
    path = tmp_path / "not_a_video.mp4"
    path.write_bytes(b"this is not real video data")
    with pytest.raises(VideoUnderstandingError):
        analyze_video(str(path))


# ---------------------------------------------------------------------------
# C12A-VIDEO-1.0 contract review, F-C12-2: analyze_video() had no
# frame-count cap at all — an arbitrarily long video would be processed in
# full.
# ---------------------------------------------------------------------------


def test_analyze_video_rejects_frame_count_exceeding_max_frames(tmp_path):
    path = str(tmp_path / "test.mp4")
    synthesize_test_video(path, n_frames=20)
    with pytest.raises(VideoUnderstandingError):
        analyze_video(path, max_frames=5)


def test_analyze_video_within_max_frames_still_succeeds(tmp_path):
    path = str(tmp_path / "test.mp4")
    synthesize_test_video(path, n_frames=20)
    result = analyze_video(path, max_frames=100)
    assert result.frame_count >= 15
