"""fix1215 W6a K2 item 43 (JV-MNT-611): every reviewed dormant A0-A5 module
carries the DORMANT marker, and no live entry point imports one (static AST
closure over the kernel and platform packages)."""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MARKER = "DORMANT A0-A5 (JV-MNT-611): reviewed, merged, not activated; " \
         "not reachable from any live entry point."
DORMANT = ("decision_ledger", "objective_selector", "a5_gate", "planner", "executor",
           "coordinator", "continuous_cycle", "campaign_registration", "eligibility_streak")
LIVE_ENTRY_POINTS = ("core.route_entrypoint", "core.bootstrap", "core.reconciliation_sweep",
                     "core.state_writer", "core.f108_supervision", "core.f108_worker",
                     "core.f108_launcher", "core.mission_runner")
PACKAGES = ("core", "infrastructure", "security", "capabilities", "jarvis_platform", "tools")


@pytest.mark.parametrize("name", DORMANT)
def test_mnt611_dormant_module_has_marker(name):
    doc = ast.get_docstring(ast.parse((ROOT / "core" / f"{name}.py").read_text(encoding="utf-8")))
    assert doc is not None and doc.splitlines()[0] == MARKER


def test_mnt611_marker_only_on_the_inventory():
    marked = {p.stem for p in (ROOT / "core").glob("*.py")
              if MARKER in p.read_text(encoding="utf-8")}
    assert marked == set(DORMANT)


def _module_path(name):
    base = ROOT.joinpath(*name.split("."))
    for path in (base.with_suffix(".py"), base / "__init__.py"):
        if path.is_file():
            return path
    return None


def _imports(name, path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    package = name if path.name == "__init__.py" else name.rpartition(".")[0]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                parts = package.split(".")
                parts = parts[:len(parts) - (node.level - 1)]
                module = ".".join(parts + ([node.module] if node.module else []))
            else:
                module = node.module or ""
            yield module
            for alias in node.names:
                yield f"{module}.{alias.name}"


def test_mnt611_no_live_entry_point_imports_a_dormant_module():
    roots = list(LIVE_ENTRY_POINTS) + [
        ".".join(p.relative_to(ROOT).with_suffix("").parts).removesuffix(".__init__")
        for p in (ROOT / "jarvis_platform").rglob("*.py")]
    seen, stack = set(), [r for r in roots if _module_path(r)]
    while stack:
        name = stack.pop()
        if name in seen:
            continue
        seen.add(name)
        for imported in _imports(name, _module_path(name)):
            if imported.split(".")[0] in PACKAGES and imported not in seen:
                if _module_path(imported) is not None:
                    stack.append(imported)
    reached = {f"core.{d}" for d in DORMANT} & seen
    assert reached == set(), f"live entry points reach dormant modules: {sorted(reached)}"
    assert "core.mission_runner" in seen and "core.campaign_state" in seen
