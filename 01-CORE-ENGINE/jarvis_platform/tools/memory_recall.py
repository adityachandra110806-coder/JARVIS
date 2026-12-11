"""memory_recall: read-only search of platform memory."""
from __future__ import annotations

import os
from typing import Callable, Optional

from ._common import ToolError, need

_store_factory: Optional[Callable] = None


def configure(store_factory: Optional[Callable] = None) -> None:
    global _store_factory
    _store_factory = store_factory


def _store():
    if _store_factory:
        return _store_factory()
    from jarvis_platform.memory import SQLiteMemory
    return SQLiteMemory(os.path.join(os.environ.get("JARVIS_DATA", "."), "platform_memory.db"))


def run(params: dict) -> dict:
    from jarvis_platform.memory.base import MemoryType
    try:
        mtype = MemoryType((params or {}).get("type", "episodic") if isinstance(params, dict) else None)
    except (ValueError, TypeError) as exc:
        raise ToolError("unknown memory type") from exc
    ns, q = need(params, "namespace"), need(params, "query")
    limit = params.get("limit", 5)
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ToolError("limit must be an integer >= 1")
    limit = min(limit, 25)
    items = _store().search(mtype, ns, q, limit)
    return {"ok": True, "items": [{"key": i.key, "value": i.value, "score": i.score} for i in items]}


TOOLS = [{"action": "memory_recall", "tier": 0, "scopes": ["memory.read"], "run": run,
          "description": ("Search memory by words (read-only). Lexical (improved), NOT semantic: "
                          "matches words, word forms, accents and partial words; synonyms like "
                          "'vehicle'/'automobile' still do not match until an embedding model exists.")}]
