"""Shared helpers for batch-2 tools."""
from __future__ import annotations

import json
from typing import Any, Callable, Dict, List, Optional


def tool(action: str, tier: int, scopes: List[str], run: Callable[[dict], dict],
         description: str) -> Dict[str, Any]:
    if not 0 <= tier <= 3:
        raise ValueError("tier must be 0-3")
    return {"action": action, "tier": tier, "scopes": list(scopes), "run": run,
            "description": description}


def ok(**kw) -> dict:
    return {"ok": True, **kw}


def fail(error: str, **kw) -> dict:
    return {"ok": False, "error": error, **kw}


def safe(fn: Callable[[dict], dict]) -> Callable[[dict], dict]:
    """Wrap a tool body so exceptions become {'ok': False}; never leaks secrets."""
    def run(params: dict) -> dict:
        try:
            return fn(params or {})
        except KeyError as exc:
            # a tool body reading p["name"]: say which parameter, not a raw KeyError repr
            return fail(f"missing required parameter: {str(exc.args[0])[:80] if exc.args else '?'}")
        except Exception as exc:
            return fail(f"{type(exc).__name__}: {str(exc)[:200]}")
    run.__name__ = getattr(fn, "__name__", "run")
    return run


def publish(bus: Any, event_type: str, source: str, payload: dict) -> bool:
    """Publish an Envelope on the bus; False when no bus or on failure."""
    if bus is None:
        return False
    try:
        from core.identity import EntityType, new_id
        from jarvis_platform.bus.envelope import Envelope
        bus.publish(Envelope(type=event_type, source=source,
                             correlation_id=new_id(EntityType.CORRELATION),
                             payload=payload).validate())
        return True
    except Exception:
        return False


def dumps(o: Any) -> str:
    return json.dumps(o, sort_keys=True, separators=(",", ":"), default=str)
