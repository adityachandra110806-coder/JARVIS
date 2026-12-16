"""JV-MNT-607 (COUNCIL-fix1215-w3 item 10): layer direction. The kernel (core/, security/,
infrastructure/) never imports the platform (jarvis_platform), at module level or inside a
function. A preventive test: it passes at the baseline and fails the moment such an import is
added. The TaskContext refactor and the cycle / global-state finding stay open (deferred)."""
import ast
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
KERNEL_ROOTS = ("core", "security", "infrastructure")
PLATFORM = "jarvis_platform"


def platform_imports(tree):
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            hits += [(node.lineno, a.name) for a in node.names
                     if a.name == PLATFORM or a.name.startswith(PLATFORM + ".")]
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module and (
                node.module == PLATFORM or node.module.startswith(PLATFORM + ".")):
            hits.append((node.lineno, node.module))
        elif (isinstance(node, ast.Call) and isinstance(node.func, (ast.Name, ast.Attribute))
              and (getattr(node.func, "id", None) == "__import__"
                   or getattr(node.func, "attr", None) == "import_module")
              and node.args and isinstance(node.args[0], ast.Constant)
              and isinstance(node.args[0].value, str)
              and (node.args[0].value == PLATFORM or node.args[0].value.startswith(PLATFORM + "."))):
            hits.append((node.lineno, node.args[0].value))
    return hits


def test_kernel_does_not_import_platform():
    files = [p for root in KERNEL_ROOTS for p in (ENGINE / root).rglob("*.py")
             if "__pycache__" not in p.parts]
    assert ENGINE / "core" / "mission_runner.py" in files
    offenders = []
    for p in files:
        tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
        offenders += [f"{p.relative_to(ENGINE).as_posix()}:{line}: {mod}"
                      for line, mod in platform_imports(tree)]
    assert offenders == []


def test_layer_scan_diagnoses_a_forbidden_import_in_a_fixture():
    fixture = (
        "import os\n"
        "from jarvis_platform.daemon import procs\n"
        "def later():\n"
        "    import jarvis_platform.tools.containment as cm\n"
        "    from jarvis_platform import api\n"
        "    import importlib\n"
        "    importlib.import_module('jarvis_platform.bus')\n"
        "    from jarvis_platformx import y\n"     # lookalike: not the platform package
        "    from . import jarvis_platform\n"      # relative: a kernel-local name, not the platform
    )
    assert [m for _, m in platform_imports(ast.parse(fixture))] == [
        "jarvis_platform.daemon", "jarvis_platform.tools.containment", "jarvis_platform",
        "jarvis_platform.bus"]
