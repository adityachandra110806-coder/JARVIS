"""Memory interface: six types, common put/get/search/forget, pluggable embedder."""
from __future__ import annotations

import abc
import hashlib
import math
import re
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Protocol, Sequence


class MemoryType(str, Enum):
    WORKING = "working"
    EPISODIC = "episodic"
    SEMANTIC = "semantic"
    PROCEDURAL = "procedural"
    PROJECT = "project"
    PREFERENCE = "preference"


@dataclass
class MemoryItem:
    type: MemoryType
    namespace: str
    key: str
    value: str
    metadata: Dict[str, Any] = field(default_factory=dict)
    id: str = ""
    created_at: float = 0.0
    updated_at: float = 0.0
    expires_at: Optional[float] = None  # used by working memory
    score: float = 0.0  # set by search


class Embedder(Protocol):
    dim: int

    def embed(self, text: str) -> List[float]: ...


class HashEmbedder:
    """Deterministic bag-of-words hashing embedder; a test fake and offline fallback."""

    def __init__(self, dim: int = 64) -> None:
        self.dim = dim

    def embed(self, text: str) -> List[float]:
        v = [0.0] * self.dim
        for tok in re.findall(r"[a-z0-9]+", text.lower()):
            h = int.from_bytes(hashlib.sha256(tok.encode()).digest()[:8], "big")
            v[h % self.dim] += 1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(x * x for x in b)) or 1.0
    return sum(x * y for x, y in zip(a, b)) / (na * nb)


def validate_item(item: MemoryItem) -> None:
    if not isinstance(item.type, MemoryType):
        raise ValueError("type must be a MemoryType")
    if not item.namespace or not item.key:
        raise ValueError("namespace and key must be non-empty")
    if not isinstance(item.value, str):
        raise ValueError("value must be a string")


class MemoryStore(abc.ABC):
    @abc.abstractmethod
    def put(self, item: MemoryItem) -> MemoryItem: ...

    @abc.abstractmethod
    def get(self, type: MemoryType, namespace: str, key: str) -> Optional[MemoryItem]: ...

    @abc.abstractmethod
    def search(self, type: MemoryType, namespace: str, query: str, limit: int = 5) -> List[MemoryItem]: ...

    @abc.abstractmethod
    def forget(self, type: MemoryType, namespace: str, key: str) -> bool: ...

    def now(self) -> float:
        return time.time()