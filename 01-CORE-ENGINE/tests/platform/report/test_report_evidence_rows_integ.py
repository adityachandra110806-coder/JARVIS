"""Integration fix (b6r1/integration): the evidence section must not print "the audit log has no
row for it" for a step that HAS audit rows, nor when the audit log is unavailable. Found by the
integrator in WP-C e30c7fa (if/else replaced the elif chain)."""
from __future__ import annotations

from jarvis_platform.report import morning

NO_ROW = "the audit log has no row for it"


def _rec(steps, audit, available=True, truncated=()):
    return {"paths": {"missions_db": "m.db", "audit_db": "a.db"},
            "audit_available": available, "audit": audit,
            "audit_rows_truncated": list(truncated), "ev": {"steps": steps}}


def _render(rec):
    lines = []
    morning._s_evidence(rec, lines)
    return "\n".join(lines)


def test_step_with_rows_has_no_no_row_line():
    rec = _rec([{"step_index": 0, "action": "a", "correlation_id": "c1"}],
               {"c1": [{"seq": 1, "phase": "INTENT"}, {"seq": 2, "phase": "OUTCOME"}]})
    out = _render(rec)
    assert "audit seqs" in out and NO_ROW not in out


def test_step_without_rows_says_no_row():
    rec = _rec([{"step_index": 0, "action": "a", "correlation_id": "c1"}], {})
    assert NO_ROW in _render(rec)


def test_unavailable_audit_never_claims_no_row():
    rec = _rec([{"step_index": 0, "action": "a", "correlation_id": "c1"}], {}, available=False)
    assert NO_ROW not in _render(rec)


def test_truncated_ids_get_only_the_not_recorded_line():
    rec = _rec([{"step_index": 0, "action": "a", "correlation_id": "c1"}],
               {"c1": [{"seq": 1, "phase": "INTENT"}]}, truncated=["c1"])
    out = _render(rec)
    assert NO_ROW not in out and "were cut from the state writer's reply" in out
    rec2 = _rec([{"step_index": 0, "action": "a", "correlation_id": "c2"}], {}, truncated=["c2"])
    out2 = _render(rec2)
    assert NO_ROW not in out2 and "were cut from the state writer's reply" in out2
