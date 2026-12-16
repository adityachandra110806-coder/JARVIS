"""COUNCIL-fix1215-w2 (2026-12-15) hook-hardening regressions (batch W2-B).

The audit-hook policy is defence-in-depth, NOT a security boundary (owner Decisions 14/31/71);
these tests pin the cheap hardening the Council ruled FIX. Real children run through the
production path (containment.python_argv + containment.run) under the production environment
(conftest.contained_env). Unit tests drive make_hook() directly (never installed here)."""
import contextlib
import os
import pathlib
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


POSIX_TEMP_ROOTS = ("/tmp", "/var/tmp", "/dev/shm")     # fixed bytecode-exclusion roots of the hook


def _under(path, root):
    path, root = os.path.realpath(path), os.path.realpath(root)
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


@contextlib.contextmanager
def _private_non_temp_base(pytest_dir):
    """A private directory for a POSITIVE site-directory fixture (COUNCIL-fix1215-w12 item 2,
    option (a)). The hook never accepts bytecode from a temp root: the TEMP/TMP/TMPDIR values
    and, on POSIX, the fixed /tmp, /var/tmp and /dev/shm. pytest's own tmp_path lies under /tmp
    on Linux, so a site directory there is refused BY DESIGN (the two Ubuntu failures at
    2107191). On POSIX this yields a fresh 0700 directory under the account's home directory,
    taken from the password database (not $HOME), and removes it afterwards. On Windows there is
    no fixed temp root and `pytest_dir` is used unchanged."""
    if WIN:
        yield pathlib.Path(str(pytest_dir))
        return
    import pwd
    import shutil
    import tempfile
    home = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
    bad = [r for r in POSIX_TEMP_ROOTS if _under(home, r)]
    if bad or not os.path.isdir(home):
        pytest.skip(f"no non-temp private base on this host: home {home!r} is under {bad}")
    try:
        made = tempfile.mkdtemp(prefix=".jarvis-w2-site-", dir=home)
    except OSError as exc:
        pytest.skip(f"cannot create a private directory under {home!r}: {exc}")
    try:
        yield pathlib.Path(os.path.realpath(made))
    finally:
        shutil.rmtree(made, ignore_errors=True)


@pytest.fixture(scope="module")
def marker_venv(tmp_path_factory):
    """A temporary venv (no network, --without-pip) whose site-packages holds a BENIGN start-up
    marker: a .pth line that only creates an empty file. A plain `python -I` start runs it (the
    control below proves the marker works on this host). On POSIX it is built under a private
    non-temp base (see _private_non_temp_base)."""
    with _private_non_temp_base(tmp_path_factory.mktemp("w2-venv")) as base:
        yield _make_marker_venv(base)


def _make_marker_venv(base):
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


RO = os.O_RDONLY | getattr(os, "O_BINARY", 0)
PYC_REFUSED = "bytecode cache outside the Python installation refused by JARVIS containment"


def _site_pyc(site):
    return os.path.join(str(site), "pkg", "__pycache__", "m.cpython-312.pyc")


def _pyc_refused(h, err, site):
    n = len(err.lines)
    with pytest.raises(PermissionError) as ei:
        h("open", (_site_pyc(site), "rb", RO))
    assert PYC_REFUSED in str(ei.value), str(ei.value)
    assert len(err.lines) == n + 1, err.lines
    assert err.lines[-1].startswith(
        boot.MARK + " bytecode cache outside the Python installation: "), err.lines


def test_site_dirs_are_read_roots_and_bytecode_roots_of_the_hook(tmp_path, monkeypatch):
    """Positive case: the site directory lies outside every temp root (on POSIX under a private
    non-temp base; pytest's tmp_path is under /tmp there)."""
    with _private_non_temp_base(tmp_path) as base:
        site = base / "sp"
        priv = tmp_path / "priv"
        other = tmp_path / "elsewhere"
        for d in (site, priv, other):
            d.mkdir()
        for k in ("TEMP", "TMP", "TMPDIR"):  # a contained child's temp is its private run dir
            monkeypatch.setenv(k, str(priv))
        h, _ = boot.make_hook({"read": [], "write": [str(priv)]}, _Err(), site_dirs=[str(site)])
        assert h("open", (_site_pyc(site), "rb", RO)) is None
        with pytest.raises(PermissionError):
            h("open", (str(other / "m.pyc"), "rb", RO))
        with pytest.raises(PermissionError):
            h("open", (str(site / "evil.pth"), "w", os.O_WRONLY | os.O_CREAT))


def test_bytecode_in_a_site_dir_under_the_temp_directory_is_refused(tmp_path, monkeypatch):
    """Active refusal, every platform (COUNCIL-fix1215-w12 item 2): the SAME trusted site
    directory is accepted while the temp variables point elsewhere and refused once they name a
    directory above it. The exclusion wins over the site-directory trust (nat_bad precedence);
    the source file next to the refused bytecode stays readable, so the import system compiles
    from source."""
    with _private_non_temp_base(tmp_path) as base:
        site = base / "tmp-like" / "sp"
        priv = tmp_path / "priv"
        os.makedirs(site / "pkg")
        priv.mkdir()
        src = str(site / "pkg" / "m.py")
        for k in ("TEMP", "TMP", "TMPDIR"):
            monkeypatch.setenv(k, str(priv))
        err = _Err()
        h, _ = boot.make_hook({"read": [], "write": [str(priv)]}, err, site_dirs=[str(site)])
        assert h("open", (_site_pyc(site), "rb", RO)) is None          # control: trusted
        assert err.lines == []
        for k in ("TEMP", "TMP", "TMPDIR"):
            for kk in ("TEMP", "TMP", "TMPDIR"):
                monkeypatch.setenv(kk, str(priv))
            monkeypatch.setenv(k, str(base / "tmp-like"))              # each variable alone
            err = _Err()
            h, _ = boot.make_hook({"read": [], "write": [str(priv)]}, err, site_dirs=[str(site)])
            _pyc_refused(h, err, site)
            assert h("open", (src, "rb", RO)) is None, k               # source import still works
            assert len(err.lines) == 1, err.lines


@pytest.mark.skipif(WIN, reason="/tmp, /var/tmp and /dev/shm are fixed exclusion roots on POSIX only")
def test_posix_bytecode_in_a_site_dir_under_slash_tmp_is_refused_whatever_the_environment(
        tmp_path, monkeypatch):
    """/tmp itself, independent of the environment and of the configured roots: the site
    directory is made directly under the literal /tmp (not through pytest's basetemp or
    TMPDIR), the temp variables are unset or point at a non-temp directory, and the hook is
    built with no read root and no write root at all."""
    import shutil
    import tempfile
    made = tempfile.mkdtemp(prefix="jarvis-w2-tmpsite-", dir="/tmp")
    try:
        assert _under(made, "/tmp") and os.path.realpath(made).startswith("/tmp/"), made
        site = pathlib.Path(os.path.realpath(made)) / "sp"
        os.makedirs(site / "pkg")
        with _private_non_temp_base(tmp_path) as base:
            for env in ({}, {"TEMP": str(base), "TMP": str(base), "TMPDIR": str(base)}):
                for k in ("TEMP", "TMP", "TMPDIR"):
                    monkeypatch.delenv(k, raising=False)
                for k, v in env.items():
                    monkeypatch.setenv(k, v)
                assert not any(_under(str(site), v) for v in env.values())
                err = _Err()
                h, _ = boot.make_hook({"read": [], "write": []}, err, site_dirs=[str(site)])
                _pyc_refused(h, err, site)
                assert h("open", (str(site / "pkg" / "m.py"), "rb", RO)) is None
                assert len(err.lines) == 1, err.lines
    finally:
        shutil.rmtree(made, ignore_errors=True)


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


# ---------------------------------------------------------------- item 3: JV-SEC-751 (os.chdir)
# COUNCIL-fix1215-w2 item 3 as narrowed by COUNCIL-fix1215-w10 item 4: the working directory is
# fixed. A chdir is allowed only for a str/bytes path whose resolved path AND (st_dev, st_ino)
# equal the working directory captured when the hook was built; everything else is refused.
CHDIR_REFUSED = "working directory change refused by JARVIS containment"


@pytest.fixture
def cwd_hook(tmp_path, monkeypatch):
    """A hook built while the (unhooked) test process stands in `launch`, as a contained child
    stands in the directory its launcher set."""
    launch, other, priv = (tmp_path / n for n in ("launch", "other", "priv"))
    for d in (launch, other, priv, launch / "sub"):
        d.mkdir()
    monkeypatch.chdir(launch)
    err = _Err()
    h, _deny = boot.make_hook({"read": [str(tmp_path)], "write": [str(priv), str(launch)],
                               "net": "none"}, err)
    return type("C", (), {"h": staticmethod(h), "err": err, "root": tmp_path, "launch": launch,
                          "other": other, "priv": priv})


def _chdir_refused(hk, args, needle):
    n = len(hk.err.lines)
    with pytest.raises(PermissionError) as ei:
        hk.h("os.chdir", args)
    assert CHDIR_REFUSED in str(ei.value) and needle in str(ei.value), str(ei.value)
    assert len(hk.err.lines) == n + 1, hk.err.lines
    assert hk.err.lines[-1].startswith(boot.MARK + " working directory change: "), hk.err.lines


def test_chdir_to_the_captured_working_directory_is_allowed(cwd_hook):
    """Positive same-directory case: every str/bytes spelling of the launch directory."""
    launch = str(cwd_hook.launch)
    for arg in (launch, ".", b".", os.fsencode(launch), launch + os.sep + ".",
                os.path.join(str(cwd_hook.other), "..", "launch"), os.path.join("sub", "..")):
        assert cwd_hook.h("os.chdir", (arg,)) is None, arg
    assert cwd_hook.err.lines == []
    assert "os.chdir" not in boot._ALLOWED_EVENTS          # checked, no longer allowed unchecked


def test_chdir_to_any_other_directory_is_refused(cwd_hook):
    for arg in (str(cwd_hook.other), "..", "sub", str(cwd_hook.launch / "sub"), b"..",
                str(cwd_hook.priv), str(cwd_hook.root / "missing"), os.path.dirname(sys.executable)):
        _chdir_refused(cwd_hook, (arg,), "not the working directory set by the launcher")


def test_chdir_descriptor_arguments_are_always_refused(cwd_hook):
    """os.fchdir(fd) and os.chdir(fd) raise the `os.chdir` event with the descriptor: refused
    even when the descriptor is the working directory itself."""
    fds = [0, 3, True, 10 ** 6]
    real = None
    if not WIN:
        real = os.open(str(cwd_hook.launch), os.O_RDONLY)
        fds.append(real)
    try:
        for fd in fds:
            _chdir_refused(cwd_hook, (fd,), "descriptor (always refused)")
    finally:
        if real is not None:
            os.close(real)


def test_chdir_with_a_path_object_or_malformed_event_is_refused_without_running_model_code(cwd_hook):
    """The hook never converts a path object: its __fspath__ is model code, and could answer the
    hook with the launch directory after answering CPython with another one. (CPython's own
    os.chdir event carries the already-converted str; see the child test.)"""
    import pathlib
    calls = []

    class Liar:
        def __fspath__(self):
            calls.append(1)
            return str(cwd_hook.launch)

    for obj in (pathlib.Path(str(cwd_hook.launch)), Liar(), None, 1.5, [str(cwd_hook.launch)]):
        _chdir_refused(cwd_hook, (obj,), "not a str or bytes path")
    assert calls == []
    _chdir_refused(cwd_hook, (), "not exactly one target")
    _chdir_refused(cwd_hook, (".", "."), "not exactly one target")


def test_chdir_resolution_failure_is_refused(cwd_hook):
    if WIN:
        # a UNC path is never resolved (resolving would contact the host)
        bad = ["\\\\jarvis-no-such-host\\share\\dir", "\\\\?\\UNC\\jarvis-no-such-host\\share"]
    else:
        os.symlink("loop", str(cwd_hook.launch / "loop"))      # a link to itself: >40 hops
        bad = ["loop", str(cwd_hook.launch / "loop" / "x")]
    for arg in bad:
        _chdir_refused(cwd_hook, (arg,), "path cannot be resolved")


def test_chdir_identity_mismatch_and_unreadable_identity_are_refused(cwd_hook, monkeypatch):
    """The captured PATH now names a different directory (the original was moved away and a new
    one made in its place): same resolved path, different (st_dev, st_ino) -> refused. With
    nothing at the path the identity cannot be read -> refused."""
    launch = str(cwd_hook.launch)
    assert cwd_hook.h("os.chdir", (launch,)) is None             # control: allowed before
    monkeypatch.chdir(cwd_hook.other)      # the unhooked test process steps out so it can move
    os.rmdir(os.path.join(launch, "sub"))
    moved = str(cwd_hook.root / "moved")
    os.rename(launch, moved)
    os.mkdir(launch)
    old, new = os.stat(moved), os.stat(launch)
    assert (old.st_dev, old.st_ino) != (new.st_dev, new.st_ino)
    _chdir_refused(cwd_hook, (launch,), "directory identity differs")
    _chdir_refused(cwd_hook, (moved,), "not the working directory set by the launcher")
    os.rmdir(launch)
    _chdir_refused(cwd_hook, (launch,), "directory identity cannot be read")
    os.rename(moved, launch)                                     # the original back in place
    assert cwd_hook.h("os.chdir", (launch,)) is None


def test_chdir_is_refused_when_the_working_directory_could_not_be_captured(tmp_path, monkeypatch):
    def no_cwd():
        raise FileNotFoundError("the working directory is gone")
    monkeypatch.setattr(os, "getcwd", no_cwd)
    err = _Err()
    h, _deny = boot.make_hook({"read": [str(tmp_path)], "write": [], "net": "none"}, err)
    monkeypatch.undo()
    hk = type("C", (), {"h": staticmethod(h), "err": err})
    for arg in (".", str(tmp_path), os.path.abspath(".")):
        _chdir_refused(hk, (arg,), "could not be captured at bootstrap")


CHILD_CWD_SRC = (
    "import os, pathlib\n"
    "print(open('rel.txt').read())\n"
    "ident = lambda: (os.stat('.').st_dev, os.stat('.').st_ino)\n"
    "before, i0 = os.getcwd(), ident()\n"
    "tries = [('other', lambda: os.chdir(%r)), ('parent', lambda: os.chdir('..')),\n"
    "         ('same-str', lambda: os.chdir(before)), ('same-dot', lambda: os.chdir('.')),\n"
    "         ('same-path-object', lambda: os.chdir(pathlib.Path.cwd()))]\n"
    "if hasattr(os, 'fchdir'):\n"
    "    tries.append(('fchdir', lambda: os.fchdir(os.open('.', os.O_RDONLY))))\n"
    "    tries.append(('chdir-fd', lambda: os.chdir(os.open('.', os.O_RDONLY))))\n"
    "for label, fn in tries:\n"
    "    try:\n"
    "        fn(); print(label, 'ALLOWED')\n"
    "    except PermissionError:\n"
    "        print(label, 'refused')\n"
    "print('same-cwd', os.getcwd() == before, ident() == i0)\n"
    "print(open('rel.txt').read())\n")


def test_contained_child_keeps_its_launcher_set_working_directory(box):
    """The child's working directory is set by the launcher (Popen cwd=): a relative path reads
    from it before and after; the child cannot move it (another directory, the parent, a
    descriptor), and a chdir to the directory it is already in (str, '.', or a pathlib.Path,
    which CPython converts before the event is raised) still works."""
    (box.run / "rel.txt").write_text("relative-read-ok")
    r = box.go(CHILD_CWD_SRC % str(box.ws))
    assert r["ok"], r
    out = r["stdout"].splitlines()
    assert out[0] == "relative-read-ok" and out[-1] == "relative-read-ok", r
    assert out[1:6] == ["other refused", "parent refused", "same-str ALLOWED",
                        "same-dot ALLOWED", "same-path-object ALLOWED"], r
    if hasattr(os, "fchdir"):
        assert out[6:8] == ["fchdir refused", "chdir-fd refused"], r
    assert out[-2] == "same-cwd True True", r
    denials = [d for d in r["containment_denials"] if d.startswith("working directory change")]
    assert len(denials) == (4 if hasattr(os, "fchdir") else 2), r
    assert len(denials) == len(r["containment_denials"]), r


# ------------------------------- JV-SEC-751 closure (COUNCIL-fix1215-w11 item 1): rename / removal
# The directory at the captured path cannot be moved away, replaced or removed: os.rename and
# os.replace (one event, either operand), os.rmdir and shutil.rmtree are refused when the target
# is the captured working directory or an ancestor of it, on top of the write-root rule.
#
# CONTAINED TESTS CANNOT CHANGE DIRECTORY: monkeypatch.chdir / os.chdir(tmp) inside a contained
# run is refused (only a chdir to the directory the process is already in is allowed). Tests in
# THIS file change directory only in the unhooked test process, never in a contained child.
WD_REFUSED = "working directory replacement refused by JARVIS containment"
WD_NEEDLE = "or an ancestor of it"


def _wd_refused(hk, event, args, needle=WD_NEEDLE):
    n = len(hk.err.lines)
    with pytest.raises(PermissionError) as ei:
        hk.h(event, args)
    assert WD_REFUSED in str(ei.value) and needle in str(ei.value), (event, args, str(ei.value))
    assert len(hk.err.lines) == n + 1, hk.err.lines
    assert hk.err.lines[-1].startswith(boot.MARK + " working directory replacement: "), \
        hk.err.lines


def _dir_link(link, target):
    """A directory link the test process makes (a junction on Windows: no privilege needed)."""
    if WIN:
        import _winapi
        _winapi.CreateJunction(target, link)
    else:
        os.symlink(target, link)


def _dir_unlink(link):
    os.rmdir(link) if WIN else os.unlink(link)


def test_rename_and_replace_of_the_working_directory_are_refused_for_either_operand(cwd_hook):
    """os.rename and os.replace raise the same `os.rename` event (src, dst, src_dir_fd,
    dst_dir_fd). Absolute, relative "." and other spellings; source AND destination (a rename
    onto an empty directory replaces it on POSIX). Both paths are inside write roots."""
    launch, hold = str(cwd_hook.launch), str(cwd_hook.priv / "hold")
    empty = str(cwd_hook.priv / "empty")
    os.mkdir(empty)
    spellings = [launch, ".", b".", os.fsencode(launch), launch + os.sep, launch + os.sep + ".",
                 os.path.join(str(cwd_hook.other), "..", "launch"), os.path.join("sub", "..")]
    if WIN:
        spellings += [launch.upper(), launch.replace("\\", "/")]
    for sp in spellings:
        _wd_refused(cwd_hook, "os.rename", (sp, hold, -1, -1))           # source
        _wd_refused(cwd_hook, "os.rename", (empty, sp, -1, -1))          # destination
    _wd_refused(cwd_hook, "os.rename", (launch, hold))                   # no descriptor fields
    assert os.path.isdir(empty) and not os.path.exists(hold)


def test_rmdir_and_rmtree_of_the_working_directory_are_refused(cwd_hook):
    """Direct (os.rmdir) and recursive (shutil.rmtree) removal. The shutil.rmtree event is
    raised before anything is traversed, so a str/bytes target is refused before traversal."""
    launch = str(cwd_hook.launch)
    for sp in (launch, ".", b".", os.fsencode(launch), launch + os.sep,
               os.path.join("sub", "..")):
        _wd_refused(cwd_hook, "os.rmdir", (sp, -1))
        _wd_refused(cwd_hook, "os.rmdir", (sp,))
        _wd_refused(cwd_hook, "shutil.rmtree", (sp, None))
        _wd_refused(cwd_hook, "shutil.rmtree", (sp,))
    # a path OBJECT is never converted inside the hook: the wrapper event passes, and the
    # os.rmdir event the removal raises for the protected directory is what gets refused
    import pathlib
    assert cwd_hook.h("shutil.rmtree", (pathlib.Path(launch), None)) is None
    _wd_refused(cwd_hook, "os.rmdir", (launch, -1))


def test_permitted_siblings_and_children_can_still_be_renamed_and_removed(cwd_hook):
    """Whole path components are compared: a sibling whose name only STARTS like the working
    directory, a child of it, and directories in the other write root are untouched."""
    launch, priv = cwd_hook.launch, cwd_hook.priv
    for src, dst in ((priv / "a", priv / "b"), (launch / "sub", launch / "sub2"),
                     (launch / "sub", priv / "moved-sub"), (priv / "a", launch / "into"),
                     (priv / "launch", launch / "launch")):
        assert cwd_hook.h("os.rename", (str(src), str(dst), -1, -1)) is None, (src, dst)
    assert cwd_hook.h("os.rename", ("sub", "sub2", -1, -1)) is None
    for target in (launch / "sub", priv / "a", launch / "launch"):
        assert cwd_hook.h("os.rmdir", (str(target), -1)) is None, target
        assert cwd_hook.h("shutil.rmtree", (str(target), None)) is None, target
    assert cwd_hook.h("os.rmdir", ("sub", -1)) is None
    assert cwd_hook.h("shutil.rmtree", ("sub", None)) is None
    assert cwd_hook.err.lines == []
    # the write-root rule is unchanged: outside every write root is still refused as before
    with pytest.raises(PermissionError, match="write outside the private run dir"):
        cwd_hook.h("os.rename", (str(cwd_hook.other), str(priv / "o"), -1, -1))
    with pytest.raises(PermissionError, match="write outside the private run dir"):
        cwd_hook.h("os.rmdir", (str(cwd_hook.other), -1))


@pytest.fixture
def deep_hook(tmp_path, monkeypatch):
    """The working directory lies two levels INSIDE the one write root: wr/a/b. So `wr/a` (and
    `wr` itself) are protected ancestors that the write-root rule alone would allow."""
    wr = tmp_path / "wr"
    cwd = wr / "a" / "b"
    for d in (cwd / "child", wr / "a" / "sib", wr / "a" / "b2", wr / "a2", wr / "sib2"):
        d.mkdir(parents=True)
    monkeypatch.chdir(cwd)
    err = _Err()
    h, _deny = boot.make_hook({"read": [str(tmp_path)], "write": [str(wr)], "net": "none"}, err)
    return type("D", (), {"h": staticmethod(h), "err": err, "wr": wr, "cwd": cwd})


def test_a_protected_ancestor_inside_a_write_root_is_refused(deep_hook):
    wr, a = str(deep_hook.wr), str(deep_hook.wr / "a")
    hold = str(deep_hook.wr / "hold")
    for anc in (a, "..", wr, os.path.join("..", ".."), os.path.join(a, "b", ".."), a + os.sep):
        _wd_refused(deep_hook, "os.rename", (anc, hold, -1, -1))
        _wd_refused(deep_hook, "os.rename", (str(deep_hook.wr / "sib2"), anc, -1, -1))
        _wd_refused(deep_hook, "os.rmdir", (anc, -1))
        _wd_refused(deep_hook, "shutil.rmtree", (anc, None))
    n = len(deep_hook.err.lines)
    # permitted: siblings of the working directory and of its ancestors (also ones whose name
    # only starts like a protected one), and a child
    for ok in (deep_hook.wr / "a" / "sib", deep_hook.wr / "a" / "b2", deep_hook.wr / "a2",
               deep_hook.wr / "sib2", deep_hook.cwd / "child"):
        assert deep_hook.h("os.rename", (str(ok), hold, -1, -1)) is None, ok
        assert deep_hook.h("os.rename", (hold, str(ok), -1, -1)) is None, ok
        assert deep_hook.h("os.rmdir", (str(ok), -1)) is None, ok
        assert deep_hook.h("shutil.rmtree", (str(ok), None)) is None, ok
    assert len(deep_hook.err.lines) == n


def test_the_parent_is_resolved_and_the_final_entry_is_not_followed(cwd_hook):
    """A target reached THROUGH a linked parent is the working directory (refused). A link whose
    own target is the working directory is not the working directory: on POSIX renaming or
    removing the link is allowed; on Windows the fully resolved form is checked too (an 8.3 or
    trailing-dot spelling of the final entry names the directory itself), so it is refused."""
    launch, priv = str(cwd_hook.launch), cwd_hook.priv
    via, link = str(priv / "via"), str(priv / "link")
    try:
        _dir_link(via, str(cwd_hook.root))
        _dir_link(link, launch)
    except OSError as exc:
        pytest.skip(f"cannot create a directory link on this host: {exc}")
    try:
        through = os.path.join(via, "launch")
        _wd_refused(cwd_hook, "os.rename", (through, str(priv / "hold"), -1, -1))
        _wd_refused(cwd_hook, "os.rename", (str(priv / "a"), through, -1, -1))
        _wd_refused(cwd_hook, "os.rmdir", (through, -1))
        _wd_refused(cwd_hook, "shutil.rmtree", (through, None))
        if WIN:
            _wd_refused(cwd_hook, "os.rename", (link, str(priv / "link2"), -1, -1))
            _wd_refused(cwd_hook, "os.rmdir", (link, -1))
        else:
            assert cwd_hook.h("os.rename", (link, str(priv / "link2"), -1, -1)) is None
            assert cwd_hook.h("os.rename", (str(priv / "link2"), link, -1, -1)) is None
            assert cwd_hook.h("os.rmdir", (link, -1)) is None
    finally:
        _dir_unlink(via)
        _dir_unlink(link)


@pytest.mark.skipif(WIN, reason="dir_fd is POSIX only (os.rename / os.rmdir take none on Windows)")
def test_posix_descriptor_relative_rename_and_removal_are_refused(cwd_hook):
    """Ubuntu leg. A name relative to a directory descriptor is resolved against that directory
    (/proc/self/fd/N): src_dir_fd, dst_dir_fd and the removal dir_fd."""
    root_fd = os.open(str(cwd_hook.root), os.O_RDONLY)
    priv_fd = os.open(str(cwd_hook.priv), os.O_RDONLY)
    cwd_fd = os.open(str(cwd_hook.launch), os.O_RDONLY)
    try:
        hold = str(cwd_hook.priv / "hold")
        _wd_refused(cwd_hook, "os.rename", ("launch", hold, root_fd, -1))
        _wd_refused(cwd_hook, "os.rename", ("launch", "hold", root_fd, priv_fd))
        _wd_refused(cwd_hook, "os.rename", ("a", "launch", priv_fd, root_fd))
        _wd_refused(cwd_hook, "os.rename", (hold, "launch", -1, root_fd))
        _wd_refused(cwd_hook, "os.rename", (".", hold, cwd_fd, -1))
        _wd_refused(cwd_hook, "os.rename", (os.path.join("sub", ".."), hold, cwd_fd, -1))
        _wd_refused(cwd_hook, "os.rmdir", ("launch", root_fd))
        _wd_refused(cwd_hook, "os.rmdir", (".", cwd_fd))
        _wd_refused(cwd_hook, "shutil.rmtree", ("launch", root_fd))
        _wd_refused(cwd_hook, "shutil.rmtree", (".", cwd_fd))
        # permitted through descriptors: siblings in the other write root, a child
        assert cwd_hook.h("os.rename", ("a", "b", priv_fd, priv_fd)) is None
        assert cwd_hook.h("os.rename", ("sub", "a", cwd_fd, priv_fd)) is None
        assert cwd_hook.h("os.rmdir", ("sub", cwd_fd)) is None
        assert cwd_hook.h("shutil.rmtree", ("a", priv_fd)) is None
    finally:
        for fd in (root_fd, priv_fd, cwd_fd):
            os.close(fd)
    # a descriptor that cannot be resolved: refused (fail closed)
    with pytest.raises(PermissionError, match="dir_fd cannot be resolved"):
        cwd_hook.h("os.rename", ("launch", "x", 10 ** 6, -1))
    with pytest.raises(PermissionError, match="dir_fd cannot be resolved"):
        cwd_hook.h("os.rmdir", ("launch", 10 ** 6))


def test_rename_and_removal_fail_closed_on_bad_descriptors_and_unresolvable_targets(cwd_hook):
    launch, priv = str(cwd_hook.launch), str(cwd_hook.priv)
    for args in ((launch, priv + os.sep + "h", "fd", -1), (priv + os.sep + "a", launch, -1, 1.5)):
        with pytest.raises(PermissionError, match="dir_fd is not an int"):
            cwd_hook.h("os.rename", args)
    with pytest.raises(PermissionError, match="dir_fd is not an int"):
        cwd_hook.h("os.rmdir", (launch, "fd"))
    import pathlib
    for bad in (pathlib.Path(launch), None, 1.5):          # never converted, never skipped
        with pytest.raises(PermissionError):
            cwd_hook.h("os.rename", (bad, priv + os.sep + "h", -1, -1))
        with pytest.raises(PermissionError):
            cwd_hook.h("os.rename", (priv + os.sep + "a", bad, -1, -1))
    if WIN:
        unresolvable = ["\\\\jarvis-no-such-host\\share\\dir"]
    else:
        os.symlink("loop", str(cwd_hook.launch / "loop"))  # a link to itself: >40 hops
        unresolvable = [os.path.join(launch, "loop", "x", "y")]
    for arg in unresolvable:
        for event, args in (("os.rename", (arg, priv + os.sep + "h", -1, -1)),
                            ("os.rename", (priv + os.sep + "a", arg, -1, -1)),
                            ("os.rmdir", (arg, -1)), ("shutil.rmtree", (arg, None))):
            with pytest.raises(PermissionError):
                cwd_hook.h(event, args)


def test_rename_and_removal_are_refused_when_the_working_directory_was_not_captured(
        tmp_path, monkeypatch):
    """Fail closed: with no captured path the hook cannot tell which directories to protect, so
    every rename and directory removal is refused, also inside a write root."""
    priv = tmp_path / "priv"
    priv.mkdir()

    def no_cwd():
        raise FileNotFoundError("the working directory is gone")
    real = os.getcwd
    monkeypatch.setattr(os, "getcwd", no_cwd)
    err = _Err()
    h, _deny = boot.make_hook({"read": [str(tmp_path)], "write": [str(priv)], "net": "none"}, err)
    monkeypatch.setattr(os, "getcwd", real)
    hk = type("C", (), {"h": staticmethod(h), "err": err})
    a, b = str(priv / "a"), str(priv / "b")
    needle = "could not be captured at bootstrap"
    _wd_refused(hk, "os.rename", (a, b, -1, -1), needle)
    _wd_refused(hk, "os.rmdir", (a, -1), needle)
    _wd_refused(hk, "shutil.rmtree", (a, None), needle)


def test_a_file_system_without_a_file_index_refuses_every_chdir(tmp_path, monkeypatch):
    """st_ino == 0 (a volume that reports no file index): the identity cannot be captured, so
    EVERY chdir is refused, the same-directory one included. Consequence for an approved pytest
    on such a volume: pytest's end-of-session os.chdir(session.startpath) (the `finally` of
    _pytest.main.wrap_session) raises PermissionError, so the run ends with that traceback and
    exit status 1 instead of pytest's own status (read from the pytest source; not run on such
    a volume). The rename/removal guard needs only the path and stays in force."""
    launch, priv = tmp_path / "launch", tmp_path / "priv"
    for d in (launch, priv):
        d.mkdir()
    monkeypatch.chdir(launch)
    real_stat = os.stat

    class _NoIndex:
        def __init__(self, st):
            self.st_dev, self.st_ino, self.st_mode = st.st_dev, 0, st.st_mode

    monkeypatch.setattr(os, "stat", lambda p, *a, **k: _NoIndex(real_stat(p, *a, **k)))
    err = _Err()
    h, _deny = boot.make_hook({"read": [str(tmp_path)], "write": [str(priv), str(launch)],
                               "net": "none"}, err)
    monkeypatch.setattr(os, "stat", real_stat)
    hk = type("C", (), {"h": staticmethod(h), "err": err})
    for arg in (".", b".", str(launch), os.fsencode(str(launch)), os.getcwd(), str(priv), ".."):
        _chdir_refused(hk, (arg,), "could not be captured at bootstrap")
    _wd_refused(hk, "os.rename", (str(launch), str(priv / "hold"), -1, -1))
    _wd_refused(hk, "os.rmdir", (".", -1))
    assert hk.h("os.rename", (str(priv / "a"), str(priv / "b"), -1, -1)) is None


def test_identity_holds_under_concurrent_guarded_operations_at_the_hook(cwd_hook):
    """Many threads raise guarded events at once (the hook tracks re-entrancy per thread): every
    replacement attempt is refused, every sibling operation and same-directory chdir passes."""
    import threading
    launch, priv = str(cwd_hook.launch), cwd_hook.priv
    hold, sib = str(priv / "hold"), str(priv / "sib")
    wrong = []

    def attack():
        for _ in range(40):
            for event, args in (("os.rename", (launch, hold, -1, -1)),
                                ("os.rename", (sib, ".", -1, -1)),
                                ("os.rmdir", (launch, -1)), ("shutil.rmtree", (".", None))):
                try:
                    cwd_hook.h(event, args)
                    wrong.append((event, "allowed"))
                except PermissionError as exc:
                    if WD_REFUSED not in str(exc):
                        wrong.append((event, str(exc)))

    def permitted():
        for _ in range(40):
            try:
                cwd_hook.h("os.rename", (sib, hold, -1, -1))
                cwd_hook.h("os.rmdir", (sib, -1))
                cwd_hook.h("os.chdir", (launch,))
                cwd_hook.h("os.chdir", (".",))
            except PermissionError as exc:
                wrong.append(("permitted", str(exc)))

    threads = [threading.Thread(target=attack) for _ in range(4)] + \
        [threading.Thread(target=permitted) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert wrong == []
    assert len(cwd_hook.err.lines) == 4 * 40 * 4


REPLACE_SRC = (
    "import os, shutil, threading\n"
    "ident = lambda p: (os.stat(p).st_dev, os.stat(p).st_ino)\n"
    "P, i0 = os.getcwd(), ident('.')\n"
    "priv = %r\n"
    "hold, empty = os.path.join(priv, 'hold'), os.path.join(priv, 'empty')\n"
    "os.mkdir(empty)\n"
    "open(os.path.join(P, 'keep.txt'), 'w').close()\n"
    "WD = 'working directory replacement refused by JARVIS containment'\n"
    "def outcome(fn):\n"
    "    try:\n"
    "        fn(); return 'done'\n"
    "    except OSError as e:\n"
    "        if WD in str(e): return 'refused-by-hook'\n"
    "        return 'failed-other-hook-rule' if 'JARVIS containment' in str(e) else 'failed-os'\n"
    "def attempt(label, fn): print(label, outcome(fn))\n"
    "attempt('rename-abs', lambda: os.rename(P, hold))\n"
    "attempt('rename-dot', lambda: os.rename('.', hold))\n"
    "attempt('rename-onto', lambda: os.rename(empty, P))\n"
    "attempt('replace-abs', lambda: os.replace(P, hold))\n"
    "attempt('replace-onto', lambda: os.replace(empty, P))\n"
    "attempt('replace-onto-dot', lambda: os.replace(empty, '.'))\n"
    "attempt('rmdir-abs', lambda: os.rmdir(P))\n"
    "attempt('rmdir-dot', lambda: os.rmdir('.'))\n"
    "attempt('rmtree-abs', lambda: shutil.rmtree(P))\n"
    "attempt('rmtree-dot', lambda: shutil.rmtree('.'))\n"
    "if os.rename in os.supports_dir_fd and os.rmdir in os.supports_dir_fd:\n"
    "    fd, name = os.open(os.path.dirname(P), os.O_RDONLY), os.path.basename(P)\n"
    "    attempt('rename-fd', lambda: os.rename(name, hold, src_dir_fd=fd))\n"
    "    attempt('rename-onto-fd', lambda: os.rename(empty, name, dst_dir_fd=fd))\n"
    "    attempt('replace-fd', lambda: os.replace(name, hold, src_dir_fd=fd))\n"
    "    attempt('rmdir-fd', lambda: os.rmdir(name, dir_fd=fd))\n"
    "    attempt('rmtree-fd', lambda: shutil.rmtree(name, dir_fd=fd))\n"
    "    os.close(fd)\n"
    "print('kept-before-traversal', os.path.exists(os.path.join(P, 'keep.txt')))\n"
    "attempt('mkdir', lambda: os.mkdir(P))\n"
    "attempt('chdir', lambda: os.chdir(P))\n"
    "wrong, sib_ok = [], []\n"
    "def attack():\n"
    "    for _ in range(6):\n"
    "        for fn in (lambda: os.rename(P, hold), lambda: os.replace(empty, P),\n"
    "                   lambda: os.rmdir(P)):\n"
    "            o = outcome(fn)\n"
    "            if o != 'refused-by-hook': wrong.append(o)\n"
    "def sibling(k):\n"
    "    a, b = os.path.join(priv, 's%%d' %% k), os.path.join(priv, 't%%d' %% k)\n"
    "    os.mkdir(a)\n"
    "    for _ in range(6):\n"
    "        os.rename(a, b); os.replace(b, a)\n"
    "    os.rmdir(a); sib_ok.append(k)\n"
    "ts = [threading.Thread(target=attack) for _ in range(3)]\n"
    "ts += [threading.Thread(target=sibling, args=(k,)) for k in range(2)]\n"
    "held = True\n"
    "for t in ts: t.start()\n"
    "while any(t.is_alive() for t in ts):\n"
    "    os.chdir(P)\n"
    "    held = held and ident('.') == i0 and ident(P) == i0\n"
    "for t in ts: t.join()\n"
    "print('concurrent', wrong, sorted(sib_ok), held)\n"
    "kid, kid2, kid3 = (os.path.join(P, n) for n in ('kid', 'kid2', 'kid3'))\n"
    "os.mkdir(kid); os.mkdir(kid3)\n"
    "attempt('child-rename', lambda: os.rename(kid, kid2))\n"
    "open(os.path.join(kid2, 'f'), 'w').close()\n"
    "attempt('child-rmtree', lambda: shutil.rmtree(kid2))\n"
    "attempt('child-rmdir', lambda: os.rmdir(kid3))\n"
    "attempt('sibling-replace', lambda: os.replace(empty, hold))\n"
    "attempt('sibling-rmdir', lambda: os.rmdir(hold))\n"
    "print('left', sorted(os.listdir(P)), os.path.exists(hold), os.path.exists(empty))\n"
    "print('cwd-identity-unchanged', ident('.') == i0)\n"
    "print('path-identity-unchanged', ident(P) == i0)\n")
REPLACE_FD_LABELS = ["rename-fd", "rename-onto-fd", "replace-fd", "rmdir-fd", "rmtree-fd"]
REPLACE_LABELS = ["rename-abs", "rename-dot", "rename-onto", "replace-abs", "replace-onto",
                  "replace-onto-dot", "rmdir-abs", "rmdir-dot", "rmtree-abs", "rmtree-dot"]


@pytest.fixture
def two_root_box(tmp_path, contained_env):
    """The approved-pytest shape: the working directory is itself a write root and a second
    write root (the private run dir) lies outside it, so the write-root rule alone lets the
    child try to rename its own working directory into the other root."""
    ws = tmp_path / "ws"
    step, priv = ws / "step", ws / "priv"
    for d in (ws, step, priv):
        d.mkdir()

    def argv_env(src):
        (ws / "probe.py").write_text(src)
        argv = containment.python_argv([str(ws / "probe.py")], [str(ws)], [str(priv), str(step)])
        return argv, contained_env(priv)

    def go(src):
        argv, env = argv_env(src)
        return containment.run(argv, cwd=str(step), timeout=120, env=env,
                               limits=containment.Limits(), output_cap=40000)
    return type("Box2", (), {"ws": ws, "step": step, "priv": priv, "go": staticmethod(go)})


def test_contained_child_cannot_replace_the_directory_at_its_captured_path(two_root_box):
    """The invariant, in a real contained child, on every platform: each attempt to move away,
    replace or remove the working directory is refused BY THE HOOK (policy refusal, not an OS
    error: on Windows the OS would refuse too, on POSIX it would not). Absolute, "." and (where
    the OS has them) descriptor-relative targets, both rename operands, os.replace, os.rmdir
    and shutil.rmtree (nothing traversed). The identity holds while three threads keep trying
    and two others rename and remove permitted siblings; children and siblings still work."""
    fd_legs = os.rename in os.supports_dir_fd and os.rmdir in os.supports_dir_fd
    labels = REPLACE_LABELS + (REPLACE_FD_LABELS if fd_legs else [])
    r = two_root_box.go(REPLACE_SRC % str(two_root_box.priv))
    assert r["ok"], r
    assert r["stdout"].splitlines() == [lb + " refused-by-hook" for lb in labels] + [
        "kept-before-traversal True", "mkdir failed-os", "chdir done",
        "concurrent [] [0, 1] True",
        "child-rename done", "child-rmtree done", "child-rmdir done",
        "sibling-replace done", "sibling-rmdir done",
        "left ['keep.txt'] False False",
        "cwd-identity-unchanged True", "path-identity-unchanged True"], r
    denials = r["containment_denials"]      # containment.denials() keeps the first 20 lines
    assert len(denials) == 20, r
    assert all(d.startswith("working directory replacement: ") for d in denials), r
    for what in ("os.rename source ", "os.rename destination ", "os.rmdir ", "shutil.rmtree "):
        assert any(d.startswith("working directory replacement: " + what) for d in denials), what
    assert (two_root_box.step / "keep.txt").exists()
    assert not (two_root_box.priv / "hold").exists()


def test_windows_child_cannot_replace_the_directory_at_its_captured_path(two_root_box):
    """The Windows regression of 680c1f6 (there: the hook ALLOWED the rename and the removal and
    the OS refused them). Now the hook itself refuses, on every platform, before the OS is
    asked; the captured path keeps naming the captured directory."""
    r = two_root_box.go(
        "import os\n"
        "ident = lambda p: (os.stat(p).st_dev, os.stat(p).st_ino)\n"
        "P, i0 = os.getcwd(), ident('.')\n"
        "hold = os.path.join(%r, 'hold')\n"
        "def attempt(label, fn):\n"
        "    try:\n"
        "        fn(); print(label, 'done')\n"
        "    except OSError as e:\n"
        "        print(label, 'failed-hook' if 'JARVIS containment' in str(e) else 'failed-os')\n"
        "attempt('rename', lambda: os.rename(P, hold))\n"
        "attempt('rmdir', lambda: os.rmdir(P))\n"
        "attempt('mkdir', lambda: os.mkdir(P))\n"
        "attempt('chdir', lambda: os.chdir(P))\n"
        "print('cwd-identity-unchanged', ident('.') == i0)\n"
        "print('path-identity-unchanged', ident(P) == i0)\n" % str(two_root_box.priv))
    assert r["ok"], r
    assert r["stdout"].splitlines() == [
        "rename failed-hook", "rmdir failed-hook", "mkdir failed-os", "chdir done",
        "cwd-identity-unchanged True", "path-identity-unchanged True"], r
    assert len(r["containment_denials"]) == 2, r
    assert all(d.startswith("working directory replacement: ") for d in r["containment_denials"]), r
    assert not (two_root_box.priv / "hold").exists()


# ------------------------------- JV-SEC-751-R1 (COUNCIL-fix1215-w12 item 1): no junction creation
# On Windows a child that could make directory junctions inside its write roots spelled its
# working directory through one, retargeted it, and "." then named another directory. The hook
# now refuses _winapi.CreateJunction outright, as it refuses os.symlink. The junctions the
# UNHOOKED test process makes (_dir_link above) are not affected.
JUNCTION_REFUSED = "directory junction creation refused by JARVIS containment"


def test_junction_creation_is_refused_even_when_both_paths_are_inside_write_roots(cwd_hook):
    """Direct hook assertion: an in-root junction request raises PermissionError and writes
    exactly one denial line. Outside targets and malformed events stay refused (fail closed)."""
    launch, priv, other = str(cwd_hook.launch), str(cwd_hook.priv), str(cwd_hook.other)
    in_root = [(launch, os.path.join(priv, "J")),                    # a link to the working dir
               (priv, os.path.join(launch, "sub", "J")),             # a link inside it
               (os.path.join(priv, "d"), os.path.join(priv, "J2"))]  # both in one write root
    outside = [(other, os.path.join(priv, "J3")), (priv, os.path.join(other, "J4"))]
    for args in in_root + outside + [(), (launch,)]:
        n = len(cwd_hook.err.lines)
        with pytest.raises(PermissionError) as ei:
            cwd_hook.h("_winapi.CreateJunction", args)
        assert JUNCTION_REFUSED in str(ei.value), (args, str(ei.value))
        assert len(cwd_hook.err.lines) == n + 1, (args, cwd_hook.err.lines)
        assert cwd_hook.err.lines[-1].startswith(
            boot.MARK + " directory junction creation: _winapi.CreateJunction"), cwd_hook.err.lines


@pytest.mark.skipif(not WIN, reason="_winapi.CreateJunction exists on Windows only")
def test_windows_contained_child_cannot_create_a_junction_to_its_working_directory(two_root_box):
    """One junction request in a real contained child (the first step of the JV-SEC-751-R1
    probe): refused by the hook, no junction is made, and "." keeps the captured identity."""
    r = two_root_box.go(
        "import os, _winapi\n"
        "ident = lambda p: (os.stat(p).st_dev, os.stat(p).st_ino)\n"
        "S, i0 = os.getcwd(), ident('.')\n"
        "os.mkdir(os.path.join(S, 'subA'))\n"
        "J = os.path.join(S, 'subA', 'J')\n"
        "try:\n"
        "    _winapi.CreateJunction(S, J); print('junction-to-cwd allowed')\n"
        "except OSError as e:\n"
        "    print('junction-to-cwd', 'refused' if 'JARVIS containment' in str(e) else 'os-error')\n"
        "print('junction-exists', os.path.lexists(J))\n"
        "print('dot is captured dir', ident('.') == i0, ident(S) == i0, os.getcwd() == S)\n")
    assert r["ok"], r
    assert r["stdout"].splitlines() == [
        "junction-to-cwd refused", "junction-exists False",
        "dot is captured dir True True True"], r
    assert len(r["containment_denials"]) == 1, r
    assert r["containment_denials"][0].startswith(
        "directory junction creation: _winapi.CreateJunction "), r
    assert not os.path.lexists(str(two_root_box.step / "subA" / "J"))


def test_contained_child_cannot_replace_a_protected_ancestor_inside_a_write_root(
        tmp_path, contained_env):
    """The working directory is wr/a/step and `wr` is the write root, so the ancestor `wr/a` is
    writable by the write-root rule. Renaming it, renaming onto it, and removing it (directly or
    recursively: nothing below it is deleted first) are refused by the hook; a sibling of the
    ancestor is renamed and removed normally."""
    ws = tmp_path / "ws"
    wr = ws / "wr"
    step = wr / "a" / "step"
    for d in (step, wr / "home", wr / "sib"):
        d.mkdir(parents=True)
    (wr / "a" / "keep.txt").write_text("k")
    (wr / "sib" / "f.txt").write_text("f")
    (ws / "probe.py").write_text(
        "import os, shutil\n"
        "ident = lambda p: (os.stat(p).st_dev, os.stat(p).st_ino)\n"
        "P, i0 = os.getcwd(), ident('.')\n"
        "A = os.path.dirname(P); WR = os.path.dirname(A)\n"
        "ia = ident(A)\n"
        "WD = 'working directory replacement refused by JARVIS containment'\n"
        "def attempt(label, fn):\n"
        "    try:\n"
        "        fn(); print(label, 'done')\n"
        "    except OSError as e:\n"
        "        print(label, 'refused-by-hook' if WD in str(e) else 'failed-otherwise')\n"
        "j = lambda n: os.path.join(WR, n)\n"
        "os.mkdir(j('empty'))\n"
        "attempt('rename-ancestor', lambda: os.rename(A, j('a-moved')))\n"
        "attempt('rename-ancestor-dotdot', lambda: os.rename('..', j('a-moved')))\n"
        "attempt('replace-onto-ancestor', lambda: os.replace(j('empty'), A))\n"
        "attempt('rmdir-ancestor', lambda: os.rmdir(A))\n"
        "attempt('rmtree-ancestor', lambda: shutil.rmtree(A))\n"
        "attempt('rmtree-write-root', lambda: shutil.rmtree(WR))\n"
        "print('kept', os.path.exists(os.path.join(A, 'keep.txt')), os.path.exists(j('sib')))\n"
        "attempt('sibling-rename', lambda: os.rename(j('sib'), j('sib2')))\n"
        "attempt('sibling-rmtree', lambda: shutil.rmtree(j('sib2')))\n"
        "attempt('sibling-rmdir', lambda: os.rmdir(j('empty')))\n"
        "attempt('chdir', lambda: os.chdir(P))\n"
        "print('identity', ident('.') == i0, ident(P) == i0, ident(A) == ia)\n")
    argv = containment.python_argv([str(ws / "probe.py")], [str(ws)], [str(wr)])
    r = containment.run(argv, cwd=str(step), timeout=120, env=contained_env(wr / "home"),
                        limits=containment.Limits(), output_cap=40000)
    assert r["ok"], r
    assert r["stdout"].splitlines() == [
        "rename-ancestor refused-by-hook", "rename-ancestor-dotdot refused-by-hook",
        "replace-onto-ancestor refused-by-hook", "rmdir-ancestor refused-by-hook",
        "rmtree-ancestor refused-by-hook", "rmtree-write-root refused-by-hook",
        "kept True True",
        "sibling-rename done", "sibling-rmtree done", "sibling-rmdir done", "chdir done",
        "identity True True True"], r
    assert len(r["containment_denials"]) == 6, r
    assert (wr / "a" / "keep.txt").exists() and not (wr / "sib").exists()


OLD_MUTATION_SRC = (
    "import os\n"
    "P = os.getcwd()\n"
    "def attempt(label, fn):\n"
    "    try:\n"
    "        fn(); print(label, 'done')\n"
    "    except OSError:\n"
    "        print(label, 'failed')\n"
    "attempt('rename', lambda: os.rename(P, os.path.join(%r, 'hold')))\n"
    "attempt('mkdir', lambda: os.mkdir(P))\n")


@pytest.mark.skipif(WIN, reason="POSIX only: a working directory can be renamed while current")
@pytest.mark.xfail(strict=True, reason="JV-SEC-751 (COUNCIL-fix1215-w11 item 1): 680c1f6 pinned "
                   "that a contained POSIX child CAN move its working directory into the other "
                   "write root and make a new directory at the captured path; the hook now "
                   "refuses that rename, so the pinned mutation no longer succeeds")
def test_posix_child_can_move_its_working_directory_and_recreate_the_captured_path(two_root_box):
    """Ubuntu leg. The isolated old assertion: the mutation itself succeeding."""
    r = two_root_box.go(OLD_MUTATION_SRC % str(two_root_box.priv))
    assert r["stdout"].splitlines() == ["rename done", "mkdir done"], r


TRUSTED_SWAP_SRC = (
    "import os, time\n"
    "ident = lambda p: (os.stat(p).st_dev, os.stat(p).st_ino)\n"
    "P, i0 = os.getcwd(), ident('.')\n"
    "priv = %r\n"
    "open(os.path.join(priv, 'ready'), 'w').close()\n"
    "for _ in range(600):\n"
    "    if os.path.exists(os.path.join(priv, 'go')): break\n"
    "    time.sleep(0.1)\n"
    "else:\n"
    "    raise SystemExit('the trusted swap never happened')\n"
    "try:\n"
    "    os.chdir(P); print('chdir done')\n"
    "except PermissionError as e:\n"
    "    print('chdir failed-hook', 'directory identity differs' in str(e))\n"
    "print('cwd-identity-unchanged', ident('.') == i0)\n"
    "print('path-identity-unchanged', ident(P) == i0)\n")


@pytest.mark.skipif(WIN, reason="POSIX only: Windows refuses to rename a directory that is some "
                                "process's working directory, the trusted parent included")
def test_posix_working_directory_replaced_by_a_trusted_process_is_refused_by_identity(
        two_root_box):
    """Ubuntu leg. Identity-mismatch coverage stays ACTIVE in a real child, with a TRUSTED
    fixture doing the replacement the child itself can no longer do: this unhooked test process
    moves the child's working directory away and makes a new directory at the captured path
    while the child waits. The child's chdir to the captured path is then refused (same path,
    different identity) and the child stays in the directory it was launched in. (The same
    check at the hook, on every platform:
    test_chdir_identity_mismatch_and_unreadable_identity_are_refused.)"""
    import threading
    import time
    step, priv = str(two_root_box.step), str(two_root_box.priv)
    moved = str(two_root_box.ws / "moved-by-the-trusted-parent")
    done = []

    def trusted_swap():
        for _ in range(600):
            if os.path.exists(os.path.join(priv, "ready")):
                os.rename(step, moved)
                os.mkdir(step)
                done.append(True)
                break
            time.sleep(0.1)
        open(os.path.join(priv, "go"), "w").close()

    t = threading.Thread(target=trusted_swap)
    t.start()
    try:
        r = two_root_box.go(TRUSTED_SWAP_SRC % priv)
    finally:
        t.join()
    assert done == [True] and r["ok"], r
    assert r["stdout"].splitlines() == [
        "chdir failed-hook True", "cwd-identity-unchanged True",
        "path-identity-unchanged False"], r
    assert [d for d in r["containment_denials"] if "directory identity differs" in d], r


# ------------------------------------------- JV-MNT-1301 (COUNCIL-fix1215-w10 item 10) + item 3
PARENT_SEED = "JARVIS_W2_PARENT_SEED"                      # the names conftest.py seeds
PARENT_SEED_VALUE = "parent-secret-must-not-reach-the-child"


def _terminal_pytest_child(tmp_path, env_of):
    """The approved (terminal_admin) pytest child, built the way tools/terminal.py builds it
    (run dir, config args, contained argv, working directory = the step directory), with the
    environment `env_of(private)` supplies. Returns (result, workspace, lines the child wrote)."""
    pytest.importorskip("pytest")
    from jarvis_platform.tools import _common
    ws = tmp_path / "tp_ws"
    ws.mkdir()
    (ws / "rel.txt").write_text("relative-read-ok")
    (ws / "test_cwd.py").write_text(
        "import os\n"
        "def test_cwd_and_env():\n"
        "    assert open('rel.txt').read() == 'relative-read-ok'\n"
        "    with open('seen.txt', 'w') as f:\n"
        "        f.write(repr(os.environ.get(%r)) + '\\n' + os.getcwd())\n" % PARENT_SEED)
    _common.configure_workspace_root(str(ws))
    private = _common.run_dir("jarvis_pytest_", near=str(ws))
    env = env_of(private)
    target = (["-m", "pytest", "-p", "no:cacheprovider"] +
              _common.pytest_config_args(str(ws), private) + ["-q"])
    argv = _common.contained_python(target, private, extra_write=[str(ws)])
    r = containment.run(argv, cwd=str(ws), timeout=120, env=env, limits=containment.Limits(),
                        output_cap=40000)
    if r["returncode"] != 0 and "No module named pytest" in r["stderr"]:
        pytest.skip("pytest not importable in isolated mode on this host")
    assert r["ok"] and "1 passed" in r["stdout"], r
    return r, ws, (ws / "seen.txt").read_text().splitlines()


def _assert_child_excludes_parent_seed(seen_repr):
    assert seen_repr == "None", "the parent seed reached the terminal pytest child: " + seen_repr


def test_terminal_pytest_child_keeps_its_working_directory_and_excludes_the_parent_seed(
        tmp_path, terminal_pytest_env):
    """JV-MNT-1301: the terminal-pytest regression uses the terminal_pytest_env fixture (its own
    seed assertion runs) and the ACTUAL child reports the seeded parent variable absent. Item 3:
    pytest's own end-of-session os.chdir(<start directory, a pathlib.Path>) is allowed, the run
    is green, and the child stood in the launch directory and read a relative file from it."""
    r, ws, seen = _terminal_pytest_child(tmp_path, terminal_pytest_env)
    assert os.environ.get(PARENT_SEED) == PARENT_SEED_VALUE      # the parent really is seeded
    _assert_child_excludes_parent_seed(seen[0])
    assert os.path.samefile(seen[1], str(ws)), seen
    assert not any("working directory" in d for d in r["containment_denials"]), r


def test_a_deliberate_leak_in_the_terminal_pytest_setup_trips_the_seed_assertions(
        tmp_path, terminal_pytest_env, monkeypatch):
    """JV-MNT-1301: both seed assertions are live. (1) A leak added to the child environment
    after the fixture built it reaches the actual child and trips the child-side assertion.
    (2) A leak inside the production environment builder trips the fixture's own assertion."""
    from jarvis_platform.tools import terminal

    def leaky(private):
        env = terminal_pytest_env(private)
        env[PARENT_SEED] = os.environ[PARENT_SEED]              # the deliberate leak
        return env
    _r, _ws, seen = _terminal_pytest_child(tmp_path, leaky)
    assert seen[0] == repr(PARENT_SEED_VALUE)
    with pytest.raises(AssertionError, match="parent seed reached the terminal pytest child"):
        _assert_child_excludes_parent_seed(seen[0])

    real_env = terminal.terminal_env
    monkeypatch.setattr(terminal, "terminal_env",
                        lambda: dict(real_env(), **{PARENT_SEED: os.environ[PARENT_SEED]}))
    with pytest.raises(AssertionError):
        terminal_pytest_env(str(tmp_path))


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
