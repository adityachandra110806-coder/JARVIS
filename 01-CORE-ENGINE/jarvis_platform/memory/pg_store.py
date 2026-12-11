"""Postgres + pgvector memory backend. psycopg is imported lazily; pass `conn` to inject one.

Requires the `vector` extension. Not exercised by hermetic tests (no Postgres here).

pgvector needs a DENSE embedder, so this store still defaults to HashEmbedder (exact-token
hashing: lexical, NOT semantic, weaker than the SQLite store's LexicalTfidfEmbedder). Pass a real
dense embedding model as `embedder` for semantic search; none is available offline today.
"""
from __future__ import annotations

import json
from typing import Any, List, Optional

from core.identity import EntityType, new_id

from .base import Embedder, HashEmbedder, MemoryItem, MemoryStore, MemoryType, validate_item


def _vec(v: List[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


class PgVectorMemory(MemoryStore):
    def __init__(self, dsn: str = "", embedder: Optional[Embedder] = None, conn: Any = None) -> None:
        self.embedder = embedder or HashEmbedder()
        if conn is None:
            import psycopg  # lazy
            conn = psycopg.connect(dsn, autocommit=True)
        self._c = conn
        dim = self.embedder.dim
        self._exec("CREATE EXTENSION IF NOT EXISTS vector")
        self._exec(f"""CREATE TABLE IF NOT EXISTS jarvis_memory (
            id TEXT NOT NULL, type TEXT NOT NULL, namespace TEXT NOT NULL, key TEXT NOT NULL,
            value TEXT NOT NULL, metadata JSONB NOT NULL, embedding vector({int(dim)}) NOT NULL,
            created_at DOUBLE PRECISION NOT NULL, updated_at DOUBLE PRECISION NOT NULL,
            expires_at DOUBLE PRECISION, PRIMARY KEY (type, namespace, key))""")

    def _exec(self, sql: str, params: tuple = ()):
        return self._c.execute(sql, params)

    @staticmethod
    def _item(r) -> MemoryItem:
        meta = r[5] if isinstance(r[5], dict) else json.loads(r[5])
        return MemoryItem(type=MemoryType(r[1]), namespace=r[2], key=r[3], value=r[4], metadata=meta,
                          id=r[0], created_at=r[6], updated_at=r[7], expires_at=r[8])

    _COLS = "id, type, namespace, key, value, metadata, created_at, updated_at, expires_at"

    def put(self, item: MemoryItem) -> MemoryItem:
        validate_item(item)
        now = self.now()
        mid = new_id(EntityType.MEMORY)
        self._exec(f"""INSERT INTO jarvis_memory (id,type,namespace,key,value,metadata,embedding,created_at,updated_at,expires_at)
            VALUES (%s,%s,%s,%s,%s,%s::jsonb,%s::vector,%s,%s,%s)
            ON CONFLICT (type,namespace,key) DO UPDATE SET value=EXCLUDED.value, metadata=EXCLUDED.metadata,
              embedding=EXCLUDED.embedding, updated_at=EXCLUDED.updated_at, expires_at=EXCLUDED.expires_at""",
                   (mid, item.type.value, item.namespace, item.key, item.value, json.dumps(item.metadata),
                    _vec(self.embedder.embed(item.value)), now, now, item.expires_at))
        stored = self.get(item.type, item.namespace, item.key)
        return stored or item

    def get(self, type: MemoryType, namespace: str, key: str) -> Optional[MemoryItem]:
        r = self._exec(f"SELECT {self._COLS} FROM jarvis_memory WHERE type=%s AND namespace=%s AND key=%s "
                       "AND (expires_at IS NULL OR expires_at > %s)",
                       (type.value, namespace, key, self.now())).fetchone()
        return self._item(r) if r else None

    def search(self, type: MemoryType, namespace: str, query: str, limit: int = 5) -> List[MemoryItem]:
        rows = self._exec(f"SELECT {self._COLS}, 1 - (embedding <=> %s::vector) AS score FROM jarvis_memory "
                          "WHERE type=%s AND namespace=%s AND (expires_at IS NULL OR expires_at > %s) "
                          "ORDER BY embedding <=> %s::vector LIMIT %s",
                          (_vec(self.embedder.embed(query)), type.value, namespace, self.now(),
                           _vec(self.embedder.embed(query)), limit)).fetchall()
        out = []
        for r in rows:
            it = self._item(r)
            it.score = float(r[9])
            out.append(it)
        return out

    def forget(self, type: MemoryType, namespace: str, key: str) -> bool:
        cur = self._exec("DELETE FROM jarvis_memory WHERE type=%s AND namespace=%s AND key=%s",
                         (type.value, namespace, key))
        return (cur.rowcount or 0) > 0