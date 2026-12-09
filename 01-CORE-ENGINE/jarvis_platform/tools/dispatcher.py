"""ToolDispatcher: the production dispatcher MissionRunner calls as dispatcher(step)."""
from __future__ import annotations

import importlib
import pkgutil
from typing import Any, Callable, Dict, List, Optional

from jarvis_platform.registry import Registry, RegistryEntry, RegistryError

_SKIP = {"dispatcher", "_common", "__init__"}
_KEYS = {"action", "tier", "scopes", "run", "description"}


class ToolRefused(RuntimeError):
    pass


def _validate(spec: Any, where: str) -> dict:
    if not isinstance(spec, dict) or not _KEYS <= set(spec):
        raise RegistryError(f"{where}: malformed tool spec")
    if not isinstance(spec["action"], str) or not spec["action"] or not callable(spec["run"]):
        raise RegistryError(f"{where}: bad action/run")
    return spec


def discover_tools(packages=("jarvis_platform.tools", "jarvis_platform.tools.batch2")) -> List[dict]:
    specs: List[dict] = []
    for pkg_name in packages:
        try:
            pkg = importlib.import_module(pkg_name)
        except ImportError:
            continue
        for mi in pkgutil.iter_modules(getattr(pkg, "__path__", [])):
            if mi.name in _SKIP or mi.ispkg:
                continue
            mod = importlib.import_module(f"{pkg_name}.{mi.name}")
            for s in getattr(mod, "TOOLS", []) or []:
                specs.append(_validate(s, f"{pkg_name}.{mi.name}"))
    return specs


class ToolDispatcher:
    def __init__(self, specs: Optional[List[dict]] = None, registry: Optional[Registry] = None) -> None:
        self.registry = registry or Registry()
        self._tools: Dict[str, dict] = {}
        for s in (discover_tools() if specs is None else specs):
            _validate(s, "spec")
            name = s["action"]
            if name in self._tools:
                raise RegistryError(f"duplicate tool action {name!r}")
            # RegistryEntry refuses a tier below core/tool_registry's recorded tier
            self.registry.register(RegistryEntry(
                name=name, kind="tool", version="1", risk_tier=s["tier"],
                capabilities=(name,), required_scopes=tuple(s["scopes"])))
            self._tools[name] = s

    @property
    def actions(self) -> List[str]:
        return sorted(self._tools)

    def tier(self, action: str) -> Optional[int]:
        return self.registry.snapshot().tier(action)

    def __call__(self, step: Any) -> Any:
        if not isinstance(step, dict):
            raise ToolRefused("step must be a dict")
        action = step.get("action")
        spec = self._tools.get(action) if isinstance(action, str) else None
        if spec is None:
            raise ToolRefused(f"unknown action {action!r}: refused")
        declared = step.get("risk_tier")
        if isinstance(declared, int) and not isinstance(declared, bool) and declared < spec["tier"]:
            raise ToolRefused(f"{action}: step tier {declared} below tool tier {spec['tier']}")
        args = step.get("args")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise ToolRefused("args must be a dict")
        return spec["run"](dict(args))

    def recovery(self, action: str, service: str) -> Any:
        raise ToolRefused("no recovery dispatch in the tool dispatcher: refused")


def build_production_daemon(strict_preflight: bool = True):
    """Daemon wired with the real ToolDispatcher (replaces RefusingDispatcher)."""
    from jarvis_platform.__main__ import build_daemon
    return build_daemon(dispatcher=ToolDispatcher(), strict_preflight=strict_preflight)
