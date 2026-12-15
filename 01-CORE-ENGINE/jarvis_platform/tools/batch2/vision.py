"""Vision: Claude vision API (anthropic, lazy) + webcam capture (opencv, lazy)."""
from __future__ import annotations

import base64
import mimetypes
import os
from typing import Any, Callable, List, Optional

from ._common import fail, ok, safe, tool
from jarvis_platform.tools._common import contained, workspace
from jarvis_platform.infra.secrets import get_secret

DEFAULT_MODEL = "claude-sonnet-5-5"
MAX_FRAMES = 8


def media_type(path: str) -> str:
    mt = mimetypes.guess_type(path)[0] or "image/jpeg"
    if mt not in ("image/jpeg", "image/png", "image/gif", "image/webp"):
        raise ValueError("unsupported image type")
    return mt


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
        with open(path, "rb") as f:
            return self.ask([image_block(f.read(), media_type(path))], question)

    def video_frames(self, path: str, n: int = 4) -> List[bytes]:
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
    tool("vision.describe_image", 0, ["vision", "fs.read"], _img, "Describe an image file via Claude vision."),
    tool("vision.describe_video", 0, ["vision", "fs.read"], _vid, "Sample frames from a video and describe."),
    # tier 3 (audit 2026-12-10): a live camera frame leaves the machine for a remote API, so a human
    # approves each capture. File-based describe_* stay tier 0 (workspace-contained paths only).
    tool("vision.look", 3, ["vision", "camera"], _look,
         "Capture a webcam frame and send it to the remote vision API (tier 3, needs approval)."),
]
