from __future__ import annotations

import json
import sqlite3
import threading
from typing import List, Optional

from .base import Edge, GraphStore, Node


class SQLiteGraph(GraphStore):
    def __init__(self, path: str = ":memory:") -> None:
        self._lock = threading.RLock()
        self._c = sqlite3.connect(path, check_same_thread=False)
        self._c.executescript("""
            CREATE TABLE IF NOT EXISTS nodes (id TEXT PRIMARY KEY, type TEXT NOT NULL, props TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS edges (src TEXT NOT NULL, dst TEXT NOT NULL, type TEXT NOT NULL,
                props TEXT NOT NULL, PRIMARY KEY (src, dst, type));
            CREATE INDEX IF NOT EXISTS edges_dst ON edges(dst);""")

    def add_node(self, node: Node) -> None:
        with self._lock:
            self._c.execute("INSERT OR REPLACE INTO nodes VALUES (?,?,?)",
                            (node.id, node.type, json.dumps(node.props)))
            self._c.commit()

    def add_edge(self, edge: Edge) -> None:
        with self._lock:
            for n in (edge.src, edge.dst):
                if self._c.execute("SELECT 1 FROM nodes WHERE id=?", (n,)).fetchone() is None:
                    raise KeyError(f"unknown node {n}")
            self._c.execute("INSERT OR REPLACE INTO edges VALUES (?,?,?,?)",
                            (edge.src, edge.dst, edge.type, json.dumps(edge.props)))
            self._c.commit()

    def get_node(self, node_id: str) -> Optional[Node]:
        with self._lock:
            r = self._c.execute("SELECT id,type,props FROM nodes WHERE id=?", (node_id,)).fetchone()
        return Node(r[0], r[1], json.loads(r[2])) if r else None

    def edges(self, node_id: str, direction: str = "out") -> List[Edge]:
        self._check(direction)
        q = {"out": "WHERE src=?", "in": "WHERE dst=?", "both": "WHERE src=? OR dst=?"}[direction]
        args = (node_id, node_id) if direction == "both" else (node_id,)
        with self._lock:
            rows = self._c.execute(f"SELECT src,dst,type,props FROM edges {q} ORDER BY src,dst,type", args).fetchall()
        return [Edge(r[0], r[1], r[2], json.loads(r[3])) for r in rows]

    def neighbors(self, node_id: str, edge_type: Optional[str] = None, direction: str = "out") -> List[Node]:
        seen, out = set(), []
        for e in self.edges(node_id, direction):
            if edge_type and e.type != edge_type:
                continue
            other = e.dst if e.src == node_id else e.src
            if direction == "in":
                other = e.src
            if other in seen:
                continue
            seen.add(other)
            n = self.get_node(other)
            if n:
                out.append(n)
        return out

    def remove_node(self, node_id: str) -> bool:
        with self._lock:
            self._c.execute("DELETE FROM edges WHERE src=? OR dst=?", (node_id, node_id))
            cur = self._c.execute("DELETE FROM nodes WHERE id=?", (node_id,))
            self._c.commit()
            return cur.rowcount > 0