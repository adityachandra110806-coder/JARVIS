"""SQLite memory backend; semantic search is cosine over stored JSON embeddings."""
from __future__ import annotations

import json
import sqlite3
import threading
from typing import List, Optional

from core.identity import EntityType, new_id

from .base import (Embedder, HashEmbedder, MemoryItem, MemoryStore, MemoryType, cosine,
                   validate_item)


class SQLiteMemory(MemoryStore):
    def __init__(self, path: str = ":memory:", embedder: Optional[Embedder] = None) -> None:
        self.embedder = embedder or HashEmbedder()
        self._lock = threading.RLock()
        self._c = sqlite3.connect(path, check_same_thread=False)
        self._c.execute("""CREATE TABLE IF NOT EXISTS memory (
            id TEXT NOT NULL, type TEXT NOT NULL, namespace TEXT NOT NULL, key TEXT NOT NULL,
            value TEXT NOT NULL, metadata TEXT NOT NULL, embedding TEXT NOT NULL,
            created_at REAL NOT NULL, updated_at REAL NOT NULL, expires_at REAL,
            PRIMARY KEY (type, namespace, key))""")
        self._c.commit()

    def _row(self, r) -> MemoryItem:
        return MemoryItem(type=MemoryType(r[1]), namespace=r[2], key=r[3], value=r[4],
                          metadata=json.loads(r[5]), id=r[0], created_at=r[7],
                          updated_at=r[8], expires_at=r[9])

    def _expired(self, item: MemoryItem) -> bool:
        return item.expires_at is not None and item.expires_at <= self.now()

    def put(self, item: MemoryItem) -> MemoryItem:
        validate_item(item)
        now = self.now()
        emb = json.dumps(self.embedder.embed(item.value))
        with self._lock:
            old = self._c.execute("SELECT id, created_at FROM memory WHERE type=? AND namespace=? AND key=?",
                                  (item.type.value, item.namespace, item.key)).fetchone()
            mid = old[0] if old else new_id(EntityType.MEMORY)
            created = old[1] if old else now
            self._c.execute("INSERT OR REPLACE INTO memory VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (mid, item.type.value, item.namespace, item.key, item.value,
                             json.dumps(item.metadata), emb, created, now, item.expires_at))
            self._c.commit()
        item.id, item.created_at, item.updated_at = mid, created, now
        return item

    def get(self, type: MemoryType, namespace: str, key: str) -> Optional[MemoryItem]:
        with self._lock:
            r = self._c.execute("SELECT * FROM memory WHERE type=? AND namespace=? AND key=?",
                                (type.value, namespace, key)).fetchone()
        if not r:
            return None
        item = self._row(r)
        return None if self._expired(item) else item

    def search(self, type: MemoryType, namespace: str, query: str, limit: int = 5) -> List[MemoryItem]:
        qv = self.embedder.embed(query)
        with self._lock:
            rows = self._c.execute("SELECT * FROM memory WHERE type=? AND namespace=?",
                                   (type.value, namespace)).fetchall()
        out = []
        for r in rows:
            item = self._row(r)
            if self._expired(item):
                continue
            item.score = cosine(qv, json.loads(r[6]))
            out.append(item)
        out.sort(key=lambda i: (-i.score, i.key))
        return out[:limit]

    def forget(self, type: MemoryType, namespace: str, key: str) -> bool:
        with self._lock:
            cur = self._c.execute("DELETE FROM memory WHERE type=? AND namespace=? AND key=?",
                                  (type.value, namespace, key))
            self._c.commit()
            return cur.rowcount > 0