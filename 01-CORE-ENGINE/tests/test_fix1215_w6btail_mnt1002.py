"""JV-MNT-1002 (COUNCIL-fix1215-w6b item 45, option (a), refined by COUNCIL-fix1215-w17 item 1):
a process launch is CRITICAL only when its command/argv carries data from a recognized model or
plan payload source; a wrapper's own argv PARAMETER name alone stays HIGH. Independent CRITICAL
rules (shell=True) and the CLI exit contract (1 only for a CRITICAL finding) are unchanged.
Fixtures are source text written to a temp directory and parsed by the tracer only; nothing here
imports or runs them."""
import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tools.interpreter_trace import Severity, scan_file

ENGINE_ROOT = Path(__file__).resolve().parents[1]

CRIT, HIGH = Severity.CRITICAL.value, Severity.HIGH.value


def _cli(tmp_path, source):
    (tmp_path / "fixture_mod.py").write_text(textwrap.dedent(source), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "tools.interpreter_trace", str(tmp_path), "--json"],
        cwd=ENGINE_ROOT, capture_output=True, text=True, check=False, timeout=60,
    )
    return result.returncode, [(f["severity"], f["sink"]) for f in json.loads(result.stdout)]


def _scan(tmp_path, source):
    p = tmp_path / "fixture_mod.py"
    p.write_text(textwrap.dedent(source), encoding="utf-8")
    return [(f.severity, f.sink) for f in scan_file(str(p))[0]]


# ---------------------------------------------------------------- CLI legs (ruled fixtures)

def test_mnt1002_model_derived_argv_is_critical_and_exits_1(tmp_path):
    rc, findings = _cli(tmp_path, """\
    import subprocess
    def handle(step):
        argv = step["args"]["argv"]
        subprocess.Popen([argv[0], "--flag"])
    """)
    assert findings == [(CRIT, "subprocess.Popen")]
    assert rc == 1


def test_mnt1002_wrapper_only_parameter_is_high_and_exits_0(tmp_path):
    rc, findings = _cli(tmp_path, """\
    import subprocess
    def launch(argv):
        subprocess.Popen([argv[0], "--flag"])
    """)
    assert findings == [(HIGH, "subprocess.Popen")]
    assert rc == 0


def test_mnt1002_constant_argv_is_clean_and_exits_0(tmp_path):
    rc, findings = _cli(tmp_path, """\
    import subprocess
    def launch(payload):
        subprocess.Popen(["git", "status"])
    """)
    assert findings == []
    assert rc == 0


def test_mnt1002_shell_true_stays_critical_without_a_model_source(tmp_path):
    rc, findings = _cli(tmp_path, """\
    import subprocess
    def launch(cmd):
        subprocess.run(cmd, shell=True)
    """)
    assert findings == [(CRIT, "subprocess.run")]
    assert rc == 1


# ---------------------------------------------------------------- model sources -> CRITICAL

@pytest.mark.parametrize("body", [
    "subprocess.run(payload['cmd'])",
    "subprocess.run(input_payload.get('argv'))",
    "subprocess.run([sys.executable, tool_input['script']])",
    "subprocess.call(args=arguments['argv'])",
    "subprocess.check_output([*plan['steps'][0]['argv']])",
    "subprocess.check_call(action.get('argv'))",
    "subprocess.run(*step['argv'])",
    "c = payload['cmd']\n    subprocess.run(c)",
    "argv = ['git']\n    argv += payload['args']\n    subprocess.run(argv)",
    "for part in payload['parts']:\n        subprocess.run([part])",
    "parts = [p for p in payload['parts']]\n    subprocess.run(parts)",
    "subprocess.run(['echo', payload['msg']], cwd='/tmp')",
])
def test_mnt1002_model_payload_argv_is_critical(tmp_path, body):
    src = ("import subprocess, sys\n"
           "def go(payload, input_payload, tool_input, arguments, plan, step):\n"
           f"    {body}\n")
    findings = _scan(tmp_path, src)
    assert len(findings) == 1 and findings[0][0] == CRIT, findings


def test_mnt1002_mixed_wrapper_and_model_values_keep_the_model_origin(tmp_path):
    src = ("import subprocess\ndef go(argv, payload):\n"
           "    full = [argv[0], payload['flag']]\n    subprocess.run(full)\n")
    assert _scan(tmp_path, src) == [(CRIT, "subprocess.run")]


def test_mnt1002_read_back_model_content_in_argv_is_critical(tmp_path):
    src = ("import subprocess\ndef go(payload):\n"
           "    with open('/tmp/x', 'w') as f:\n        f.write(payload['cmd'])\n"
           "    cmd = open('/tmp/x').read()\n    subprocess.run([cmd])\n")
    assert (CRIT, "subprocess.run") in _scan(tmp_path, src)


@pytest.mark.parametrize("imp,call,sink", [
    ("from jarvis_platform.tools._common import run_cmd\n", "run_cmd(payload['argv'])", "run_cmd"),
    ("from jarvis_platform.tools import containment\n", "containment.spawn(payload['argv'], None)",
     "containment.spawn"),
    ("from jarvis_platform.daemon import procs\n", "procs.run(step['argv'])", "procs.run"),
    ("import asyncio\n", "asyncio.create_subprocess_exec('git', payload['arg'])",
     "asyncio.create_subprocess_exec"),
])
def test_mnt1002_model_argv_at_wrapper_and_async_sinks_is_critical(tmp_path, imp, call, sink):
    src = imp + f"async def go(payload, step):\n    {call}\n"
    assert _scan(tmp_path, src) == [(CRIT, sink)]


# ---------------------------------------------------------------- wrapper names alone -> HIGH

@pytest.mark.parametrize("param,call,sink", [
    ("argv", "subprocess.run(argv)", "subprocess.run"),
    ("args", "subprocess.call(args=args)", "subprocess.call"),
    ("cmd", "subprocess.check_output(cmd)", "subprocess.check_output"),
    ("command", "subprocess.check_call([*command])", "subprocess.check_call"),
    ("argv", "subprocess.run(*argv)", "subprocess.run"),
    ("args", "subprocess.run(args[0])", "subprocess.run"),
    ("argv", "c = list(argv)\n    subprocess.Popen(c)", "subprocess.Popen"),
])
def test_mnt1002_wrapper_parameter_name_alone_is_high(tmp_path, param, call, sink):
    src = f"import subprocess\ndef go({param}):\n    {call}\n"
    assert _scan(tmp_path, src) == [(HIGH, sink)]


@pytest.mark.parametrize("imp,call,sink", [
    ("from jarvis_platform.tools._common import run_cmd\n", "run_cmd(argv)", "run_cmd"),
    ("from jarvis_platform.tools import containment\n", "containment.spawn(argv, None)",
     "containment.spawn"),
    ("from jarvis_platform.daemon import procs\n", "procs.run(argv)", "procs.run"),
    ("import asyncio\n", "asyncio.create_subprocess_exec('git', argv)",
     "asyncio.create_subprocess_exec"),
])
def test_mnt1002_wrapper_parameter_at_wrapper_and_async_sinks_is_high(tmp_path, imp, call, sink):
    src = imp + f"async def go(argv):\n    {call}\n"
    assert _scan(tmp_path, src) == [(HIGH, sink)]


def test_mnt1002_model_taint_outside_the_argv_keeps_high(tmp_path):
    src = "import subprocess\ndef go(payload):\n    subprocess.run(['ls'], cwd=payload['dir'])\n"
    assert _scan(tmp_path, src) == [(HIGH, "subprocess.run")]


def test_mnt1002_constant_argv_running_model_written_file_keeps_high(tmp_path):
    src = ("import subprocess, sys\ndef go(payload):\n"
           "    with open('/tmp/job.py', 'w') as f:\n        f.write(payload['code'])\n"
           "    subprocess.run([sys.executable, '/tmp/job.py'])\n")
    findings = _scan(tmp_path, src)
    assert (HIGH, "subprocess.run") in findings
    assert all(sev != CRIT for sev, _ in findings)
