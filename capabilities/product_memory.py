"""ProductMemory — Capability #8 (persistent memory) MMI.

Deliberately distinct from every H0 control-plane SQLite database
(`JARVIS_SAFETY_DB`/`JARVIS_AUTONOMY_DB`/`JARVIS_AUDIT_DB`): this is
user/context memory for the product layer, not governance state, and lives
in its own file so the two can never be confused or share a schema.

MMI, per the overnight campaign directive: store a genuine memory, survive
a real process boundary (not just an in-process object), retrieve it
correctly, and enforce a namespace boundary (one namespace's key can never
leak into another's read).
"""

from __future__ import annotations

import sqlite3
import time
from typing import Any, Dict, Optional


class ProductMemory:
    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self._conn = sqlite3.connect(db_path)
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS memory (
                namespace TEXT NOT NULL,
                key TEXT NOT NULL,
                value TEXT NOT NULL,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                PRIMARY KEY (namespace, key)
            )
            """
        )
        self._conn.commit()

    def remember(self, namespace: str, key: str, value: str) -> None:
        if not namespace or not key:
            raise ValueError("ProductMemory: namespace and key must be non-empty")
        now = time.time()
        self._conn.execute(
            """
            INSERT INTO memory (namespace, key, value, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(namespace, key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
            """,
            (namespace, key, value, now, now),
        )
        self._conn.commit()

    def recall(self, namespace: str, key: str) -> Optional[str]:
        row = self._conn.execute(
            "SELECT value FROM memory WHERE namespace = ? AND key = ?",
            (namespace, key),
        ).fetchone()
        return row[0] if row else None

    def forget(self, namespace: str, key: str) -> None:
        self._conn.execute(
            "DELETE FROM memory WHERE namespace = ? AND key = ?", (namespace, key)
        )
        self._conn.commit()

    def all_for(self, namespace: str) -> Dict[str, str]:
        rows = self._conn.execute(
            "SELECT key, value FROM memory WHERE namespace = ?", (namespace,)
        ).fetchall()
        return {k: v for k, v in rows}

    def close(self) -> None:
        self._conn.close()
