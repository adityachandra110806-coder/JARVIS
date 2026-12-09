"""Batch-2 tools: voice, vision, scheduling, whatsapp, smarthome, sync, self_improve.

Each module exposes TOOLS = [{"action","tier","scopes","run","description"}].
Real backends are lazily imported; tests inject fakes.
"""
from __future__ import annotations

from typing import Any, Dict, List

_MODULES = ("voice", "vision", "scheduling", "whatsapp", "smarthome", "sync", "self_improve")


def all_tools() -> List[Dict[str, Any]]:
    import importlib
    out: List[Dict[str, Any]] = []
    for m in _MODULES:
        out.extend(importlib.import_module(f"{__name__}.{m}").TOOLS)
    return out
