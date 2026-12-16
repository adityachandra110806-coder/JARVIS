"""B-2 frozen registry coverage, provenance, and scope boundaries."""

import ast
import inspect
import re
from pathlib import Path

import pytest

from core import tool_registry as registry


DECIDED = {
    "run_python": 3,
    "schedule_task": 3,
    "unschedule_task": 1,
    "check_task_exists": 1,
    # COUNCIL-fix1215-w6a-RULING item 38 (JV-GOV-1059).
    "delete_file": 3,
    "move_file": 3,
}
UNDECIDED = (
    "write_file", "read_file", "list_dir",
    "memory_write", "memory_read", "generate_document", "web_fetch",
    "describe_image", "analyze_video",
)


def test_exact_action_inventory_matches_local_dispatcher():
    assert set(registry.TOOL_REGISTRY) == set(DECIDED) | set(UNDECIDED)
    source = (Path(__file__).resolve().parents[1]
              / "capabilities/local_dispatcher.py").read_text(encoding="utf-8")
    allowlist = next(
        ast.literal_eval(node.value)
        for node in ast.parse(source).body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "_ALLOWED_ACTIONS"
                for target in node.targets)
    )
    assert len(allowlist) == len(registry.TOOL_REGISTRY) == 15
    assert set(registry.TOOL_REGISTRY) == set(allowlist)


@pytest.mark.parametrize("action, tier", DECIDED.items())
def test_decided_tiers(action, tier):
    actual = registry.known_risk_tier(action)
    assert type(actual) is int
    assert actual == tier


@pytest.mark.parametrize("action", UNDECIDED)
def test_undeclared_tiers_are_explicitly_none(action):
    assert registry.TOOL_REGISTRY[action].risk_tier is None
    assert registry.known_risk_tier(action) is None


def test_unknown_action_has_no_tier():
    assert registry.known_risk_tier("made_up_b2_action") is None


def test_registry_mapping_rejects_mutation():
    with pytest.raises(TypeError):
        registry.TOOL_REGISTRY["run_python"] = registry.ToolEntry(risk_tier=0)
    with pytest.raises(TypeError):
        del registry.TOOL_REGISTRY["run_python"]
    assert registry.known_risk_tier("run_python") == 3


def test_registry_entry_rejects_mutation():
    with pytest.raises(AttributeError):
        registry.TOOL_REGISTRY["run_python"].risk_tier = 0
    assert registry.known_risk_tier("run_python") == 3


def test_no_forbidden_module_references_in_source():
    source = inspect.getsource(registry)
    forbidden = (
        "core.a5_gate", "core.continuous_cycle", "core.coordinator",
        "core.executor", "core.route_entrypoint", "core.decision_ledger",
    )
    assert not [name for name in forbidden
                if name in source or name.replace(".", "/") in source]
    # Standard-library-only imports also catch "from core import ..." forms.
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            assert all(alias.name in {"typing", "types"} for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0
            assert node.module in {"typing", "types"}


def test_no_action_vocabulary_in_source():
    source = inspect.getsource(registry)
    forbidden = {
        "RECOVER", "NOTIFY", "RECORD", "ESCALATE", "PROPOSE_ACTION",
        "NO_ACTION_WARRANTED", "ESCALATE_UNDEFINED",
    }
    # Whole words: the required DECISION_RECORD provenance is not RECORD.
    assert not forbidden.intersection(re.findall(r"\b\w+\b", source))


@pytest.mark.xfail(strict=True, reason="JV-GOV-1059: delete_file and move_file now carry a "
                   "recorded tier 3 (COUNCIL-fix1215-w6a item 38)")
@pytest.mark.parametrize("action", ["delete_file", "move_file"])
def test_legacy_delete_and_move_tiers_were_undeclared(action):
    assert registry.TOOL_REGISTRY[action].risk_tier is None
