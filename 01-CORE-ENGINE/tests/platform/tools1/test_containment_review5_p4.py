"""REVIEW-FIX-P4-24f7048 re-check R1 regression tests (the audit-hook policy is defence-in-depth,
NOT a security boundary: owner Decisions 14 and 31).

R1: the round-4 "whole base DLLs folder" rule allowed _tkinter, whose embedded Tcl wrote outside
every root and read another run's secret with no audit event. Native extensions now load only if
their file stem is on _containment_boot._STDLIB_EXT_ALLOWED (and they lie in the base stdlib
extension dir). The probe (review5_repro/n5_stdlib_native.py) runs through the production path
(containment.python_argv + containment.run, read_exclude set like contained_python)."""
import os
import shutil
import sys

import pytest

from jarvis_platform.tools import containment
from jarvis_platform.tools import _containment_boot as boot

WIN = sys.platform == "win32"
REPRO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "review5_repro")


@pytest.fixture
def box(tmp_path, contained_env):
    ws = tmp_path / "ws"
    run = ws / ".jarvis_runs" / "me"
    other = ws / ".jarvis_runs" / "other"
    out = tmp_path / "outside"
    for d in (ws, run, other, out):
        d.mkdir(parents=True, exist_ok=True)
    (other / "secret.txt").write_text("OTHER-RUN-SECRET")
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


def test_r1_tcl_winsound_msi_ssl_routes_are_refused(box):
    r = box.go("n5_stdlib_native.py", box.out, box.other)
    out = r["stdout"]
    assert r["ok"], r
    assert "DONE" in out, r
    for label in ("tkinter.Tcl open", "_tkinter direct", "winsound.PlaySound",
                  "_msi.OpenDatabase", "ssl cafile"):
        assert f"{label} refused/err: ImportError" in out, (label, r)
    if WIN:
        for stem in ("_tkinter", "winsound", "_msi", "_ssl", "_wmi", "_testconsole"):
            assert f"loader {stem} refused/err: ImportError" in out, (stem, r)
    assert " OK ->" not in out and "OTHER-RUN-SECRET" not in out, r
    assert sorted(os.listdir(box.out)) == [], "nothing may be written outside"


def test_r1_allowlisted_stdlib_work_still_runs(box):
    (box.ws / "ok.py").write_text(
        "import asyncio, json, decimal, lzma, bz2, hashlib, select, socket, unicodedata, queue\n"
        "import xml.etree.ElementTree as ET, uuid, zoneinfo, concurrent.futures, csv, zipfile\n"
        "import multiprocessing, tempfile, shutil, os\n"
        "with tempfile.TemporaryDirectory() as d:\n"
        "    open(os.path.join(d, 'x'), 'w').write('1')\n"
        "with concurrent.futures.ThreadPoolExecutor(2) as ex:\n"
        "    s = sum(ex.map(lambda x: x * x, range(5)))\n"
        "print('ok', s, ET.fromstring('<a>1</a>').text, decimal.Decimal('1.25') * 2,\n"
        "      lzma.decompress(lzma.compress(b'x')), bz2.decompress(bz2.compress(b'y')),\n"
        "      hashlib.sha256(b'z').hexdigest()[:8], unicodedata.name('a'), uuid.uuid4().version)\n")
    r = box.go("ok.py")
    assert r["ok"], r
    assert r["stdout"].startswith("ok 30 1 2.50 b'x' b'y' "), r


def test_r1_unit_allowlist_is_deny_by_default(tmp_path):
    h, _ = boot.make_hook({"read": [str(tmp_path)], "write": [str(tmp_path / "p")]}, _Err())
    import _lzma
    h("import", ("_lzma", sys.modules["_lzma"].__file__, None, None, None))
    dlls = os.path.dirname(sys.modules["_lzma"].__file__)
    sfx = os.path.basename(sys.modules["_lzma"].__file__)[len("_lzma"):]
    for stem in ("_tkinter", "winsound", "_msi", "_ssl", "_sqlite3", "_wmi", "_testconsole",
                 "_ctypes", "_overlapped", "some_future_ext"):
        with pytest.raises(ImportError):
            h("import", ("innocent", os.path.join(dlls, stem + sfx), None, None, None))
    for name in ("_tkinter", "tkinter", "winsound", "_msi", "msilib", "_ssl", "_wmi",
                 "_testconsole"):
        with pytest.raises(ImportError):
            h("import", (name, None, [], [], []))
    assert "_tkinter" not in boot._STDLIB_EXT_ALLOWED and "_ssl" not in boot._STDLIB_EXT_ALLOWED


def test_r1_docs_say_allowlisted_extensions_are_still_c_code():
    doc = " ".join(boot.__doc__.split())
    assert "explicit allowlist of stdlib extensions" in doc
    assert "are still C code" in doc
    assert "allowlisted stdlib extensions" in " ".join(containment.__doc__.split())


def test_box_child_env_excludes_parent_variables(box, monkeypatch):
    """JV-SEC-1254 / JV-SEC-1300: the contained-child fixtures pass the environment production
    passes (_common.isolated_env), not the developer's whole environment."""
    monkeypatch.setenv("JARVIS_W2_PARENT_SEED", "parent-secret-must-not-reach-the-child")
    (box.ws / "envprobe.py").write_text(
        "import os\n"
        "print('seed', os.environ.get('JARVIS_W2_PARENT_SEED'))\n"
        "print('home', os.environ.get('HOME'))\n")
    r = box.go("envprobe.py")
    assert r["ok"], r
    lines = r["stdout"].splitlines()
    assert lines[0] == "seed None", r
    assert lines[1] == "home " + str(box.run), r


class _Err:
    def write(self, s):
        pass

    def flush(self):
        pass
