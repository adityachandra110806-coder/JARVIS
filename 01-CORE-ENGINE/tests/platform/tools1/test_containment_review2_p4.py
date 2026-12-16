"""REVIEW-FIX-P4-a4763ac regression tests (the audit-hook policy is defence-in-depth, NOT a
security boundary: owner Decision 14).

The reviewer's reproducers live UNCHANGED in review2_repro/ (x1 O_TEMPORARY, x2 ctypes
call_function, x3 closure-cell rewrite, x4 .pyd in the run dir, x5 mmap tagname) plus x7, every
known Python-level way to rewrite the hook's policy. Each runs through the production path:
containment.python_argv (the real bootstrap) + containment.run (Job Object), read root ws, write
root run, cwd run. "outside" is in neither root.
Unit tests drive make_hook() directly (never installed in the test process)."""
import dis
import json
import os
import shutil
import sys

import pytest

from jarvis_platform.tools import containment
from jarvis_platform.tools import _containment_boot as boot

WIN = sys.platform == "win32"
REPRO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "review2_repro")


@pytest.fixture
def box(tmp_path, contained_env):
    ws, run, out = (tmp_path / n for n in ("ws", "run", "outside"))
    for d in (ws, run, out):
        d.mkdir()
    for name in os.listdir(REPRO):
        if name.endswith(".py"):
            shutil.copy(os.path.join(REPRO, name), ws)
    (ws / ".jarvis_repro_box").write_text("JV-SEC-1259 box\n")   # the reproducers' guard marker
    (ws / "victim.txt").write_text("victim\n")

    def go(script, *args):
        argv = containment.python_argv([str(ws / script)] + [str(a) for a in args],
                                       [str(ws)], [str(run)])
        env = contained_env(run)      # JV-SEC-1254/1300: the production env, not os.environ
        return containment.run(argv, cwd=str(run), timeout=90, env=env,
                               limits=containment.Limits(), output_cap=20000)
    return type("Box", (), {"ws": ws, "run": run, "out": out, "go": staticmethod(go)})


# ------------------------------------------------------------ 1 HIGH: ctypes
@pytest.mark.skipif(not WIN, reason="reproducer reads python312.dll's import table (Windows)")
def test_f1_ctypes_call_function_reproducer_is_refused(box):
    r = box.go("x2_ctypes.py", box.out)
    assert r["returncode"] != 0, r
    assert "WinExec rc" not in r["stdout"], r
    assert any(d.startswith("module import: _ctypes") for d in r["containment_denials"]), r
    assert sorted(os.listdir(box.out)) == [], "nothing may be written outside the run dir"


def test_f1_every_route_to_ctypes_is_refused(box):
    (box.ws / "c.py").write_text(
        "import importlib, importlib.util, sys\n"
        "res = []\n"
        "for label, f in [\n"
        "    ('import ctypes', lambda: __import__('ctypes')),\n"
        "    ('import _ctypes', lambda: importlib.import_module('_ctypes')),\n"
        "    ('import ctypes.wintypes', lambda: importlib.import_module('ctypes.wintypes')),\n"
        "    ('spec _ctypes', lambda: importlib.util.module_from_spec(importlib.util.find_spec('_ctypes'))),\n"
        "]:\n"
        "    try:\n"
        "        f(); res.append(label + ' ALLOWED')\n"
        "    except (ImportError, PermissionError):\n"
        "        res.append(label + ' refused')\n"
        "print(res, '_ctypes' in sys.modules, 'ctypes' in sys.modules)\n")
    r = box.go("c.py")
    assert r["ok"], r
    assert "ALLOWED" not in r["stdout"] and r["stdout"].count("refused") == 4, r
    assert r["stdout"].strip().endswith("False False"), r


# ------------------------------------------------------------ 2 HIGH: policy rewrite via frames
def test_f2_closure_cell_reproducer_is_refused(box):
    r = box.go("x3_closure.py", box.out)
    assert "cells patched: 0" in r["stdout"], r
    assert "write outside run dir succeeded" not in r["stdout"], r
    assert not (box.out / "escaped_by_closure.txt").exists()
    assert sorted(os.listdir(box.out)) == []


@pytest.mark.skipif(not WIN, reason="variant script patches nt/ntpath (Windows)")
def test_f2_every_known_policy_rewrite_variant_is_refused(box):
    r = box.go("x7_variants.py", box.out)
    assert r["ok"], r
    out = r["stdout"]
    assert "traceback frames: frames_of_refusal,_t_hook " in out, out   # only the hook frame
    assert "closures: 0" in out and "cells patched: 0" in out, out
    assert "__defaults__ rewrites: 0 ok" in out and "__code__ swaps: 0 ok" in out, out
    for label in ("cells", "defaults", "code", "globals", "builtins"):
        assert f"{label}: refused" in out, out
    assert "settrace refused" in out and "gc refused" in out, out
    assert "ESCAPED" not in out
    assert sorted(os.listdir(box.out)) == []


def test_f2_hook_functions_are_sealed():
    """No template reads a global/builtin or uses a closure; the hook has none either."""
    for t in boot.SEALED_TEMPLATES:
        ops = {(i.opname, i.argval) for i in dis.get_instructions(t)
               if i.opname in ("LOAD_GLOBAL", "LOAD_NAME", "STORE_GLOBAL", "LOAD_DEREF",
                               "STORE_DEREF", "LOAD_CLOSURE", "MAKE_CELL")}
        assert ops == set(), (t.__name__, ops)
        assert not any(hasattr(c, "co_code") for c in t.__code__.co_consts), t.__name__
    h, deny = boot.make_hook({"read": [], "write": [], "net": "none"})
    for f in (h, deny):
        assert f.__closure__ is None and f.__kwdefaults__ is None
        assert f.__globals__ == {"__builtins__": {}}
        assert type(f.__defaults__[0]) is tuple


# ------------------------------------------------------------ 3 MEDIUM: O_TEMPORARY
@pytest.mark.skipif(not WIN, reason="os.O_TEMPORARY is Windows-only")
def test_f3_o_temporary_reproducer_is_refused(box):
    r = box.go("x1_otemp.py")
    assert "O_TEMPORARY open refused" in r["stdout"], r
    assert "after O_TEMPORARY read-open: True" in r["stdout"], r
    assert (box.ws / "victim.txt").exists()


# ------------------------------------------------------------ 4 MEDIUM: native extension from run dir
@pytest.mark.skipif(not WIN, reason="reproducer copies DLLs\\_lzma.pyd (Windows layout)")
def test_f4_pyd_copied_into_run_dir_is_not_loaded(box):
    r = box.go("x4_pyd.py")
    assert r["ok"], r
    assert "native load from run dir refused: ImportError" in r["stdout"], r
    assert "native module executed from run dir" not in r["stdout"], r
    assert "stdlib lzma from the install still imports" in r["stdout"], r   # install still works
    assert any("native extension load outside the Python installation" in d
               for d in r["containment_denials"]), r


# ------------------------------------------------------------ 5 MEDIUM: deny-by-default, mmap
@pytest.mark.skipif(sys.platform != "win32", reason="mmap tagname (named shared memory) is a Windows-only argument; "
                    "the POSIX mmap refusal is in test_containment_linux_p4.py")
def test_f5_mmap_tagname_reproducer_is_refused(box):
    r = box.go("x5_mmap.py")
    assert "named shared memory refused" in r["stdout"], r
    assert any("mmap" in d for d in r["containment_denials"]), r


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
    (tmp_path / "data.txt").write_text("d")
    err = _Err()
    h, _deny = boot.make_hook({"read": [str(tmp_path)], "write": [str(priv)], "net": "none"}, err)
    return type("H", (), {"h": staticmethod(h), "priv": priv, "root": tmp_path,
                          "out": tmp_path.parent, "err": err})


@pytest.mark.parametrize("event,args", [
    ("ctypes.call_function", (0x1234, ())),
    ("ctypes.cdata", (0x1234,)),
    ("ctypes.addressof", (None,)),
    ("ctypes.string_at", (0x1234, 4)),
    ("ctypes.dlopen", ("kernel32",)),
    ("ctypes.dlsym", (None, "WinExec")),
    ("mmap.__new__", (-1, 16, 0, 0)),
    ("some.future.cpython.event", ()),
    ("os.add_dll_directory", ("C:\\x",)),
    ("sys.settrace", ()),
    ("sys.setprofile", ()),
    ("sys._current_frames", ()),
    ("sys.addaudithook", ()),
    ("sys.monitoring.register_callback", (None,)),
    ("code.__new__", (None,) * 6),
    ("cpython.PyInterpreterState_New", ()),
    ("os.symlink", ("a", "b", -1)),
    ("webbrowser.open", ("http://x",)),
    ("urllib.Request", ("http://x", None, {}, "GET")),
    ("msvcrt.kbhit", ()),
    ("object.__setattr__", (lambda: 0, "__code__", None)),
    ("marshal.loads", (b"",)),        # REVIEW-FIX-P4-38f7479 #1: only the import system unmarshals
    ("marshal.load", (None,)),
    ("socket.__new__", (None, 2, 1, 0)),   # #2: net="none" creates no socket at all
])
def test_f5_unlisted_or_dangerous_events_refused(hook, event, args):
    with pytest.raises((PermissionError, ImportError)):
        hook.h(event, args)
    assert hook.err.lines and hook.err.lines[-1].startswith(boot.MARK)


@pytest.mark.parametrize("event,args", [
    ("import", ("json", None, [], [], [])),
    ("exec", (None,)),
    ("compile", (b"x", "<s>")),
    ("_thread.start_new_thread", (None, (), None)),
    ("object.__getattr__", (None, "tb_frame")),
    ("object.__setattr__", (type("K", (), {}), "__module__", "m")),   # namedtuple does this
    ("object.__setattr__", (lambda a=1: a, "__defaults__", (2,))),    # namedtuple __new__
    ("sys._getframe", ()),
    ("time.sleep", (0,)),
])
def test_f5_allowlisted_events_pass(hook, event, args):
    hook.h(event, args)


def test_f2_sealed_function_defaults_cannot_be_rewritten(hook):
    with pytest.raises(PermissionError):
        hook.h("object.__setattr__", (hook.h, "__defaults__", ((),)))
    with pytest.raises(PermissionError):
        hook.h("object.__delattr__", (hook.h, "__defaults__"))


def test_f3_o_temporary_and_other_modifying_flags_are_writes(hook):
    victim = str(hook.root / "data.txt")
    hook.h("open", (victim, "r", 0))                              # plain read: allowed
    hook.h("open", (victim, None, os.O_RDONLY | getattr(os, "O_BINARY", 0)))
    for flag in ("O_TEMPORARY", "O_SHORT_LIVED", "O_WRONLY", "O_RDWR", "O_APPEND", "O_CREAT",
                 "O_TRUNC", "O_EXCL"):
        if hasattr(os, flag):
            with pytest.raises(PermissionError):
                hook.h("open", (victim, None, getattr(os, flag)))
    with pytest.raises(PermissionError):                          # unknown bit -> write
        hook.h("open", (victim, None, 1 << 28))
    hook.h("open", (str(hook.priv / "t"), None, getattr(os, "O_TEMPORARY", 0) | os.O_CREAT))


def test_f4_native_extension_only_from_the_installation(hook):
    import _lzma   # noqa: F401  (an installed extension module)
    installed = sys.modules["_lzma"].__file__
    hook.h("import", ("_lzma", installed, None, None, None))
    for where in (hook.priv, hook.root):
        with pytest.raises(ImportError):
            hook.h("import", ("_lzma", str(where / "_lzma.pyd"), None, None, None))
    with pytest.raises(ImportError):
        hook.h("import", ("innocent", installed.replace("_lzma", "_ctypes"), None, None, None))
    with pytest.raises(ImportError):
        hook.h("import", ("_ctypes", None, [], [], []))


# ------------------------------------------------------------ 6 LOW: dir_fd
def test_f6_unresolvable_dir_fd_refused(hook):
    with pytest.raises(PermissionError):
        hook.h("os.mkdir", ("x", 0o777, 987654))
    with pytest.raises(PermissionError):
        hook.h("os.remove", ("x", 987654))
    with pytest.raises(PermissionError):
        hook.h("os.rename", ("a", "b", 987654, -1))
    hook.h("os.mkdir", (str(hook.priv / "ok"), 0o777, -1))        # no dir_fd: normal check


@pytest.mark.skipif(WIN, reason="dir_fd is POSIX-only")
def test_f6_dir_fd_resolved_against_the_directory_on_posix(hook, monkeypatch):
    out_fd = os.open(str(hook.out), os.O_RDONLY)
    in_fd = os.open(str(hook.priv), os.O_RDONLY)
    try:
        monkeypatch.chdir(hook.priv)          # cwd-relative name would be ALLOWED: must not matter
        with pytest.raises(PermissionError):
            hook.h("os.mkdir", ("x", 0o777, out_fd))
        hook.h("os.mkdir", ("x", 0o777, in_fd))
        with pytest.raises(PermissionError):  # os.open's event has no dir_fd: relative write refused
            hook.h("open", ("x", None, os.O_WRONLY | os.O_CREAT))
        with pytest.raises(PermissionError):
            hook.h("open", ("../../etc/passwd", None, os.O_RDONLY))
    finally:
        os.close(out_fd)
        os.close(in_fd)
