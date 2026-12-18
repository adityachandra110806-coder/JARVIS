import pytest

from capabilities.image_understanding import (
    ImageUnderstandingError,
    synthesize_test_image, find_regions, dominant_colors, describe_image,
)
# AUD-1211-023: Pillow is optional; skip (with a reason) on a host without it.
pytest.importorskip("PIL", reason="requires Pillow (optional; capabilities/requirements.txt)")
from PIL import Image, ImageDraw  # noqa: E402


def test_synthesize_produces_real_decodable_png(tmp_path):
    path = str(tmp_path / "test.png")
    synthesize_test_image(path)
    img = Image.open(path)
    assert img.format == "PNG"
    assert img.size == (300, 200)


def test_finds_three_distinct_regions(tmp_path):
    path = str(tmp_path / "test.png")
    synthesize_test_image(path)
    img = Image.open(path)
    regions = find_regions(img)
    assert len(regions) == 3
    colors = {r.color for r in regions}
    assert (220, 30, 30) in colors  # red circle
    assert (30, 30, 220) in colors  # blue square
    assert (30, 160, 30) in colors  # green triangle


def test_shape_classification_matches_ground_truth(tmp_path):
    path = str(tmp_path / "test.png")
    synthesize_test_image(path)
    img = Image.open(path)
    regions = {r.color: r for r in find_regions(img)}
    assert regions[(30, 30, 220)].shape_guess == "square/rectangle"
    assert regions[(220, 30, 30)].shape_guess == "circle/ellipse"
    assert regions[(30, 160, 30)].shape_guess == "triangle-like"


def test_dominant_colors_includes_background(tmp_path):
    path = str(tmp_path / "test.png")
    synthesize_test_image(path)
    img = Image.open(path)
    top = dominant_colors(img, n=1)
    assert top[0][0] == (255, 255, 255)  # white background dominates by area


def test_dominant_colors_rejects_oversized_image_before_conversion():
    class OversizedImage:
        size = (10_001, 5_000)

        def convert(self, mode):
            pytest.fail("oversized image reached RGB conversion")

    with pytest.raises(ImageUnderstandingError, match="exceeds max_pixels=50000000"):
        dominant_colors(OversizedImage())


def test_dominant_colors_preserves_counts_and_first_seen_order_for_ties():
    with Image.new("L", (5, 1)) as img:
        img.putdata([200, 100, 0, 100, 100])
        assert dominant_colors(img) == [
            ((100, 100, 100), 3),
            ((200, 200, 200), 1),
            ((0, 0, 0), 1),
        ]


def test_describe_image_end_to_end(tmp_path):
    path = str(tmp_path / "test.png")
    synthesize_test_image(path)
    desc = describe_image(path)
    assert "3 non-background region(s)" in desc
    assert "square/rectangle" in desc


# ---------------------------------------------------------------------------
# Negative / boundary — real PIL images, real algorithm, not just the one
# fixed synthesized fixture. These probe the actual contract of connected-
# component labeling (connectivity, not color-counting) and its real,
# honest limitations.
# ---------------------------------------------------------------------------

def test_blank_image_finds_no_regions(tmp_path):
    path = str(tmp_path / "blank.png")
    Image.new("RGB", (50, 50), "white").save(path)
    img = Image.open(path)
    assert find_regions(img) == []


def test_region_smaller_than_min_size_is_excluded(tmp_path):
    path = str(tmp_path / "dot.png")
    img = Image.new("RGB", (50, 50), "white")
    draw = ImageDraw.Draw(img)
    draw.point([(5, 5)], fill=(1, 2, 3))  # a single pixel: far below min_size
    img.save(path)
    reopened = Image.open(path)
    assert find_regions(reopened, min_size=30) == []


def test_two_same_color_non_touching_regions_counted_separately(tmp_path):
    path = str(tmp_path / "two_dots.png")
    img = Image.new("RGB", (100, 50), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle([5, 5, 15, 15], fill=(1, 2, 3))
    draw.rectangle([80, 5, 90, 15], fill=(1, 2, 3))  # same color, not adjacent
    img.save(path)
    reopened = Image.open(path)
    regions = find_regions(reopened, min_size=1)
    # Real connected-component behavior: two disjoint same-color blobs are
    # two regions, not one — this is what distinguishes flood-fill labeling
    # from naive color counting.
    assert len(regions) == 2


def test_two_same_color_touching_regions_merge_into_one(tmp_path):
    # Honest, documented limitation of pure 4-connected same-color flood
    # fill: two adjacent same-color shapes are indistinguishable from one
    # larger shape. Asserted explicitly so this limitation is a known,
    # tested contract rather than a silent surprise.
    path = str(tmp_path / "touching.png")
    img = Image.new("RGB", (100, 50), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle([5, 5, 20, 20], fill=(1, 2, 3))
    draw.rectangle([21, 5, 36, 20], fill=(1, 2, 3))  # touches the first, same color
    img.save(path)
    reopened = Image.open(path)
    regions = find_regions(reopened, min_size=1)
    assert len(regions) == 1


def test_custom_background_color_is_respected(tmp_path):
    path = str(tmp_path / "black_bg.png")
    img = Image.new("RGB", (50, 50), "black")
    draw = ImageDraw.Draw(img)
    draw.rectangle([10, 10, 30, 30], fill=(255, 255, 255))  # white square on black bg
    img.save(path)
    reopened = Image.open(path)
    # With white treated as background (default), the white square is
    # excluded and black is foreground.
    regions_white_bg = find_regions(reopened, background=(255, 255, 255))
    assert len(regions_white_bg) == 1
    assert regions_white_bg[0].color == (0, 0, 0)
    # With black treated as background, the white square is foreground.
    reopened2 = Image.open(path)
    regions_black_bg = find_regions(reopened2, background=(0, 0, 0))
    assert len(regions_black_bg) == 1
    assert regions_black_bg[0].color == (255, 255, 255)


def test_dominant_colors_n_larger_than_actual_distinct_colors(tmp_path):
    path = str(tmp_path / "two_color.png")
    Image.new("RGB", (10, 10), "white").save(path)
    img = Image.open(path)
    # A single-color image has exactly one distinct color; requesting more
    # than exist must not raise or fabricate entries.
    top = dominant_colors(img, n=5)
    assert len(top) == 1
    assert top[0][0] == (255, 255, 255)
    assert top[0][1] == 100  # 10x10 all one color


def test_describe_image_with_zero_regions(tmp_path):
    path = str(tmp_path / "blank.png")
    Image.new("RGB", (50, 50), "white").save(path)
    desc = describe_image(path)
    assert "0 non-background region(s)" in desc


def test_overlapping_regions_of_different_colors_corrupt_shape_classification(tmp_path):
    # Landed from FABLE_ADVERSARIAL_REPORT_2026-08-21.md (#11 section, item
    # 7): a real, previously-undiscovered limitation found by adversarial
    # testing, never before captured as a permanent regression test. A
    # rectangle partially overlapped (occluded) by a different-colored
    # shape drawn on top has its filled-pixel/bbox-area ratio corrupted by
    # the notch the occlusion carves out — fill_ratio no longer reflects
    # "how rectangular is this region" once part of it is missing, so the
    # classifier misreads the notched remainder as a non-rectangle. This is
    # an honest, tested limitation of a fill-ratio heuristic under
    # occlusion, not a hidden defect — a real fix would require an
    # occlusion-robust shape descriptor, which is out of scope for this
    # deterministic-fallback MMI.
    path = str(tmp_path / "overlap.png")
    img = Image.new("RGB", (100, 100), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle([10, 10, 60, 60], fill=(30, 30, 220))  # blue rectangle, drawn first
    draw.polygon(
        [(30, 10), (60, 10), (60, 40)], fill=(30, 160, 30)
    )  # green triangle overlapping the rectangle's top-right corner, drawn on top
    img.save(path)
    reopened = Image.open(path)
    regions = [r for r in find_regions(reopened, min_size=1)]
    blue = next(r for r in regions if r.color == (30, 30, 220))
    # The occlusion does not disconnect the region (bbox is still the full
    # original rectangle, confirmed real by direct probe), but the notch it
    # carves out pulls the measured fill_ratio down enough to cross the
    # square/rectangle classification threshold — a real, reproducible
    # misclassification of a shape that is genuinely still a rectangle.
    assert blue.bbox == (10, 10, 60, 60)
    assert blue.fill_ratio < 0.90
    assert blue.shape_guess != "square/rectangle"


# ---------------------------------------------------------------------------
# C11A-IMAGE-1.0 contract review, F-C11-1: this module had no dedicated
# exception type at all and no negative test for a corrupt/non-image file.
# ---------------------------------------------------------------------------


def test_describe_image_rejects_corrupt_file(tmp_path):
    path = tmp_path / "not_an_image.png"
    path.write_bytes(b"this is not real image data")
    with pytest.raises(ImageUnderstandingError):
        describe_image(str(path))


def test_describe_image_rejects_non_str_path():
    # Found while extending this campaign's mutation-testing coverage: a
    # non-str path let a raw AttributeError leak from PIL's own
    # file-vs-file-like detection instead of ImageUnderstandingError.
    with pytest.raises(ImageUnderstandingError):
        describe_image(None)


# ---------------------------------------------------------------------------
# C11A-IMAGE-1.0 contract review, F-C11-2: find_regions() had no size guard
# at all — an arbitrarily large image would be flood-filled in full.
# ---------------------------------------------------------------------------


def test_find_regions_rejects_image_exceeding_max_pixels(tmp_path):
    img = Image.new("RGB", (10, 10), "white")
    with pytest.raises(ImageUnderstandingError):
        find_regions(img, max_pixels=50)  # 10x10=100 > 50


def test_find_regions_within_max_pixels_still_succeeds(tmp_path):
    img = Image.new("RGB", (10, 10), "white")
    regions = find_regions(img, max_pixels=1000)  # 10x10=100 <= 1000
    assert regions == []
