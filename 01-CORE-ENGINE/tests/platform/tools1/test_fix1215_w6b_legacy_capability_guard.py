"""fix1215 W6b items 10 and 11 (COUNCIL-fix1215-w6b-RULING), JV-SEC-211 + JV-SEC-510: guard test.

capabilities/local_dispatcher.py (its `run_python` runs a script with the full daemon environment
and no limits), capabilities/scheduling.py and capabilities.security_assistant.run_interpreter_trace
are ungated `subprocess.run` sinks with no production caller. This guard keeps it that way:

* no deployed module (jarvis_platform/, core/, security/, infrastructure/, tools/) imports the
  legacy dispatcher, the legacy scheduler or the demo launcher that drives them, directly, by a
  module-name string, or through another capabilities module it does import;
* no deployed module touches `run_interpreter_trace` (the subprocess entry point of
  security_assistant) or `run_python`'s owner `LocalDispatcher`.

The live `security_scan` tool's DATA-ONLY use of capabilities.security_assistant (its patterns and
directory filters) is allowed and is shown still working. Deleting or changing the legacy modules
is not done here (JV-MNT-612, owner decision)."""
import ast
import pathlib
import sys

import pytest

ENGINE_ROOT = pathlib.Path(__file__).resolve().parents[3]
DEPLOYED_ROOTS = ("jarvis_platform", "core", "security", "infrastructure", "tools")
FORBIDDEN_MODULES = ("capabilities.local_dispatcher", "capabilities.scheduling",
                     "capabilities.demo_harness")
FORBIDDEN_NAMES = ("run_interpreter_trace", "LocalDispatcher")


def violations(source: str, module: str = "") -> list:
    """Forbidden imports / references in one module's source (parsed, never imported)."""
    out = []
    tree = ast.parse(source)
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                docstrings.add(id(body[0].value))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name.startswith(FORBIDDEN_MODULES):
                    out.append(f"{module}:{node.lineno}: import {a.name}")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if node.level and module:                      # relative import: resolve it
                base = module.split(".")[: -node.level]
                mod = ".".join(base + ([mod] if mod else []))
            for a in node.names:
                full = f"{mod}.{a.name}"
                if mod.startswith(FORBIDDEN_MODULES) or full.startswith(FORBIDDEN_MODULES):
                    out.append(f"{module}:{node.lineno}: from {mod} import {a.name}")
                if a.name in FORBIDDEN_NAMES:
                    out.append(f"{module}:{node.lineno}: imports the name {a.name}")
        elif isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_NAMES:
            out.append(f"{module}:{node.lineno}: attribute .{node.attr}")
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            out.append(f"{module}:{node.lineno}: name {node.id}")
        elif (isinstance(node, ast.Constant) and isinstance(node.value, str)
              and id(node) not in docstrings):
            v = node.value.strip()
            if v.startswith(FORBIDDEN_MODULES) or v in FORBIDDEN_NAMES:
                out.append(f"{module}:{node.lineno}: string {v[:60]!r}")
    return out


def capability_imports(source: str) -> set:
    """Top-level `capabilities.<module>` names a module's source imports."""
    out = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            out |= {".".join(a.name.split(".")[:2]) for a in node.names
                    if a.name.startswith("capabilities.")}
        elif isinstance(node, ast.ImportFrom) and not node.level:
            mod = node.module or ""
            if mod == "capabilities":
                out |= {f"capabilities.{a.name}" for a in node.names}
            elif mod.startswith("capabilities."):
                out.add(".".join(mod.split(".")[:2]))
    return out


def deployed_files():
    for root in DEPLOYED_ROOTS:
        base = ENGINE_ROOT / root
        assert base.is_dir(), root
        for path in sorted(base.rglob("*.py")):
            yield path, ".".join(path.relative_to(ENGINE_ROOT).with_suffix("").parts)


# ---- the guard is shown to fail on synthetic violations
@pytest.mark.parametrize("source", [
    "import capabilities.local_dispatcher\n",
    "from capabilities.local_dispatcher import LocalDispatcher\n",
    "from capabilities import local_dispatcher\n",
    "from capabilities import scheduling as s\n",
    "from capabilities.scheduling import create_one_shot_task\n",
    "import capabilities.demo_harness as h\n",
    "import importlib\nm = importlib.import_module('capabilities.local_dispatcher')\n",
    "m = __import__('capabilities.scheduling')\n",
    "from capabilities.security_assistant import run_interpreter_trace\n",
    "from capabilities import security_assistant as sa\nsa.run_interpreter_trace('.')\n",
    "from capabilities import security_assistant as sa\nf = getattr(sa, 'run_interpreter_trace')\n",
    "def f(d):\n    return d.LocalDispatcher().dispatch({'action': 'run_python'})\n",
])
def test_guard_rejects_synthetic_forbidden_imports_and_references(source):
    assert violations(source, "jarvis_platform.synthetic") != []


def test_guard_accepts_the_data_only_security_assistant_use():
    ok = ("from capabilities import security_assistant as sa\n"
          "patterns = list(sa._SECRET_PATTERNS)\nskip = sa._SKIP_DIR_NAMES\n"
          "'''a docstring may name capabilities.local_dispatcher'''\n")
    assert violations(ok, "jarvis_platform.tools.security") == []


# ---- the live tree
def test_no_deployed_module_reaches_the_legacy_dispatcher_scheduler_or_trace_subprocess():
    found, direct = [], set()
    n = 0
    for path, module in deployed_files():
        n += 1
        src = path.read_text(encoding="utf-8")
        found += violations(src, module)
        direct |= capability_imports(src)
    assert n > 100, "the deployed tree was not found"
    assert found == []
    # transitive: what the capabilities modules that ARE imported by deployed code import in turn
    seen, todo = set(), sorted(direct)
    while todo:
        mod = todo.pop()
        if mod in seen:
            continue
        seen.add(mod)
        path = ENGINE_ROOT / (mod.replace(".", "/") + ".py")
        if path.is_file():
            todo += sorted(capability_imports(path.read_text(encoding="utf-8")) - seen)
    assert "capabilities.security_assistant" in seen          # the allowed, data-only import
    assert not [m for m in seen if m.startswith(FORBIDDEN_MODULES)], sorted(seen)


def test_live_security_scan_still_works_with_the_data_only_import(tmp_path):
    from jarvis_platform.tools import security
    (tmp_path / "app.py").write_text('GITHUB_TOKEN = "ghp_' + "a1B2" * 9 + '"\nx = 1\n', encoding="utf-8")
    (tmp_path / "clean.py").write_text("x = 1\n", encoding="utf-8")
    found = security.scan(str(tmp_path))
    assert found and {f["path"] for f in found} == {"app.py"}
    assert all(set(f) == {"path", "line", "kind"} for f in found)      # excerpts withheld

# ---- JV-SEC-501-L2 (COUNCIL-fix1215-w10-RULING item 10: FIX, test and record only)
# Finding: capabilities/local_dispatcher.py's `web_fetch` has no `destination_check`. It is not
# reachable in production: no jarvis_platform or core module imports LocalDispatcher. The guard
# above is what keeps that true; these tests show it rejects an INERT LocalDispatcher import (the
# files are parsed, never imported or run) planted in each of the two roots the ruling names.
# The legacy dispatcher itself is not touched.
INERT_LOCAL_DISPATCHER_IMPORTS = (
    "from capabilities.local_dispatcher import LocalDispatcher\n",
    "import capabilities.local_dispatcher\n",
    "from capabilities import local_dispatcher\n",
    "def later():\n    from capabilities.local_dispatcher import LocalDispatcher as _L\n",
)


@pytest.mark.parametrize("root", ["jarvis_platform", "core"])
@pytest.mark.parametrize("source", INERT_LOCAL_DISPATCHER_IMPORTS)
def test_sec501_l2_guard_rejects_an_inert_local_dispatcher_import_in_each_root(root, source):
    """JV-SEC-501-L2: the SEC-211 / SEC-510 static guard covers both roots."""
    assert root in DEPLOYED_ROOTS
    found = violations(source, f"{root}.synthetic_inert")
    assert found and all(f.startswith(f"{root}.synthetic_inert:") for f in found)


def test_sec501_l2_the_tree_scan_finds_the_inert_import_in_both_roots(tmp_path, monkeypatch):
    """JV-SEC-501-L2: the same walk the live-tree test uses (deployed_files + violations), run on
    a synthetic tree in which one jarvis_platform module and one core module carry the inert
    import and every other module is clean."""
    for root in DEPLOYED_ROOTS:
        (tmp_path / root / "sub").mkdir(parents=True)
        (tmp_path / root / "clean.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "jarvis_platform" / "sub" / "inert.py").write_text(
        INERT_LOCAL_DISPATCHER_IMPORTS[0], encoding="utf-8")
    (tmp_path / "core" / "inert.py").write_text(INERT_LOCAL_DISPATCHER_IMPORTS[0], encoding="utf-8")
    monkeypatch.setattr(sys.modules[__name__], "ENGINE_ROOT", tmp_path)
    found = [v for path, module in deployed_files()
             for v in violations(path.read_text(encoding="utf-8"), module)]
    assert {f.split(":")[0] for f in found} == {"jarvis_platform.sub.inert", "core.inert"}


def test_sec501_l2_no_live_jarvis_platform_or_core_module_names_local_dispatcher():
    """JV-SEC-501-L2, the live tree: the two roots are scanned and are clean today."""
    seen = {"jarvis_platform": 0, "core": 0}
    for path, module in deployed_files():
        root = module.split(".")[0]
        if root in seen:
            seen[root] += 1
            assert violations(path.read_text(encoding="utf-8"), module) == [], module
    assert seen["jarvis_platform"] > 50 and seen["core"] > 20, seen
