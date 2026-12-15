"""AUD-1211-036 (owner Decisions 39/42): the containment layer on a clean Linux host.

The audit-hook policy is defence-in-depth, best-effort, NOT a security boundary (Decisions 14/31).
On Ubuntu 24.04 / Python 3.12.3 every contained child failed or reported a false denial because
  * the hook refused cpython.PyInterpreterState_Clear, the notification CPython raises itself at
    normal interpreter exit, and
  * stdlib modules that are built into the interpreter on Windows (_contextvars, _json, mmap,
    resource, ...) are separate lib-dynload files on Linux and were not on the extension allowlist.
These tests pin the fix AND every refusal around it: the Windows allowlist is unchanged, the POSIX
additions apply on POSIX only and only from the base interpreter's lib-dynload, and subinterpreter
creation, setrlimit, mmap and the path/process/tty extensions stay refused."""
import os
import subprocess
import sys

import pytest

from jarvis_platform.tools import _common, app_builder, containment
from jarvis_platform.tools import _containment_boot as boot

POSIX = os.name == "posix"
LABEL = "best-effort, NOT a security sandbox"
# stay refused on every platform, wherever the file lies
NEVER = ("_posixsubprocess", "_posixshmem", "termios", "grp", "readline", "_curses",
         "_curses_panel", "_lsprof", "_crypt", "_dbm", "_gdbm", "syslog", "ossaudiodev",
         "audioop", "nis", "spwd", "xxlimited", "_ctypes", "_ssl", "_sqlite3", "_tkinter",
         "_testcapi", "_xxsubinterpreters", "some_future_ext")
POSIX_SAMPLE = ("_contextvars", "_json", "resource", "mmap", "math", "_struct", "fcntl", "zlib")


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
    return type("H", (), {"h": staticmethod(h), "err": err, "root": tmp_path})


def _ext_dir_and_suffix():
    """The real stdlib extension dir of this interpreter and its file suffix, from _lzma."""
    import _lzma
    f = getattr(_lzma, "__file__", None)
    if not f:
        pytest.skip("_lzma is built into this interpreter: no stdlib extension dir to probe")
    return os.path.dirname(f), os.path.basename(f)[len("_lzma"):]


# ---------------------------------------------------------------- interpreter teardown event
def test_interpreter_teardown_event_is_allowed_and_prints_nothing(hook):
    assert hook.h("cpython.PyInterpreterState_Clear", ()) is None
    assert hook.err.lines == []


def test_a_hook_error_at_interpreter_teardown_is_discarded_by_cpython(tmp_path):
    """REVIEW-wp00a finding 4 (Decision 45): the comment at _ALLOWED_EVENTS says a hook error
    raised at cpython.PyInterpreterState_Clear changes nothing. This checks that on the
    interpreter running the tests, with a plain (uncontained) child: the hook sees the event and
    raises, yet the exit code is 0 and no traceback is printed. If a CPython version starts to
    honour the error this fails, and the allow decision must be reviewed again."""
    script = tmp_path / "teardown_probe.py"
    # the hook's inputs are bound as defaults: module globals are already cleared at teardown
    script.write_text(
        "import os, sys\n"
        "def hook(event, args, _write=os.write, _exc=RuntimeError):\n"
        "    if event == 'cpython.PyInterpreterState_Clear':\n"
        "        _write(2, b'HOOK-SAW-CLEAR\\n')\n"
        "        raise _exc('refused at teardown')\n"
        "sys.addaudithook(hook)\n"
        "print('BODY-DONE')\n", encoding="utf-8")
    p = subprocess.run([sys.executable, "-I", str(script)], stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=120)
    assert "BODY-DONE" in p.stdout
    assert "HOOK-SAW-CLEAR" in p.stderr, p.stderr      # the event did reach the hook
    assert p.returncode == 0, (p.returncode, p.stderr)
    assert "RuntimeError" not in p.stderr and "Traceback" not in p.stderr, p.stderr


def test_honest_limits_section_names_both_extension_allowlists():
    """REVIEW-wp00a finding 3: the "WHAT THIS DOES NOT DO" section must not describe the
    extension allowlist as the Windows list only."""
    limits = boot.__doc__.split("WHAT THIS DOES NOT DO", 1)[1]
    para = limits.split("NATIVE EXTENSIONS PERFORM I/O WITHOUT AUDIT EVENTS", 1)[1].split("\n  * ", 1)[0]
    assert "_STDLIB_EXT_ALLOWED;" in para and "_STDLIB_EXT_ALLOWED_POSIX" in para


@pytest.mark.parametrize("event", ["cpython.PyInterpreterState_New", "sys.addaudithook",
                                   "sys.settrace", "gc.get_objects", "cpython.some_future_event",
                                   "resource.setrlimit", "resource.prlimit", "fcntl.ioctl",
                                   "mmap.__new__", "os.fork", "os.posix_spawn",
                                   "_posixsubprocess.fork_exec", "syslog.syslog", "pty.spawn"])
def test_neighbouring_events_stay_refused(hook, event):
    with pytest.raises(PermissionError):
        hook.h(event, ())
    assert hook.err.lines and hook.err.lines[-1].startswith(boot.MARK)


# ---------------------------------------------------------------- extension allowlist (unit)
def test_windows_allowlist_is_unchanged_and_posix_list_is_pinned():
    assert boot._STDLIB_EXT_ALLOWED == frozenset({
        "_asyncio", "_bz2", "_decimal", "_elementtree", "_hashlib", "_lzma", "_multiprocessing",
        "_queue", "_socket", "_uuid", "_zoneinfo", "pyexpat", "select", "unicodedata"})
    assert boot._STDLIB_EXT_ALLOWED_POSIX == frozenset({
        "_bisect", "_blake2", "_codecs_cn", "_codecs_hk", "_codecs_iso2022", "_codecs_jp",
        "_codecs_kr", "_codecs_tw", "_contextvars", "_csv", "_datetime", "_heapq", "_json",
        "_md5", "_multibytecodec", "_opcode", "_pickle", "_random", "_sha1", "_sha2", "_sha3",
        "_statistics", "_struct", "_typing", "array", "binascii", "cmath", "fcntl", "math",
        "mmap", "resource", "zlib"})
    both = boot._STDLIB_EXT_ALLOWED | boot._STDLIB_EXT_ALLOWED_POSIX
    assert not both & boot._BANNED_MODULES
    assert not [s for s in both if s.startswith(boot._BANNED_EXT_PREFIXES)]
    assert not both & set(NEVER)


def test_posix_additions_load_only_on_posix_and_only_from_the_stdlib_extension_dir(hook):
    ext_dir, sfx = _ext_dir_and_suffix()
    for stem in POSIX_SAMPLE:
        args = ("innocent", os.path.join(ext_dir, stem + sfx), None, None, None)
        if POSIX:
            assert hook.h("import", args) is None, stem
        else:
            with pytest.raises(ImportError):        # Windows: these are built in, never files
                hook.h("import", args)
    if POSIX:
        assert hook.err.lines == []
    # the same file names anywhere else: workspace, a look-alike lib-dynload in a "venv", temp
    fake = hook.root / "venv" / "lib" / ("python%d.%d" % sys.version_info[:2]) / "lib-dynload"
    fake.mkdir(parents=True)
    for d in (str(hook.root), str(fake), os.path.dirname(ext_dir)):
        for stem in POSIX_SAMPLE + ("_lzma",):
            with pytest.raises(ImportError):
                hook.h("import", ("innocent", os.path.join(d, stem + sfx), None, None, None))


def test_path_process_and_tty_extensions_stay_refused_in_the_stdlib_extension_dir(hook):
    ext_dir, sfx = _ext_dir_and_suffix()
    for stem in NEVER:
        with pytest.raises(ImportError):
            hook.h("import", ("innocent", os.path.join(ext_dir, stem + sfx), None, None, None))
    assert all(ln.startswith(boot.MARK) for ln in hook.err.lines) and len(hook.err.lines) == len(NEVER)


@pytest.mark.skipif(not POSIX, reason="a symlinked extension dir is a POSIX layout question")
def test_posix_symlink_to_an_extension_outside_the_stdlib_dir_is_refused(hook):
    ext_dir, sfx = _ext_dir_and_suffix()
    real = hook.root / ("math" + sfx)
    real.write_bytes(b"not a real extension")
    link_dir = hook.root / "links"
    link_dir.mkdir()
    os.symlink(ext_dir, link_dir / "dyn")            # a link TO the real dir resolves inside it
    assert hook.h("import", ("m", str(link_dir / "dyn" / ("math" + sfx)), None, None, None)) is None
    os.symlink(real, link_dir / ("zlib" + sfx))      # a link to a workspace file does not
    with pytest.raises(ImportError):
        hook.h("import", ("m", str(link_dir / ("zlib" + sfx)), None, None, None))


# ---------------------------------------------------------------- real contained children
@pytest.fixture
def box(tmp_path, contained_env):
    ws = tmp_path / "ws"
    run = ws / ".jarvis_runs" / "me"
    run.mkdir(parents=True)

    def go(src):
        (ws / "probe.py").write_text(src)
        argv = containment.python_argv([str(ws / "probe.py")], [str(ws)], [str(run)],
                                       read_exclude=[str(ws / ".jarvis_runs")])
        env = contained_env(run)      # JV-SEC-1254/1300: the production env, not os.environ
        return containment.run(argv, cwd=str(run), timeout=120, env=env,
                               limits=containment.Limits(), output_cap=40000)
    return type("Box", (), {"ws": ws, "run": run, "go": staticmethod(go)})


def test_a_normal_child_exits_without_any_denial_line(box):
    r = box.go("import json, math, struct, datetime, random, heapq, bisect, hashlib, decimal\n"
               "import contextvars, pickle, csv, zlib, binascii, array, statistics, typing\n"
               "print('ok', json.dumps([math.floor(2.5), struct.calcsize('<i')]),\n"
               "      decimal.Decimal('1.5') * 2, pickle.loads(pickle.dumps(7)),\n"
               "      zlib.decompress(zlib.compress(b'x')), contextvars.ContextVar('v').get(1))\n")
    assert r["ok"], r
    assert r["stdout"].strip() == "ok [2, 4] 3.0 7 b'x' 1", r
    assert r["containment_denials"] == [] and boot.MARK not in r["stderr"], r
    assert r["containment"] == LABEL


@pytest.mark.skipif(not POSIX, reason="resource, fcntl and the lib-dynload layout are POSIX-only")
def test_posix_resource_mmap_fcntl_load_but_their_dangerous_calls_stay_refused(box):
    r = box.go(
        "import resource, mmap, fcntl, os\n"
        "print('cpu', resource.getrlimit(resource.RLIMIT_CPU)[0])\n"
        "def attempt(label, fn):\n"
        "    try:\n"
        "        fn(); print(label, 'ALLOWED')\n"
        "    except PermissionError:\n"
        "        print(label, 'refused')\n"
        "attempt('setrlimit', lambda: resource.setrlimit(resource.RLIMIT_CPU, (1, 1)))\n"
        "attempt('mmap', lambda: mmap.mmap(-1, 4096))\n"
        "fd = os.open(os.path.abspath('f.bin'), os.O_RDWR | os.O_CREAT)\n"
        "attempt('ioctl', lambda: fcntl.ioctl(fd, 0))\n"
        "fcntl.flock(fd, fcntl.LOCK_EX); print('flock ok')\n"
        "for name in ('termios', 'readline', '_posixshmem', '_curses', '_lsprof'):\n"
        "    try:\n"
        "        __import__(name); print(name, 'LOADED')\n"
        "    except ImportError:\n"
        "        print(name, 'refused-or-absent')\n")
    out = r["stdout"].split("\n")
    assert r["ok"], r
    assert out[0] == "cpu %d" % containment.Limits().cpu_seconds, r
    assert out[1:5] == ["setrlimit refused", "mmap refused", "ioctl refused", "flock ok"], r
    assert " ALLOWED" not in r["stdout"], r
    # a module that is a lib-dynload FILE on this host must have been refused by the hook; one
    # that is built into this interpreter loads without a file (nothing the hook can refuse)
    dyn, _sfx = _ext_dir_and_suffix()
    for name in ("termios", "readline", "_posixshmem", "_curses", "_lsprof"):
        if any(f.startswith(name + ".") for f in os.listdir(dyn)):
            assert f"{name} refused-or-absent" in r["stdout"], (name, r)
    assert not any("PyInterpreterState" in d for d in r["containment_denials"]), r


# ---------------------------------------------------------------- contained pytest from a venv
@pytest.fixture(scope="module")
def venv_python(tmp_path_factory):
    """A venv like the deployment layout (HARDWARE_RUNBOOK Stage 4: the daemon runs from a venv
    that holds pytest). No network: the venv is made --without-pip, and pytest and its
    dependencies are STAGED DIRECTLY (copied) into its site-packages from the directories this
    test session imported them from (a stand-in for `pip install pytest` into the venv).
    JV-SEC-759: the contained launcher passes -S, so nothing reachable only through a .pth file
    is importable any more; the earlier .pth stand-in would not be seen."""
    import shutil
    if not POSIX:
        pytest.skip("the Windows test session already runs from a venv (existing tests cover it)")
    d = tmp_path_factory.mktemp("venv-host") / "venv"
    try:
        p = subprocess.run([sys.executable, "-I", "-m", "venv", "--without-pip", str(d)],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as exc:
        pytest.skip(f"python -m venv is not usable on this host: {exc}")
    py = d / "bin" / "python"
    if p.returncode != 0 or not py.exists():
        pytest.skip(f"python -m venv --without-pip failed on this host: {p.stderr[-300:]}")
    site = d / "lib" / ("python%d.%d" % sys.version_info[:2]) / "site-packages"
    import _pytest
    import iniconfig
    import packaging
    import pluggy
    for mod in (pytest, _pytest, pluggy, iniconfig, packaging):
        src = os.path.abspath(mod.__file__)
        if os.path.basename(src) == "__init__.py":
            shutil.copytree(os.path.dirname(src), site / mod.__name__,
                            ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy(src, site)
    assert not [n for n in os.listdir(site) if n.endswith(".pth")], "no .pth stand-in any more"
    # -I -S: importable WITHOUT the site module, i.e. really staged in the venv's own directory
    chk = subprocess.run([str(py), "-I", "-S", "-c",
                          "import sys; sys.path.append(%r); import pytest" % str(site)],
                         stdin=subprocess.DEVNULL,
                         capture_output=True, text=True, timeout=120)
    if chk.returncode != 0:
        pytest.skip(f"pytest not importable in the test venv: {chk.stderr[-300:]}")
    return str(py)


def test_posix_contained_pytest_runs_from_a_venv_and_keeps_its_refusals(venv_python, tmp_path,
                                                                        monkeypatch):
    root = tmp_path / "ws"
    root.mkdir()
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET")
    _common.configure_workspace_root(str(root))
    monkeypatch.setattr(sys, "executable", venv_python)     # what the daemon would run from
    try:
        app_builder.scaffold({"name": "demo", "description": "demo"})
        (root / "demo" / "test_net.py").write_text(
            "import socket, subprocess, pytest\n"
            "def test_no_net():\n"
            "    with pytest.raises(PermissionError):\n"
            "        socket.create_connection(('127.0.0.1', 9), timeout=1)\n"
            "def test_no_outside_read():\n"
            "    with pytest.raises(PermissionError):\n"
            f"        open({str(secret)!r}).read()\n"
            "def test_no_process_start():\n"
            "    with pytest.raises(PermissionError):\n"
            "        subprocess.run(['/bin/true'])\n")
        r = app_builder.test({"name": "demo"})
    finally:
        app_builder.configure()
    assert r["ok"], r
    assert "4 passed" in r["stdout"] and r["containment"] == LABEL, r
    assert not any("PyInterpreterState" in d or "native extension load" in d
                   for d in r["containment_denials"]), r


def test_posix_terminal_pytest_runs_from_a_venv_under_dash_s(venv_python, tmp_path, monkeypatch):
    """JV-SEC-759, the second real pytest path: the approved terminal_admin `python -m pytest`
    started from a venv whose pytest is staged directly (the launcher passes -I -S)."""
    from jarvis_platform.tools import terminal
    root = tmp_path / "ws"
    root.mkdir()
    _common.configure_workspace_root(str(root))
    monkeypatch.setattr(sys, "executable", venv_python)
    (root / "test_t.py").write_text("import sys\n"
                                    "def test_t():\n"
                                    "    assert sys.flags.no_site == 1\n")
    admin = [t["run"] for t in terminal.TOOLS if t["action"] == "terminal_admin"][0]
    terminal.configure()
    r = admin({"argv": ["python", "-m", "pytest", "-q"], "timeout": 100})
    assert r["ok"], r
    assert "1 passed" in r["stdout"] and r["containment"] == LABEL, r
