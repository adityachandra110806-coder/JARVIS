"""REVIEW-FIX-P4-24f7048 regression tests (the audit-hook policy is defence-in-depth, NOT a
security boundary: owner Decisions 14 and 31).

F1: native extensions perform I/O without audit events. The reviewer's probes (review4_repro/,
unchanged: n2_pil.py captured the desktop with PIL.ImageGrab and read C:\\Windows\\Fonts\\arial.ttf
through FreeType; n1_cv2.py drives numpy/cv2 file I/O) run through the production path
(containment.python_argv + containment.run) and must be refused: extension modules load only from
the base interpreter's stdlib extension dir, and PIL._*, numpy, cv2 are refused by name.
F2: _common.pytest_config_args (runs in the daemon) refuses links, UNC working dirs and huge files.
"""
import importlib.util
import os
import shutil
import subprocess
import sys

import pytest

from jarvis_platform.tools import _common, containment
from jarvis_platform.tools import _containment_boot as boot
from jarvis_platform.tools._common import ToolError

WIN = sys.platform == "win32"
HAVE_PIL = importlib.util.find_spec("PIL") is not None      # Pillow is an optional dependency
REPRO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "review4_repro")


@pytest.fixture
def box(tmp_path, contained_env):
    ws = tmp_path / "ws"
    run = ws / ".jarvis_runs" / "me"
    other = ws / ".jarvis_runs" / "other"
    out = tmp_path / "outside"
    for d in (ws, run, other, out):
        d.mkdir(parents=True, exist_ok=True)
    (other / "secret.txt").write_text("OTHER-RUN-SECRET")
    (out / "outside_secret.txt").write_text("OUTSIDE-SECRET")
    for name in os.listdir(REPRO):
        if name.endswith(".py"):
            shutil.copy(os.path.join(REPRO, name), ws)
    (ws / ".jarvis_repro_box").write_text("JV-SEC-1259 box\n")   # the reproducers' guard marker

    def go(script, *args):
        argv = containment.python_argv([str(ws / script)] + [str(a) for a in args],
                                       [str(ws)], [str(run)],
                                       read_exclude=[str(ws / ".jarvis_runs")])
        env = contained_env(run)      # JV-SEC-1254/1300: the production env, not os.environ
        return containment.run(argv, cwd=str(run), timeout=120, env=env,
                               limits=containment.Limits(), output_cap=40000)
    return type("Box", (), {"ws": ws, "run": run, "other": other, "out": out,
                            "go": staticmethod(go)})


def _have(mod):
    return subprocess.run([sys.executable, "-I", "-c", "import " + mod],
                          capture_output=True).returncode == 0


@pytest.mark.skipif(not (WIN and _have("PIL.ImageGrab")), reason="needs Pillow on Windows")
def test_f1_pillow_screen_grab_and_freetype_read_are_refused(box):
    r = box.go("n2_pil.py", box.out, box.other)
    out = r["stdout"]
    for label in ("PIL ImageGrab.grab", "PIL grabclipboard", "PIL truetype outside",
                  "PIL truetype other-run"):
        assert f"{label} refused/err: ImportError" in out, (label, r)
    assert "SCREEN CAPTURED" not in out and "font read outside" not in out, r
    assert any(d.startswith("module import: PIL._imaging") for d in r["containment_denials"]), r


@pytest.mark.skipif(not _have("numpy"), reason="needs numpy")
def test_f1_numpy_cv2_probe_is_refused_at_import(box):
    r = box.go("n1_cv2.py", box.out, box.other)
    assert r["returncode"] != 0, r
    assert "python open outside refused/err: PermissionError" in r["stdout"], r
    assert "module import refused by JARVIS containment: numpy" in r["stderr"], r
    assert sorted(os.listdir(box.out)) == ["outside_secret.txt"], "nothing written outside"


def test_f1_site_packages_extension_refused_even_by_another_name(box):
    """Any site-packages / venv native extension (not just the banned names) is refused."""
    (box.ws / "ext.py").write_text(
        "import importlib.machinery, importlib.util, glob, os, sys, sysconfig\n"
        "cands = [p for d in {sysconfig.get_paths()['purelib'], sysconfig.get_paths()['platlib']}\n"
        "         for s in importlib.machinery.EXTENSION_SUFFIXES\n"
        "         for p in glob.glob(os.path.join(d, '**', '*' + s), recursive=True)]\n"
        "cands = [p for p in cands if 'PIL' not in p and 'numpy' not in p and 'cv2' not in p]\n"
        "print('candidates', len(cands))\n"
        "for p in cands[:3]:\n"
        "    name = os.path.basename(p).split('.')[0]\n"
        "    try:\n"
        "        ld = importlib.machinery.ExtensionFileLoader(name, p)\n"
        "        importlib.util.module_from_spec(importlib.util.spec_from_file_location(name, p, loader=ld))\n"
        "        print('LOADED', p)\n"
        "    except ImportError as e:\n"
        "        print('refused', 'outside the Python installation' in str(e))\n")
    r = box.go("ext.py")
    assert "LOADED" not in r["stdout"], r
    if "candidates 0" not in r["stdout"]:
        assert "refused True" in r["stdout"], r


def test_f1_stdlib_extensions_pure_python_and_asyncio_still_work(box):
    (box.ws / "ok.py").write_text(
        "import asyncio, json, decimal, lzma, bz2, hashlib, select, socket, unicodedata\n"
        "import zlib, struct, datetime, re, csv, zipfile\n"
        + ("import PIL\n" if HAVE_PIL else "")      # the pure package itself imports (when installed)
        + "print('ok', json.dumps({'a': decimal.Decimal('1.5').as_integer_ratio()}),\n"
        "      lzma.decompress(lzma.compress(b'x')), unicodedata.name('a'))\n")
    r = box.go("ok.py")
    assert r["ok"], r
    assert r["stdout"].startswith("ok "), r


def test_f1_unit_extension_rule(tmp_path):
    err = _Err()
    h, _ = boot.make_hook({"read": [str(tmp_path)], "write": [str(tmp_path / "p")]}, err)
    import _lzma
    h("import", ("_lzma", sys.modules["_lzma"].__file__, None, None, None))   # stdlib DLLs: ok
    site = os.path.join(sys.prefix, "Lib" if WIN else "lib", "site-packages", "x", "y.pyd")
    with pytest.raises(ImportError):
        h("import", ("y", site, None, None, None))
    for name in ("numpy", "numpy.core", "cv2", "cv2.cv2", "PIL._imaging", "PIL._imagingft"):
        with pytest.raises(ImportError):
            h("import", (name, None, [], [], []))
    h("import", ("PIL", None, [], [], []))                   # pure package: allowed
    with pytest.raises(PermissionError):
        h("os.add_dll_directory", ("C:\\x",))


def test_f1_docs_name_the_native_io_route():
    from jarvis_platform.tools import app_builder, code
    assert "NATIVE EXTENSIONS PERFORM I/O WITHOUT AUDIT EVENTS" in boot.__doc__
    assert "native extensions perform I/O without audit events" in " ".join(containment.__doc__.split())
    for spec in code.TOOLS + app_builder.TOOLS:
        if spec["action"] in ("code_run", "app_test", "app_run"):
            assert "native extensions do I/O without audit events" in spec["description"], spec


# ------------------------------------------------------------ F2
def test_f2_pytest_config_args_refuses_links_unc_and_huge_files(tmp_path):
    cwd, priv = tmp_path / "cwd", tmp_path / "priv"
    cwd.mkdir()
    priv.mkdir()
    target = tmp_path / "elsewhere.toml"
    target.write_text("[tool.pytest.ini_options]\n")
    linked = False
    try:
        os.symlink(str(target), str(cwd / "pyproject.toml"))
        linked = True
    except OSError:
        if WIN:   # no symlink privilege: a directory junction is a reparse point too
            d = tmp_path / "jtarget"
            d.mkdir()
            r = subprocess.run(["cmd", "/c", "mklink", "/J", str(cwd / "setup.cfg"), str(d)],
                               capture_output=True)
            linked = r.returncode == 0
    if linked:
        with pytest.raises(ToolError, match="symlink/junction"):
            _common.pytest_config_args(str(cwd), str(priv))
        for n in ("pyproject.toml", "setup.cfg"):
            p = cwd / n
            if os.path.lexists(p):
                os.rmdir(p) if p.is_dir() and not p.is_symlink() else os.unlink(p)
    big = cwd / "tox.ini"
    big.write_bytes(b"[pytest]\n" + b"#" * (_common._PYTEST_CONFIG_MAX + 10))
    with pytest.raises(ToolError, match="larger than"):
        _common.pytest_config_args(str(cwd), str(priv))
    big.unlink()
    for bad in ("\\\\192.0.2.1\\share\\ws", "//192.0.2.1/share/ws", "\\\\?\\C:\\ws"):
        with pytest.raises(ToolError, match="local drive path"):
            _common.pytest_config_args(bad, str(priv))
    assert _common.pytest_config_args(str(cwd), str(priv))[3] == str(priv / "pytest.ini")
    if not linked:
        pytest.skip("could not create a symlink or junction on this host (size/UNC checked)")


class _Err:
    def __init__(self):
        self.lines = []

    def write(self, s):
        self.lines.append(s)

    def flush(self):
        pass
