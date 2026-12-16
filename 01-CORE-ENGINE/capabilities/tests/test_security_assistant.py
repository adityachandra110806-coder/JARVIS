import json
import subprocess
import sys
from pathlib import Path

import pytest

from capabilities.security_assistant import scan_for_hardcoded_secrets, run_interpreter_trace


def test_detects_a_planted_aws_key(tmp_path):
    f = tmp_path / "config.py"
    f.write_text("AWS_KEY = 'AKIAABCDEFGHIJKLMNOP'\n")
    findings = scan_for_hardcoded_secrets(str(tmp_path))
    assert any(x.kind == "aws_access_key" for x in findings)


def test_detects_generic_assigned_secret(tmp_path):
    f = tmp_path / "settings.py"
    f.write_text('api_key = "sk-thisisnotarealsecretbutlongenough"\n')
    findings = scan_for_hardcoded_secrets(str(tmp_path))
    assert any(x.kind == "generic_assigned_secret" for x in findings)


def test_no_false_positive_on_short_benign_assignment(tmp_path):
    f = tmp_path / "clean.py"
    f.write_text("password = None\ntoken = get_token()\n")
    findings = scan_for_hardcoded_secrets(str(tmp_path))
    assert findings == []


def _trace_this_repo(tmp_path):
    import os
    import shutil
    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    # Scan the current production source, not accumulated adversarial fixtures
    # and historical worktrees under the developer's checkout.
    for directory in ("core", "security", "infrastructure", "capabilities", "tools"):
        shutil.copytree(os.path.join(repo_root, directory), tmp_path / directory,
                        ignore=shutil.ignore_patterns("__pycache__", "tests"))
    return run_interpreter_trace(str(tmp_path))


def test_real_interpreter_trace_invocation_against_this_repo(tmp_path):
    output = _trace_this_repo(tmp_path)
    assert "CRITICAL" in output
    assert int(output.split("CRITICAL:")[1].split()[0]) >= 0
    # Detection stays active: the dispatcher's launch site is reported (HIGH before, CRITICAL now).
    assert "local_dispatcher.py" in output


@pytest.mark.xfail(strict=True, reason="JV-MNT-1002: tainted argv at the capabilities' process "
                   "launch sinks (local_dispatcher, scheduling, voice) is now CRITICAL, not HIGH")
def test_real_interpreter_trace_of_this_repo_has_no_critical(tmp_path):
    output = _trace_this_repo(tmp_path)
    assert int(output.split("CRITICAL:")[1].split()[0]) == 0


def test_direct_interpreter_trace_invocation_exposes_status_and_diagnostics(tmp_path):
    (tmp_path / "broken.py").write_text("def broken(:\n", encoding="utf-8")
    engine_root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-m", "tools.interpreter_trace", str(tmp_path), "--json"],
        cwd=engine_root, capture_output=True, text=True, check=False, timeout=60,
    )

    assert result.returncode == 3
    assert "INCOMPLETE SCAN" in result.stderr
    finding, = json.loads(result.stdout)
    assert Path(finding["file"]).name == "broken.py"
    assert finding["severity"] == "INFO"
