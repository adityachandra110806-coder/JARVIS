"""DEPRECATED (owner decision 8, Aditya 2026-12-10): use jarvis_platform.tools.batch2.vision instead.

This old capabilities/ module is kept only for reference and its existing tests;
production code (jarvis_platform) must not import it. Importing it emits a
DeprecationWarning. Deletion is a separate, later owner decision.

Image understanding — Capability #11 MMI.

Honest scope: this repo has no local vision-model weights, no API key for
a hosted vision backend, and no camera. Rather than fabricate "AI image
understanding" with either, this is real, deterministic computer-vision
analysis using Pillow (installed this campaign, the one legitimate new
dependency this capability needed): dominant-color extraction, and
connected-component shape classification (circle/square/triangle-ish) by
comparing each region's filled-pixel ratio against its bounding box —
genuine per-pixel algorithmic work, not a stub, but geometric/deterministic,
not learned semantic understanding. Classified honestly as PARTIAL for
that reason, not VERIFIED.

Images are synthesized locally with real PIL drawing (no photo library is
available in this environment) so the ingestion + analysis pipeline can be
exercised against real, independently-decodable PNG bytes rather than a
fabricated in-memory array.

Additional honest scope note (independent Council architectural review,
COUNCIL_REVIEW_2026-08-22.md): `find_regions()` uses EXACT RGB equality for
both background detection and flood-fill membership. This only works
because `synthesize_test_image()` draws un-antialiased solid-color shapes
on a pure-white field. This analyzer has never been run on a real
photograph, a JPEG, or any antialiased render — on any of those, every
shape edge is a gradient, no two adjacent pixels share an exact value, and
the algorithm degenerates silently to "0 regions detected." The evidence
for this module covers deterministic-vs-learned honestly; it does not
cover synthetic-vs-real-world input at all, and should not be read as
implying it does.
"""

from __future__ import annotations

import warnings as _warnings

_warnings.warn(
    "capabilities.image_understanding is DEPRECATED (owner decision 8, 2026-12-10); "
    "use jarvis_platform.tools.batch2.vision instead",
    DeprecationWarning, stacklevel=2)

from collections import Counter, deque
from dataclasses import dataclass
from typing import List, Tuple

class ImageUnderstandingError(RuntimeError):
    """Landed from C11A-IMAGE-1.0 contract review (F-C11-1): this module
    had no dedicated exception type at all and no negative test for a
    corrupt/non-image file (a raw PIL.UnidentifiedImageError would leak,
    inconsistent with every other capability module in this campaign)."""


def _pil():
    """AUD-1211-023: Pillow is an OPTIONAL dependency, imported lazily so
    that importing this module (and capabilities.local_dispatcher, which
    imports it) works on a host without Pillow. A missing Pillow is
    reported as this module's own typed error at call time (the action
    fails; nothing is simulated)."""
    try:
        from PIL import Image, ImageDraw, UnidentifiedImageError
    except ImportError as exc:
        raise ImageUnderstandingError(
            f"Pillow is not installed; image understanding is unavailable: {exc}"
        ) from exc
    return Image, ImageDraw, UnidentifiedImageError


def synthesize_test_image(path: str) -> None:
    """A real PNG: white background, one red circle, one blue square, one
    green triangle, at distinct, non-overlapping positions."""
    Image, ImageDraw, _ = _pil()
    img = Image.new("RGB", (300, 200), "white")
    draw = ImageDraw.Draw(img)
    draw.ellipse([20, 20, 90, 90], fill=(220, 30, 30))
    draw.rectangle([120, 20, 190, 90], fill=(30, 30, 220))
    draw.polygon([(240, 90), (210, 20), (270, 20)], fill=(30, 160, 30))
    img.save(path, format="PNG")


@dataclass
class Region:
    color: Tuple[int, int, int]
    pixel_count: int
    bbox: Tuple[int, int, int, int]  # x0, y0, x1, y1 inclusive
    fill_ratio: float
    shape_guess: str


def _classify_shape(fill_ratio: float) -> str:
    if fill_ratio >= 0.90:
        return "square/rectangle"
    if 0.65 <= fill_ratio < 0.90:
        return "circle/ellipse"
    return "triangle-like"


_DEFAULT_MAX_PIXELS = 50_000_000  # 50 megapixels


def dominant_colors(img: Image.Image, n: int = 5) -> List[Tuple[Tuple[int, int, int], int]]:
    # F-129: Check original dimensions before converting or materializing pixels.
    w, h = img.size
    if w * h > _DEFAULT_MAX_PIXELS:
        raise ImageUnderstandingError(
            f"image is {w}x{h} ({w * h} pixels), exceeds max_pixels={_DEFAULT_MAX_PIXELS}"
        )
    rgb = img.convert("RGB")
    counts = Counter(rgb.get_flattened_data())
    return counts.most_common(n)


def find_regions(
    img: Image.Image,
    background=(255, 255, 255),
    min_size: int = 30,
    max_pixels: int = _DEFAULT_MAX_PIXELS,
) -> List[Region]:
    """Flood-fill connected-component labeling over non-background pixels.
    Pure stdlib/Pillow, no numpy/scipy/skimage.

    Landed from C11A-IMAGE-1.0 contract review (F-C11-2): this is O(w*h)
    with no prior size guard — an arbitrarily large image would consume
    proportionally large memory/time with nothing to stop it.
    """
    rgb = img.convert("RGB")
    w, h = rgb.size
    if w * h > max_pixels:
        raise ImageUnderstandingError(
            f"image is {w}x{h} ({w * h} pixels), exceeds max_pixels={max_pixels} "
            f"— refusing to flood-fill"
        )
    pixels = rgb.load()
    visited = [[False] * h for _ in range(w)]
    regions: List[Region] = []

    for sx in range(w):
        for sy in range(h):
            if visited[sx][sy] or pixels[sx, sy] == background:
                continue
            target_color = pixels[sx, sy]
            q = deque([(sx, sy)])
            visited[sx][sy] = True
            pts = []
            while q:
                x, y = q.popleft()
                pts.append((x, y))
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < w and 0 <= ny < h and not visited[nx][ny]:
                        if pixels[nx, ny] == target_color:
                            visited[nx][ny] = True
                            q.append((nx, ny))
            if len(pts) < min_size:
                continue
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            bbox = (min(xs), min(ys), max(xs), max(ys))
            bbox_area = (bbox[2] - bbox[0] + 1) * (bbox[3] - bbox[1] + 1)
            fill_ratio = len(pts) / bbox_area if bbox_area else 0.0
            regions.append(
                Region(
                    color=target_color,
                    pixel_count=len(pts),
                    bbox=bbox,
                    fill_ratio=fill_ratio,
                    shape_guess=_classify_shape(fill_ratio),
                )
            )
    return regions


def describe_image(path: str) -> str:
    if not isinstance(path, str):
        # Landed from a real, directly-reproduced gap found while
        # extending this campaign's mutation-testing coverage: a non-str
        # path (e.g. None) let a raw AttributeError ("'NoneType' object
        # has no attribute 'read'") leak from PIL's own file-vs-file-like
        # object detection, instead of ImageUnderstandingError.
        raise ImageUnderstandingError(f"path must be a str, got {type(path).__name__}")
    Image, _, UnidentifiedImageError = _pil()
    try:
        img = Image.open(path)
        img.load()
    except (UnidentifiedImageError, OSError) as exc:
        raise ImageUnderstandingError(f"cannot open {path!r} as an image: {exc}") from exc
    w, h = img.size
    regions = find_regions(img)
    lines = [f"image {w}x{h}px, {len(regions)} non-background region(s) detected:"]
    for r in sorted(regions, key=lambda r: -r.pixel_count):
        lines.append(
            f"  color={r.color} pixels={r.pixel_count} bbox={r.bbox} "
            f"fill_ratio={r.fill_ratio:.2f} -> guessed shape: {r.shape_guess}"
        )
    return "\n".join(lines)
