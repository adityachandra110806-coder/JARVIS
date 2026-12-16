"""fix1215 W6b items 19 and 20 (COUNCIL-fix1215-w6b-RULING).

JV-SEC-505  file-based vision tools are tier 1 and say that content goes to the remote vision API.
JV-SEC-1057 20 MiB image / 200 MiB video caps, checked (type, then size) before any media
            processing; the image read itself is bounded.
Fakes only: no Anthropic client, no OpenCV, no camera."""
import sys
import types

import pytest

from jarvis_platform.tools.batch2 import all_tools, vision


class FakeClient:
    def __init__(self):
        self.calls = []
        self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        return types.SimpleNamespace(content=[types.SimpleNamespace(text="a cat")])


class SpyCv2(types.ModuleType):
    """Stands in for OpenCV: counts every VideoCapture; decodes nothing."""
    CAP_PROP_FRAME_COUNT, CAP_PROP_POS_FRAMES = 7, 1

    def __init__(self):
        super().__init__("cv2")
        self.opened = []

    def VideoCapture(self, path):
        self.opened.append(path)
        return types.SimpleNamespace(get=lambda prop: 2, set=lambda prop, v: None,
                                     read=lambda: (True, b"frame"), release=lambda: None)

    def imencode(self, ext, frame):
        return True, types.SimpleNamespace(tobytes=lambda: b"jpg")


@pytest.fixture
def cv2spy(monkeypatch):
    spy = SpyCv2()
    monkeypatch.setitem(sys.modules, "cv2", spy)
    return spy


@pytest.fixture
def wired(tmp_path, monkeypatch):
    """The registered tools over a fake client, with tmp_path as the workspace root."""
    from jarvis_platform.tools import _common
    monkeypatch.setattr(_common, "_WS_ROOT", str(tmp_path))
    client = FakeClient()
    vision.configure(vision.Vision(client=client))
    run = {t["action"]: t["run"] for t in vision.TOOLS}
    yield types.SimpleNamespace(client=client, run=run, ws=tmp_path)
    vision.configure(None)


# ------------------------------------------------------------------ JV-SEC-505
def test_sec505_file_tools_are_tier1_and_disclose_the_remote_api():
    by = {t["action"]: t for t in all_tools()}
    assert by["vision.describe_image"]["tier"] == 1 and by["vision.describe_video"]["tier"] == 1
    img, vid = by["vision.describe_image"]["description"], by["vision.describe_video"]["description"]
    assert "image content is sent to the remote vision API" in img
    assert "sampled frames are sent to the remote vision API" in vid
    assert by["vision.look"]["tier"] == 3                       # webcam capture stays tier 3


# ------------------------------------------------------------------ JV-SEC-1057
def test_sec1057_limits_are_20_mib_and_200_mib():
    assert vision.MAX_IMAGE_BYTES == 20 * 1024 * 1024
    assert vision.MAX_VIDEO_BYTES == 200 * 1024 * 1024


def test_sec1057_oversized_image_is_refused_before_any_read_or_provider_work(wired, monkeypatch):
    big = wired.ws / "big.png"
    with open(big, "wb") as f:
        f.truncate(vision.MAX_IMAGE_BYTES + 1)                  # real size, nothing written
    opened = []
    real_open = open

    def spy_open(path, *a, **k):
        opened.append(str(path))
        return real_open(path, *a, **k)

    monkeypatch.setattr("builtins.open", spy_open)
    res = wired.run["vision.describe_image"]({"path": "big.png"})
    assert res["ok"] is False and "too large" in res["error"]
    assert wired.client.calls == [] and str(big) not in opened  # never opened, never sent


def test_sec1057_in_limit_image_is_described(wired):
    (wired.ws / "ok.png").write_bytes(b"\x89PNG" + b"0" * 64)
    res = wired.run["vision.describe_image"]({"path": "ok.png"})
    assert res == {"ok": True, "text": "a cat"} and len(wired.client.calls) == 1


def test_sec1057_wrong_type_and_non_file_are_refused_before_the_provider(wired):
    (wired.ws / "notes.txt").write_text("x")
    (wired.ws / "dir.png").mkdir()
    assert wired.run["vision.describe_image"]({"path": "notes.txt"})["ok"] is False
    res = wired.run["vision.describe_image"]({"path": "dir.png"})
    assert res["ok"] is False and "regular file" in res["error"]
    assert wired.client.calls == []


def test_sec1057_the_image_read_itself_is_bounded(tmp_path):
    p = tmp_path / "grown.png"
    p.write_bytes(b"x" * 101)
    with pytest.raises(ValueError, match="too large"):
        vision.read_bounded(str(p), 100, "image")               # grew after the size check
    assert vision.read_bounded(str(p), 101, "image") == b"x" * 101


def test_sec1057_oversized_video_is_refused_before_opencv(wired, cv2spy, monkeypatch):
    monkeypatch.setattr(vision, "MAX_VIDEO_BYTES", 1000)
    (wired.ws / "big.mp4").write_bytes(b"0" * 1001)
    res = wired.run["vision.describe_video"]({"path": "big.mp4"})
    assert res["ok"] is False and "too large" in res["error"]
    assert cv2spy.opened == [] and wired.client.calls == []


def test_sec1057_non_video_type_is_refused_before_opencv(wired, cv2spy):
    (wired.ws / "payload.bin").write_bytes(b"0" * 10)
    res = wired.run["vision.describe_video"]({"path": "payload.bin"})
    assert res["ok"] is False and "unsupported video type" in res["error"]
    assert cv2spy.opened == [] and wired.client.calls == []


def test_sec1057_in_limit_video_reaches_opencv_and_the_provider(wired, cv2spy):
    (wired.ws / "clip.mp4").write_bytes(b"0" * 100)
    res = wired.run["vision.describe_video"]({"path": "clip.mp4", "frames": 2})
    assert res == {"ok": True, "text": "a cat"}
    assert len(cv2spy.opened) == 1 and len(wired.client.calls) == 1
