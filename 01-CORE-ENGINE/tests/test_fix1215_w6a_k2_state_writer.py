"""fix1215 W6a K2 (COUNCIL-fix1215-w6a-RULING items 16 and 17): state writer
read bound (JV-PERF-802) and state.sock fairness (JV-REL-808). Hermetic."""

import math
import socket

import pytest

from core import state_protocol as sp
from core import state_writer as sw
from tests.test_state_writer import READER_UID, call, env, intent, peer  # noqa: F401


def _insert_rows(env, cid, count, reason="r"):
    env.audit.conn.executemany(
        "INSERT INTO audit_log (correlation_id, phase, actor, tool, payload_json, decision, "
        "reason, risk_tier, recorded_at, prev_hash, row_hash) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        [(cid, "intent", "jarvis:runner", "noop", '{"i":%d}' % i, None, reason, None, 1.0,
          "0" * 64, "%064x" % i) for i in range(count)])


LOG_BOUND = 40   # > log2(REPLY_CAP) + 2; the legacy one-row-at-a-time loop needs thousands


def _count_overflow_checks(monkeypatch):
    calls = []
    real = sw._reply_overflowed

    def counting(result):
        calls.append(1)
        if len(calls) > LOG_BOUND:      # fail fast instead of running the quadratic loop
            raise AssertionError("more than a logarithmic number of overflow checks")
        return real(result)

    monkeypatch.setattr(sw, "_reply_overflowed", counting)
    return calls


# ------------------------------------------------------------ JV-PERF-802
def test_perf802_20000_rows_bounded_retrieval_reply_and_log_checks(env, monkeypatch):
    _insert_rows(env, "big", 20000)
    fetched = []
    real_conn = env.audit.conn

    class Conn:
        def execute(self, sql, params=()):
            cursor = real_conn.execute(sql, params)
            rows = cursor.fetchall()
            fetched.append(len(rows))

            class C:
                def fetchall(self_inner):
                    return rows
            return C()

    monkeypatch.setattr(type(env.audit), "conn", property(lambda self: Conn()), raising=False)
    calls = _count_overflow_checks(monkeypatch)
    ok, result, err = call(env, "AUDIT_READ_BY_CORRELATION", {"ids": ["big"]})
    assert ok is True and err is None
    assert result["rows_truncated"] is True
    rows = result["rows"]["big"]
    assert 0 < len(rows) < 20000
    assert [r["seq"] for r in rows] == sorted(r["seq"] for r in rows)
    # bounded retrieval: at most the budget-derived limit plus the probe row
    assert fetched and max(fetched) <= sw._correlation_row_limit() + 1 < 20000
    # logarithmic overflow checks (the legacy loop made thousands)
    assert len(calls) <= math.ceil(math.log2(sw._correlation_row_limit() + 1)) + 2
    # reply size within the cap
    assert len(sp.encode_reply("0" * 32, True, result, None)) <= sp.REPLY_CAP


def test_perf802_limit_alone_sets_rows_truncated(env, monkeypatch):
    _insert_rows(env, "mid", 12)
    monkeypatch.setattr(sw, "_correlation_row_limit", lambda: 10)
    ok, result, _ = call(env, "AUDIT_READ_BY_CORRELATION", {"ids": ["mid"]})
    assert ok is True and result["rows_truncated"] is True
    assert len(result["rows"]["mid"]) == 10


def test_perf802_small_result_whole_in_sequence_order(env):
    for i in range(5):
        call(env, "AUDIT_RECORD", intent(cid="small", payload={"n": i}))
    ok, result, _ = call(env, "AUDIT_READ_BY_CORRELATION", {"ids": ["small"]})
    assert ok is True and result["rows_truncated"] is False
    rows = result["rows"]["small"]
    assert len(rows) == 5
    assert [r["seq"] for r in rows] == sorted(r["seq"] for r in rows)
