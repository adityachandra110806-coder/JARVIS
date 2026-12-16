"""JV-MNT-1002 (COUNCIL-fix1215-w6b item 45, option (a), after SEC-1000): a tainted command or
argv at a recognized process-launch sink is CRITICAL; the CLI exit contract is unchanged
(1 only for a CRITICAL finding). Fixtures are source text written to a temp directory and
parsed by the tracer only; nothing here imports or runs them."""
import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tools.interpreter_trace import Severity, scan_file

ENGINE_ROOT = Path(__file__).resolve().parents[1]

TAINTED_POPEN = """\
import subprocess
def launch(argv):
    subprocess.Popen([argv[0], "--flag"])
"""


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


def test_mnt1002_tainted_popen_argv_is_critical_and_exits_1(tmp_path):
    rc, findings = _cli(tmp_path, TAINTED_POPEN)
    assert findings == [(Severity.CRITICAL.value, "subprocess.Popen")]
    assert rc == 1


def test_mnt1002_constant_argv_is_clean_and_exits_0(tmp_path):
    rc, findings = _cli(tmp_path, """\
    import subprocess
    def launch(argv):
        subprocess.Popen(["git", "status"])
    """)
    assert findings == []
    assert rc == 0


def test_mnt1002_unrelated_high_finding_still_exits_0(tmp_path):
    rc, findings = _cli(tmp_path, """\
    def save(path):
        open(path, "w").write("x")
    """)
    assert findings == [(Severity.HIGH.value, "open")]
    assert rc == 0


@pytest.mark.parametrize("call", [
    "subprocess.run(argv)",
    "subprocess.call(args=argv)",
    "subprocess.check_output(argv)",
    "subprocess.check_call([*argv])",
    "subprocess.run(*argv)",
])
def test_mnt1002_tainted_argv_at_subprocess_sinks_is_critical(tmp_path, call):
    src = f"import subprocess\ndef go(argv):\n    {call}\n"
    assert _scan(tmp_path, src) == [(Severity.CRITICAL.value, call.split("(")[0])]


@pytest.mark.parametrize("imp,call,sink", [
    ("from jarvis_platform.tools._common import run_cmd\n", "run_cmd(argv)", "run_cmd"),
    ("from jarvis_platform.tools import containment\n", "containment.spawn(argv, None)",
     "containment.spawn"),
    ("from jarvis_platform.daemon import procs\n", "procs.run(argv)", "procs.run"),
    ("import asyncio\n", "asyncio.create_subprocess_exec('git', argv)",
     "asyncio.create_subprocess_exec"),
])
def test_mnt1002_tainted_argv_at_wrapper_and_async_sinks_is_critical(tmp_path, imp, call, sink):
    src = imp + f"async def go(argv):\n    {call}\n"
    assert _scan(tmp_path, src) == [(Severity.CRITICAL.value, sink)]


def test_mnt1002_taint_outside_the_argv_keeps_high(tmp_path):
    src = "import subprocess\ndef go(path):\n    subprocess.run(['ls'], cwd=path)\n"
    assert _scan(tmp_path, src) == [(Severity.HIGH.value, "subprocess.run")]
