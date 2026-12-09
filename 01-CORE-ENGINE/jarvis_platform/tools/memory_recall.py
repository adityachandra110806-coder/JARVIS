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
        mtype = MemoryType(params.get("type", "episodic"))
    except ValueError as exc:
        raise ToolError("unknown memory type") from exc
    ns, q = need(params, "namespace"), need(params, "query")
    limit = max(1, min(int(params.get("limit", 5)), 25))
    items = _store().search(mtype, ns, q, limit)
    return {"ok": True, "items": [{"key": i.key, "value": i.value, "score": i.score} for i in items]}


TOOLS = [{"action": "memory_recall", "tier": 0, "scopes": ["memory.read"], "run": run,
          "description": "Search memory by meaning (read-only)."}]
