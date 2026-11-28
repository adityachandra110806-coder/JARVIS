import ast
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    ("module", "usage_scope"),
    [
        ("deployment", "demo/dev use on a test HTTP artifact"),
        ("voice", "Windows demo/dev use"),
        ("smart_home", "discovery-only demo/dev use"),
        ("cross_device_sync", "isolated demo/dev testing"),
        ("security_assistant", "defensive repository development only"),
    ],
)
def test_module_docstring_discloses_h0_boundary_and_usage_scope(module, usage_scope):
    # F-027: Read the module docstring without importing the capability.
    source = Path(__file__).resolve().parents[1] / f"{module}.py"
    docstring = ast.get_docstring(ast.parse(source.read_text(encoding="utf-8")))
    assert docstring is not None
    disclosure = " ".join(docstring.split())

    assert "outside the H0 gate sequence" in disclosure
    assert "H0 kill switch does not govern" in disclosure
    assert "H0 writes no audit rows" in disclosure
    assert usage_scope in disclosure
