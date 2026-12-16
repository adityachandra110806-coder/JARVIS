"""Vision: Claude vision API (anthropic, lazy) + webcam capture (opencv, lazy)."""
from __future__ import annotations

import base64
import mimetypes
import os
import stat
from typing import Any, Callable, List, Optional

from ._common import fail, ok, safe, tool
from jarvis_platform.tools._common import contained, workspace
from jarvis_platform.infra.secrets import get_secret

DEFAULT_MODEL = "claude-sonnet-5-5"
MAX_FRAMES = 8
# JV-SEC-1057: untrusted workspace media is size-capped BEFORE it is read or decoded in the daemon.
MAX_IMAGE_BYTES = 20 * 1024 * 1024       # 20 MiB
MAX_VIDEO_BYTES = 200 * 1024 * 1024      # 200 MiB
VIDEO_SUFFIXES = (".mp4", ".m4v", ".mov", ".avi", ".mkv", ".webm", ".mpg", ".mpeg")


def media_type(path: str) -> str:
    mt = mimetypes.guess_type(path)[0] or "image/jpeg"
    if mt not in ("image/jpeg", "image/png", "image/gif", "image/webp"):
        raise ValueError("unsupported image type")
    return mt


def check_media_file(path: str, limit: int, what: str) -> int:
    """JV-SEC-1057: the size of `path`, after checking (os.stat only: nothing is opened, read or
    decoded) that it is a regular file of at most `limit` bytes. ValueError otherwise."""
    st = os.stat(path)
    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"{what} is not a regular file: refused")
    if st.st_size > limit:
        raise ValueError(f"{what} too large: {st.st_size} bytes (limit {limit} bytes): refused")
    return st.st_size


def read_bounded(path: str, limit: int, what: str = "image") -> bytes:
    """Read at most `limit` bytes; a file that holds more (it grew after the size check) is
    refused, never truncated and sent."""
    with open(path, "rb") as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{what} too large: more than {limit} bytes: refused")
    return data


def video_type(path: str) -> str:
    """The lower-case suffix of an accepted video file name; ValueError for anything else."""
    suffix = os.path.splitext(path)[1].lower()
    if suffix not in VIDEO_SUFFIXES:
        raise ValueError("unsupported video type")
    return suffix


def image_block(data: bytes, mt: str) -> dict:
    return {"type": "image", "source": {"type": "base64", "media_type": mt,
                                        "data": base64.b64encode(data).decode()}}


def sample_indices(total: int, n: int) -> List[int]:
    n = max(1, min(n, MAX_FRAMES, total)) if total > 0 else 0
    if n == 0:
        return []
    if n == 1:
        return [0]
    return sorted({round(i * (total - 1) / (n - 1)) for i in range(n)})


def _default_client():
    import anthropic  # lazy
    key = get_secret("anthropic_api_key") or os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError("no Anthropic API key available")
    # JV-PERF-608: no implicit SDK retries on the metered path (each attempt is checked and
    # metered once by the caller's meter; this tool makes one attempt)
    return anthropic.Anthropic(api_key=key, max_retries=0)


def _budget_meter():
    try:
        from jarvis_platform.budget.usage import active_meter
    except ImportError:
        return None
    return active_meter()


class Vision:
    def __init__(self, client: Any = None, model: str = DEFAULT_MODEL,
                 camera_factory: Optional[Callable[[int], Any]] = None) -> None:
        self._client, self.model, self._cam = client, model, camera_factory

    def _c(self):
        if self._client is None:
            self._client = _default_client()
        return self._client

    def ask(self, images: List[dict], question: str) -> str:
        # WP-06: this is a paid Claude call made by a tool, not by the planner provider. It is
        # budget-checked BEFORE it is made (BudgetExceeded = the call is not made) and its usage is
        # recorded, through the running daemon's meter. Outside a mission it is recorded as
        # "unattributed"; with no daemon meter (unit tests, standalone use) it is not metered.
        meter = _budget_meter()
        task = meter.before() if meter is not None else None
        msg = self._c().messages.create(model=self.model, max_tokens=1024, messages=[
            {"role": "user", "content": images + [{"type": "text", "text": question}]}])
        if meter is not None:
            from jarvis_platform.planner.providers import usage_counts
            meter.record(task, "claude", self.model, usage_counts(getattr(msg, "usage", None)))
        return "".join(getattr(b, "text", "") for b in msg.content)

    def describe_image(self, path: str, question: str = "Describe this image.") -> str:
        # JV-SEC-1057: type, then size (stat), then a bounded read; all before any provider work
        mt = media_type(path)
        check_media_file(path, MAX_IMAGE_BYTES, "image")
        return self.ask([image_block(read_bounded(path, MAX_IMAGE_BYTES, "image"), mt)], question)

    def video_frames(self, path: str, n: int = 4) -> List[bytes]:
        # JV-SEC-1057: type and size are checked before OpenCV is imported or opens the file
        video_type(path)
        check_media_file(path, MAX_VIDEO_BYTES, "video")
        import cv2  # lazy
        cap = cv2.VideoCapture(path)
        try:
            total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            frames = []
            for i in sample_indices(total, n):
                cap.set(cv2.CAP_PROP_POS_FRAMES, i)
                good, fr = cap.read()
                if good:
                    frames.append(cv2.imencode(".jpg", fr)[1].tobytes())
            return frames
        finally:
            cap.release()

    def describe_video(self, path: str, question: str = "Describe what happens.", n: int = 4,
                       frames: Optional[List[bytes]] = None) -> str:
        frames = frames if frames is not None else self.video_frames(path, n)
        if not frames:
            raise RuntimeError("no frames extracted")
        return self.ask([image_block(f, "image/jpeg") for f in frames], question)

    def capture_webcam(self, index: int = 0) -> bytes:
        if self._cam is not None:
            return self._cam(index)
        import cv2  # lazy
        cap = cv2.VideoCapture(index)
        try:
            good, fr = cap.read()
            if not good:
                raise RuntimeError("webcam capture failed")
            return cv2.imencode(".jpg", fr)[1].tobytes()
        finally:
            cap.release()

    def look(self, question: str = "What do you see?", index: int = 0) -> str:
        return self.ask([image_block(self.capture_webcam(index), "image/jpeg")], question)


_V: Optional[Vision] = None


def configure(v: Optional[Vision]) -> None:
    global _V
    _V = v


def _vis() -> Vision:
    return _V or Vision()


def _media_path(p: dict) -> str:
    """The step's `path` must resolve inside the ONE configured workspace root (owner decision
    2026-12-09): no reading arbitrary files and sending them to a remote vision API."""
    return contained(workspace(p), str(p.get("path", "")), "path")


@safe
def _img(p: dict) -> dict:
    return ok(text=_vis().describe_image(_media_path(p), str(p.get("question", "Describe this image."))))


@safe
def _vid(p: dict) -> dict:
    return ok(text=_vis().describe_video(_media_path(p), str(p.get("question", "Describe what happens.")),
                                         int(p.get("frames", 4))))


@safe
def _look(p: dict) -> dict:
    return ok(text=_vis().look(str(p.get("question", "What do you see?")), int(p.get("camera", 0))))


TOOLS = [
    # JV-SEC-505: tier 1, not 0. The file stays workspace-contained, but its content leaves the
    # machine for a remote API; both descriptions say so.
    tool("vision.describe_image", 1, ["vision", "fs.read"], _img,
         "Describe a workspace image file: the image content is sent to the remote vision API "
         f"(tier 1; at most {MAX_IMAGE_BYTES // (1024 * 1024)} MiB)."),
    tool("vision.describe_video", 1, ["vision", "fs.read"], _vid,
         "Describe a workspace video file: sampled frames are sent to the remote vision API "
         f"(tier 1; at most {MAX_VIDEO_BYTES // (1024 * 1024)} MiB)."),
    # tier 3 (audit 2026-12-10): a live camera frame leaves the machine for a remote API, so a human
    # approves each capture.
    tool("vision.look", 3, ["vision", "camera"], _look,
         "Capture a webcam frame and send it to the remote vision API (tier 3, needs approval)."),
]
