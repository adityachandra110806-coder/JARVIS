"""JV-MNT-1009 (COUNCIL-fix1215-w6c-RULING.md item 91): audit.sh gates.

audit.sh must describe what it actually does, use real `grep -E` alternation, run the
interpreter tracer in JSON mode, derive every executable check from the actual exit status
(also through pipelines), and label keyword matches as INVENTORY instead of PASS/FAIL.

Static checks run on every host. The behaviour checks run audit.sh under bash with a stubbed
`python3` (tracer and pytest) and a stubbed `timeout`, so nothing real is scanned or tested; they
are POSIX-only (skipped on Windows, where the bash tool is not used).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parent.parent
AUDIT_SH = APP / "audit.sh"


def _src():
    return AUDIT_SH.read_text(encoding="utf-8")


def _code_lines():
    return [ln for ln in _src().splitlines() if not ln.lstrip().startswith("#")]


# --------------------------------------------------------------------------- static checks
def test_header_describes_the_actual_effects():
    head = _src().split("set -uo pipefail", 1)[0]
    assert "READ-ONLY BY DESIGN" not in head
    assert "never edits" not in head.lower().replace("\n#", " ")
    for word in ("pytest", "network", "INVENTORY", "interpreter tracer"):
        assert word in head, f"header does not mention {word!r}"


def test_no_escaped_bar_in_extended_regexes():
    """`\\|` inside a grep -E pattern is a literal bar, not alternation."""
    bad = [ln for ln in _code_lines() if "\\|" in ln]
    assert bad == [], bad


def test_runs_the_interpreter_tracer_in_json_mode():
    lines = [ln for ln in _code_lines() if "tools.interpreter_trace" in ln]
    assert lines and all("--json" in ln for ln in lines), lines


def test_no_short_circuit_pass_fail_idiom():
    """`cmd && pass ... || fail ...` reports FAIL for a grep error and hides the exit status."""
    joined = "\n".join(_code_lines())
    assert not re.search(r"&&\s*(\\\s*\n\s*)?(pass|fail)\b", joined)
    assert not re.search(r"\|\|\s*(\\\s*\n\s*)?(pass|fail)\b", joined)


def test_executed_commands_are_not_piped():
    """pytest / tracer runs write to a file and their own exit status is taken directly."""
    for ln in _code_lines():
        if re.search(r"(-m pytest|interpreter_trace)", ln):
            assert "|" not in ln.split("#", 1)[0], ln


def test_keyword_matches_are_labelled_inventory():
    src = _src()
    assert "INVENTORY" in src
    assert "inv()" in src or "inv ()" in src


# --------------------------------------------------------------------------- behaviour (POSIX)
posix_only = pytest.mark.skipif(
    os.name != "posix" or shutil.which("bash") is None,
    reason="audit.sh behaviour checks need bash on a POSIX host (lead's Ubuntu run)")

PY_STUB = """#!/bin/sh
case "$*" in
  *"import pytest_cov"*) exit 1 ;;
  *"-m tools.interpreter_trace"*)
      printf '%s\\n' "$STUB_TRACE_JSON"; exit "${STUB_TRACE_RC:-0}" ;;
  *"--collect-only"*) echo "3 tests collected"; exit "${STUB_COLLECT_RC:-0}" ;;
  *"-m pytest"*"not live"*) echo "stub hermetic run"; exit "${STUB_PYTEST_RC:-0}" ;;
  *"-m pytest"*) echo "stub live run"; exit "${STUB_LIVE_RC:-0}" ;;
esac
exec "$REAL_PYTHON" "$@"
"""

TIMEOUT_STUB = """#!/bin/sh
shift
if [ -n "${STUB_TIMEOUT_MATCH:-}" ]; then
  case "$*" in *"$STUB_TIMEOUT_MATCH"*) exit 124 ;; esac
fi
exec "$@"
"""


def _stub(path: Path, text: str):
    path.write_text(text, encoding="utf-8", newline="\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _run(tmp_path, **env_over):
    app = tmp_path / "app"
    for rel in ("core/evidence.py", "core/plan_safety.py", "core/idempotency.py",
                "infrastructure/guards.py"):
        (app / rel).parent.mkdir(parents=True, exist_ok=True)
        (app / rel).write_text("", encoding="utf-8")
    (app / "pytest.ini").write_text("[pytest]\nmarkers =\n    live: x\n", encoding="utf-8")
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    _stub(bin_ / "python3", PY_STUB)
    _stub(bin_ / "timeout", TIMEOUT_STUB)
    env = {"PATH": f"{bin_}{os.pathsep}{os.environ.get('PATH', '')}",
           "REAL_PYTHON": sys.executable, "HOME": str(tmp_path), "LC_ALL": "C",
           "STUB_TRACE_JSON": "[]"}
    env.update({k: str(v) for k, v in env_over.items()})
    p = subprocess.run(["bash", str(AUDIT_SH), str(app)], capture_output=True, text=True,
                       env=env, timeout=120)
    return p.returncode, p.stdout + p.stderr


@posix_only
def test_success_case(tmp_path):
    rc, out = _run(tmp_path)
    assert "PASS       interpreter tracer" in out, out
    assert "PASS       hermetic suite green" in out, out
    assert not re.search(r"^\s*FAIL ", out, re.M), out
    assert "INVENTORY" in out
    assert rc == 0, out


@posix_only
def test_tracer_critical_finding_fails(tmp_path):
    crit = json.dumps([{"severity": "CRITICAL", "file": "x.py", "line": 1}])
    rc, out = _run(tmp_path, STUB_TRACE_RC=1, STUB_TRACE_JSON=crit)
    assert "FAIL       interpreter tracer" in out, out
    assert rc == 1, out


@posix_only
def test_tracer_unusable_output_fails(tmp_path):
    rc, out = _run(tmp_path, STUB_TRACE_RC=0, STUB_TRACE_JSON="not json")
    assert "FAIL       interpreter tracer" in out, out
    assert rc == 1, out


@posix_only
def test_tracer_exit_status_and_json_must_agree(tmp_path):
    crit = json.dumps([{"severity": "CRITICAL", "file": "x.py", "line": 1}])
    rc, out = _run(tmp_path, STUB_TRACE_RC=0, STUB_TRACE_JSON=crit)
    assert "FAIL       interpreter tracer" in out, out
    assert rc == 1, out


@posix_only
def test_pytest_failure_fails(tmp_path):
    rc, out = _run(tmp_path, STUB_PYTEST_RC=1)
    assert "FAIL       hermetic suite not green (exit 1)" in out, out
    assert "PASS       hermetic suite green" not in out
    assert rc == 1, out


@posix_only
def test_pytest_timeout_is_unverified_not_pass(tmp_path):
    rc, out = _run(tmp_path, STUB_TIMEOUT_MATCH="not live")
    assert "UNVERIFIED hermetic run TIMED OUT" in out, out
    assert "PASS       hermetic suite green" not in out
