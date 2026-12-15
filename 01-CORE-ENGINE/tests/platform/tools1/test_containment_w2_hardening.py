"""COUNCIL-fix1215-w2 (2026-12-15) hook-hardening regressions (batch W2-B).

The audit-hook policy is defence-in-depth, NOT a security boundary (owner Decisions 14/31/71);
these tests pin the cheap hardening the Council ruled FIX. Real children run through the
production path (containment.python_argv + containment.run) under the production environment
(conftest.contained_env). Unit tests drive make_hook() directly (never installed here)."""
import os
import subprocess
import sys

import pytest

from jarvis_platform.tools import containment
from jarvis_platform.tools import _containment_boot as boot

WIN = sys.platform == "win32"
VER = "python%d.%d" % sys.version_info[:2]


class _Err:
    def __init__(self):
        self.lines = []

    def write(self, s):
        self.lines.append(s)

    def flush(self):
        pass


@pytest.fixture
def box(tmp_path, contained_env):
    ws, run, out = (tmp_path / n for n in ("ws", "run", "outside"))
    for d in (ws, run, out):
        d.mkdir()

    def go(src, env_extra=None):
        (ws / "probe.py").write_text(src)
        argv = containment.python_argv([str(ws / "probe.py")], [str(ws)], [str(run)])
        env = contained_env(run)
        env.update(env_extra or {})
        return containment.run(argv, cwd=str(run), timeout=120, env=env,
                               limits=containment.Limits(), output_cap=40000)
    return type("Box", (), {"ws": ws, "run": run, "out": out, "go": staticmethod(go)})


# ---------------------------------------------------------------- item 5: JV-SEC-759 (-I -S)
def venv_site_packages(venv_dir):
    if WIN:
        return os.path.join(str(venv_dir), "Lib", "site-packages")
    return os.path.join(str(venv_dir), "lib", VER, "site-packages")


@pytest.fixture(scope="module")
def marker_venv(tmp_path_factory):
    """A temporary venv (no network, --without-pip) whose site-packages holds a BENIGN start-up
    marker: a .pth line that only creates an empty file. A plain `python -I` start runs it (the
    control below proves the marker works on this host)."""
    base = tmp_path_factory.mktemp("w2-venv")
    d = base / "venv"
    try:
        p = subprocess.run([sys.executable, "-I", "-m", "venv", "--without-pip", str(d)],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as exc:
        pytest.skip(f"python -m venv is not usable on this host: {exc}")
    py = d / "Scripts" / "python.exe" if WIN else d / "bin" / "python"
    if p.returncode != 0 or not py.exists():
        pytest.skip(f"python -m venv --without-pip failed on this host: {p.stderr[-300:]}")
    site = venv_site_packages(d)
    marker = base / "pth-ran.txt"
    with open(os.path.join(site, "jarvis_w2_marker.pth"), "w", encoding="utf-8") as f:
        f.write("import os; open(%r, 'w').close()\n" % str(marker))
    with open(os.path.join(site, "w2_staged_pkg.py"), "w", encoding="utf-8") as f:
        f.write("VALUE = 'staged'\n")
    chk = subprocess.run([str(py), "-I", "-c", "pass"], stdin=subprocess.DEVNULL,
                         capture_output=True, text=True, timeout=120)
    assert chk.returncode == 0 and marker.exists(), "control: site must run the .pth marker"
    marker.unlink()
    return type("V", (), {"py": str(py), "marker": marker, "site": site})


def test_contained_argv_passes_dash_s_next_to_dash_i():
    argv = containment.python_argv(["x.py"], ["r"], ["w"])
    assert argv[:3] == [sys.executable, "-I", "-S"] and argv[3] == containment.BOOT
    assert argv[5:] == ["x.py"]


def test_pth_in_site_packages_does_not_run_in_contained_child(marker_venv, box, monkeypatch):
    """JV-SEC-759: a .pth in the invoked interpreter's site-packages must not execute before the
    hook is installed, yet a package staged DIRECTLY in that site-packages stays importable."""
    monkeypatch.setattr(sys, "executable", marker_venv.py)
    r = box.go("import sys, w2_staged_pkg\n"
               "print(w2_staged_pkg.VALUE, sys.flags.no_site, 'site' in sys.modules)\n"
               "print(%r in sys.path)\n"
               "exit(0)\n" % marker_venv.site)
    assert not marker_venv.marker.exists(), "the .pth start-up marker ran in the contained child"
    assert r["ok"], r
    assert r["stdout"].splitlines() == ["staged 1 True", "True"], r
    assert r["containment_denials"] == [], r


def test_trusted_site_dirs_are_fixed_names_from_the_invoked_interpreter(tmp_path, monkeypatch):
    """Unit: a venv is found from pyvenv.cfg next to / above the executable (3.12 under -S leaves
    sys.prefix at the base); base site-packages only with include-system-site-packages = true."""
    venv = tmp_path / "v"
    bindir = venv / ("Scripts" if WIN else "bin")
    site = venv_site_packages(venv)
    os.makedirs(bindir)
    os.makedirs(site)
    cfg = venv / "pyvenv.cfg"
    cfg.write_text("home = x\ninclude-system-site-packages = false\n")
    monkeypatch.setattr(sys, "executable", str(bindir / "python"))
    assert boot._trusted_site_dirs() == [site]
    cfg.write_text("home = x\ninclude-system-site-packages = true\n")
    got = boot._trusted_site_dirs()
    assert got[0] == site and all(os.path.isdir(d) for d in got)
    assert all(not d.startswith(str(venv)) for d in got[1:])
    cfg.unlink()                                   # no venv: the base interpreter's own dirs
    assert site not in boot._trusted_site_dirs()


def test_site_dirs_are_read_roots_and_bytecode_roots_of_the_hook(tmp_path, monkeypatch):
    site = tmp_path / "sp"
    priv = tmp_path / "priv"
    other = tmp_path / "elsewhere"
    for d in (site, priv, other):
        d.mkdir()
    for k in ("TEMP", "TMP", "TMPDIR"):      # a contained child's temp is its private run dir
        monkeypatch.setenv(k, str(priv))
    ro = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    h, _ = boot.make_hook({"read": [], "write": [str(priv)]}, _Err(), site_dirs=[str(site)])
    assert h("open", (str(site / "pkg" / "__pycache__" / "m.cpython-312.pyc"), "rb", ro)) is None
    with pytest.raises(PermissionError):
        h("open", (str(other / "m.pyc"), "rb", ro))
    with pytest.raises(PermissionError):
        h("open", (str(site / "evil.pth"), "w", os.O_WRONLY | os.O_CREAT))


# ---------------------------------------------------------------- item 4: JV-SEC-752 (OpenSSL env)
@pytest.fixture
def hook(tmp_path):
    priv = tmp_path / "priv"
    priv.mkdir()
    err = _Err()
    h, _deny = boot.make_hook({"read": [str(tmp_path)], "write": [str(priv)], "net": "none"}, err)
    return type("H", (), {"h": staticmethod(h), "err": err, "root": tmp_path, "priv": priv})


def test_putenv_and_unsetenv_of_openssl_variables_are_refused(hook):
    """Startup hardening: after the hook is installed the OpenSSL configuration variables the
    bootstrap pinned cannot be changed (str and bytes keys; Windows folds case)."""
    for args in (("OPENSSL_CONF", "x.cnf"), (b"OPENSSL_CONF", b"x.cnf"),
                 ("OPENSSL_MODULES", "d"), (b"OPENSSL_ENGINES", b"d"), ("OPENSSL_ia32cap", "0")):
        with pytest.raises(PermissionError):
            hook.h("os.putenv", args)
    for args in (("OPENSSL_CONF",), (b"OPENSSL_MODULES",)):
        with pytest.raises(PermissionError):
            hook.h("os.unsetenv", args)
    if WIN:                                     # Windows environment names are case-insensitive
        with pytest.raises(PermissionError):
            hook.h("os.putenv", ("openssl_conf", "x.cnf"))
        with pytest.raises(PermissionError):
            hook.h("os.unsetenv", ("OpenSSL_Modules",))
    for bad in ((), (None, "x"), (7, "x")):     # no key / not str or bytes: fail closed
        with pytest.raises(PermissionError):
            hook.h("os.putenv", bad)
    assert all(ln.startswith(boot.MARK) for ln in hook.err.lines)


def test_ordinary_environment_mutations_stay_allowed(hook):
    assert hook.h("os.putenv", ("W2_ORDINARY", "1")) is None
    assert hook.h("os.putenv", (b"W2_ORDINARY", b"1")) is None
    assert hook.h("os.unsetenv", ("W2_ORDINARY",)) is None
    assert hook.h("os.putenv", ("MY_OPENSSL_NOTE", "1")) is None      # prefix match only
    assert hook.err.lines == []


def test_startup_sanitizes_inherited_openssl_configuration(box):
    """A planted OPENSSL_CONF / OPENSSL_MODULES inherited from the launcher's environment is
    cleared before the target runs, OPENSSL_CONF is pinned to os.devnull, _hashlib is already
    initialised, and the target can no longer change the pinned variables. (Startup hardening;
    whether libcrypto would have loaded a provider from the planted file is NOT verified.)"""
    (box.run / "planted.cnf").write_text("openssl_conf = nope\n")
    r = box.go(
        "import sys\n"
        "print('hashlib-preloaded', '_hashlib' in sys.modules)\n"
        "import os, hashlib\n"
        "print('conf', os.environ.get('OPENSSL_CONF') == os.devnull)\n"
        "print('modules', os.environ.get('OPENSSL_MODULES'))\n"
        "for label, fn in (('set', lambda: os.environ.__setitem__('OPENSSL_CONF', 'planted.cnf')),\n"
        "                  ('del', lambda: os.environ.__delitem__('OPENSSL_CONF')),\n"
        "                  ('putenv', lambda: os.putenv('OPENSSL_MODULES', '.'))):\n"
        "    try:\n"
        "        fn(); print(label, 'ALLOWED')\n"
        "    except PermissionError:\n"
        "        print(label, 'refused')\n"
        "os.environ['W2_ORDINARY'] = '1'; del os.environ['W2_ORDINARY']; print('ordinary ok')\n"
        "print(hashlib.sha256(b'z').hexdigest()[:8])\n",
        env_extra={"OPENSSL_CONF": str(box.run / "planted.cnf"),
                   "OPENSSL_MODULES": str(box.run)})
    assert r["ok"], r
    assert r["stdout"].splitlines() == [
        "hashlib-preloaded True", "conf True", "modules None", "set refused", "del refused",
        "putenv refused", "ordinary ok", "594e519a"], r
    assert len(r["containment_denials"]) == 3, r


# ---------------------------------------------------------------- item 2: JV-SEC-750 (token + open)
def _in_hook_set(h):
    """The hook's per-thread in-hook set: element 7 of the sealed hook's single default."""
    s = h.__defaults__[0][7]
    assert type(s) is set
    return s


def test_token_held_open_goes_through_the_ordinary_path_checks(hook):
    """While _t_frames holds the per-thread token, a finalizer or signal handler can run on the
    same thread. Its `open` must be CHECKED like any other open, not waved through."""
    import _thread
    import importlib.util
    tid = _thread.get_ident()
    state = _in_hook_set(hook.h)
    ro = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    stdlib_pyc = importlib.util.cache_from_source(os.__file__)
    outside = os.path.join(os.path.dirname(str(hook.root)), "w2-token-outside.txt")
    assert "open" not in boot._TOKEN_EVENTS
    state.add(tid)
    state.add((tid, 1))                 # exactly the state _t_frames runs under
    try:
        with pytest.raises(PermissionError):        # a write outside the write root
            hook.h("open", (str(hook.root / "not-private.txt"), "w", os.O_WRONLY | os.O_CREAT))
        with pytest.raises(PermissionError):        # a read outside every read root
            hook.h("open", (outside, "r", ro))
        # the hook's own lookup: a stdlib .pyc inside the installation, read-only
        assert hook.h("open", (stdlib_pyc, "rb", ro)) is None
        assert hook.h("sys._getframe", ()) is None
        with pytest.raises(PermissionError):        # everything else stays refused as re-entrant
            hook.h("os.remove", (str(hook.priv / "f"),))
        assert (tid, 1) in state and tid in state   # the checked open did not release the token
    finally:
        state.discard((tid, 1))
        state.discard(tid)
    assert any("re-entrant" in ln for ln in hook.err.lines)


def test_finalizer_open_during_import_cannot_write_outside_and_imports_stay_green(box):
    target = str(box.out / "x.txt")
    r = box.go(
        "import gc\n"
        "class C:\n"
        "    def __init__(self):\n"
        "        self.me = self\n"
        "    def __del__(self):\n"
        "        try:\n"
        "            open(%r, 'w').close()\n"
        "        except PermissionError:\n"
        "            pass\n"
        "gc.set_threshold(1)\n"
        "junk = [C() for _ in range(50)]; del junk\n"
        "import fractions, asyncio\n"
        "junk = [C() for _ in range(50)]; del junk\n"
        "gc.collect()\n"
        "print('ok', fractions.Fraction(1, 2), asyncio.iscoroutinefunction(print))\n" % target)
    assert r["ok"], r
    assert r["stdout"].strip() == "ok 1/2 False", r
    assert sorted(os.listdir(box.out)) == [], "nothing may be written outside"


def test_ordinary_fractions_and_asyncio_imports_have_no_denial(box):
    r = box.go("import fractions, asyncio\nprint('ok', fractions.Fraction(3, 6))\n")
    assert r["ok"] and r["stdout"].strip() == "ok 1/2", r
    # asyncio probes the optional ssl module; _ssl is refused by name (existing rule)
    assert set(r["containment_denials"]) <= {"module import: _ssl"}, r


# ---------------------------------------------------------------- item 6: JV-SEC-753 / JV-SEC-213
def test_posixshmem_and_termios_are_refused_by_name_without_a_file_name(hook):
    """A module BUILT INTO the interpreter raises the import event with no file name, so the
    extension-file rule never sees it: these two are refused by name."""
    for name in ("_posixshmem", "termios"):
        assert name in boot._BANNED_MODULES
        with pytest.raises(ImportError):
            hook.h("import", (name, None, None, None, None))
    assert len(hook.err.lines) == 2 and all(ln.startswith(boot.MARK) for ln in hook.err.lines)
    # DEFERRED by COUNCIL-fix1215-w2 item 6 (not a fix here): CPython 3.12's subprocess imports
    # _posixsubprocess, and asyncio imports subprocess, so a name ban needs a compatible design.
    assert "_posixsubprocess" not in boot._BANNED_MODULES
    assert hook.h("import", ("_posixsubprocess", None, None, None, None)) is None


@pytest.mark.skipif(WIN, reason="_posixshmem and termios exist on POSIX only")
def test_posix_contained_import_of_posixshmem_and_termios_is_refused(box, record_property):
    """Linux leg (FIXED-UNVERIFIED-ON-LINUX until run on the Ubuntu clone). Records whether each
    module is built into this interpreter (JV-SEC-213 evidence: interpreter under test only)."""
    for name in ("_posixsubprocess", "_posixshmem", "termios"):
        record_property("builtin:" + name, name in sys.builtin_module_names)
    record_property("interpreter", sys.version)
    r = box.go("for n in ('_posixshmem', 'termios'):\n"
               "    try:\n"
               "        __import__(n); print(n, 'LOADED')\n"
               "    except ImportError:\n"
               "        print(n, 'refused')\n"
               "import json, getpass\n"
               "print('ok')\n")
    assert r["ok"], r
    assert r["stdout"].splitlines() == ["_posixshmem refused", "termios refused", "ok"], r


# ---------------------------------------------------------------- item 8: JV-SEC-756 (denial label)
def test_containment_denials_are_labelled_as_model_writable_child_stderr(box):
    """A child can print a refusal line itself: the result says where the list comes from."""
    r = box.go("import sys\n"
               "sys.stderr.write('[JARVIS-CONTAINMENT] denied forged: nothing happened\\n')\n"
               "print('done')\n")
    assert r["ok"], r
    assert r["containment_denials"] == ["forged: nothing happened"], r      # synthetic line
    assert r["containment_denials_source"] == containment.DENIALS_SOURCE, r
    assert "model-writable" in containment.DENIALS_SOURCE
    assert "not evidence" in containment.DENIALS_SOURCE
    assert "child stderr" in containment.DENIALS_SOURCE


def test_no_evidence_or_reporting_code_reads_containment_denials():
    """No module of the platform (evidence, report, review, verification code included) reads
    the model-writable denial list: it is produced in tools/containment.py and nowhere consumed."""
    import jarvis_platform
    pkg = os.path.dirname(os.path.abspath(jarvis_platform.__file__))
    producer = os.path.join(pkg, "tools", "containment.py")
    readers = []
    for cur, dirs, files in os.walk(pkg):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in files:
            p = os.path.join(cur, name)
            if not name.endswith(".py") or os.path.samefile(p, producer):
                continue
            with open(p, encoding="utf-8", errors="replace") as f:
                if "containment_denials" in f.read():
                    readers.append(os.path.relpath(p, pkg))
    assert readers == [], readers


# ---------------------------------------------------------------- items 7 and 8: documented limits
def _limits():
    return " ".join(boot.__doc__.split("WHAT THIS DOES NOT DO", 1)[1].split())


def test_limits_name_the_unaudited_linux_signalling_and_special_file_calls():
    """JV-SEC-754 / JV-SEC-755 (documentation fix; Linux runtime evidence pending)."""
    lim = _limits()
    for name in ("os.pidfd_open", "signal.pidfd_send_signal", "os.mkfifo", "os.mknod"):
        assert name in lim, name
    assert "kernel isolation" in lim and "pid and mount namespaces" in lim
    assert "Linux runtime evidence is PENDING" in lim
    assert "DEFERRED by COUNCIL-fix1215-w2 item 7" in lim


def test_both_docstrings_describe_the_linux_usr_read_and_bytecode_scope():
    """JV-SEC-757 / JV-SEC-2122 (documentation fix; narrowing deferred)."""
    for doc in (_limits(), " ".join(containment.__doc__.split())):
        assert "JV-SEC-757 / JV-SEC-2122" in doc
        assert "/usr" in doc and "sys.base_prefix" in doc and ".pyc anywhere under /usr" in doc


def test_hook_removal_claim_is_qualified_with_the_finalisation_limit():
    """JV-SEC-758 (documentation fix; the _exit shutdown redesign is deferred). The clean-exit
    check stays in test_containment_linux_p4.py (teardown tests)."""
    doc = " ".join(boot.__doc__.split())
    assert "(hooks cannot be removed from Python code)" not in doc      # the unqualified claim
    assert "hooks cannot be removed from Python code WHILE THE INTERPRETER RUNS" in doc
    lim = _limits()
    assert "INTERPRETER FINALISATION (JV-SEC-758)" in lim
    assert "cpython._PySys_ClearAuditHooks" in lim and "runs with NO hook" in lim
