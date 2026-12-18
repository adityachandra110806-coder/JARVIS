"""BOM handling and exit-status regressions for the interpreter tracer."""

import codecs
import json
import subprocess
import sys
from pathlib import Path

import pytest

from tools import interpreter_trace


ENGINE_ROOT = Path(__file__).resolve().parents[1]
BOM_SOURCE = codecs.BOM_UTF8 + b"def evaluate(expression):\n    return eval(expression)\n"


@pytest.mark.parametrize(
    ("sources", "status", "incomplete", "expected_findings"),
    [
        ({"clean.py": b"x = 1\n"}, 0, False, []),
        ({"bom.py": BOM_SOURCE}, 1, False, [("bom.py", "CRITICAL", 2)]),
        ({"syntax.py": b"def broken(:\n"}, 3, True, [("syntax.py", "INFO", 0)]),
        ({"decode.py": b"# \xff\n"}, 3, True, [("decode.py", "INFO", 0)]),
        (
            {"syntax.py": b"def broken(:\n", "bom.py": BOM_SOURCE},
            1,
            True,
            [("bom.py", "CRITICAL", 2), ("syntax.py", "INFO", 0)],
        ),
    ],
    ids=["clean", "bom-critical", "syntax-error", "decode-error", "mixed"],
)
def test_json_cli_exit_status(tmp_path, sources, status, incomplete, expected_findings):
    for name, source in sources.items():
        (tmp_path / name).write_bytes(source)

    result = subprocess.run(
        [sys.executable, "-m", "tools.interpreter_trace", str(tmp_path), "--json"],
        cwd=ENGINE_ROOT, capture_output=True, text=True, check=False, timeout=30,
    )

    assert result.returncode == status, result.stderr
    findings = json.loads(result.stdout)
    assert [(Path(f["file"]).name, f["severity"], f["line"]) for f in findings] == expected_findings
    if incomplete:
        assert "INCOMPLETE SCAN" in result.stderr
        assert any(f["note"].startswith("unparsed: ") for f in findings)
    else:
        assert result.stderr == ""


def test_text_cli_reports_critical_and_incomplete_scan(tmp_path, capsys):
    (tmp_path / "bom.py").write_bytes(BOM_SOURCE)
    (tmp_path / "syntax.py").write_bytes(b"def broken(:\n")

    assert interpreter_trace.main([str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert "[CRITICAL]" in captured.out
    assert "bom.py" in captured.out
    assert "INCOMPLETE SCAN" in captured.out
    assert captured.err == ""


def test_text_scan_reports_read_failure(tmp_path, monkeypatch, capsys):
    (tmp_path / "unreadable.py").touch()

    def unreadable(*args, **kwargs):
        raise PermissionError("access denied")

    monkeypatch.setattr(interpreter_trace, "open", unreadable, raising=False)

    assert interpreter_trace.main([str(tmp_path)]) == 3
    report = capsys.readouterr().out
    assert "INCOMPLETE SCAN" in report
    assert "unreadable.py" in report
    assert "access denied" in report
    assert "No CRITICAL findings" not in report


def test_invalid_root_is_usage_error(tmp_path, capsys):
    missing = tmp_path / "missing"

    assert interpreter_trace.main([str(missing)]) == 2
    assert "not a directory" in capsys.readouterr().err


def test_malformed_argument_is_usage_error(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc_info:
        interpreter_trace.main([str(tmp_path), "--invalid-option"])

    assert exc_info.value.code == 2
    assert "unrecognized arguments: --invalid-option" in capsys.readouterr().err
