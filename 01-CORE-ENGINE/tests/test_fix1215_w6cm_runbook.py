"""fix1215 W6c missing rows: HARDWARE_RUNBOOK.md Stage 13 (COUNCIL-fix1215-w6c items 42, 44).

JV-GOV-1703: test 10 also covers a TAIL deletion (after JV-SEC-301), on a disposable verified
copy; tests 7 and 8 record the JV-GOV-104 coverage limit. The documented test 10 procedure is run
against a synthetic recovery set.
"""
import os
import re
import subprocess
import sys

import pytest

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNBOOK = os.path.join(os.path.dirname(ENGINE), "02-DOCUMENTATION", "03-governance",
                       "HARDWARE_RUNBOOK.md")


def _runbook():
    with open(RUNBOOK, encoding="utf-8") as f:
        return f.read()


def _stage13_row(num):
    rows = [l for l in _runbook().splitlines() if l.startswith(f"| {num} | 13")]
    assert len(rows) == 1, rows
    return rows[0]


def _procedure_block(title):
    text = _runbook()
    start = text.index(f"**{title}")
    fence = text.index("```bash\n", start)
    end = text.index("\n```\n", fence + 8)
    return text[fence + 8:end + 1]


def _test10_python():
    block = _procedure_block("Test 10 procedure")
    m = re.search(r"<<'PY'\n(.*?)\nPY\n", block, re.S)
    assert m, "test 10 has no python heredoc"
    return m.group(1) + "\n"


# --------------------------------------------------------------------------- JV-GOV-1703
def test_gov1703_test10_row_names_first_and_tail_deletion():
    row = _stage13_row(10).lower()
    assert "tail row deleted" in row and "first row deleted" in row
    assert "append" in row and "refused" in row and "live data untouched" in row


def test_gov1703_test10_procedure_scope_and_verdicts():
    py = _test10_python()
    assert '"MIN"' in py and '"MAX"' in py, "both the first-row and the tail-row case"
    assert "audit tail removed" in py and "record_intent" in py
    assert "dir=recovery_set.parent" in py, "scratch copies live beside the recovery set"
    assert "/srv/jarvis/data" not in py, "the procedure never names the live data directory"
    assert "PASS: tail deletion detected and append refused on the disposable copy" in py
    assert "JV-SEC-301" in py and "JV-GOV-1703" in py


def test_gov1703_tests_7_and_8_record_the_gov104_limit():
    text = _runbook()
    note = text[text.index("**Tests 7 and 8 coverage limit"):][:1500]
    assert "JV-GOV-104" in note and "not_evaluated" in note and "write_paths" in note
    for num in (7, 8):
        assert "coverage limit" in _stage13_row(num)


def _synthetic_recovery_set(tmp_path, rows=3, complete=True):
    sys.path.insert(0, ENGINE)
    try:
        from core.audit_log import AuditLog
    finally:
        sys.path.remove(ENGINE)
    rs = tmp_path / "backups" / "set-1"
    rs.mkdir(parents=True)
    log = AuditLog(str(rs / "jarvis_audit.db"))
    try:
        for i in range(rows):
            log.record_intent(f"cor_{i}", "agent", "tool", {"i": i})
    finally:
        log.close()
    if complete:
        (rs / "COMPLETE").write_text("ok\n")
    return rs


def _run_test10(rs):
    return subprocess.run([sys.executable, "-", str(rs)], input=_test10_python(), text=True,
                          capture_output=True, cwd=ENGINE, timeout=120,
                          env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))


def test_gov1703_documented_procedure_passes_on_a_synthetic_recovery_set(tmp_path):
    rs = _synthetic_recovery_set(tmp_path)
    before = {p.name: p.read_bytes() for p in rs.iterdir()}
    p = _run_test10(rs)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "PASS: deletion detected on the disposable copy" in p.stdout
    assert "PASS: tail deletion detected and append refused on the disposable copy" in p.stdout
    assert {q.name: q.read_bytes() for q in rs.iterdir()} == before, "recovery set untouched"
    scratch = sorted(d.name for d in rs.parent.iterdir() if d.name.startswith("tamper-drill-"))
    assert len(scratch) == 2 and any("tail" in s for s in scratch), scratch


def test_gov1703_documented_procedure_stops_on_an_incomplete_set(tmp_path):
    rs = _synthetic_recovery_set(tmp_path, complete=False)
    p = _run_test10(rs)
    assert p.returncode != 0 and "STOP: incomplete recovery set" in p.stderr
