"""JV-ARCH-2261 (COUNCIL-fix1215-w3 item 9): no product module imports the test tree.

Emulated enrollment and safety construction live in non-deployed test support
(tests/_demo_runtime.py, tests/platform/_b6_test_binding.py); product code takes an injected
runtime (capabilities demo, reflection, memory-documents harness) or an injected simulation
binding (jarvis_platform/sim/harness.py). This AST scan covers module-level and function-local
imports across every product root, including jarvis_platform/sim/harness.py.
"""
import ast
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
PRODUCT_ROOTS = ("core", "security", "infrastructure", "capabilities", "jarvis_platform")
EXCLUDED = (ENGINE / "capabilities" / "tests",)


def _imports_tests(tree):
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            hits += [(node.lineno, a.name) for a in node.names
                     if a.name == "tests" or a.name.startswith("tests.")]
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module and (
                node.module == "tests" or node.module.startswith("tests.")):
            hits.append((node.lineno, node.module))
    return hits


def _product_files():
    for root in PRODUCT_ROOTS:
        for p in (ENGINE / root).rglob("*.py"):
            if "__pycache__" in p.parts or any(ex in p.parents for ex in EXCLUDED):
                continue
            yield p


def test_no_product_module_imports_tests():
    files = list(_product_files())
    assert ENGINE / "jarvis_platform" / "sim" / "harness.py" in files
    assert ENGINE / "capabilities" / "demo_harness.py" in files
    offenders = []
    for p in files:
        tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
        offenders += [f"{p.relative_to(ENGINE).as_posix()}:{line}: {mod}" for line, mod in _imports_tests(tree)]
    assert offenders == []


def test_scan_detects_function_local_tests_import():
    tree = ast.parse("def f():\n    from tests._x import y\n    import tests.platform.z as q\n")
    assert [m for _, m in _imports_tests(tree)] == ["tests._x", "tests.platform.z"]


# ---- the callers take their runtime / binding by injection and refuse without it

def test_demo_callers_refuse_without_an_injected_runtime(tmp_path):
    import pytest
    from capabilities import demo_harness, reflection
    from capabilities import memory_documents_integration_harness as mdh
    assert demo_harness.main() == 2
    assert mdh.main() == 2
    with pytest.raises(RuntimeError, match="not injected"):
        reflection.run_reflection_cycle()
    with pytest.raises(RuntimeError, match="not injected"):
        mdh.run_development_integration_harness(str(tmp_path / "r"))
    assert not (tmp_path / "r").exists()


def test_demo_runtime_builder_is_test_support_and_keeps_the_r1_refusal():
    import inspect
    from tests import _demo_runtime
    assert "refuse_in_r1(\"build_throwaway_runtime\")" in inspect.getsource(
        _demo_runtime.build_throwaway_runtime)


def test_sim_world_refuses_without_an_injected_binding(tmp_path, monkeypatch):
    import pytest
    from jarvis_platform.sim import harness
    monkeypatch.setattr(harness, "_SIM_BINDING", None)
    if not harness._b6_present():
        pytest.skip("no B6 code in this tree: the sim needs no binding")
    assert harness.b6_binding_mode() == harness.SIM_BINDING_NOT_INJECTED
    with pytest.raises(harness.SimBindingNotInjected):
        with harness.Sim(str(tmp_path)):
            pass
