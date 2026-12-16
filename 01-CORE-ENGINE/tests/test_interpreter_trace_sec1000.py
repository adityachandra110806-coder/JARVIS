"""JV-SEC-1000 (COUNCIL-fix1215-w3 item 8): tools.interpreter_trace treats `argv` as a
model-derived name and the platform's named subprocess wrappers (run_cmd, containment.run,
containment.spawn, cm.spawn, procs.run, contained_python) as subprocess sinks, with qualified-name
and import-alias resolution where the tracer supports it. Scope: the tracer and its tests."""
import textwrap

import pytest

from tools.interpreter_trace import Severity, scan_file

WRAPPER_CALLS = [
    ("run_cmd", "from jarvis_platform.tools._common import run_cmd\n", "run_cmd({arg})"),
    ("contained_python", "from jarvis_platform.tools._common import contained_python\n",
     "contained_python({arg}, '/tmp/p')"),
    ("containment.run", "from jarvis_platform.tools import containment\n", "containment.run({arg})"),
    ("containment.spawn", "from jarvis_platform.tools import containment\n",
     "containment.spawn({arg}, None)"),
    ("cm.spawn", "from . import containment as cm\n", "cm.spawn({arg}, None)"),
    ("aliased containment.spawn", "from jarvis_platform.tools import containment as box\n",
     "box.spawn({arg}, None)"),
    ("procs.run", "from jarvis_platform.daemon import procs\n", "procs.run({arg})"),
    ("aliased procs.run", "from jarvis_platform.daemon import procs as _procs\n", "_procs.run({arg})"),
]


def _scan(tmp_path, source):
    p = tmp_path / "fixture_mod.py"
    p.write_text(textwrap.dedent(source), encoding="utf-8")
    findings, _ = scan_file(str(p))
    return findings


@pytest.mark.parametrize("name,imp,call", WRAPPER_CALLS, ids=[w[0] for w in WRAPPER_CALLS])
def test_model_derived_argv_into_wrapper_is_flagged(tmp_path, name, imp, call):
    src = imp + "def run(params):\n    argv = params[\"argv\"]\n    " + call.format(arg="argv") + "\n"
    findings = _scan(tmp_path, src)
    assert [f for f in findings if f.severity in (Severity.CRITICAL.value, Severity.HIGH.value)], (
        name, findings)


@pytest.mark.parametrize("name,imp,call", WRAPPER_CALLS, ids=[w[0] for w in WRAPPER_CALLS])
def test_argv_parameter_into_wrapper_is_flagged(tmp_path, name, imp, call):
    src = imp + "def go(argv):\n    " + call.format(arg="argv") + "\n"
    findings = _scan(tmp_path, src)
    assert [f for f in findings if f.severity in (Severity.CRITICAL.value, Severity.HIGH.value)
            and "argv" in f.tainted_by], (name, findings)


@pytest.mark.parametrize("name,imp,call", WRAPPER_CALLS, ids=[w[0] for w in WRAPPER_CALLS])
def test_constant_argv_into_wrapper_is_not_flagged(tmp_path, name, imp, call):
    src = imp + "def run(options):\n    " + call.format(arg="['git', 'status']") + "\n"
    assert _scan(tmp_path, src) == []


def test_argv_into_subprocess_run_is_flagged(tmp_path):
    findings = _scan(tmp_path, "import subprocess\ndef go(argv):\n    subprocess.run(argv)\n")
    assert [f.sink for f in findings] == ["subprocess.run"]


@pytest.mark.xfail(strict=True, reason="JV-MNT-1002: a tainted argv at a recognized process "
                   "launch sink is CRITICAL, no longer HIGH")
def test_argv_into_subprocess_run_is_high(tmp_path):
    findings = _scan(tmp_path, "import subprocess\ndef go(argv):\n    subprocess.run(argv)\n")
    assert [f.severity for f in findings] == [Severity.HIGH.value]


def test_shell_true_wrapper_call_is_critical(tmp_path):
    findings = _scan(tmp_path, "from jarvis_platform.tools._common import run_cmd\n"
                               "def go(options):\n    run_cmd(['sh'], shell=True)\n")
    assert [f.severity for f in findings] == [Severity.CRITICAL.value]
