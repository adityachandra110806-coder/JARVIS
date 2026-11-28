"""Record the F-016 bootstrap behaviour pending an owner decision."""

import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from textwrap import dedent

import pytest

from core.campaign_state import CampaignStateStore


def _schema_object_exists(conn, object_type, name):
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = ? AND name = ?",
        (object_type, name),
    ).fetchone() is not None


def test_interrupted_bootstrap_leaves_delete_trigger_missing(tmp_path):
    db_path = tmp_path / "campaign_state.db"
    helper_script = tmp_path / "interrupt_bootstrap.py"
    helper_script.write_text(
        dedent("""\
            import os
            import sqlite3
            import sys

            sys.path.insert(0, os.getcwd())
            from core.campaign_state import CampaignStateStore

            original_connect = sqlite3.connect

            def interrupt_at_trigger(statement):
                if statement.lstrip().upper().startswith(
                    "CREATE TRIGGER IF NOT EXISTS FORBID_RESOURCE_STATE_DELETE"
                ):
                    print("Reached delete trigger creation", flush=True)
                    os._exit(0)

            def connect_with_interrupt(*args, **kwargs):
                conn = original_connect(*args, **kwargs)
                conn.set_trace_callback(interrupt_at_trigger)
                return conn

            sqlite3.connect = connect_with_interrupt
            CampaignStateStore(sys.argv[1])
            raise SystemExit("Initialisation completed without reaching the stop point")
            """),
        encoding="utf-8",
    )
    child = subprocess.run(
        [sys.executable, str(helper_script), str(db_path)],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert child.returncode == 0, child.stderr
    assert child.stdout.strip() == "Reached delete trigger creation"
    assert db_path.is_file()

    trigger_name = "forbid_resource_state_delete"
    with closing(sqlite3.connect(db_path, isolation_level=None)) as conn:
        table_exists = _schema_object_exists(conn, "table", "resource_state")
        trigger_exists = _schema_object_exists(conn, "trigger", trigger_name)
        print(f"After interruption: table={table_exists}, trigger={trigger_exists}")
        assert (table_exists, trigger_exists) == (True, False)

        conn.execute(
            "INSERT INTO resource_state (resource_key, state, generation, updated_at) "
            "VALUES (?, ?, 0, 0)",
            ("removed-during-bootstrap", "registering"),
        )
        deleted_rows = conn.execute(
            "DELETE FROM resource_state WHERE resource_key = ?",
            ("removed-during-bootstrap",),
        ).rowcount
        assert deleted_rows == 1
        print(f"Before restart: DELETE removed {deleted_rows} row")

    with closing(CampaignStateStore(str(db_path))) as store:
        assert _schema_object_exists(store.conn, "trigger", trigger_name)
        assert store.read("removed-during-bootstrap") is None
        assert store.create("protected-after-restart", "registering", {}) == 0
        with pytest.raises(sqlite3.IntegrityError, match="resource_state rows are never deleted"):
            store.conn.execute(
                "DELETE FROM resource_state WHERE resource_key = ?",
                ("protected-after-restart",),
            )
        assert store.read("protected-after-restart") is not None
        print("After restart: trigger installed, DELETE refused, removed row still absent")
