"""Verify atomic F-016 bootstrap and repair of an existing table."""

import multiprocessing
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


def test_interrupted_bootstrap_leaves_no_partial_schema(tmp_path):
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
        assert (table_exists, trigger_exists) == (False, False)

    with closing(CampaignStateStore(str(db_path))) as store:
        assert _schema_object_exists(store.conn, "table", "resource_state")
        assert _schema_object_exists(store.conn, "trigger", trigger_name)
        assert store.create("protected-after-restart", "registering", {}) == 0
        with pytest.raises(sqlite3.IntegrityError, match="resource_state rows are never deleted"):
            store.conn.execute(
                "DELETE FROM resource_state WHERE resource_key = ?",
                ("protected-after-restart",),
            )
        assert store.read("protected-after-restart") is not None


def _open_cold_store(db_path, start):
    start.wait()
    with closing(CampaignStateStore(db_path)) as store:
        assert not store.conn.in_transaction
        assert _schema_object_exists(store.conn, "table", "resource_state")
        assert _schema_object_exists(
            store.conn, "trigger", "forbid_resource_state_delete"
        )


def test_concurrent_cold_opens_commit_complete_schema(tmp_path):
    db_path = tmp_path / "campaign_state.db"
    assert not db_path.exists()
    ctx = multiprocessing.get_context("spawn")
    start = ctx.Barrier(5, timeout=30)
    children = []
    try:
        for _ in range(4):
            child = ctx.Process(target=_open_cold_store, args=(str(db_path), start))
            child.start()
            children.append(child)
        start.wait()
        for child in children:
            child.join(timeout=60)
            assert child.exitcode == 0, (child.pid, child.exitcode)
    finally:
        for child in children:
            if child.is_alive():
                child.kill()
            child.join()
            child.close()

    with closing(sqlite3.connect(db_path, isolation_level=None)) as conn:
        assert _schema_object_exists(conn, "table", "resource_state")
        assert _schema_object_exists(conn, "trigger", "forbid_resource_state_delete")
        conn.execute(
            "INSERT INTO resource_state VALUES (?, ?, NULL, 0, 0)",
            ("protected", "registering"),
        )
        with pytest.raises(sqlite3.IntegrityError, match="resource_state rows are never deleted"):
            conn.execute("DELETE FROM resource_state WHERE resource_key = ?", ("protected",))
        assert conn.execute(
            "SELECT generation FROM resource_state WHERE resource_key = ?", ("protected",)
        ).fetchone() == (0,)


def test_existing_table_without_trigger_is_repaired_on_open(tmp_path):
    db_path = tmp_path / "campaign_state.db"
    trigger_name = "forbid_resource_state_delete"
    rows = [
        ("active", "active", '{"phase": "ready"}', 3, 1.25),
        ("terminal", "terminal", None, 7, 2.5),
    ]
    with closing(sqlite3.connect(db_path, isolation_level=None)) as conn:
        conn.execute("""
            CREATE TABLE resource_state (
                resource_key TEXT PRIMARY KEY,
                state TEXT NOT NULL,
                state_payload TEXT,
                generation INTEGER NOT NULL,
                updated_at REAL NOT NULL
            )
        """)
        conn.executemany("INSERT INTO resource_state VALUES (?, ?, ?, ?, ?)", rows)
        assert not _schema_object_exists(conn, "trigger", trigger_name)

    with closing(CampaignStateStore(str(db_path))):
        pass

    with closing(sqlite3.connect(db_path, isolation_level=None)) as conn:
        assert _schema_object_exists(conn, "trigger", trigger_name)
        with pytest.raises(sqlite3.IntegrityError, match="resource_state rows are never deleted"):
            conn.execute("DELETE FROM resource_state")
        assert conn.execute("SELECT * FROM resource_state ORDER BY resource_key").fetchall() == rows
