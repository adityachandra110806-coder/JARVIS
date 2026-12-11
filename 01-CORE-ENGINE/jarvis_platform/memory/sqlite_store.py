"""SQLite memory backend.

Search is LEXICAL (improved), NOT SEMANTIC. The default embedder is LexicalTfidfEmbedder: each
row stores raw lexical feature counts, the `memory_df` table keeps document frequencies (updated
on every put/forget), and search scores TF-IDF cosine. Synonyms like 'vehicle'/'automobile' still
do not match until an embedding model exists.

Pluggable: pass any dense `Embedder` (e.g. a real model) or sparse one. Every row records the id
of the embedder that produced it (`embedder` column). When the store opens, rows written by
another embedder -- including legacy rows from before the column existed, which were always
HashEmbedder(64) vectors -- are re-embedded from their stored `value` (startup migration), and
the document-frequency table is rebuilt. `last_migration` reports how many rows were re-embedded.

ROLLBACK HAZARD (REVIEW-P4-1210 #5): the migration adds an 11th column (`embedder`). Pre-P4 code
writes with `INSERT OR REPLACE INTO memory VALUES (?,?,?,?,?,?,?,?,?,?)` (10 values, no column
list), so after this store has opened a database once, rolling back to pre-P4 code makes every
memory write fail ("table memory has 11 columns but 10 values were supplied"). No data is lost.
To roll back: stop the daemon, back up the database, then run
`ALTER TABLE memory DROP COLUMN embedder;` (SQLite >= 3.35) and optionally
`DROP TABLE memory_df; DROP TABLE memory_meta;` before starting the old code. This does NOT
restore the HashEmbedder(64) vectors: re-embedded rows keep the P4 embedder's `embedding` format,
and how pre-P4 search treats that was not verified. The clean rollback is to restore a database
backup taken before the first P4 start.
"""
from __future__ import annotations

import json
import math
import sqlite3
import threading
from typing import Any, Dict, List, Optional

from core.identity import EntityType, new_id

from .base import (Embedder, MemoryItem, MemoryStore, MemoryType, cosine, default_embedder,
                   embedder_id, is_sparse, validate_item)

LEGACY_EMBEDDER_ID = "hash-64"   # what every row written before the `embedder` column held


class SQLiteMemory(MemoryStore):
    def __init__(self, path: str = ":memory:", embedder: Optional[Any] = None) -> None:
        self.embedder = embedder or default_embedder()
        self._eid = embedder_id(self.embedder)
        self._sparse = is_sparse(self.embedder)
        self._lock = threading.RLock()
        self._c = sqlite3.connect(path, check_same_thread=False)
        self._c.execute("""CREATE TABLE IF NOT EXISTS memory (
            id TEXT NOT NULL, type TEXT NOT NULL, namespace TEXT NOT NULL, key TEXT NOT NULL,
            value TEXT NOT NULL, metadata TEXT NOT NULL, embedding TEXT NOT NULL,
            created_at REAL NOT NULL, updated_at REAL NOT NULL, expires_at REAL,
            PRIMARY KEY (type, namespace, key))""")
        cols = [r[1] for r in self._c.execute("PRAGMA table_info(memory)")]
        if "embedder" not in cols:
            self._c.execute("ALTER TABLE memory ADD COLUMN embedder TEXT")
        self._c.execute("""CREATE TABLE IF NOT EXISTS memory_df (
            feature TEXT PRIMARY KEY, df INTEGER NOT NULL)""")
        self._c.execute("""CREATE TABLE IF NOT EXISTS memory_meta (
            k TEXT PRIMARY KEY, v TEXT NOT NULL)""")
        self._c.commit()
        self.last_migration = self._migrate()

    # ---------------------------------------------------------------- embedding helpers
    def _encode(self, text: str) -> Any:
        return self.embedder.features(text) if self._sparse else self.embedder.embed(text)

    def _df_add(self, feats: Dict[str, float], delta: int) -> None:
        if not self._sparse or not feats:
            return
        if delta > 0:
            self._c.executemany("INSERT INTO memory_df(feature, df) VALUES (?, 1) "
                                "ON CONFLICT(feature) DO UPDATE SET df = df + 1",
                                [(f,) for f in feats])
        else:
            self._c.executemany("UPDATE memory_df SET df = df - 1 WHERE feature = ?",
                                [(f,) for f in feats])
            self._c.execute("DELETE FROM memory_df WHERE df <= 0")

    def _migrate(self) -> int:
        """Re-embed every row not produced by the current embedder; rebuild DF if anything changed
        (or if the DF table was built for another embedder). Returns the number re-embedded."""
        with self._lock:
            rows = self._c.execute(
                "SELECT type, namespace, key, value FROM memory "
                "WHERE COALESCE(embedder, ?) != ?", (LEGACY_EMBEDDER_ID, self._eid)).fetchall()
            df_owner = self._c.execute("SELECT v FROM memory_meta WHERE k='df_embedder'").fetchone()
            need_df = self._sparse and (rows or (df_owner or [None])[0] != self._eid)
            for t, ns, k, value in rows:
                self._c.execute("UPDATE memory SET embedding=?, embedder=? "
                                "WHERE type=? AND namespace=? AND key=?",
                                (json.dumps(self._encode(value)), self._eid, t, ns, k))
            if need_df:
                self._c.execute("DELETE FROM memory_df")
                counts: Dict[str, int] = {}
                for (emb,) in self._c.execute("SELECT embedding FROM memory"):
                    feats = json.loads(emb)
                    if isinstance(feats, dict):
                        for f in feats:
                            counts[f] = counts.get(f, 0) + 1
                self._c.executemany("INSERT INTO memory_df(feature, df) VALUES (?, ?)",
                                    list(counts.items()))
                self._c.execute("INSERT OR REPLACE INTO memory_meta(k, v) VALUES ('df_embedder', ?)",
                                (self._eid,))
            self._c.commit()
            return len(rows)

    def _idf(self):
        """Smoothed IDF over the whole store: ln((N + 1) / (df + 1)) + 1."""
        n = self._c.execute("SELECT COUNT(*) FROM memory").fetchone()[0]
        cache: Dict[str, float] = {}

        def idf(feature: str) -> float:
            v = cache.get(feature)
            if v is None:
                r = self._c.execute("SELECT df FROM memory_df WHERE feature=?", (feature,)).fetchone()
                v = cache[feature] = math.log((n + 1) / ((r[0] if r else 0) + 1)) + 1.0
            return v
        return idf

    # ---------------------------------------------------------------- MemoryStore API
    def _row(self, r) -> MemoryItem:
        return MemoryItem(type=MemoryType(r[1]), namespace=r[2], key=r[3], value=r[4],
                          metadata=json.loads(r[5]), id=r[0], created_at=r[7],
                          updated_at=r[8], expires_at=r[9])

    def _expired(self, item: MemoryItem) -> bool:
        return item.expires_at is not None and item.expires_at <= self.now()

    _COLS = "id, type, namespace, key, value, metadata, embedding, created_at, updated_at, expires_at"

    def put(self, item: MemoryItem) -> MemoryItem:
        validate_item(item)
        now = self.now()
        enc = self._encode(item.value)
        emb = json.dumps(enc)
        with self._lock:
            old = self._c.execute("SELECT id, created_at, embedding, embedder FROM memory "
                                  "WHERE type=? AND namespace=? AND key=?",
                                  (item.type.value, item.namespace, item.key)).fetchone()
            mid = old[0] if old else new_id(EntityType.MEMORY)
            created = old[1] if old else now
            if old and old[3] == self._eid:
                prev = json.loads(old[2])
                if isinstance(prev, dict):
                    self._df_add(prev, -1)
            self._c.execute(f"INSERT OR REPLACE INTO memory ({self._COLS}, embedder) "
                            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                            (mid, item.type.value, item.namespace, item.key, item.value,
                             json.dumps(item.metadata), emb, created, now, item.expires_at, self._eid))
            if isinstance(enc, dict):
                self._df_add(enc, +1)
            self._c.commit()
        item.id, item.created_at, item.updated_at = mid, created, now
        return item

    def get(self, type: MemoryType, namespace: str, key: str) -> Optional[MemoryItem]:
        with self._lock:
            r = self._c.execute(f"SELECT {self._COLS} FROM memory WHERE type=? AND namespace=? AND key=?",
                                (type.value, namespace, key)).fetchone()
        if not r:
            return None
        item = self._row(r)
        return None if self._expired(item) else item

    def search(self, type: MemoryType, namespace: str, query: str, limit: int = 5) -> List[MemoryItem]:
        """Rank rows of one type/namespace by lexical similarity to `query` (NOT semantic)."""
        q = self._encode(query)
        with self._lock:
            rows = self._c.execute(f"SELECT {self._COLS} FROM memory WHERE type=? AND namespace=?",
                                   (type.value, namespace)).fetchall()
            idf = self._idf() if self._sparse else None
            out = []
            for r in rows:
                item = self._row(r)
                if self._expired(item):
                    continue
                stored = json.loads(r[6])
                if self._sparse:
                    item.score = self.embedder.similarity(q, stored, idf) if isinstance(stored, dict) else 0.0
                else:
                    item.score = cosine(q, stored) if isinstance(stored, list) else 0.0
                out.append(item)
        out.sort(key=lambda i: (-i.score, i.key))
        return out[:limit]

    def forget(self, type: MemoryType, namespace: str, key: str) -> bool:
        with self._lock:
            old = self._c.execute("SELECT embedding, embedder FROM memory "
                                  "WHERE type=? AND namespace=? AND key=?",
                                  (type.value, namespace, key)).fetchone()
            cur = self._c.execute("DELETE FROM memory WHERE type=? AND namespace=? AND key=?",
                                  (type.value, namespace, key))
            if old and old[1] == self._eid:
                prev = json.loads(old[0])
                if isinstance(prev, dict):
                    self._df_add(prev, -1)
            self._c.commit()
            return cur.rowcount > 0

    def close(self) -> None:
        with self._lock:
            self._c.close()
