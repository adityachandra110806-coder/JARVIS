"""computer.* tools (owner decision 9, 2026-12-10).

All input tests use a FAKE user32/gdi32 layer: no real click or key press is ever sent.
The one real test (screenshot) only reads the screen and is skipped without an interactive desktop.
"""
import os
import struct
import sys
import zlib
from types import SimpleNamespace

import pytest

from jarvis_platform.tools import computer as C
from jarvis_platform.tools.dispatcher import DAEMON_SCOPES, ToolDispatcher, daemon_principal


class FakeKS:
    def __init__(self, halted=False, after=None):
        self.halted, self.after, self.calls = halted, after, 0

    def status(self):
        self.calls += 1
        h = self.halted or (self.after is not None and self.calls > self.after)
        return SimpleNamespace(halted=h, detail="SIMULATED halt" if h else "armed")


class BrokenKS:
    def status(self):
        raise OSError("safety db unreadable")


class FakeUser32:
    def __init__(self, w=1920, h=1080):
        self.w, self.h, self.log = w, h, []

    def GetSystemMetrics(self, i):
        return {0: self.w, 1: self.h}[i]

    def SetCursorPos(self, x, y):
        self.log.append(("SetCursorPos", x, y))
        return 1

    def SendInput(self, n, arr, size):
        ev = []
        for i in range(n):
            it = arr[i]
            if it.type == C.INPUT_MOUSE:
                ev.append(("mouse", it.mi.dwFlags))
            else:
                ev.append(("key", it.ki.wVk, it.ki.wScan, it.ki.dwFlags))
        self.log.append(("SendInput", ev, size))
        return n


def backend(**kw):
    return C.Win32Backend(user32=FakeUser32(**kw), gdi32=object())


@pytest.fixture
def wired():
    be = backend()
    ks = FakeKS()
    C.configure(backend=be, kill_switch=ks)
    yield SimpleNamespace(be=be, u=be.user32, ks=ks)
    C.configure(None, None)


def sends(u):
    return [e for e in u.log if e[0] == "SendInput"]


def test_click_sends_move_then_left_down_up(wired):
    out = C._click({"x": 10, "y": 20})
    assert out == {"ok": True, "x": 10, "y": 20, "button": "left", "double": False}
    assert wired.u.log[0] == ("SetCursorPos", 10, 20)
    import ctypes
    assert sends(wired.u) == [("SendInput", [("mouse", 0x0002), ("mouse", 0x0004)],
                               ctypes.sizeof(C._structs()[3]))]


def test_right_double_click(wired):
    assert C._click({"x": 1, "y": 1, "button": "right", "double": True})["ok"]
    assert [e[1] for e in sends(wired.u)] == [[("mouse", 0x0008), ("mouse", 0x0010)]] * 2


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 INPUT struct layout (wintypes sizes differ on other platforms)")
def test_input_struct_size_matches_win32():
    import ctypes
    assert ctypes.sizeof(C._structs()[3]) == (40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)


def test_type_sends_unicode_key_events_and_vk_for_tab_newline(wired):
    assert C._type({"text": "aé\t\n😀"}) == {"ok": True, "typed": 5}
    ev = [e for s in sends(wired.u) for e in s[1]]
    U, UP = C.KEYEVENTF_UNICODE, C.KEYEVENTF_KEYUP
    assert ev == [("key", 0, ord("a"), U), ("key", 0, ord("a"), U | UP),
                  ("key", 0, 0xE9, U), ("key", 0, 0xE9, U | UP),
                  ("key", 0x09, 0, 0), ("key", 0x09, 0, UP),
                  ("key", 0x0D, 0, 0), ("key", 0x0D, 0, UP),
                  ("key", 0, 0xD83D, U), ("key", 0, 0xD83D, U | UP),
                  ("key", 0, 0xDE00, U), ("key", 0, 0xDE00, U | UP)]


def test_move(wired):
    assert C._move({"x": 1919, "y": 1079}) == {"ok": True, "x": 1919, "y": 1079}
    assert wired.u.log == [("SetCursorPos", 1919, 1079)]


@pytest.mark.parametrize("fn,args", [(C._click, {"x": 5, "y": 5}), (C._move, {"x": 5, "y": 5}),
                                     (C._type, {"text": "hello"}), (C._screenshot, {})])
@pytest.mark.parametrize("ks", [FakeKS(halted=True), BrokenKS()])
def test_halted_or_unreadable_kill_switch_blocks_before_any_input(fn, args, ks):
    be = backend()
    C.configure(backend=be, kill_switch=ks)
    try:
        out = fn(dict(args))
    finally:
        C.configure(None, None)
    assert out["ok"] is False and out.get("halted") is True, out
    assert be.user32.log == []          # nothing sent, cursor not moved, nothing captured


def test_type_rechecks_kill_switch_between_chunks():
    be = backend()
    ks = FakeKS(after=2)                 # running for 2 checks, then halted
    C.configure(backend=be, kill_switch=ks)
    try:
        out = C._type({"text": "x" * (C.CHUNK * 4)})
    finally:
        C.configure(None, None)
    assert out["ok"] is False and out["halted"] is True and out["typed"] == 2 * C.CHUNK
    assert len(sends(be.user32)) == 2


@pytest.mark.parametrize("args", [{"x": -1, "y": 0}, {"x": 1920, "y": 0}, {"x": 0, "y": 1080},
                                  {"x": 10**9, "y": 5}, {"x": True, "y": 0}, {"x": 1.5, "y": 0},
                                  {"x": "10", "y": 0}, {"y": 0}])
def test_bad_or_out_of_bounds_coordinates_refused(wired, args):
    for fn in (C._click, C._move):
        out = fn(dict(args))
        assert out["ok"] is False
    assert wired.u.log == []


@pytest.mark.parametrize("text", ["", "a\rb", "a\x00b", "a\x1bb", "a\x7fb", "x" * (C.MAX_TEXT + 1), None, 5,
                                  "lone \ud800 surrogate"])
def test_bad_text_refused(wired, text):
    assert C._type({"text": text})["ok"] is False
    assert wired.u.log == []


# REVIEW-P4-1210 #6: format (Cf), unassigned (Cn) and private-use (Co) characters are refused
@pytest.mark.parametrize("text", ["pay\u202eusd", "a\u200bb", "a\u2060b", "a\ufeffb", "a\u061cb",
                                  "a\u0378b", "a\ue000b", "a\U000f0000b"])
def test_format_unassigned_private_use_text_refused(wired, text):
    out = C._type({"text": text})
    assert out["ok"] is False, out
    assert wired.u.log == []


# REVIEW-FIX-P4-a4763ac info items: line/paragraph separators and blank-rendering Hangul fillers
@pytest.mark.parametrize("code", [0x2028, 0x2029, 0x3164, 0x115F, 0x1160, 0xFFA0])
def test_separators_and_invisible_letters_refused(wired, code):
    out = C._type({"text": "a" + chr(code) + "b"})
    assert out["ok"] is False and "refused" in out["error"], out
    assert wired.u.log == []


def test_zwj_emoji_sequence_still_allowed(wired):
    assert C._type({"text": "\U0001F468\u200d\U0001F4BB"})["ok"] is True


def test_bad_button_refused(wired):
    assert C._click({"x": 1, "y": 1, "button": "x1"})["ok"] is False
    assert C._click({"x": 1, "y": 1, "double": "yes"})["ok"] is False
    assert wired.u.log == []


def test_non_windows_is_honest(monkeypatch):
    C.configure(None, FakeKS())
    monkeypatch.setattr(C.sys, "platform", "linux")
    try:
        for fn in (C._click, C._move, C._type, C._screenshot):
            assert fn({"x": 1, "y": 1, "text": "a"}) == {"ok": False, "error": C.WINDOWS_ONLY}
    finally:
        C.configure(None, None)


def test_every_action_is_tier3_with_desktop_scope_in_dispatcher():
    d = ToolDispatcher(principal=daemon_principal())
    acts = {"computer.screenshot", "computer.move", "computer.click", "computer.type"}
    assert acts <= set(d.actions)
    for a in acts:
        assert d.tier(a) == 3
        assert d.registry.snapshot().get("tool", a).required_scopes == ("desktop.control",)
    assert "desktop.control" in DAEMON_SCOPES
    with pytest.raises(Exception, match="below tool tier"):
        d({"action": "computer.click", "risk_tier": 2, "args": {"x": 1, "y": 1}})


def test_png_encoder_roundtrip():
    w, h = 3, 2
    bgra = bytes([1, 2, 3, 255] * (w * h))
    data = C.png_bytes(w, h, bgra)
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    assert struct.unpack(">II", data[16:24]) == (w, h)
    idat_len = struct.unpack(">I", data[33:37])[0]
    raw = zlib.decompress(data[41:41 + idat_len])
    assert raw == (b"\x00" + bytes([3, 2, 1]) * w) * h


def test_screenshot_path_must_stay_in_workspace(wired):
    assert C._screenshot({"path": "../escape.png"})["ok"] is False
    assert C._screenshot({"path": "shot.txt"})["ok"] is False


# ---- through the real kernel gates: no approver -> denied, nothing sent ----

@pytest.fixture
def kernel(tmp_path, monkeypatch, b6_binding):
    from core.autonomy import AutonomyLevel
    from core.bootstrap import Runtime
    app = tmp_path / "app"
    (app / "core").mkdir(parents=True)
    (app / "core" / "safety.py").write_text("# stand-in\n")
    (app / "workspace").mkdir()
    data = tmp_path / "data"
    data.mkdir()
    (tmp_path / "halt").mkdir()
    for k, v in {"JARVIS_HOME": tmp_path, "JARVIS_APP": app, "JARVIS_WORKSPACE": app / "workspace",
                 "JARVIS_DATA": data, "JARVIS_HALT_FILE": tmp_path / "halt" / "HALT",
                 "JARVIS_SAFETY_DB": data / "jarvis_safety.db",
                 "JARVIS_AUTONOMY_DB": data / "jarvis_autonomy.db",
                 "JARVIS_AUDIT_DB": data / "jarvis_audit.db"}.items():
        monkeypatch.setenv(k, str(v))
    monkeypatch.setenv("JARVIS_AUTORECOVER_SERVICES", "")
    b6_binding(data / "jarvis_safety.db", tmp_path / "halt" / "HALT")  # TEST-ONLY; no-op without B6
    rt = Runtime()
    rt.autonomy.set_level(AutonomyLevel.ACT_AND_REPORT, by="test-operator", operator=True)
    be = backend()
    C.configure(backend=be, kill_switch=rt.kill_switch)
    yield SimpleNamespace(rt=rt, be=be)
    C.configure(None, None)


def test_mission_runner_without_approver_denies_every_computer_action(kernel):
    from core.idempotency import IdempotencyLedger
    from core.identity import EntityType, new_id
    from core.mission_runner import MissionRunner, ledger_path
    disp = ToolDispatcher(C.TOOLS, principal=daemon_principal())
    ledger = IdempotencyLedger(ledger_path(kernel.rt))
    for i, (action, args) in enumerate([("computer.click", {"x": 1, "y": 1}),
                                        ("computer.type", {"text": "hi"}),
                                        ("computer.move", {"x": 1, "y": 1}),
                                        ("computer.screenshot", {})]):
        step = {"step_id": f"c-{i}", "action": action, "risk_tier": 3,
                "description": f"SIMULATED {action}", "args": args}
        out = MissionRunner(kernel.rt, new_id(EntityType.MISSION), disp, ledger=ledger).run_step(step, 0)
        assert out.status.value == "denied", (action, out)
    assert kernel.be.user32.log == []


def test_runtime_kill_switch_trip_blocks(kernel):
    kernel.rt.kill_switch.trip("SIMULATED operator halt", by="test")
    out = C._click({"x": 1, "y": 1})
    assert out["ok"] is False and out["halted"] is True
    assert kernel.be.user32.log == []


# ---- the ONE real test: a screenshot (reads the screen only; never sends input) ----

def _desktop_available() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        u = ctypes.WinDLL("user32")
        if u.GetSystemMetrics(0) <= 0 or u.GetSystemMetrics(1) <= 0:
            return False
        u.OpenInputDesktop.restype = ctypes.c_void_p
        u.CloseDesktop.argtypes = [ctypes.c_void_p]
        hdesk = u.OpenInputDesktop(0, False, 0x0001)   # DESKTOP_READOBJECTS; fails on a locked/service desktop
        if hdesk:
            u.CloseDesktop(hdesk)
        return bool(hdesk)
    except Exception:
        return False


# REVIEW-P4-1210 #4: this captures the REAL screen, so it is `live` (out of the default hermetic
# run: screen contents must not go to disk on every suite run) and it deletes the PNG in `finally`
# whatever the assertions say. Run it explicitly with `-m live`.
@pytest.mark.live
@pytest.mark.skipif(not _desktop_available(), reason="no interactive Windows desktop available")
def test_REAL_screenshot_writes_valid_png(tmp_path):
    from core.safety import KillSwitch
    import ctypes
    ks = KillSwitch(db_path=str(tmp_path / "safety.db"), halt_file=str(tmp_path / "HALT"))
    C.configure(backend=None, kill_switch=ks)
    out = {}
    try:
        try:
            out = C._screenshot({"path": "shots/real.png"})
        finally:
            C.configure(None, None)
        assert out["ok"], out
        u = ctypes.WinDLL("user32")
        w, h = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
        with open(out["path"], "rb") as f:
            data = f.read()
        assert data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR"
        assert struct.unpack(">II", data[16:24]) == (w, h) == (out["width"], out["height"])
    finally:
        p = out.get("path") if isinstance(out, dict) else None
        if p and os.path.exists(p):
            os.remove(p)
        assert not (p and os.path.exists(p)), "real screenshot left on disk"
