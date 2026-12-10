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


def test_no_capability_module_imports_an_optional_package_at_module_level():
    offenders = []
    for path in sorted((ROOT / "capabilities").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:           # module level only; function bodies are lazy
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module or ""]
            for name in names:
                if name.split(".")[0] in OPTIONAL:
                    offenders.append(f"{path.name}:{node.lineno}: {name}")
    assert offenders == []
