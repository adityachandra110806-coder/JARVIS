"""Local simulators for outside resources. Stdlib + PIL/opencv/numpy only; no network beyond 127.0.0.1."""
from __future__ import annotations

import base64
import io
import json
import os
import struct
import threading
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional
from urllib.error import HTTPError
from urllib.request import Request, urlopen

# ----------------------------------------------------------------------------- http helpers


class _Resp:
    def __init__(self, status: int, body: bytes) -> None:
        self.status_code, self._b = status, body

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self) -> Any:
        return json.loads(self._b or b"null")

    @property
    def text(self) -> str:
        return self._b.decode("utf-8", "replace")


class UrllibRequests:
    """A tiny `requests` look-alike (requests is not installed here); get/post only."""

    @staticmethod
    def _do(req: Request, timeout: float) -> _Resp:
        try:
            with urlopen(req, timeout=timeout) as r:
                return _Resp(r.status, r.read())
        except HTTPError as e:
            return _Resp(e.code, e.read())

    def get(self, url: str, headers: Optional[dict] = None, timeout: float = 10, **_: Any) -> _Resp:
        return self._do(Request(url, headers=headers or {}), timeout)

    def post(self, url: str, headers: Optional[dict] = None, json: Any = None, timeout: float = 10,
             **_: Any) -> _Resp:
        import json as _json
        h = {"Content-Type": "application/json", **(headers or {})}
        return self._do(Request(url, data=_json.dumps(json).encode(), headers=h, method="POST"), timeout)


class _Server:
    """Base: a ThreadingHTTPServer on 127.0.0.1:<free port> serving `handler(self_req)`."""

    def __init__(self) -> None:
        sim = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *a: Any) -> None:
                pass

            def _go(self, method: str) -> None:
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                try:
                    code, ctype, data = sim.handle(method, self.path, dict(self.headers), body)
                except Exception as exc:  # a simulator bug must not hang the run
                    code, ctype, data = 500, "text/plain", f"sim error {type(exc).__name__}".encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                self._go("GET")

            def do_POST(self) -> None:
                self._go("POST")

        self._srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self._srv.daemon_threads = True
        self.port = self._srv.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self._t = threading.Thread(target=self._srv.serve_forever, daemon=True)
        self._t.start()

    def handle(self, method: str, path: str, headers: dict, body: bytes):  # pragma: no cover
        raise NotImplementedError

    def close(self) -> None:
        try:
            self._srv.shutdown()
            self._srv.server_close()
        except Exception:
            pass


def _json_reply(code: int, obj: Any):
    return code, "application/json", json.dumps(obj).encode()


# ----------------------------------------------------------------------------- Home Assistant


class HomeAssistantSim(_Server):
    """REST subset: GET /api/states, POST /api/services/<domain>/<service> (Bearer token)."""
    TOKEN = "sim-ha-token"

    def __init__(self) -> None:
        self.states: Dict[str, str] = {
            "light.living_room": "off", "switch.heater": "off", "lock.front_door": "locked",
            "sensor.temperature": "21.5"}
        self.service_calls: List[dict] = []
        super().__init__()

    _EFFECT = {"turn_on": "on", "turn_off": "off", "lock": "locked", "unlock": "unlocked",
               "toggle": None}

    def handle(self, method, path, headers, body):
        if headers.get("Authorization") != f"Bearer {self.TOKEN}":
            return _json_reply(401, {"message": "unauthorized"})
        if method == "GET" and path == "/api/states":
            return _json_reply(200, [{"entity_id": k, "state": v} for k, v in self.states.items()])
        parts = path.strip("/").split("/")
        if method == "POST" and len(parts) == 4 and parts[:2] == ["api", "services"]:
            domain, service = parts[2], parts[3]
            data = json.loads(body or b"{}")
            eid = data.get("entity_id", "")
            if eid not in self.states or not eid.startswith(domain + "."):
                return _json_reply(404, {"message": "entity not found"})
            self.service_calls.append({"domain": domain, "service": service, "entity_id": eid})
            if service == "toggle":
                self.states[eid] = "off" if self.states[eid] == "on" else "on"
            elif service in self._EFFECT:
                self.states[eid] = self._EFFECT[service]
            return _json_reply(200, [{"entity_id": eid, "state": self.states[eid]}])
        return _json_reply(404, {"message": "not found"})


# ----------------------------------------------------------------------------- WhatsApp Web


_WA_PAGE = """<!doctype html><html><head><title>SIM WhatsApp Web</title></head><body>
<h3>SIMULATED WhatsApp Web (not WhatsApp)</h3><div id="log"></div>
<footer><div contenteditable="true" id="compose" role="textbox"></div></footer>
<script>
const q = new URLSearchParams(location.search);
const box = document.getElementById('compose');
box.textContent = q.get('text') || ''; box.focus();
const phone = q.get('phone') || '';
box.addEventListener('keydown', async (e) => {
  if (e.key === 'Enter') { e.preventDefault();
    const text = box.textContent; box.textContent = '';
    await fetch('/sent', {method:'POST', headers:{'Content-Type':'application/json'},
                          body: JSON.stringify({phone: phone, text: text})});
    document.getElementById('log').textContent = 'sent: ' + text;
    // outgoing bubble with no pending clock icon = the delivery evidence the real tool waits for (P4b-6)
    const b = document.createElement('div'); b.className = 'message-out'; b.textContent = text;
    document.body.insertBefore(b, document.querySelector('footer')); }
});
</script></body></html>"""


class WhatsAppSim(_Server):
    """HTML page with the same compose selector the real tool uses; records what is 'sent'."""

    def __init__(self) -> None:
        self.sent: List[dict] = []
        super().__init__()

    def handle(self, method, path, headers, body):
        p = path.split("?")[0]
        if method == "GET" and p == "/send":
            return 200, "text/html; charset=utf-8", _WA_PAGE.encode()
        if method == "POST" and p == "/sent":
            self.sent.append(json.loads(body or b"{}"))
            return _json_reply(200, {"ok": True})
        return _json_reply(404, {})

    def http_fallback_sender(self) -> Callable[[str, str], str]:
        """Used only when no browser can be launched: posts straight to the simulator. The simulator's
        200 reply is the (SIMULATED) delivery evidence, so it returns SENT; any error raises."""
        def send(phone: str, text: str) -> str:
            UrllibRequests().post(self.url + "/sent", json={"phone": phone, "text": text}).raise_for_status()
            return "SENT"
        return send


def whatsapp_browser_available() -> bool:
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b = pw.chromium.launch(headless=True)
            b.close()
        return True
    except Exception:
        return False


# ----------------------------------------------------------------------------- sync peer / web


class SyncPeer(_Server):
    """A phone stand-in: holds its own SyncStore and exchanges signed changes over HTTP."""

    def __init__(self, store: Any) -> None:
        self.store = store
        self.received: List[str] = []
        super().__init__()

    def handle(self, method, path, headers, body):
        if path.split("?")[0] != "/sync":
            return _json_reply(404, {})
        if method == "POST":
            data = json.loads(body or b"{}")
            res = [self.store.apply(c) for c in data.get("changes", [])]
            self.received += res
            return _json_reply(200, {"results": res})
        return _json_reply(200, {"changes": self.store.changes_since(0)})


class WebSim(_Server):
    """A tiny local 'web' of static pages for the research tool."""

    PAGES = {
        "/a": ("Solar basics", "Solar panels convert sunlight into electricity. Typical efficiency is 20 percent."),
        "/b": ("Battery storage", "Home batteries store surplus solar energy. Typical capacity is 10 kWh."),
        "/c": ("Costs", "A residential solar install costs about 3 dollars per watt before incentives."),
    }

    def handle(self, method, path, headers, body):
        if path in self.PAGES:
            t, x = self.PAGES[path]
            return 200, "text/html", f"<html><title>{t}</title><body>{x}</body></html>".encode()
        return 404, "text/plain", b"nope"

    def fetcher(self) -> Callable[[str], dict]:
        import re
        http = UrllibRequests()

        def fetch(url: str) -> dict:
            r = http.get(url)
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code}")
            m = re.search(r"<title>(.*?)</title>", r.text)
            text = re.sub(r"<[^>]+>", " ", r.text)
            return {"url": url, "status": r.status_code, "title": m.group(1) if m else "", "text": text.strip()}
        return fetch


# ----------------------------------------------------------------------------- email / voice


class EmailSink:
    """Collects 'sent' email instead of using SMTP."""

    def __init__(self) -> None:
        self.messages: List[dict] = []

    def __call__(self, to: str, subject: str, text: str) -> None:
        self.messages.append({"to": to, "subject": subject, "text": text})


def make_wav_stub(text: str, rate: int = 16000) -> bytes:
    """A valid WAV file (0.1 s per word of quiet noise) whose trailing 'jtxt' chunk carries the words."""
    n = max(1, len(text.split())) * rate // 10
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack("<" + "h" * n, *[(i * 37 % 200) - 100 for i in range(n)]))
    raw = bytearray(buf.getvalue())
    payload = text.encode("utf-8")
    pad = b"\0" if len(payload) % 2 else b""
    raw += b"jtxt" + struct.pack("<I", len(payload)) + payload + pad
    raw[4:8] = struct.pack("<I", len(raw) - 8)
    return bytes(raw)


class SimSTT:
    """Speech-to-text stand-in: reads the words back out of a stub WAV (no audio recognition)."""

    def __init__(self) -> None:
        self.heard: List[str] = []

    def transcribe(self, audio: bytes, sample_rate: int = 16000) -> str:
        i = audio.find(b"jtxt")
        if i < 0:
            return ""
        (n,) = struct.unpack("<I", audio[i + 4:i + 8])
        text = audio[i + 8:i + 8 + n].decode("utf-8", "replace")
        self.heard.append(text)
        return text


class SimTTS:
    """Text-to-speech stand-in: records the text and writes a stub WAV per utterance."""

    def __init__(self, out_dir: Optional[str] = None) -> None:
        self.spoken: List[str] = []
        self.out_dir = out_dir
        self.files: List[str] = []

    def speak(self, text: str, should_stop: Callable[[], bool] = lambda: False) -> bool:
        if should_stop():
            return False
        self.spoken.append(text)
        if self.out_dir:
            os.makedirs(self.out_dir, exist_ok=True)
            p = os.path.join(self.out_dir, f"utterance-{len(self.spoken):03d}.wav")
            with open(p, "wb") as f:
                f.write(make_wav_stub(text))
            self.files.append(p)
        return True


# ----------------------------------------------------------------------------- webcam / vision

_COLORS = [("red", (200, 30, 30)), ("green", (30, 170, 60)), ("blue", (40, 60, 200)),
           ("yellow", (220, 200, 40))]


def color_name(rgb) -> str:
    best, bd = "unknown", 10 ** 9
    for name, c in _COLORS + [("black", (10, 10, 10)), ("white", (245, 245, 245))]:
        d = sum((int(a) - int(b)) ** 2 for a, b in zip(rgb, c))
        if d < bd:
            best, bd = name, d
    return best


def make_image_bytes(color_index: int = 0, size=(96, 64), fmt: str = "JPEG") -> bytes:
    from PIL import Image, ImageDraw
    img = Image.new("RGB", size, _COLORS[color_index % len(_COLORS)][1])
    ImageDraw.Draw(img).rectangle([4, 4, 20, 20], outline=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, fmt)
    return buf.getvalue()


class WebcamSim:
    """camera_factory stand-in: each capture is a differently coloured frame (frame counter)."""

    def __init__(self) -> None:
        self.captures = 0

    def __call__(self, index: int = 0) -> bytes:
        self.captures += 1
        return make_image_bytes(self.captures - 1)


def write_test_video(path: str, frames: int = 8, size=(96, 64)) -> str:
    """A real (MJPG .avi) video written with opencv: colour changes every two frames."""
    import cv2
    import numpy as np
    vw = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), 4.0, size)
    if not vw.isOpened():
        raise RuntimeError("opencv cannot write MJPG video here")
    for i in range(frames):
        r, g, b = _COLORS[(i // 2) % len(_COLORS)][1]
        vw.write(np.full((size[1], size[0], 3), (b, g, r), dtype=np.uint8))
    vw.release()
    return path


class ScriptedVisionClient:
    """Stands in for the Claude vision client: reports colours/size it measures from the pixels.
    It is deterministic arithmetic, not a vision model."""

    def __init__(self) -> None:
        self.calls = 0
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, model: str = "", max_tokens: int = 0, messages: Optional[list] = None, **_: Any):
        from PIL import Image
        self.calls += 1
        content = (messages or [{}])[0].get("content", [])
        seen = []
        for blk in content:
            if blk.get("type") == "image":
                raw = base64.b64decode(blk["source"]["data"])
                im = Image.open(io.BytesIO(raw)).convert("RGB")
                seen.append(f"{im.size[0]}x{im.size[1]} {color_name(im.getpixel((im.size[0] - 5, im.size[1] - 5)))}")
        q = next((b.get("text", "") for b in content if b.get("type") == "text"), "")
        text = f"SIM-VISION ({len(seen)} image(s)) for '{q[:40]}': " + "; ".join(seen)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)])
