"""computer: screenshot / move / click / type on the local Windows desktop (owner decision 9, 2026-12-10).

Windows built-ins only, through ctypes (no downloads, no Pillow):
  * user32: GetSystemMetrics (primary screen size), SetCursorPos, SendInput with MOUSEINPUT /
    KEYBDINPUT (text is sent as KEYEVENTF_UNICODE key events, tab/newline as VK_TAB / VK_RETURN);
  * gdi32: CreateCompatibleDC / CreateCompatibleBitmap / BitBlt / GetDIBits to capture the screen;
  * the PNG is written with stdlib zlib + struct into the ONE configured workspace root.

Safety (decision 9):
  * EVERY action is tier 3: MissionRunner asks a human approver for each step. Production wires no
    approver yet (F-102), so these actions stay blocked there. That is intended.
  * Each action checks the kill switch IMMEDIATELY before it touches the desktop (and `type` checks
    it again before every chunk). Any error reading the kill switch counts as HALTED (fail closed).
  * JV-REL-1051 (COUNCIL-fix1215-w3 item 18): a halt AFTER part of the input was sent (some typed
    chunks, the first click of a double-click) is `side_effect_unknown` with the completed count
    (`typed` / `clicked`), so the dispatch boundary treats it as final (never retried or revised).
    A halt before any input stays an ordinary `halted` failure.
  * Required scope: "desktop.control".
  * Coordinates must lie on the primary screen; text is length-capped and control characters other
    than tab and newline are refused.

Honest limits:
  * Windows only. On any other OS every action returns ok False ("computer control is Windows-only
    for now"); nothing is simulated.
  * Primary monitor only (SM_CXSCREEN/SM_CYSCREEN); no multi-monitor virtual desktop.
  * The process is not made DPI-aware (that is a process-wide side effect), so on a scaled display
    coordinates and screenshots are in the DPI-virtualised (logical) resolution.
  * SendInput is subject to UIPI: input into an elevated window from a non-elevated process is
    silently dropped by Windows. A locked or secure desktop cannot be captured or driven.
  * Kill switch: `configure(kill_switch=rt.kill_switch)` binds the runtime's own KillSwitch. If
    nothing is bound, `core.safety_reader.switch_for_environment()` builds one (a KillSwitch in
    legacy mode, the K-2 SafetyReader in F-093 R1 mode) with only the explicit JARVIS_HALT_FILE /
    JARVIS_SAFETY_DB overrides, so the halt file and the persisted safety DB flag are both seen;
    only another object's in-memory latch is not (the DB write is).
"""
from __future__ import annotations

import functools
import os
import struct
import sys
import time
import unicodedata
import zlib
from typing import Any, List, Optional, Tuple

from jarvis_platform.tools._common import contained, workspace
from jarvis_platform.tools.batch2._common import fail, ok, safe, tool

SCOPE = "desktop.control"
WINDOWS_ONLY = "computer control is Windows-only for now"
MAX_TEXT = 2000          # characters per computer.type step
# Hangul choseong/jungseong fillers, Hangul filler, halfwidth Hangul filler: letters that render blank
_INVISIBLE_LETTERS = frozenset(chr(c) for c in (0x115F, 0x1160, 0x3164, 0xFFA0))
_ZWJ = "\u200d"          # the only format (Cf) character computer.type accepts (emoji sequences)
CHUNK = 32               # characters sent per SendInput call; kill switch re-checked between chunks
BUTTONS = ("left", "right", "middle")

# ---- Win32 constants ----
SM_CXSCREEN, SM_CYSCREEN = 0, 1
INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOUSEEVENTF = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}
KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x0002, 0x0004
VK_TAB, VK_RETURN = 0x09, 0x0D
SRCCOPY = 0x00CC0020
DIB_RGB_COLORS, BI_RGB = 0, 0


class Halted(RuntimeError):
    pass


# ---------------------------------------------------------------- input structs (ctypes)

@functools.lru_cache(maxsize=1)
def _structs():
    import ctypes
    from ctypes import wintypes
    ulong_ptr = ctypes.c_size_t

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ulong_ptr)]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ulong_ptr)]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

    class _U(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                    ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                    ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                    ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]

    return ctypes, MOUSEINPUT, KEYBDINPUT, INPUT, BITMAPINFOHEADER


def mouse_inputs(button: str) -> List[Tuple[int, int]]:
    """(type, dwFlags) pairs for one click of `button`: down then up."""
    down, up = MOUSEEVENTF[button]
    return [(INPUT_MOUSE, down), (INPUT_MOUSE, up)]


def key_inputs(text: str) -> List[Tuple[int, int, int]]:
    """(wVk, wScan, dwFlags) key events for `text`: down+up per UTF-16 code unit, tab/newline as VKs."""
    out: List[Tuple[int, int, int]] = []
    for ch in text:
        if ch in ("\t", "\n"):
            vk = VK_TAB if ch == "\t" else VK_RETURN
            out += [(vk, 0, 0), (vk, 0, KEYEVENTF_KEYUP)]
            continue
        units = ch.encode("utf-16-le")
        for i in range(0, len(units), 2):
            cu = units[i] | (units[i + 1] << 8)
            out += [(0, cu, KEYEVENTF_UNICODE), (0, cu, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)]
    return out


def _declare_user32():
    """Real user32 with explicit prototypes (handles are pointer-sized; never truncated to int)."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.GetSystemMetrics.argtypes, u.GetSystemMetrics.restype = [ctypes.c_int], ctypes.c_int
    u.SetCursorPos.argtypes, u.SetCursorPos.restype = [ctypes.c_int, ctypes.c_int], wintypes.BOOL
    u.SendInput.argtypes, u.SendInput.restype = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int], wintypes.UINT
    u.GetDC.argtypes, u.GetDC.restype = [wintypes.HWND], wintypes.HDC
    u.ReleaseDC.argtypes, u.ReleaseDC.restype = [wintypes.HWND, wintypes.HDC], ctypes.c_int
    return u


def _declare_gdi32():
    import ctypes
    from ctypes import wintypes
    g = ctypes.WinDLL("gdi32", use_last_error=True)
    g.CreateCompatibleDC.argtypes, g.CreateCompatibleDC.restype = [wintypes.HDC], wintypes.HDC
    g.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    g.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    g.SelectObject.argtypes, g.SelectObject.restype = [wintypes.HDC, wintypes.HGDIOBJ], wintypes.HGDIOBJ
    g.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                         wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
    g.BitBlt.restype = wintypes.BOOL
    g.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                            ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
    g.GetDIBits.restype = ctypes.c_int
    g.DeleteObject.argtypes, g.DeleteObject.restype = [wintypes.HGDIOBJ], wintypes.BOOL
    g.DeleteDC.argtypes, g.DeleteDC.restype = [wintypes.HDC], wintypes.BOOL
    return g


class Win32Backend:
    """Thin ctypes layer. `user32` / `gdi32` are injectable (tests pass fakes; nothing real is sent)."""

    def __init__(self, user32: Any = None, gdi32: Any = None) -> None:
        if user32 is None:
            user32 = _declare_user32()
        if gdi32 is None:
            gdi32 = _declare_gdi32()
        self.user32, self.gdi32 = user32, gdi32

    def screen_size(self) -> Tuple[int, int]:
        w, h = int(self.user32.GetSystemMetrics(SM_CXSCREEN)), int(self.user32.GetSystemMetrics(SM_CYSCREEN))
        if w <= 0 or h <= 0:
            raise RuntimeError("no interactive desktop (screen size is 0)")
        return w, h

    def move(self, x: int, y: int) -> None:
        if not self.user32.SetCursorPos(int(x), int(y)):
            raise RuntimeError("SetCursorPos failed")

    def _send(self, inputs: list) -> None:
        ctypes, _, _, INPUT, _ = _structs()
        arr = (INPUT * len(inputs))(*inputs)
        sent = self.user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))
        if sent != len(inputs):
            raise RuntimeError(f"SendInput sent {sent} of {len(inputs)} events (blocked by UIPI or the desktop)")

    def click(self, button: str) -> None:
        _, MOUSEINPUT, _, INPUT, _ = _structs()
        self._send([INPUT(type=t, mi=MOUSEINPUT(0, 0, 0, f, 0, 0)) for t, f in mouse_inputs(button)])

    def type_chunk(self, text: str) -> None:
        _, _, KEYBDINPUT, INPUT, _ = _structs()
        self._send([INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(vk, sc, f, 0, 0))
                    for vk, sc, f in key_inputs(text)])

    def capture(self) -> Tuple[int, int, bytes]:
        """Primary screen as (width, height, top-down BGRA bytes)."""
        ctypes, _, _, _, BITMAPINFOHEADER = _structs()
        w, h = self.screen_size()
        u, g = self.user32, self.gdi32
        sdc = u.GetDC(None)
        if not sdc:
            raise RuntimeError("GetDC failed")
        mdc = bmp = old = None
        try:
            mdc = g.CreateCompatibleDC(sdc)
            bmp = g.CreateCompatibleBitmap(sdc, w, h)
            if not mdc or not bmp:
                raise RuntimeError("CreateCompatibleDC/Bitmap failed")
            old = g.SelectObject(mdc, bmp)
            if not g.BitBlt(mdc, 0, 0, w, h, sdc, 0, 0, SRCCOPY):
                raise RuntimeError("BitBlt failed")
            bih = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, BI_RGB, 0, 0, 0, 0, 0)
            buf = ctypes.create_string_buffer(w * h * 4)
            # an unselected bitmap is what GetDIBits expects
            g.SelectObject(mdc, old)
            old = None
            rows = g.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bih), DIB_RGB_COLORS)
            if rows != h:
                raise RuntimeError(f"GetDIBits returned {rows} of {h} rows")
            return w, h, buf.raw
        finally:
            if old is not None:
                g.SelectObject(mdc, old)
            if bmp:
                g.DeleteObject(bmp)
            if mdc:
                g.DeleteDC(mdc)
            u.ReleaseDC(None, sdc)


def png_bytes(width: int, height: int, bgra: bytes) -> bytes:
    """Encode top-down BGRA pixels as an 8-bit RGB PNG (stdlib zlib/struct only)."""
    if len(bgra) != width * height * 4:
        raise ValueError("pixel buffer size does not match width*height*4")
    rgb = bytearray(width * height * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = bgra[2::4], bgra[1::4], bgra[0::4]
    stride = width * 3
    raw = b"".join(b"\x00" + bytes(rgb[r * stride:(r + 1) * stride]) for r in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")


# ---------------------------------------------------------------- wiring

_BACKEND: Any = None
_KS: Any = None
_DEFAULT_KS: Any = None


def configure(backend: Any = None, kill_switch: Any = None) -> None:
    """Bind the desktop backend and the kill switch (None = defaults; see module docstring)."""
    global _BACKEND, _KS
    _BACKEND, _KS = backend, kill_switch


def _backend() -> Any:
    if _BACKEND is not None:
        return _BACKEND
    if sys.platform != "win32":
        return None
    return Win32Backend()


def _kill_switch() -> Any:
    global _DEFAULT_KS
    if _KS is not None:
        return _KS
    if _DEFAULT_KS is None:
        # F-093 R1 (CONTRACT-B6-R1 W16): SafetyReader in R1 mode, KillSwitch in legacy mode, built
        # with ONLY the explicit JARVIS_SAFETY_DB / JARVIS_HALT_FILE overrides. The old `<data>`
        # default db override latched on every B6 host (pre-existing defect). R1 required without
        # JARVIS_STATE, or an undetermined mode, reads as halted.
        from core.safety_reader import switch_for_environment
        _DEFAULT_KS = switch_for_environment(os.environ.get("JARVIS_SAFETY_DB"),
                                             os.environ.get("JARVIS_HALT_FILE"))
    return _DEFAULT_KS


def check_halt(where: str) -> None:
    """Raise Halted unless the kill switch positively reports running. Any error = halted."""
    try:
        st = _kill_switch().status()
        halted = st.halted is not False
        detail = str(getattr(st, "detail", ""))
    except Exception as exc:  # fail closed
        raise Halted(f"kill switch unreadable before {where}: {type(exc).__name__}: refused") from None
    if halted:
        raise Halted(f"JARVIS is halted: {where} refused ({detail[:160]})")


# ---------------------------------------------------------------- validation

def _int(p: dict, key: str) -> int:
    v = p.get(key)
    if isinstance(v, bool) or not isinstance(v, int):
        raise ValueError(f"{key} must be an integer")
    return v


def _point(p: dict, be: Any) -> Tuple[int, int]:
    x, y = _int(p, "x"), _int(p, "y")
    w, h = be.screen_size()
    if not (0 <= x < w and 0 <= y < h):
        raise ValueError(f"point ({x}, {y}) is outside the screen {w}x{h}: refused")
    return x, y


def check_text(text: Any) -> str:
    if not isinstance(text, str) or not text:
        raise ValueError("text must be a non-empty string")
    if len(text) > MAX_TEXT:
        raise ValueError(f"text longer than {MAX_TEXT} characters: refused")
    for i, ch in enumerate(text):
        if ch in ("\t", "\n"):
            continue
        cat = unicodedata.category(ch)
        if cat in ("Cc", "Cs"):
            raise ValueError(f"control character U+{ord(ch):04X} at index {i}: refused "
                             "(only tab and newline are allowed)")
        # REVIEW-P4-1210 #6: format characters (bidi overrides such as U+202E, zero-width
        # U+200B/U+2060, ...) make typed text look different from what it is; unassigned and
        # private-use code points have no defined meaning. Only ZERO WIDTH JOINER (emoji
        # sequences) is kept.
        if (cat == "Cf" and ch != _ZWJ) or cat in ("Cn", "Co"):
            raise ValueError(f"format/unassigned/private-use character U+{ord(ch):04X} "
                             f"(category {cat}) at index {i}: refused")
        # REVIEW-FIX-P4-a4763ac info: line/paragraph separators (Zl/Zp, U+2028/U+2029) act as
        # line breaks in some targets, and the Hangul filler letters (category Lo) render blank.
        if cat in ("Zl", "Zp") or ch in _INVISIBLE_LETTERS:
            raise ValueError(f"separator/invisible character U+{ord(ch):04X} (category {cat}) "
                             f"at index {i}: refused")
    return text


# ---------------------------------------------------------------- actions

def _guarded(fn):
    @safe
    def run(p: dict) -> dict:
        be = _backend()
        if be is None:
            return fail(WINDOWS_ONLY)
        try:
            return fn(p, be)
        except Halted as exc:
            return fail(str(exc), halted=True)
    run.__name__ = fn.__name__
    return run


@_guarded
def _screenshot(p: dict, be: Any) -> dict:
    root = workspace(p)
    rel = p.get("path") or os.path.join("screenshots", time.strftime("screen-%Y%m%d-%H%M%S.png"))
    if not isinstance(rel, str) or not rel.lower().endswith(".png"):
        raise ValueError("path must name a .png file")
    full = contained(root, rel, "path")
    check_halt("computer.screenshot")
    w, h, pixels = be.capture()
    data = png_bytes(w, h, pixels)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    full = contained(root, full, "path")   # re-check after creating the parent directory
    with open(full, "wb") as f:
        f.write(data)
    return ok(path=full, width=w, height=h, bytes=len(data))


@_guarded
def _move(p: dict, be: Any) -> dict:
    x, y = _point(p, be)
    check_halt("computer.move")
    be.move(x, y)
    return ok(x=x, y=y)


@_guarded
def _click(p: dict, be: Any) -> dict:
    x, y = _point(p, be)
    button = p.get("button", "left")
    if button not in BUTTONS:
        raise ValueError(f"button must be one of {list(BUTTONS)}")
    double = p.get("double", False)
    if not isinstance(double, bool):
        raise ValueError("double must be a boolean")
    check_halt("computer.click")
    be.move(x, y)
    want = 2 if double else 1
    clicked = 0
    for _ in range(want):
        try:
            check_halt("computer.click")
        except Halted as exc:
            if clicked == 0:
                raise                                   # no click sent: ordinary halted failure
            return fail(f"{exc}; clicked {clicked} of {want} times before the halt; the click "
                        "may have acted -- check before retrying",
                        halted=True, clicked=clicked, side_effect_unknown=True)
        be.click(button)
        clicked += 1
    return ok(x=x, y=y, button=button, double=double)


@_guarded
def _type(p: dict, be: Any) -> dict:
    text = check_text(p.get("text"))
    sent = 0
    for i in range(0, len(text), CHUNK):
        try:
            check_halt("computer.type")
        except Halted as exc:
            if sent == 0:                               # nothing typed: ordinary halted failure
                return fail(f"{exc}; typed 0 of {len(text)} characters before the halt",
                            halted=True, typed=0)
            return fail(f"{exc}; typed {sent} of {len(text)} characters before the halt; the "
                        "partial input may have acted -- check before retrying",
                        halted=True, typed=sent, side_effect_unknown=True)
        part = text[i:i + CHUNK]
        be.type_chunk(part)
        sent += len(part)
    return ok(typed=sent)


TOOLS = [
    tool("computer.screenshot", 3, [SCOPE], _screenshot,
         "Capture the primary screen to a PNG in the workspace (Windows; tier 3, needs approval)."),
    tool("computer.move", 3, [SCOPE], _move,
         "Move the mouse pointer to (x, y) on the primary screen (Windows; tier 3, needs approval)."),
    tool("computer.click", 3, [SCOPE], _click,
         "Click at (x, y): button left/right/middle, optional double (Windows; tier 3, needs approval)."),
    tool("computer.type", 3, [SCOPE], _type,
         "Type text into the focused window (Windows; tier 3, needs approval; max 2000 chars)."),
]
