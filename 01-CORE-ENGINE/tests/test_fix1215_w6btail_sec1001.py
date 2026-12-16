"""JV-SEC-1001 (COUNCIL-fix1215-w6b item 44, FIX after SEC-1000): the tracer traces module and
class bodies with scope-aware traversal, and reports each finding once. Fixtures are source text
written to a temp file and parsed by the tracer only; nothing here is imported or executed."""
import textwrap

from tools.interpreter_trace import scan_file


def _scan(tmp_path, source):
    p = tmp_path / "fixture_mod.py"
    p.write_text(textwrap.dedent(source), encoding="utf-8")
    findings, _ = scan_file(str(p))
    return [(f.function, f.sink, f.line) for f in findings]


def test_sec1001_module_body_is_traced(tmp_path):
    src = """\
    import subprocess
    cmd = payload["command"]
    subprocess.run(cmd)
    """
    assert _scan(tmp_path, src) == [("<module>", "subprocess.run", 3)]


def test_sec1001_class_body_is_traced(tmp_path):
    src = """\
    import subprocess
    class Job:
        cmd = payload["command"]
        subprocess.run(cmd)
    """
    assert _scan(tmp_path, src) == [("Job", "subprocess.run", 4)]


def test_sec1001_module_decorator_and_default_are_traced_in_the_module_scope(tmp_path):
    src = """\
    import os
    @register(os.system(payload["a"]))
    def f(x=eval(payload["b"])):
        return x
    """
    assert sorted(_scan(tmp_path, src)) == [("<module>", "eval", 3), ("<module>", "os.system", 2)]


def test_sec1001_function_finding_still_appears_once(tmp_path):
    src = """\
    import subprocess
    def go(command):
        subprocess.run(command)
    """
    assert _scan(tmp_path, src) == [("go", "subprocess.run", 3)]


def test_sec1001_method_finding_appears_once(tmp_path):
    src = """\
    import subprocess
    class Job:
        def go(self, command):
            subprocess.run(command)
    """
    assert _scan(tmp_path, src) == [("go", "subprocess.run", 4)]


def test_sec1001_nested_function_finding_appears_once(tmp_path):
    src = """\
    import subprocess
    def outer(command):
        def inner(command):
            subprocess.run(command)
        return inner
    """
    assert _scan(tmp_path, src) == [("inner", "subprocess.run", 4)]


def test_sec1001_closure_taint_still_reaches_a_nested_function_once(tmp_path):
    src = """\
    import subprocess
    def outer(command):
        def inner():
            subprocess.run(command)
        return inner
    """
    assert _scan(tmp_path, src) == [("inner", "subprocess.run", 4)]


def test_sec1001_class_body_taint_does_not_leak_into_methods(tmp_path):
    src = """\
    import subprocess
    class Job:
        cmd = payload["command"]
        def go(self):
            subprocess.run(cmd)
    """
    assert _scan(tmp_path, src) == []


def test_sec1001_clean_module_and_class_bodies_report_nothing(tmp_path):
    src = """\
    import subprocess
    subprocess.run(["git", "status"])
    class Job:
        subprocess.run(["git", "log"])
    """
    assert _scan(tmp_path, src) == []
