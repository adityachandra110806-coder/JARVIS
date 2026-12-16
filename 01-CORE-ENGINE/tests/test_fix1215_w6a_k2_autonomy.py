"""fix1215 W6a K2 item 18 (JV-GOV-307): a no-op AUTONOMY_LOWER keeps the
preceding operator's provenance; a genuine lower still records its change."""

import sqlite3

from core.autonomy import AutonomyLevel
from tests.test_state_writer import call, env  # noqa: F401


def _row(env):
    conn = sqlite3.connect(env.paths.autonomy)
    try:
        return conn.execute(
            "SELECT level, set_at, set_by FROM autonomy_state WHERE id = 1").fetchone()
    finally:
        conn.close()


def test_gov307_noop_lower_keeps_operator_set_by_and_set_at(env):
    env.autonomy.set_level(AutonomyLevel.PROPOSE, by="operator:aditya", operator=True)
    before = _row(env)
    assert before[0] == "PROPOSE" and before[2] == "operator:aditya"
    ok, result, err = call(env, "AUTONOMY_LOWER", {"level": "PROPOSE", "by": "daemon"})
    assert ok is True and err is None and result == {"level": "PROPOSE"}
    assert _row(env) == before


def test_gov307_genuine_lower_still_records_change(env):
    env.autonomy.set_level(AutonomyLevel.PROPOSE, by="operator:aditya", operator=True)
    ok, result, _ = call(env, "AUTONOMY_LOWER", {"level": "OBSERVE", "by": "daemon"})
    assert ok is True and result == {"level": "OBSERVE"}
    level, _, set_by = _row(env)
    assert level == "OBSERVE" and set_by != "operator:aditya" and set_by.endswith("daemon")
