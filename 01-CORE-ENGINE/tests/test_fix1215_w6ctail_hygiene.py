"""fix1215 w6c tail: static checks (run on every host, no engine and no bash needed).

JV-SEC-1458 (COUNCIL-fix1215-w6c-RULING.md item 20): the controller-crash test in
tests/test_sandbox_validation_docker.py must reap and list ONLY containers carrying its own,
test-owned jarvis.controller label (teardown included), and must refuse to run when Night Shift
is active or its status is indeterminate.
"""
from __future__ import annotations

import ast
from pathlib import Path

TESTS = Path(__file__).resolve().parent
DOCKER_TEST = TESTS / "test_sandbox_validation_docker.py"
CRASH_TEST = "test_no_container_is_left_after_a_controller_crash"


def _tree():
    return ast.parse(DOCKER_TEST.read_text(encoding="utf-8"))


def _func(tree, name):
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{name} not found in {DOCKER_TEST.name}")


def _calls(node, attr_or_name):
    out = []
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            f = n.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
            if name == attr_or_name:
                out.append(n)
    return out


def test_every_reap_in_the_docker_tests_names_a_controller():
    """No unfiltered reap_orphans() anywhere in the file: an unfiltered reap removes every
    jarvis.sandbox=1 container on the engine, including Night Shift's and other controllers'."""
    bad = [c.lineno for c in _calls(_tree(), "reap_orphans")
           if not any(k.arg == "controller" for k in c.keywords)]
    assert bad == [], f"reap_orphans() without controller= at lines {bad}"


def test_crash_test_lists_only_its_own_containers():
    fn = _func(_tree(), CRASH_TEST)
    direct = [c.lineno for c in _calls(fn, "containers")]
    assert direct == [], f"crash test lists containers without its controller label at {direct}"
    assert _calls(fn, "own_containers"), "crash test must list through own_containers()"
    assert _calls(fn, "reap_own"), "crash test must reap through reap_own()"


def test_crash_test_reaps_its_own_label_in_teardown():
    fn = _func(_tree(), CRASH_TEST)
    tries = [n for n in ast.walk(fn) if isinstance(n, ast.Try) and n.finalbody]
    assert tries, "crash test has no try/finally teardown"
    final_calls = [c for t in tries for s in t.finalbody for c in _calls(s, "reap_own")]
    assert final_calls, "teardown does not reap the test's own controller label"


def test_crash_test_refuses_before_touching_the_engine_and_labels_its_controller():
    fn = _func(_tree(), CRASH_TEST)
    refusal = _calls(fn, "night_shift_refusal")
    assert refusal, "crash test does not check Night Shift before running"
    first_engine = min(c.lineno for c in _calls(fn, "reap_own") + _calls(fn, "Popen"))
    assert min(c.lineno for c in refusal) < first_engine
    src = ast.get_source_segment(DOCKER_TEST.read_text(encoding="utf-8"), fn) or ""
    assert "set_controller(" in src, "the crash controller must carry the test-owned label"
