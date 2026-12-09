"""Memory interface: six types, common put/get/search/forget, pluggable embedder.

Search is LEXICAL (improved), NOT SEMANTIC: the default SQLite embedder (LexicalTfidfEmbedder)
matches words, word forms and character n-grams. Synonyms like 'vehicle'/'automobile' still do
not match until an embedding model exists; one plugs in as a dense `Embedder`."""
from __future__ import annotations

import abc
import hashlib
import math
import re
import time
import unicodedata
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Protocol, Sequence, Tuple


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
    """A DENSE embedder: fixed-size vectors compared by cosine. A real embedding model (the only
    thing that would make search semantic) plugs in here: give it a stable `id` (stored per row;
    rows embedded under another id are re-embedded when a store opens) plus `dim` and `embed()`."""
    dim: int

    def embed(self, text: str) -> List[float]: ...


class SparseEmbedder(Protocol):
    """A SPARSE lexical embedder: `features()` returns raw term counts per feature; the store keeps
    document frequencies and applies IDF weighting at search time (so weights track the corpus)."""
    id: str
    kind: str  # "sparse"

    def features(self, text: str) -> Dict[str, float]: ...

    def similarity(self, q: Dict[str, float], d: Dict[str, float], idf) -> float: ...


def embedder_id(embedder: Any) -> str:
    """Stable identity stored with each row. Legacy rows (written before ids were stored) were
    always HashEmbedder(64) output, so they read as 'hash-64'."""
    eid = getattr(embedder, "id", None)
    if isinstance(eid, str) and eid:
        return eid
    return f"{type(embedder).__name__}-{getattr(embedder, 'dim', '?')}"


def is_sparse(embedder: Any) -> bool:
    return getattr(embedder, "kind", "dense") == "sparse"


class HashEmbedder:
    """Deterministic bag-of-words hashing embedder. A TEST FAKE: exact lowercase tokens only (no
    stemming, no accents, no IDF, hash collisions). Kept for tests and as the dense default of the
    pgvector store; the SQLite store's default is LexicalTfidfEmbedder."""

    def __init__(self, dim: int = 64) -> None:
        self.dim = dim
        self.id = f"hash-{dim}"

    def embed(self, text: str) -> List[float]:
        v = [0.0] * self.dim
        for tok in re.findall(r"[a-z0-9]+", text.lower()):
            h = int.from_bytes(hashlib.sha256(tok.encode()).digest()[:8], "big")
            v[h % self.dim] += 1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]


# ---------------------------------------------------------------- lexical (improved) embedder
_STOPWORDS = frozenset("""
a an and are as at be been but by can could did do does for from had has have he her his i if in
into is it its me my no not of on or our she so than that the their them then there these they
this to too up us was we were what when which who will with would you your
""".split())

# (suffix, replacement, minimum stem length left) -- first match wins; deliberately conservative.
_SUFFIXES = (
    ("ational", "ate", 3), ("ization", "ize", 3), ("fulness", "ful", 3), ("iveness", "ive", 3),
    ("ements", "", 4), ("ement", "", 4), ("ments", "", 4), ("ment", "", 4), ("ness", "", 3),
    ("ingly", "", 3), ("ings", "", 3), ("ing", "", 3), ("edly", "", 3), ("ied", "y", 2),
    ("ies", "y", 2), ("sses", "ss", 2), ("ches", "ch", 2), ("shes", "sh", 2), ("xes", "x", 2),
    ("ers", "", 3), ("er", "", 3), ("ed", "", 3), ("ly", "", 3), ("s", "", 3),
)
_NO_PLURAL_S = ("ss", "us", "is")   # class, status, analysis: a final "s" that is not a plural


def normalize_text(text: str) -> str:
    """casefold + strip accents (NFKD, drop combining marks)."""
    t = unicodedata.normalize("NFKD", str(text).casefold())
    return "".join(ch for ch in t if not unicodedata.combining(ch))


def stem(word: str) -> str:
    """Light English suffix stripping (not Porter): repairing/repairs/repaired -> repair,
    cars -> car, notes -> note, fixes -> fix. Applied identically to stored text and queries, so a
    rough stem still matches itself. A doubled final consonant left by -ing/-ed is undoubled
    (running -> run)."""
    if len(word) <= 3 or not word.isalpha():
        return word
    for suf, rep, keep in _SUFFIXES:
        if suf == "s" and word.endswith(_NO_PLURAL_S):
            continue
        if word.endswith(suf) and len(word) - len(suf) >= keep:
            base = word[: len(word) - len(suf)] + rep
            if suf in ("ing", "ed", "ings", "edly", "ingly") and len(base) >= 4 \
                    and base[-1] == base[-2] and base[-1] not in "aeiouls":
                base = base[:-1]
            return base
    return word


def tokenize(text: str) -> List[str]:
    """Normalized, stopword-free, stemmed word tokens."""
    return [stem(w) for w in re.findall(r"[^\W_]+", normalize_text(text))
            if w not in _STOPWORDS]


class LexicalTfidfEmbedder:
    """LEXICAL (improved), NOT SEMANTIC. Standard library only.

    Features: stemmed word unigrams ("w:") plus character 3-5-grams of each padded word ("c:"),
    after casefolding, accent stripping and stopword removal. Stores raw counts; the SQLite store
    keeps document frequencies (updated on every write) and weights both sides by smoothed IDF at
    search time. Score = `word_weight` * cosine(words) + (1 - word_weight) * cosine(char n-grams).

    It handles inflections ("repairing cars" ~ "car repair"), accents ("cafe" ~ "café"), typos and
    word fragments (shared n-grams), and down-weights words common to the whole store. It does NOT
    understand meaning: synonyms like 'vehicle'/'automobile' still do not match until an embedding
    model exists (plug one in as a dense `Embedder`)."""

    kind = "sparse"

    def __init__(self, ngram_range: Tuple[int, int] = (3, 5), word_weight: float = 0.5) -> None:
        lo, hi = ngram_range
        if not (1 <= lo <= hi):
            raise ValueError("bad ngram_range")
        if not (0.0 <= word_weight <= 1.0):
            raise ValueError("word_weight must be in [0, 1]")
        self.ngram_range, self.word_weight = (lo, hi), float(word_weight)
        self.id = f"lexical-tfidf-v1-c{lo}{hi}-w{int(round(word_weight * 100))}"

    def features(self, text: str) -> Dict[str, float]:
        out: Dict[str, float] = {}
        lo, hi = self.ngram_range
        for w in tokenize(text):
            out["w:" + w] = out.get("w:" + w, 0.0) + 1.0
            padded = f" {w} "
            for n in range(lo, hi + 1):
                for i in range(0, max(0, len(padded) - n) + 1):
                    g = padded[i:i + n]
                    if len(g) == n and g.strip():
                        out["c:" + g] = out.get("c:" + g, 0.0) + 1.0
        return out

    @staticmethod
    def _cos(q: Dict[str, float], d: Dict[str, float], idf, prefix: str) -> float:
        qw = {f: (1.0 + math.log(c)) * idf(f) for f, c in q.items() if f.startswith(prefix) and c > 0}
        if not qw:
            return 0.0
        dw = {f: (1.0 + math.log(c)) * idf(f) for f, c in d.items() if f.startswith(prefix) and c > 0}
        if not dw:
            return 0.0
        dot = sum(w * dw.get(f, 0.0) for f, w in qw.items())
        if dot == 0.0:
            return 0.0
        nq = math.sqrt(sum(w * w for w in qw.values()))
        nd = math.sqrt(sum(w * w for w in dw.values()))
        return dot / (nq * nd)

    def similarity(self, q: Dict[str, float], d: Dict[str, float], idf) -> float:
        ww = self.word_weight
        return ww * self._cos(q, d, idf, "w:") + (1.0 - ww) * self._cos(q, d, idf, "c:")


def default_embedder() -> LexicalTfidfEmbedder:
    """The SQLite store's default: lexical (improved), NOT semantic."""
    return LexicalTfidfEmbedder()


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