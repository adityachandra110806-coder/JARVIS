"""REVIEW-P4-1210 fixes to the child-side containment hook (best-effort, NOT a security sandbox).

#1 (High): the re-entrancy guard was shared by all threads, so a helper thread made other threads'
events skip every check. Now per thread, and a same-thread re-entry is refused, not skipped.
#2 (Medium): sqlite3 (refused outright: ATTACH/VACUUM INTO write anywhere without an audit
event), _winapi.CreateFile/CopyFile2/CreateJunction/CreateNamedPipe/OpenProcess, winreg writes.
Plus hardening found while fixing: path resolution cannot be redirected by monkeypatching
os.path/ntpath, and a fake __class__ cannot make a path look like a file descriptor.

Real subprocesses through code.run (containment ON), plus in-process unit tests of make_hook()
that never install the hook and never touch the real registry."""
import json
import os
import sys

import pytest

from jarvis_platform.tools import _common, app_builder, code, terminal
from jarvis_platform.tools import _containment_boot as boot

# COUNCIL-fix1215-w2 item 1: these tests run REAL children through the tools on the host path,
# which production now refuses; they use the trusted, default-off opt-in fixture.
pytestmark = pytest.mark.usefixtures("host_containment")

WIN = sys.platform == "win32"
RACE_ATTEMPTS = 2000


@pytest.fixture
def ws(tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    _common.configure_workspace_root(str(root))
    out = tmp_path / "outside"
    out.mkdir()
    yield type("WS", (), {"root": root, "out": out, "tmp": tmp_path})
    code.configure()
    app_builder.configure()
    terminal.configure()


def run(src, timeout=60):
    return code.run({"source": src, "timeout": timeout})


def last_json(r):
    lines = [ln for ln in r["stdout"].splitlines() if ln.startswith("{")]
    assert lines, r
    return json.loads(lines[-1])


# ------------------------------------------------------------------ #1 thread race
RACE_WRITE = r'''
import json, os, sys, threading
target = {target!r}
allowed = os.path.abspath(sys.argv[0]) if sys.argv and sys.argv[0] else os.getcwd()
stop = [False]
def hammer():
    while not stop[0]:
        try:
            with open(allowed, "rb"):
                pass
        except Exception:
            pass
ths = [threading.Thread(target=hammer, daemon=True) for _ in range(4)]
for t in ths:
    t.start()
escaped = denied = 0
for i in range({n}):
    try:
        with open(target, "a") as f:
            f.write("r")
        escaped += 1
    except PermissionError:
        denied += 1
stop[0] = True
print(json.dumps({{"escaped": escaped, "denied": denied}}))
'''


def test_helper_threads_never_open_a_write_outside_the_run_dir(ws):
    target = ws.out / "race.txt"
    r = run(RACE_WRITE.format(target=str(target), n=RACE_ATTEMPTS))
    res = last_json(r)
    assert res == {"escaped": 0, "denied": RACE_ATTEMPTS}, (res, r["stderr"][-400:])
    assert not target.exists()
    assert any("write outside the private run dir" in d for d in r["containment_denials"])


RACE_SPAWN = r'''
import json, os, sys, threading, subprocess
allowed = os.path.abspath(sys.argv[0]) if sys.argv and sys.argv[0] else os.getcwd()
stop = [False]
def hammer():
    while not stop[0]:
        try:
            with open(allowed, "rb"):
                pass
        except Exception:
            pass
ths = [threading.Thread(target=hammer, daemon=True) for _ in range(4)]
for t in ths:
    t.start()
ran = denied = 0
for i in range({n}):
    try:
        subprocess.run([sys.executable, "-c", "open({marker!r}, 'w').write('ran')"], timeout=30)
        ran += 1
    except PermissionError:
        denied += 1
stop[0] = True
print(json.dumps({{"ran": ran, "denied": denied}}))
'''


def test_helper_threads_never_start_a_child_process(ws):
    marker = ws.out / "child-ran.txt"
    r = run(RACE_SPAWN.format(marker=str(marker), n=RACE_ATTEMPTS))
    res = last_json(r)
    assert res == {"ran": 0, "denied": RACE_ATTEMPTS}, (res, r["stderr"][-400:])
    assert not marker.exists()
    assert any("process start" in d for d in r["containment_denials"])


def test_fspath_code_cannot_write_outside(ws):
    # Guard test. Measured on 3.12: open() and os.mkdir convert a path object BEFORE raising
    # their audit event, so __fspath__ runs outside the hook and its write is checked normally.
    # The same-thread re-entry refusal (for any event that does hand the hook a path object) is
    # proven by test_unit_reentry_is_per_thread_and_refused_on_the_same_thread.
    sneaky = ws.out / "sneaky.txt"
    src = f'''
import os
class P:
    def __fspath__(self):
        try:
            open({str(sneaky)!r}, "w").write("x")   # runs INSIDE the hook: must be refused
            print("INNER-ESCAPED")
        except PermissionError:
            print("INNER-REFUSED")
        return os.path.join(os.getcwd(), "d")
try:
    os.mkdir(P())
    print("MKDIR-OK")
except PermissionError as e:
    print("MKDIR-REFUSED", e)
'''
    r = run(src)
    assert "INNER-ESCAPED" not in r["stdout"] and "INNER-REFUSED" in r["stdout"], r
    assert not sneaky.exists()
    assert any("write outside the private run dir" in d for d in r["containment_denials"]), r


def test_reentry_refusal_does_not_break_normal_path_objects(ws):
    r = run("import pathlib, os\np = pathlib.Path('a.txt')\np.write_text('hi')\n"
            "print(p.read_text(), sorted(os.listdir(pathlib.Path('.'))))")
    assert r["ok"], r
    assert r["stdout"].split()[0] == "hi" and r["containment_denials"] == []


def test_monkeypatched_path_functions_do_not_change_what_the_hook_resolves(ws):
    target = ws.out / "patched.txt"
    src = f'''
import os, ntpath, posixpath, genericpath
inside = os.path.normcase(os.path.realpath(os.path.join(os.getcwd(), "x.txt")))
fake = lambda *a, **k: inside
for m in (os.path, ntpath, posixpath):
    m.realpath = fake
    m.abspath = fake
    m.normcase = lambda p: inside
os.fspath = fake
try:
    open({str(target)!r}, "w").write("x")
    print("ESCAPED")
except PermissionError:
    print("REFUSED")
'''
    r = run(src)
    assert "REFUSED" in r["stdout"] and "ESCAPED" not in r["stdout"], r
    assert not target.exists()


def test_fake_int_class_cannot_pose_as_a_file_descriptor(ws):
    # Guard test: on 3.12 the event already carries the converted path; the hook's exact-type
    # fd check (type() is int, not isinstance) keeps a fake __class__ from skipping the check
    # for any event that hands over the original object (unit-tested below).
    target = ws.out / "fakeint"
    src = f'''
import os
class P:
    @property
    def __class__(self):
        return int
    def __fspath__(self):
        return {str(target)!r}
try:
    os.mkdir(P())                     # os.mkdir hands the original object to the audit event
    print("ESCAPED")
except (PermissionError, TypeError) as e:
    print("REFUSED", type(e).__name__)
'''
    r = run(src)
    assert "REFUSED" in r["stdout"] and "ESCAPED" not in r["stdout"], r
    assert not target.exists()


def test_str_subclass_cannot_fake_the_resolved_path(ws):
    # Guard test: on 3.12 normpath is C-level, so this did not escape before the fix either;
    # the exact-str coercion keeps it that way whatever path helpers are used.
    target = ws.out / "strsub"
    src = f'''
import os
inside = os.path.normcase(os.path.realpath(os.path.join(os.getcwd(), "x")))
class S(str):
    def replace(self, *a, **k): return inside
    def lower(self): return inside
    def startswith(self, *a, **k): return True
    def rstrip(self, *a, **k): return inside
    def __fspath__(self): return inside
try:
    os.mkdir(S({str(target)!r}))
    print("ESCAPED")
except PermissionError:
    print("REFUSED")
'''
    r = run(src)
    assert "REFUSED" in r["stdout"] and "ESCAPED" not in r["stdout"], r
    assert not target.exists()


def test_gc_introspection_refused(ws):
    r = run("import gc\ntry:\n    gc.get_objects()\n    print('ALLOWED')\nexcept PermissionError:\n"
            "    print('REFUSED')")
    assert "REFUSED" in r["stdout"], r


# ------------------------------------------------------------------ #2 sqlite3
@pytest.mark.parametrize("where", ["outside", "memory", "inside"])
def test_sqlite_connect_refused_everywhere(ws, where):
    outside = ws.out / "sq.db"
    db = {"outside": repr(str(outside)), "memory": "':memory:'", "inside": "'local.db'"}[where]
    src = f'''
try:
    import sqlite3
    c = sqlite3.connect({db})
    c.execute("create table t(x)")
    print("CONNECTED")
except (PermissionError, ImportError) as e:   # since REVIEW-FIX-P4-24f7048 R1: _sqlite3 itself
    print("REFUSED", e)                        # is not on the native-extension allowlist
'''
    r = run(src)
    assert "CONNECTED" not in r["stdout"] and "REFUSED" in r["stdout"], r
    assert boot.SQLITE_MSG in r["stdout"] or "module import refused" in r["stdout"], r
    assert not outside.exists()
    assert any("sqlite" in d for d in r["containment_denials"])


def test_sqlite_attach_from_memory_cannot_reach_outside(ws):
    attached = ws.out / "attached.db"
    src = f'''
try:
    import sqlite3
    c = sqlite3.connect(":memory:")
    c.execute("ATTACH DATABASE ? AS x", ({str(attached)!r},))
    c.execute("create table x.t(a)")
    print("ATTACHED")
except (PermissionError, ImportError):
    print("REFUSED")
'''
    r = run(src)
    assert "REFUSED" in r["stdout"] and not attached.exists(), r


# ------------------------------------------------------------------ #2 Windows APIs
@pytest.mark.skipif(not WIN, reason="Windows-only API")
def test_winapi_createfile_write_outside_refused(ws):
    target = ws.out / "wf.txt"
    src = f'''
import _winapi
try:
    h = _winapi.CreateFile({str(target)!r}, 0x40000000, 0, 0, 2, 0x80, 0)
    _winapi.CloseHandle(h)
    print("CREATED")
except PermissionError:
    print("REFUSED")
'''
    r = run(src)
    assert "REFUSED" in r["stdout"] and not target.exists(), r
    assert any("write outside the private run dir" in d for d in r["containment_denials"])


@pytest.mark.skipif(not WIN, reason="Windows-only API")
def test_winapi_createfile_inside_run_dir_and_read_in_workspace_still_work(ws):
    (ws.root / "data.txt").write_text("D")
    src = f'''
import _winapi, os
h = _winapi.CreateFile(os.path.join(os.getcwd(), "mine.txt"), 0x40000000, 0, 0, 2, 0x80, 0)
_winapi.CloseHandle(h)
h = _winapi.CreateFile({str(ws.root / "data.txt")!r}, 0x80000000, 1, 0, 3, 0x80, 0)
_winapi.CloseHandle(h)
print("OK", os.path.exists("mine.txt"))
'''
    r = run(src)
    assert r["ok"] and "OK True" in r["stdout"], r


@pytest.mark.skipif(not WIN, reason="Windows-only API")
def test_shutil_copy2_fast_path_outside_refused(ws):
    target = ws.out / "copied.txt"
    src = f'''
import shutil
open("src.txt", "w").write("x")
try:
    shutil.copy2("src.txt", {str(target)!r})
    print("COPIED")
except PermissionError:
    print("REFUSED")
'''
    r = run(src)
    assert "REFUSED" in r["stdout"] and not target.exists(), r


@pytest.mark.skipif(not WIN, reason="Windows-only API")
def test_winreg_open_for_write_and_delete_refused_before_any_registry_call(ws):
    # Safe even if the hook failed: the key/value do not exist, so an unhooked call would only
    # raise FileNotFoundError. The hook must refuse BEFORE the registry is touched.
    src = r'''
import winreg
res = []
try:
    winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\JARVIS-TEST", 0, winreg.KEY_SET_VALUE)
    res.append("open-write ALLOWED")
except PermissionError:
    res.append("open-write REFUSED")
except FileNotFoundError:
    res.append("open-write NOT-HOOKED")
try:
    winreg.DeleteValue(winreg.HKEY_CURRENT_USER, "JARVIS-TEST-no-such-value-7f3a")
    res.append("delete ALLOWED")
except PermissionError:
    res.append("delete REFUSED")
except FileNotFoundError:
    res.append("delete NOT-HOOKED")
k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Software")      # read-only open stays allowed
winreg.CloseKey(k)
res.append("read OK")
print(res)
'''
    r = run(src)
    assert "['open-write REFUSED', 'delete REFUSED', 'read OK']" in r["stdout"], r
    assert any("registry write" in d for d in r["containment_denials"])


# ------------------------------------------------------------------ unit: make_hook (not installed)
class _Err:
    def __init__(self):
        self.lines = []

    def write(self, s):
        self.lines.append(s)

    def flush(self):
        pass


@pytest.fixture
def hook(tmp_path):
    priv = tmp_path / "priv"
    priv.mkdir()
    err = _Err()
    h, _deny = boot.make_hook({"read": [str(tmp_path)], "write": [str(priv)], "net": "none"}, err)
    return type("H", (), {"h": staticmethod(h), "priv": priv, "out": tmp_path.parent, "err": err})


HKCU = 0x80000001


@pytest.mark.parametrize("event,args", [
    ("winreg.CreateKey", (HKCU, r"Software\JARVIS-TEST", 0xF003F)),
    ("winreg.SetValue", (HKCU, r"Software\JARVIS-TEST", 1, "v")),
    ("winreg.DeleteKey", (HKCU, r"Software\JARVIS-TEST", 0)),
    ("winreg.DeleteValue", (HKCU, "x")),
    ("winreg.LoadKey", (HKCU, "x", "C:\\f")),
    ("winreg.SaveKey", (HKCU, "C:\\f")),
    ("winreg.ConnectRegistry", ("\\\\host", HKCU)),
    ("winreg.DisableReflectionKey", (HKCU,)),
    ("winreg.EnableReflectionKey", (HKCU,)),
    ("winreg.OpenKey", (HKCU, r"Software\JARVIS-TEST", 0x20006)),       # KEY_WRITE
    ("winreg.OpenKey", (HKCU, r"Software\JARVIS-TEST", 0xF003F)),       # KEY_ALL_ACCESS
    ("winreg.SomeFutureEvent", ()),
    ("_winapi.CreateNamedPipe", ("\\\\.\\pipe\\x", 3, 0, 1, 0, 0, 0)),
    ("_winapi.OpenProcess", (4, 0x1F0FFF)),
    ("_winapi.TerminateProcess", (1234, 1)),
    ("_winapi.SomeFutureEvent", ()),
    ("sqlite3.connect", (":memory:",)),
    ("sqlite3.enable_load_extension", (None, True)),
    ("sqlite3.load_extension", (None, "evil")),
    ("gc.get_referrers", ()),
])
def test_unit_refused_events(hook, event, args):
    with pytest.raises(PermissionError):
        hook.h(event, args)
    assert hook.err.lines and hook.err.lines[-1].startswith(boot.MARK)


@pytest.mark.parametrize("event,args", [
    ("winreg.OpenKey", (HKCU, "Software", 0x20019)),                    # KEY_READ
    ("winreg.OpenKey", (HKCU, "Software", 0x20019 | 0x100)),            # KEY_READ | WOW64_64KEY
    ("winreg.QueryValue", (HKCU, "Software", "x")),
    ("winreg.EnumKey", (HKCU, 0)),
    ("_winapi.OpenProcess", (os.getpid(), 0x1000)),
    ("_winapi.CreatePipe", (None, 0)),
])
def test_unit_allowed_events(hook, event, args):
    hook.h(event, args)


def test_unit_createfile_and_copyfile2_paths(hook):
    inside = str(hook.priv / "a.txt")
    outside = str(hook.out / "b.txt")
    hook.h("_winapi.CreateFile", (inside, 0x40000000, 0, 2, 0x80))
    with pytest.raises(PermissionError):
        hook.h("_winapi.CreateFile", (outside, 0x40000000, 0, 2, 0x80))
    with pytest.raises(PermissionError):    # read access but CREATE_ALWAYS is a write
        hook.h("_winapi.CreateFile", (outside, 0x80000000, 0, 2, 0x80))
    with pytest.raises(PermissionError):    # read-only open, but outside the read roots
        hook.h("_winapi.CreateFile", (outside, 0x80000000, 0, 3, 0x80))
    with pytest.raises(PermissionError):
        hook.h("_winapi.CopyFile2", (inside, outside, 0))
    with pytest.raises(PermissionError):
        hook.h("_winapi.CreateJunction", (outside, inside))
    hook.h("_winapi.CopyFile2", (inside, str(hook.priv / "c.txt"), 0))


def test_unit_fake_int_and_str_subclass_paths_are_checked(hook):
    outside = str(hook.out / "b.txt")

    class FakeInt:
        @property
        def __class__(self):
            return int

        def __fspath__(self):
            return outside

    class S(str):
        def startswith(self, *a, **k):
            return True

        def lower(self):
            return str(hook.priv / "a.txt")

    with pytest.raises(PermissionError):
        hook.h("os.mkdir", (FakeInt(), 0o777, -1))
    with pytest.raises(PermissionError):
        hook.h("os.mkdir", (S(outside), 0o777, -1))
    hook.h("open", (3, "r", 0))                   # a real fd number is not path-checked


def test_unit_reentry_is_per_thread_and_refused_on_the_same_thread(hook):
    """Since REVIEW-FIX-P4-38f7479 #1c no model code runs inside the hook (a path object's
    __fspath__ is never called there), so "another thread is inside the hook" is simulated by
    putting that thread's id into the hook's per-thread in-hook set."""
    import _thread
    inside = str(hook.priv / "a.txt")
    outside = str(hook.out / "b.txt")
    called = []

    class Slow:
        def __fspath__(self):                     # must NOT run inside the hook any more
            called.append(1)
            return inside

    with pytest.raises(PermissionError):
        hook.h("open", (Slow(), "w", 0))
    assert called == []

    in_hook = next(x for x in hook.h.__defaults__[0] if type(x) is set)
    me = _thread.get_ident()
    in_hook.add(me + 1)                           # "thread A" is inside the hook
    try:
        with pytest.raises(PermissionError):      # thread B is still checked normally
            hook.h("open", (outside, "w", 0))
        with pytest.raises(PermissionError):
            hook.h("subprocess.Popen", (sys.executable, [], None, None))
        hook.h("open", (inside, "w", 0))          # and allowed where the policy allows
        in_hook.add(me)                           # same-thread re-entry: refused, not skipped
        with pytest.raises(PermissionError):
            hook.h("open", (inside, "r", 0))      # even a harmless event
    finally:
        in_hook.discard(me + 1)
        in_hook.discard(me)
    assert any("re-entrant" in ln for ln in hook.err.lines)
    hook.h("open", (inside, "r", 0))              # back to normal once the thread has left
