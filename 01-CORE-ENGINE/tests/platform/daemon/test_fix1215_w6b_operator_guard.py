"""fix1215 W6b item 5 (COUNCIL-fix1215-w6b-RULING), JV-GOV-109: guard test. No deployed API, CLI
or tool code makes a privileged resume() / requeue() call; the operator contract stays enforced.
"""
import ast
import os
import pathlib
import sys
import types
from types import SimpleNamespace

import pytest

from jarvis_platform.daemon import JarvisDaemon, MissionQueue, QState, intake
from jarvis_platform.mission import MissionState, MissionStore

ENGINE_ROOT = pathlib.Path(__file__).resolve().parents[3]
PLATFORM = ENGINE_ROOT / "jarvis_platform"


# ------------------------------------------------------------------ JV-GOV-109
PRIVILEGED = ("resume", "requeue")
# The one deliberate privileged caller: the simulation's own operator step (not a deployed entry
# point). The guard must tell it apart from API / CLI / tool code: it is allowed by exact file.
SIM_ALLOWED = {"sim/scenarios.py": {"resume": 1}}


def privileged_calls(source: str):
    """(lineno, name) of every resume()/requeue() call that is, or could be, privileged: an
    `operator` keyword that is not the literal False, a **kwargs or *args expansion, or a
    positional argument in the operator position."""
    out = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", None)
        if name not in PRIVILEGED:
            continue
        positional_limit = 0 if name == "resume" else 1          # requeue(item_id, operator)
        risky = len(node.args) > positional_limit or any(isinstance(a, ast.Starred) for a in node.args)
        for kw in node.keywords:
            if kw.arg is None:                                   # **kwargs
                risky = True
            elif kw.arg == "operator" and not (isinstance(kw.value, ast.Constant)
                                               and kw.value.value is False):
                risky = True
        if risky:
            out.append((node.lineno, name))
    return out


def test_gov109_guard_rejects_a_synthetic_production_call():
    assert privileged_calls("def route(d):\n    d.resume(operator=True)\n") == [(2, "resume")]
    assert privileged_calls("q.requeue(7, operator=flag)\n") == [(1, "requeue")]
    assert privileged_calls("q.requeue(7, True)\n") == [(1, "requeue")]
    assert privileged_calls("d.resume(**opts)\n") == [(1, "resume")]
    assert privileged_calls("d.resume(*a)\n") == [(1, "resume")]
    # not privileged: the default, an explicit False, and unrelated names
    assert privileged_calls("d.resume()\nd.resume(operator=False)\nq.requeue(3)\nx.resumed(operator=True)\n") == []


def test_gov109_no_deployed_api_cli_or_tool_code_makes_a_privileged_call():
    found = {}
    files = sorted(PLATFORM.rglob("*.py"))
    assert len(files) > 50, "the platform tree was not found"
    for path in files:
        rel = path.relative_to(PLATFORM).as_posix()
        hits = privileged_calls(path.read_text(encoding="utf-8"))
        if hits:
            found[rel] = hits
    # every deployed entry point (api/, daemon/, tools/, __main__.py, ...) is clean
    assert {k: v for k, v in found.items() if k not in SIM_ALLOWED} == {}
    # the simulation caller is the known, counted exception and nothing more
    for rel, allowed in SIM_ALLOWED.items():
        counts = {}
        for _line, name in found.get(rel, []):
            counts[name] = counts.get(name, 0) + 1
        assert counts == allowed, rel


def test_gov109_operator_contract_stays_enforced():
    q = MissionQueue()
    i = q.enqueue("g")
    q.claim_next()
    q.interrupt_running("x")
    with pytest.raises(PermissionError):
        q.requeue(i)
    with pytest.raises(PermissionError):
        q.requeue(i, operator="yes")             # only the literal True
    assert q.get(i).state is QState.INTERRUPTED
    with pytest.raises(PermissionError):
        JarvisDaemon.resume(SimpleNamespace(), operator=1)
