"""F-042: static reachability and exactly the five authorized dynamic predicates.

This does not detect reflection outside those predicates (for example,
sys.modules indirection or reconstructed identifiers), or establish intent.
All negative fixtures and mutations live exclusively under tmp_path.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path
import shutil

import pytest

from core.executor import FORBIDDEN_PRODUCTION_IMPORTERS


REPO_ROOT = Path(__file__).resolve().parents[1]


@dataclass
class _Closure:
    modules: set[str] = field(default_factory=set)
    files: set[Path] = field(default_factory=set)
    violations: list[str] = field(default_factory=list)


def _transitive_first_party_imports(entry_path: Path, repo_root: Path) -> _Closure:
    """Parse local imports without executing them, including package initializers.

    First-party names are resolved against repo_root, without a package allowlist.
    From-import names are also tried as submodules, conservatively covering both
    exported attributes and Python's implicit submodule loading behavior.
    """
    repo_root = repo_root.resolve()
    result = _Closure()
    pending: list[tuple[str, Path]] = []

    def queue_module(name: str) -> None:
        parts = name.split(".")
        # Queue every existing initializer, including namespace-package parents
        # that have no initializer themselves but have regular descendants.
        for length in range(1, len(parts) + 1):
            prefix = parts[:length]
            base = repo_root.joinpath(*prefix)
            module_file = base.with_suffix(".py")
            initializer = base / "__init__.py"
            if initializer.is_file():
                pending.append((".".join(prefix), initializer))
            elif module_file.is_file():
                pending.append((".".join(prefix), module_file))
                break  # A plain module cannot contain child modules.

    entry_path = entry_path.resolve()
    parts = list(entry_path.relative_to(repo_root).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    queue_module(".".join(parts))
    assert entry_path.is_file(), f"Missing entrypoint: {entry_path}"

    while pending:
        module, path = pending.pop()
        if path in result.files:
            continue
        result.files.add(path)
        result.modules.add(module)
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        package = module.split(".")
        if path.name != "__init__.py":
            package.pop()

        for node in ast.walk(tree):
            imports: list[str] = []
            if isinstance(node, ast.Import):
                imports = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    assert node.level <= len(package), (
                        f"{path}:{node.lineno}: relative import beyond package"
                    )
                    parent = package[:len(package) - node.level + 1]
                    suffix = node.module.split(".") if node.module else []
                    base = ".".join(parent + suffix)
                else:
                    base = node.module or ""
                imports = [base]
                imports.extend(
                    f"{base}.{alias.name}" for alias in node.names
                    if alias.name != "*"
                )

            for name in imports:
                if name.split(".")[0] in {"importlib", "builtins"}:
                    result.violations.append(
                        f"{path}:{node.lineno}: dynamic import capability: {name}"
                    )
                if name:
                    queue_module(name)
            if isinstance(node, ast.Name) and node.id in {"__import__", "__builtins__"}:
                result.violations.append(f"{path}:{node.lineno}: dynamic name: {node.id}")
            if isinstance(node, ast.Constant) and node.value == "__import__":
                result.violations.append(f"{path}:{node.lineno}: dynamic literal: __import__")
    return result


def _assert_isolated(closure: _Closure) -> None:
    assert not closure.violations, "\n".join(closure.violations)
    assert "core.executor" not in closure.modules, (
        "Forbidden dependency: core.executor is reachable"
    )


def _write_tree(root: Path, sources: dict[str, str]) -> Path:
    for relative, source in sources.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
    return root / "core/entry.py"


@pytest.mark.parametrize("module", FORBIDDEN_PRODUCTION_IMPORTERS)
def test_production_entrypoint_is_isolated(module: str) -> None:
    entry = REPO_ROOT.joinpath(*module.split(".")).with_suffix(".py")
    _assert_isolated(_transitive_first_party_imports(entry, REPO_ROOT))


@pytest.mark.parametrize("source", [
    "import core.executor as target",
    "from core.executor import target",
    "from core import executor",
    "from . import executor",
    "from .executor import target",
])
def test_detects_direct_forbidden_edge(tmp_path: Path, source: str) -> None:
    entry = _write_tree(tmp_path, {
        "core/__init__.py": "",
        "core/entry.py": source,
        "core/executor.py": "target = None",
    })
    closure = _transitive_first_party_imports(entry, tmp_path)
    with pytest.raises(AssertionError, match="Forbidden dependency: core.executor"):
        _assert_isolated(closure)


@pytest.mark.parametrize("source", [
    "import infrastructure.sub.bridge",
    "from infrastructure.sub import bridge",
])
def test_detects_transitive_forbidden_edge(tmp_path: Path, source: str) -> None:
    entry = _write_tree(tmp_path, {
        "core/__init__.py": "",
        "core/entry.py": source,
        "core/executor.py": "",
        "infrastructure/__init__.py": "",
        "infrastructure/sub/__init__.py": "",
        "infrastructure/sub/bridge.py": "from .. import helper",
        "infrastructure/helper.py": "from security import guard",
        "security/__init__.py": "",
        "security/guard.py": "from application import dispatch",
        "application/__init__.py": "",
        "application/dispatch.py": "import core.executor",
    })
    with pytest.raises(AssertionError, match="Forbidden dependency: core.executor"):
        _assert_isolated(_transitive_first_party_imports(entry, tmp_path))


@pytest.mark.parametrize("parent", ["infrastructure", "infrastructure/sub"])
@pytest.mark.parametrize("source", [
    "import infrastructure.sub.bridge",
    "from infrastructure.sub.bridge import target",
])
def test_detects_parent_initializer_only_edge(
    tmp_path: Path, parent: str, source: str,
) -> None:
    sources = {
        "core/__init__.py": "",
        "core/entry.py": source,
        "core/executor.py": "",
        "infrastructure/__init__.py": "",
        "infrastructure/sub/__init__.py": "",
        "infrastructure/sub/bridge.py": "target = None",
    }
    sources[f"{parent}/__init__.py"] = "from core import executor"
    entry = _write_tree(tmp_path, sources)
    with pytest.raises(AssertionError, match="Forbidden dependency: core.executor"):
        _assert_isolated(_transitive_first_party_imports(entry, tmp_path))


@pytest.mark.parametrize("source, line, predicate", [
    ('import importlib\nload = getattr(importlib, "import_module")\nload("core.executor")',
     1, "dynamic import capability: importlib"),
    ('import builtins\nload = getattr(builtins, "__import__")\nload("core.executor")',
     1, "dynamic import capability: builtins"),
    ("import importlib.util as loader", 1, "dynamic import capability: importlib.util"),
    ("from importlib import import_module as loader", 1, "dynamic import capability: importlib"),
    ("from builtins import getattr as lookup", 1, "dynamic import capability: builtins"),
    ("import builtins.example as alias", 1, "dynamic import capability: builtins.example"),
    ("\nloader = __import__", 2, "dynamic name: __import__"),
    ("namespace = __builtins__", 1, "dynamic name: __builtins__"),
    ('key = "__import__"', 1, "dynamic literal: __import__"),
])
def test_detects_dynamic_predicates_in_dependency(
    tmp_path: Path, source: str, line: int, predicate: str,
) -> None:
    entry = _write_tree(tmp_path, {
        "core/__init__.py": "",
        "core/entry.py": "from infrastructure import bridge",
        "infrastructure/__init__.py": "",
        "infrastructure/bridge.py": source,
    })
    closure = _transitive_first_party_imports(entry, tmp_path)
    diagnostic = f"{tmp_path / 'infrastructure/bridge.py'}:{line}: {predicate}"
    assert diagnostic in closure.violations
    with pytest.raises(AssertionError) as failure:
        _assert_isolated(closure)
    assert diagnostic in str(failure.value)


def test_mutated_disposable_source_copy_fails(tmp_path: Path) -> None:
    entries = [
        REPO_ROOT.joinpath(*module.split(".")).with_suffix(".py")
        for module in FORBIDDEN_PRODUCTION_IMPORTERS
    ]
    original_closures = [
        _transitive_first_party_imports(entry, REPO_ROOT) for entry in entries
    ]
    files = {REPO_ROOT / "core/executor.py"}
    for closure in original_closures:
        _assert_isolated(closure)
        files.update(closure.files)
    files.update(_transitive_first_party_imports(REPO_ROOT / "core/executor.py", REPO_ROOT).files)
    for source in files:
        destination = tmp_path / source.relative_to(REPO_ROOT)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)

    for entry, original in zip(entries, original_closures):
        copied = _transitive_first_party_imports(tmp_path / entry.relative_to(REPO_ROOT), tmp_path)
        assert copied.modules == original.modules
        _assert_isolated(copied)

    mutated = tmp_path / entries[0].relative_to(REPO_ROOT)
    with mutated.open("a", encoding="utf-8") as stream:
        stream.write("\nimport core.executor\n")
    with pytest.raises(AssertionError, match="Forbidden dependency: core.executor"):
        _assert_isolated(_transitive_first_party_imports(mutated, tmp_path))
