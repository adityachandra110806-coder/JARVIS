"""AUD-1211-023: the suite must collect on a host without the optional packages.

Pillow, opencv (cv2), numpy and playwright are OPTIONAL. The capability modules
that use them must import without them, and must report a missing package as
their own typed error when called (the action fails; nothing is simulated).

These tests do not need the optional packages, and they give the same result
whether or not the packages are installed: the child process refuses the
imports itself (a ``None`` entry in ``sys.modules`` makes ``import`` raise
ImportError).
"""
import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OPTIONAL = ("PIL", "cv2", "numpy", "playwright")

_BLOCK = (
    "import sys, warnings\n"
    "warnings.simplefilter('ignore')\n"
    "for _name in ('PIL', 'cv2', 'numpy', 'playwright', 'playwright.sync_api'):\n"
    "    sys.modules[_name] = None\n"
)


def _run(body: str) -> str:
    done = subprocess.run(
        [sys.executable, "-c", _BLOCK + body], cwd=ROOT,
        capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    return done.stdout


def test_capability_modules_import_without_optional_packages():
    out = _run(
        "import capabilities.local_dispatcher\n"
        "import capabilities.image_understanding\n"
        "import capabilities.video_understanding\n"
        "import capabilities.messaging_whatsapp\n"
        "import capabilities.demo_harness\n"
        "import capabilities.reflection\n"
        "print('imported')\n")
    assert out.strip() == "imported"


def test_missing_package_is_a_typed_error_at_call_time(tmp_path):
    out = _run(
        "import capabilities.image_understanding as image\n"
        "import capabilities.video_understanding as video\n"
        "import capabilities.messaging_whatsapp as whatsapp\n"
        f"path = {str(tmp_path / 'x.bin')!r}\n"
        "open(path, 'wb').close()\n"
        "def typed(call, error):\n"
        "    try:\n"
        "        call()\n"
        "    except error as exc:\n"
        "        return 'not installed' in str(exc)\n"
        "    return False\n"
        "print(typed(lambda: image.describe_image(path), image.ImageUnderstandingError))\n"
        "print(typed(lambda: image.synthesize_test_image(path), image.ImageUnderstandingError))\n"
        "print(typed(lambda: video.analyze_video(path), video.VideoUnderstandingError))\n"
        "print(typed(lambda: video.synthesize_test_video(path), video.VideoUnderstandingError))\n"
        "print(typed(lambda: whatsapp.probe_whatsapp_web_login_boundary(path),\n"
        "            whatsapp.MessagingError))\n"
        "print(hasattr(whatsapp, 'sync_playwright'), hasattr(whatsapp, 'PlaywrightError'))\n")
    assert out.split() == ["True", "True", "True", "True", "True", "False", "False"]


def test_argument_checks_still_come_before_the_missing_package_error():
    # The cheap validation that existed before the lazy import keeps its order.
    out = _run(
        "import capabilities.image_understanding as image\n"
        "import capabilities.video_understanding as video\n"
        "import capabilities.messaging_whatsapp as whatsapp\n"
        "def message(call, error):\n"
        "    try:\n"
        "        call()\n"
        "    except error as exc:\n"
        "        return 'not installed' not in str(exc)\n"
        "    return False\n"
        "print(message(lambda: image.describe_image(None), image.ImageUnderstandingError))\n"
        "print(message(lambda: video.synthesize_test_video('x.mp4', direction='sideways'),\n"
        "              ValueError))\n"
        "print(message(lambda: whatsapp.probe_whatsapp_web_login_boundary(''),\n"
        "              whatsapp.MessagingError))\n")
    assert out.split() == ["True", "True", "True"]


def _import_time_optional_imports(source: str) -> list[str]:
    """``line: name`` for every import of an OPTIONAL package that runs when
    the module is imported.

    That is more than the top-level statements: an import nested in a
    module-level ``try`` / ``if`` / ``with`` / loop / ``match``, or in a class
    body, also runs at import time (REVIEW-wp00b finding 7). Function and
    lambda bodies are the lazy places, so the walk stops there.

    Deliberately strict: an import under ``if TYPE_CHECKING:`` or inside a
    ``try/except ImportError`` is reported too. A capability module must not
    need either; it imports the package inside the function that uses it.
    """
    found = []
    pending = list(ast.parse(source).body)
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        names = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            names = [node.module or ""]
        found.extend(f"{node.lineno}: {name}" for name in names
                     if name.split(".")[0] in OPTIONAL)
        pending.extend(ast.iter_child_nodes(node))
    return sorted(found, key=lambda item: int(item.split(":")[0]))


def test_import_time_scan_sees_nested_module_level_imports():
    # Without the recursive walk only line 1 would be reported.
    source = (
        "import cv2\n"                                  # 1 top level
        "try:\n"
        "    import numpy as np\n"                      # 3 try body
        "except ImportError:\n"
        "    from PIL import Image\n"                   # 5 except handler
        "if True:\n"
        "    from playwright.sync_api import Error\n"   # 7 if body
        "else:\n"
        "    import PIL.Image\n"                        # 9 else body
        "class Holder:\n"
        "    import cv2 as backend\n"                   # 11 class body
        "    def method(self):\n"
        "        import numpy\n"                        # lazy
        "def lazy():\n"
        "    import cv2\n"                              # lazy
        "    from PIL import Image\n"                   # lazy
        "async def lazy_too():\n"
        "    import playwright\n"                       # lazy
        "import os, json\n"                             # not optional
        "from . import numpy\n"                         # relative: not the package
    )
    assert _import_time_optional_imports(source) == [
        "1: cv2", "3: numpy", "5: PIL", "7: playwright.sync_api",
        "9: PIL.Image", "11: cv2"]


def test_no_capability_module_imports_an_optional_package_at_module_level():
    # Scope, stated honestly: the non-test modules directly in capabilities/.
    # jarvis_platform/ and the test modules are NOT scanned here; for those,
    # the proof of clean-host collection is a collect-only run with the
    # packages absent.
    offenders = []
    for path in sorted((ROOT / "capabilities").glob("*.py")):
        offenders.extend(
            f"{path.name}:{item}"
            for item in _import_time_optional_imports(path.read_text(encoding="utf-8")))
    assert offenders == []


def _docstrings_lost_under_importorskip(source: str) -> list[str]:
    """``line: function`` where ``pytest.importorskip(...)`` comes first and a
    bare string follows it: that string was meant as the docstring, but it is
    a dead expression and ``__doc__`` is None (REVIEW-wp00b finding 4)."""
    def is_skip_call(stmt):
        return (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Attribute)
                and stmt.value.func.attr == "importorskip")

    def is_bare_string(stmt):
        return (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant)
                and isinstance(stmt.value.value, str))

    lost = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        body = list(node.body)
        if not body or not is_skip_call(body[0]):
            continue
        while body and is_skip_call(body[0]):
            body.pop(0)
        if body and is_bare_string(body[0]):
            lost.append(f"{node.lineno}: {node.name}")
    return lost


def test_docstring_scan_sees_a_docstring_placed_after_importorskip():
    lost = (
        "import pytest\n"
        "def test_lost():\n"
        "    pytest.importorskip('PIL', reason='r')\n"
        "    pytest.importorskip('cv2', reason='r')\n"
        "    '''why this check exists'''\n"
        "    assert True\n"
        "def test_kept():\n"
        "    '''why this check exists'''\n"
        "    pytest.importorskip('PIL', reason='r')\n"
        "def test_no_docstring():\n"
        "    pytest.importorskip('PIL', reason='r')\n"
        "    assert True\n"
    )
    assert _docstrings_lost_under_importorskip(lost) == ["2: test_lost"]


def test_no_test_docstring_is_lost_under_importorskip():
    offenders = []
    for folder in (ROOT / "capabilities" / "tests", ROOT / "tests"):
        for path in sorted(folder.rglob("test_*.py")):
            offenders.extend(
                f"{path.relative_to(ROOT).as_posix()}:{item}"
                for item in _docstrings_lost_under_importorskip(
                    path.read_text(encoding="utf-8")))
    assert offenders == []


def test_hardlink_disclosure_tests_run_without_optional_packages(tmp_path):
    # REVIEW-wp00b finding 5: these two confinement tests are refused on the
    # link count before Pillow / cv2 are used, so a host without the packages
    # must RUN them, not skip them.
    out = _run(
        "import pytest\n"
        "class Tally:\n"
        "    def __init__(self):\n"
        "        self.seen = []\n"
        "    def pytest_runtest_logreport(self, report):\n"
        "        if report.when == 'call' or report.outcome != 'passed':\n"
        "            self.seen.append(report.outcome)\n"
        "tally = Tally()\n"
        "code = pytest.main(['-q', '-p', 'no:cacheprovider',\n"
        f"    '--basetemp', {str(tmp_path / 'bt')!r},\n"
        "    'capabilities/tests/test_local_dispatcher.py::"
        "test_describe_image_hardlink_to_external_file_is_blocked',\n"
        "    'capabilities/tests/test_local_dispatcher.py::"
        "test_analyze_video_hardlink_to_external_file_is_blocked'],\n"
        "    plugins=[tally])\n"
        "print('RESULT', int(code), ','.join(tally.seen))\n")
    assert "RESULT 0 passed,passed" in out, out
