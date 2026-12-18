"""Owner decision 8 (Aditya, 2026-12-10): the old capabilities/ duplicates of the jarvis_platform
voice / scheduling / sync / vision / smart-home tools are DEPRECATED. They are kept (with their tests)
but must warn on import, and nothing under jarvis_platform may import them.

capabilities.messaging_whatsapp (reused by tools/batch2/whatsapp.py's login probe), documents,
research and security_assistant are NOT on the deprecation list and stay allowed.
"""
import ast
import importlib
import os
import sys
import warnings

import pytest

import jarvis_platform

DEPRECATED = {
    "voice": "jarvis_platform.tools.batch2.voice",
    "scheduling": "jarvis_platform.tools.batch2.scheduling",
    "scheduling_demo": "jarvis_platform.tools.batch2.scheduling",
    "cross_device_sync": "jarvis_platform.tools.batch2.sync",
    "cross_device_sync_server": "jarvis_platform.tools.batch2.sync",
    "image_understanding": "jarvis_platform.tools.batch2.vision",
    "video_understanding": "jarvis_platform.tools.batch2.vision",
    "smart_home": "jarvis_platform.tools.batch2.smarthome",
}
# The one known intentional capabilities reuse decision 8 mentions (not deprecated, so allowed).
KNOWN_REUSE = {("jarvis_platform/tools/batch2/whatsapp.py", "capabilities.messaging_whatsapp")}

PKG = os.path.dirname(jarvis_platform.__file__)


def _platform_files():
    for cur, dirs, files in os.walk(PKG):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for f in files:
            if f.endswith(".py"):
                yield os.path.join(cur, f)


def _imports(path):
    """Every module name imported by `path` (static imports + string literals naming capabilities.*)."""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), path)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield a.name
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            yield node.module
            if node.module == "capabilities":
                for a in node.names:
                    yield f"capabilities.{a.name}"
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and node.value.startswith("capabilities."):
            yield node.value.split()[0]          # importlib.import_module("capabilities.x") etc.


def test_no_jarvis_platform_module_imports_a_deprecated_capability():
    bad, seen = [], set()
    for path in _platform_files():
        rel = os.path.relpath(path, os.path.dirname(PKG)).replace(os.sep, "/")
        for mod in _imports(path):
            if not mod.startswith("capabilities."):
                continue
            seen.add((rel, mod))
            if mod.split(".")[1] in DEPRECATED:
                bad.append((rel, mod))
    assert bad == [], f"production code imports deprecated capabilities modules: {bad}"
    assert KNOWN_REUSE <= seen          # the scan really sees capabilities imports


@pytest.mark.parametrize("name", sorted(DEPRECATED))
def test_deprecated_module_warns_on_import_and_names_its_replacement(name):
    full = f"capabilities.{name}"
    if name in ("image_understanding",):
        pytest.importorskip("PIL")
    if name in ("video_understanding",):
        pytest.importorskip("cv2")
    saved = sys.modules.pop(full, None)
    try:
        with warnings.catch_warnings(record=True) as rec:
            warnings.simplefilter("always")
            mod = importlib.import_module(full)
    finally:
        if saved is not None:
            sys.modules[full] = saved          # keep the module identity other tests rely on
    msgs = [str(w.message) for w in rec if issubclass(w.category, DeprecationWarning)
            and full in str(w.message)]
    assert msgs and DEPRECATED[name] in msgs[0]
    assert mod.__doc__.startswith("DEPRECATED (owner decision 8") and DEPRECATED[name] in mod.__doc__
