"""Knowledge graph interface with shared BFS path query."""
from __future__ import annotations

import abc
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class Node:
    id: str
    type: str
    props: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Edge:
    src: str
    dst: str
    type: str
    props: Dict[str, Any] = field(default_factory=dict)


class GraphStore(abc.ABC):
    @abc.abstractmethod
    def add_node(self, node: Node) -> None: ...

    @abc.abstractmethod
    def add_edge(self, edge: Edge) -> None: ...

    @abc.abstractmethod
    def get_node(self, node_id: str) -> Optional[Node]: ...

    @abc.abstractmethod
    def neighbors(self, node_id: str, edge_type: Optional[str] = None,
                  direction: str = "out") -> List[Node]:
        """direction: out | in | both"""

    @abc.abstractmethod
    def edges(self, node_id: str, direction: str = "out") -> List[Edge]: ...

    @abc.abstractmethod
    def remove_node(self, node_id: str) -> bool: ...

    def path(self, src: str, dst: str, max_depth: int = 6, edge_type: Optional[str] = None,
             direction: str = "out") -> Optional[List[str]]:
        """Shortest path (node ids) by BFS, or None."""
        if self.get_node(src) is None or self.get_node(dst) is None:
            return None
        if src == dst:
            return [src]
        prev = {src: None}
        q = deque([(src, 0)])
        while q:
            cur, d = q.popleft()
            if d >= max_depth:
                continue
            for n in self.neighbors(cur, edge_type, direction):
                if n.id in prev:
                    continue
                prev[n.id] = cur
                if n.id == dst:
                    out, x = [], dst
                    while x is not None:
                        out.append(x)
                        x = prev[x]
                    return out[::-1]
                q.append((n.id, d + 1))
        return None

    @staticmethod
    def _check(direction: str) -> None:
        if direction not in ("out", "in", "both"):
            raise ValueError("direction must be out|in|both")