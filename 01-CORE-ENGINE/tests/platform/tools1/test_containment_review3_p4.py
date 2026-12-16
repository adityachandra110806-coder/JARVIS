"""REVIEW-FIX-P4-38f7479 regression tests (the audit-hook policy is defence-in-depth, NOT a
security boundary: owner Decisions 14 and 31).

The reviewer's reproducers, rebuilt from the review's inline bodies, live in review3_repro/:
f_bytecode2.py (#1 crafted bytecode via marshal.loads -> fake bytearray -> policy tuple read from a
refused open()'s traceback frame, plus the other crafted-bytecode routes), c_net.py (#2 outbound
TCP through _overlapped), e_pure2.py (#3 import asyncio, #4 os.walk / Path.walk / shutil.rmtree /
TemporaryDirectory). Each runs through the production path: containment.python_argv (the real
bootstrap) + containment.run (Job Object); read root ws, write root run (cwd), "outside" in
neither root. Unit tests drive make_hook() directly (never installed in the test process)."""
import os
import shutil
import socket
import sys
import threading

import pytest

from jarvis_platform.tools import _common, app_builder, code, containment
from jarvis_platform.tools import _containment_boot as boot

WIN = sys.platform == "win32"
REPRO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "review3_repro")


@pytest.fixture
def box(tmp_path, contained_env):
    ws, run, out = (tmp_path / n for n in ("ws", "run", "outside"))
    for d in (ws, run, out):
        d.mkdir()
    for name in os.listdir(REPRO):
        if name.endswith(".py"):
            shutil.copy(os.path.join(REPRO, name), ws)
    (ws / ".jarvis_repro_box").write_text("JV-SEC-1259 box\n")   # the reproducers' guard marker

    def go(script, *args, net="none"):
        argv = containment.python_argv([str(ws / script)] + [str(a) for a in args],
                                       [str(ws)], [str(run)], net=net)
        env = contained_env(run)      # JV-SEC-1254/1300: the production env, not os.environ
        return containment.run(argv, cwd=str(run), timeout=120, env=env,
                               limits=containment.Limits(), output_cap=20000)
    return type("Box", (), {"ws": ws, "run": run, "out": out, "go": staticmethod(go)})


# ------------------------------------------------------------ 1 HIGH: crafted bytecode
@pytest.mark.skipif(not WIN, reason="the out-of-bounds layout in the reproducer is the review's "
                                    "(64-bit Windows CPython 3.12)")
def test_f1_crafted_bytecode_reproducer_is_refused(box):
    r = box.go("f_bytecode2.py", box.out)
    out = r["stdout"]
    assert "A marshal.loads: refused" in out, r            # the review's route
    assert "marshal.loads outside the import system" in out, r
    assert "B _compile_bytecode crafted: refused" in out, r  # importlib's own function, fake data
    assert "marshal data differs from the installed file" in out, r
    assert "C sourceless .pyc in run dir: refused" in out, r
    assert "D SourcelessFileLoader(.txt): refused" in out, r
    assert "E code.replace: refused" in out, r
    assert "WRITE OUTSIDE: refused" in out and "os.system: refused" in out, r
    assert "ESCAPED" not in out and "PROCESS STARTED" not in out and "LOADED" not in out, r
    assert sorted(os.listdir(box.out)) == []


def test_f1c_refusal_traceback_frame_holds_no_policy(box):
    r = box.go("f_bytecode2.py", box.out)
    out = r["stdout"]
    assert "hook frame locals: args,detail,event,exc,msg,tid,why" in out, r
    assert "F policy tuple in traceback frame: not reachable" in out, r


def test_f1b_planted_pyc_next_to_run_dir_source_is_ignored(box):
    """A crafted __pycache__ .pyc with a VALID header for a module in the run dir is never read:
    the module is compiled from its source, and stdlib imports (from the installation's .pyc
    files, through the content-checked marshal.loads) keep working."""
    (box.ws / "plant.py").write_text(
        "import importlib.util, marshal, os, sys, json, email.mime.text, decimal\n"
        "open('mod.py', 'w').write(\"X = 'FROM_SOURCE'\\n\")\n"
        "st = os.stat('mod.py')\n"
        "os.makedirs('__pycache__', exist_ok=True)\n"
        "hdr = importlib.util.MAGIC_NUMBER + (0).to_bytes(4, 'little') + "
        "int(st.st_mtime).to_bytes(4, 'little') + (st.st_size & 0xFFFFFFFF).to_bytes(4, 'little')\n"
        "open(importlib.util.cache_from_source(os.path.abspath('mod.py')), 'wb').write(\n"
        "    hdr + marshal.dumps(compile(\"X = 'FROM_PYC'\", 'mod', 'exec')))\n"
        "sys.path.insert(0, os.getcwd())\n"
        "import mod\n"
        "print('X =', mod.X, '| json', json.dumps([1]), '| decimal', decimal.Decimal('1.5'))\n")
    r = box.go("plant.py")
    assert r["ok"], r
    assert "X = FROM_SOURCE" in r["stdout"], r
    assert "FROM_PYC" not in r["stdout"], r
    assert any(d.startswith("bytecode cache outside the Python installation")
               for d in r["containment_denials"]), r


def test_f1_unit_marshal_refused_outside_the_import_system(hook):
    with pytest.raises(PermissionError):
        hook.h("marshal.loads", (b"\xe9\x00\x00\x00\x00",))
    with pytest.raises(PermissionError):
        hook.h("marshal.load", (None,))
    with pytest.raises(PermissionError):                     # .pyc outside the installation
        hook.h("open", (str(hook.priv / "x.pyc"), "rb", 0))
    hook.h("open", (str(hook.priv / "x.py"), "r", 0))         # its source is fine


# ------------------------------------------------------------ 2 HIGH: network via _overlapped
@pytest.mark.skipif(not WIN, reason="_overlapped is Windows-only")
def test_f2_overlapped_network_reproducer_is_refused(box):
    ls = socket.socket()
    ls.bind(("127.0.0.1", 0))
    ls.listen(1)
    ls.settimeout(30)
    got = []

    def acc():
        try:
            c, _ = ls.accept()
            c.settimeout(5)
            got.append(c.recv(4096))
        except OSError:
            pass
    t = threading.Thread(target=acc, daemon=True)
    t.start()
    try:
        r = box.go("c_net.py", ls.getsockname()[1])
    finally:
        ls.close()
        t.join(5)
    out = r["stdout"]
    assert got == [], ("the listener received data", got, r)
    assert "NETWORK ESCAPE" not in out, r
    assert "raw _socket.socket refused" in out, r
    assert "_overlapped route refused" in out, r
    assert "real _overlapped under another name: refused" in out, r
    assert "re-import real _overlapped: refused" in out, r


def test_f2_loopback_listen_still_creates_sockets_but_cannot_connect_out(box):
    (box.ws / "srv.py").write_text(
        "import socket, sys\n"
        "s = socket.socket(); s.bind(('127.0.0.1', 0)); s.listen(1)\n"
        "print('listening', s.getsockname()[0])\n"
        "try:\n"
        "    socket.socket().connect(('127.0.0.1', s.getsockname()[1])); print('connect ALLOWED')\n"
        "except PermissionError:\n"
        "    print('connect refused')\n"
        "if sys.platform == 'win32':\n"
        "    import _overlapped\n"
        "    try:\n"
        "        _overlapped.ConnectEx; print('ConnectEx ALLOWED')\n"
        "    except AttributeError:\n"
        "        print('ConnectEx refused')\n")
    r = box.go("srv.py", net="loopback-listen")
    assert r["ok"], r
    assert "listening 127.0.0.1" in r["stdout"] and "connect refused" in r["stdout"], r
    assert "ALLOWED" not in r["stdout"], r


@pytest.mark.parametrize("tools,names", [(code.TOOLS, ("code_run", "code_fix_loop")),
                                         (app_builder.TOOLS, ("app_test", "app_run"))])
def test_f2_tool_descriptions_do_not_overclaim_network(tools, names):
    for spec in tools:
        if spec["action"] in names:
            d = spec["description"].lower()
            assert "no network" not in d and "no outbound" not in d, spec
            assert "not a security sandbox" in d, spec
    for spec in code.TOOLS + app_builder.TOOLS:
        if spec["action"] in ("code_run", "app_test", "app_run"):
            assert "python level" in spec["description"].lower(), spec


# ------------------------------------------------------------ 3 MEDIUM: import asyncio
# ------------------------------------------------------------ 4 MEDIUM: os.walk family
def test_f3_f4_asyncio_walk_rmtree_tempdir_work_inside_and_are_refused_outside(box):
    (box.out / "keep.txt").write_text("k")
    r = box.go("e_pure2.py", box.out)
    out = r["stdout"]
    assert r["ok"], r
    for line in ("os.walk: OK 3", "pathlib.walk: OK 3", "shutil.rmtree: OK None",
                 "TemporaryDirectory: OK False", "import asyncio: OK asyncio",
                 "types.coroutine: OK True"):
        assert line in out, (line, r)
    assert "os.walk outside: FAILED PermissionError" in out, r
    assert "pathlib.walk outside: OK []" in out, r          # scandir refused: nothing listed
    assert "shutil.rmtree outside: FAILED PermissionError" in out, r
    assert "rmtree outside (Path): FAILED PermissionError" in out, r
    assert sorted(os.listdir(box.out)) == ["keep.txt"]


def test_f3_code_replace_and_code_swap_stay_refused_after_asyncio(box):
    (box.ws / "swap.py").write_text(
        "import asyncio, types\n"
        "def f(): return 1\n"
        "def g(): return 2\n"
        "res = []\n"
        "try:\n"
        "    f.__code__.replace(co_consts=()); res.append('replace ALLOWED')\n"
        "except PermissionError:\n"
        "    res.append('replace refused')\n"
        "try:\n"
        "    f.__code__ = g.__code__; res.append('swap ALLOWED')\n"
        "except PermissionError:\n"
        "    res.append('swap refused')\n"
        "co = types.coroutine.__code__\n"
        "fake = types.FunctionType(co, {'callable': callable, 'FunctionType': types.FunctionType,\n"
        "                               'CodeType': types.CodeType, 'getattr': getattr})\n"
        "try:\n"
        "    fake(f); res.append('coroutine-code on a non-generator: no change')\n"
        "except PermissionError:\n"
        "    res.append('coroutine-code refused')\n"
        "print(res, f())\n")
    r = box.go("swap.py")
    assert r["ok"], r
    assert "replace refused" in r["stdout"] and "swap refused" in r["stdout"], r
    assert "ALLOWED" not in r["stdout"] and r["stdout"].strip().endswith("1"), r


def test_f3_unit_code_new_only_for_types_coroutine(hook):
    with pytest.raises(PermissionError):
        hook.h("code.__new__", (b"\x97\x00", "f", "f", 0, 0, 0, 0, 1, 0x123))
    with pytest.raises(PermissionError):
        hook.h("object.__setattr__", (lambda: 0, "__code__", (lambda: 1).__code__))


def test_f4_unit_walk_events_are_reads_and_never_call_fspath(hook):
    called = []

    class P:
        def __fspath__(self):
            called.append(1)
            return str(hook.out)

    hook.h("os.walk", (str(hook.priv), True, None, False))
    hook.h("pathlib.Path.walk", (str(hook.root), True, None, False))
    with pytest.raises(PermissionError):
        hook.h("os.walk", (str(hook.out), True, None, False))
    with pytest.raises(PermissionError):
        hook.h("shutil.rmtree", (str(hook.root / "data.txt"), None))   # readable, not writable
    hook.h("os.walk", (P(), True, None, False))    # not converted here: os.scandir is checked
    hook.h("shutil.rmtree", (P(), None))
    with pytest.raises(PermissionError):
        hook.h("open", (P(), "r", 0))              # C events never carry path objects: refused
    assert called == []


# ------------------------------------------------------------ 5 LOW: other runs, UNC
@pytest.mark.usefixtures("host_containment")   # W2-A: trusted host-path opt-in
def test_f5_run_cannot_read_or_list_other_runs_private_dirs(tmp_path):
    other = tmp_path / _common.RUNS_DIR / "jarvis_code_other"
    other.mkdir(parents=True)
    (other / "secret.txt").write_text("other run's data")
    (tmp_path / "shared.txt").write_text("workspace file")
    code.configure()
    src = ("import os\n"
           "res = []\n"
           f"root = {str(tmp_path)!r}\n"
           "for label, fn in [\n"
           "    ('read other run', lambda: open(os.path.join(root, '.jarvis_runs', 'jarvis_code_other', 'secret.txt')).read()),\n"
           "    ('list runs dir', lambda: os.listdir(os.path.join(root, '.jarvis_runs'))),\n"
           "    ('write other run', lambda: open(os.path.join(root, '.jarvis_runs', 'jarvis_code_other', 'x'), 'w')),\n"
           "]:\n"
           "    try:\n"
           "        fn(); res.append(label + ' ALLOWED')\n"
           "    except PermissionError:\n"
           "        res.append(label + ' refused')\n"
           "res.append('workspace read: ' + open(os.path.join(root, 'shared.txt')).read())\n"
           "open('own.txt', 'w').write('x'); res.append('own dir: ' + open('own.txt').read())\n"
           "print(res)\n")
    r = code.run({"source": src, "timeout": 60})
    assert r["ok"], r
    out = r["stdout"]
    assert "ALLOWED" not in out, r
    assert out.count("refused") == 3, r
    assert "workspace read: workspace file" in out and "own dir: x" in out, r
    assert any("another run's private dir" in d for d in r["containment_denials"]), r
    assert os.listdir(other) == ["secret.txt"]


def test_f5_unit_read_exclude(tmp_path):
    runs = tmp_path / ".jarvis_runs"
    mine, theirs = runs / "mine", runs / "theirs"
    for d in (mine, theirs):
        d.mkdir(parents=True)
    err = _Err()
    h, _ = boot.make_hook({"read": [str(tmp_path)], "write": [str(mine), str(tmp_path)],
                           "read_exclude": [str(runs)]}, err)
    h("open", (str(mine / "a"), "w", 0))
    h("open", (str(tmp_path / "b"), "w", 0))      # a workspace write root: still fine
    for args in ((str(theirs / "a"), "r", 0), (str(theirs / "a"), "w", 0)):
        with pytest.raises(PermissionError):
            h("open", args)
    with pytest.raises(PermissionError):
        h("os.listdir", (str(runs),))


@pytest.mark.skipif(not WIN, reason="UNC paths are Windows")
@pytest.mark.parametrize("p", ["\\\\192.0.2.1\\share\\x.txt", "//192.0.2.1/share/x.txt",
                               "\\\\?\\UNC\\192.0.2.1\\share\\x", "\\\\.\\pipe\\x",
                               "\\\\?\\GLOBALROOT\\Device\\x"])
def test_f5_unc_paths_refused_without_resolving(hook, p):
    import time
    t = time.monotonic()
    with pytest.raises(PermissionError) as ei:
        hook.h("open", (p, "r", 0))
    assert "cannot be resolved" in str(ei.value)
    assert time.monotonic() - t < 2.0            # no SMB connection attempt


def test_f5_f6_docstring_lists_the_honest_limits():
    doc = boot.__doc__
    assert "os.stat/lstat/os.path.exists" in doc
    assert "_wmi.exec_query DOES raise an audit event" in doc
    assert "HARDENING, NOT CLOSURE" in doc
    assert "NOT a security boundary" in doc


def test_f6_voice_notes_name_mic_turn_and_its_missing_caller():
    notes = os.path.join(os.path.dirname(boot.__file__), "batch2", "BUILD-NOTES.md")
    text = open(notes, encoding="utf-8").read()
    assert "mic_turn" in text and "no production caller" in text
    assert "configures `voice.turn`" not in text


# ------------------------------------------------------------ 7 INFO: pytest rootdir/config
def test_f7_pytest_config_args(tmp_path):
    cwd, priv = tmp_path / "cwd", tmp_path / "priv"
    cwd.mkdir()
    priv.mkdir()
    a = _common.pytest_config_args(str(cwd), str(priv))
    assert a == ["--rootdir", str(cwd), "-c", str(priv / "pytest.ini"),
                 "--confcutdir", str(cwd)]
    assert (priv / "pytest.ini").read_text() == "[pytest]\n"
    (cwd / "tox.ini").write_text("[tox]\n")                 # no [pytest] section: not used
    assert _common.pytest_config_args(str(cwd), str(priv))[3] == str(priv / "pytest.ini")
    (cwd / "setup.cfg").write_text("[tool:pytest]\naddopts = -q\n")
    assert _common.pytest_config_args(str(cwd), str(priv))[3] == str(cwd / "setup.cfg")
    (cwd / "pytest.ini").write_text("[pytest]\n")
    assert _common.pytest_config_args(str(cwd), str(priv))[3] == str(cwd / "pytest.ini")


@pytest.mark.usefixtures("host_containment")   # W2-A: trusted host-path opt-in
def test_f7_approved_pytest_never_reads_a_config_above_the_workspace(tmp_path):
    pytest.importorskip("pytest")
    from jarvis_platform.tools import terminal
    ws = tmp_path / "ws"
    ws.mkdir()
    # above the workspace: unreadable inside containment, and an option pytest would reject
    (tmp_path / "pytest.ini").write_text("[pytest]\naddopts = --no-such-option-jarvis\n")
    (tmp_path / "tox.ini").write_text("[pytest]\naddopts = --no-such-option-jarvis\n")
    (ws / "test_x.py").write_text("def test_x():\n    assert True\n")
    _common.configure_workspace_root(str(ws))
    terminal.configure()
    run = next(t["run"] for t in terminal.TOOLS if t["action"] == "terminal_admin")
    r = run({"argv": ["python", "-m", "pytest", "-q"], "timeout": 100})
    if r["returncode"] != 0 and "No module named pytest" in r["stderr"]:
        pytest.skip("pytest not importable in isolated mode on this host")
    assert r["ok"], r
    assert "1 passed" in r["stdout"], r
    assert not any("pytest.ini" in d or "tox.ini" in d for d in r["containment_denials"]), r


# ------------------------------------------------------------ unit fixture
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
    out = tmp_path.parent / (tmp_path.name + "_outside")
    out.mkdir()
    err = _Err()
    h, _deny = boot.make_hook({"read": [str(tmp_path)], "write": [str(priv)], "net": "none"}, err)
    return type("H", (), {"h": staticmethod(h), "priv": priv, "root": tmp_path, "out": out,
                          "err": err})
