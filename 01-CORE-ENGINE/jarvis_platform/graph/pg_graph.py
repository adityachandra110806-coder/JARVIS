"""Postgres knowledge graph (plain tables). psycopg imported lazily; pass `conn` to inject."""
from __future__ import annotations

import json
from typing import Any, List, Optional

from .base import Edge, GraphStore, Node


class PostgresGraph(GraphStore):
    def __init__(self, dsn: str = "", conn: Any = None) -> None:
        if conn is None:
            import psycopg  # lazy
            conn = psycopg.connect(dsn, autocommit=True)
        self._c = conn
        self._x("CREATE TABLE IF NOT EXISTS jarvis_nodes (id TEXT PRIMARY KEY, type TEXT NOT NULL, props JSONB NOT NULL)")
        self._x("""CREATE TABLE IF NOT EXISTS jarvis_edges (src TEXT NOT NULL REFERENCES jarvis_nodes(id) ON DELETE CASCADE,
            dst TEXT NOT NULL REFERENCES jarvis_nodes(id) ON DELETE CASCADE, type TEXT NOT NULL,
            props JSONB NOT NULL, PRIMARY KEY (src, dst, type))""")
        self._x("CREATE INDEX IF NOT EXISTS jarvis_edges_dst ON jarvis_edges(dst)")

    def _x(self, sql: str, params: tuple = ()):
        return self._c.execute(sql, params)

    @staticmethod
    def _p(v: Any) -> dict:
        return v if isinstance(v, dict) else json.loads(v)

    def add_node(self, node: Node) -> None:
        self._x("INSERT INTO jarvis_nodes VALUES (%s,%s,%s::jsonb) ON CONFLICT (id) DO UPDATE "
                "SET type=EXCLUDED.type, props=EXCLUDED.props", (node.id, node.type, json.dumps(node.props)))

    def add_edge(self, edge: Edge) -> None:
        self._x("INSERT INTO jarvis_edges VALUES (%s,%s,%s,%s::jsonb) ON CONFLICT (src,dst,type) DO UPDATE "
                "SET props=EXCLUDED.props", (edge.src, edge.dst, edge.type, json.dumps(edge.props)))

    def get_node(self, node_id: str) -> Optional[Node]:
        r = self._x("SELECT id,type,props FROM jarvis_nodes WHERE id=%s", (node_id,)).fetchone()
        return Node(r[0], r[1], self._p(r[2])) if r else None

    def edges(self, node_id: str, direction: str = "out") -> List[Edge]:
        self._check(direction)
        where = {"out": "src=%s", "in": "dst=%s", "both": "src=%s OR dst=%s"}[direction]
        args = (node_id, node_id) if direction == "both" else (node_id,)
        rows = self._x(f"SELECT src,dst,type,props FROM jarvis_edges WHERE {where} ORDER BY src,dst,type", args).fetchall()
        return [Edge(r[0], r[1], r[2], self._p(r[3])) for r in rows]

    def neighbors(self, node_id: str, edge_type: Optional[str] = None, direction: str = "out") -> List[Node]:
        seen, out = set(), []
        for e in self.edges(node_id, direction):
            if edge_type and e.type != edge_type:
                continue
            other = e.src if direction == "in" else (e.dst if e.src == node_id else e.src)
            if other in seen:
                continue
            seen.add(other)
            n = self.get_node(other)
            if n:
                out.append(n)
        return out

    def remove_node(self, node_id: str) -> bool:
        cur = self._x("DELETE FROM jarvis_nodes WHERE id=%s", (node_id,))
        return (cur.rowcount or 0) > 0