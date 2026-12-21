"""JV-GOV-303 (COUNCIL-fix1215-w3 item 5 (b)): the repository-local runtime
import closure of both gate chokepoints is protected by ScopeGuard Layer 2.

Every module reachable from core/mission_runner.py and core/route_entrypoint.py
through repository-local imports -- module level and function-local alike --
must be an exact FORBIDDEN_RELATIVE entry or lie under a FORBIDDEN_PREFIXES
tree. Imports guarded by `if TYPE_CHECKING:` are not runtime imports and are
not followed. This is test-time generation only; nothing is derived at
runtime.
"""

import ast
import os
from pathlib import Path

from security.scope_guard import FORBIDDEN_PREFIXES, FORBIDDEN_RELATIVE

APP_ROOT = Path(__file__).resolve().parents[1]
CHOKEPOINTS = ("core/mission_runner.py", "core/route_entrypoint.py")


def _is_type_checking(test):
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING")


def _imported_names(tree, package):
    """Yield dotted module names imported anywhere in `tree` (including inside
    functions), skipping `if TYPE_CHECKING:` bodies."""
    stack = [tree]
    while stack:
        node = stack.pop()
        if isinstance(node, ast.If) and _is_type_checking(node.test):
            stack.extend(node.orelse)
            continue
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split(".")
                base = base[: len(base) - (node.level - 1)] if node.level > 1 else base
                prefix = ".".join(base)
                mod = f"{prefix}.{node.module}" if node.module else prefix
            else:
                mod = node.module or ""
            yield mod
            for alias in node.names:
                yield f"{mod}.{alias.name}"
        stack.extend(ast.iter_child_nodes(node))


def _resolve(name, root):
    """Repository-local file for dotted `name`, or None if not local."""
    parts = name.split(".")
    candidate = root.joinpath(*parts)
    if candidate.with_suffix(".py").is_file():
        return candidate.with_suffix(".py")
    if (candidate / "__init__.py").is_file():
        return candidate / "__init__.py"
    return None


def _rel(path, root):
    return path.relative_to(root).as_posix()


def import_closure(root, starts):
    seen, queue = set(), [root / s for s in starts]
    while queue:
        path = queue.pop()
        rel = _rel(path, root)
        if rel in seen:
            continue
        seen.add(rel)
        package = ".".join(Path(rel).with_suffix("").parts[:-1])
        if path.name == "__init__.py":
            package = ".".join(Path(rel).parts[:-1])
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for name in _imported_names(tree, package):
            parts = name.split(".")
            # A package import also executes each parent package __init__.
            for i in range(1, len(parts) + 1):
                hit = _resolve(".".join(parts[:i]), root)
                if hit is not None and _rel(hit, root) not in seen:
                    queue.append(hit)
    return seen


def _covered(rel):
    if rel in FORBIDDEN_RELATIVE:
        return True
    return any(rel.startswith(p if p.endswith("/") else p + "/") for p in FORBIDDEN_PREFIXES)


def test_chokepoint_import_closure_is_protected():
    closure = import_closure(APP_ROOT, CHOKEPOINTS)
    assert set(CHOKEPOINTS) <= closure
    assert "core/plan_safety.py" in closure     # sanity: the walk follows imports
    uncovered = sorted(rel for rel in closure if not _covered(rel))
    assert uncovered == [], f"chokepoint import closure not protected: {uncovered}"


def test_closure_walk_follows_function_local_and_relative_imports(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "pkg" / "entry.py").write_text(
        "from typing import TYPE_CHECKING\n"
        "if TYPE_CHECKING:\n    import pkg.typing_only\n"
        "def run():\n    from . import local_dep\n    import pkg.deep.mod\n",
        encoding="utf-8")
    (tmp_path / "pkg" / "local_dep.py").write_text("", encoding="utf-8")
    (tmp_path / "pkg" / "typing_only.py").write_text("", encoding="utf-8")
    (tmp_path / "pkg" / "deep").mkdir()
    (tmp_path / "pkg" / "deep" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "pkg" / "deep" / "mod.py").write_text("import json\n", encoding="utf-8")

    closure = import_closure(tmp_path, ["pkg/entry.py"])

    assert closure == {"pkg/entry.py", "pkg/__init__.py", "pkg/local_dep.py",
                       "pkg/deep/__init__.py", "pkg/deep/mod.py"}
