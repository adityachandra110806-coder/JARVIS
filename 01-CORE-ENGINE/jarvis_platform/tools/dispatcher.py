"""ToolDispatcher: the production dispatcher MissionRunner calls as dispatcher(step)."""
from __future__ import annotations

import importlib
import pkgutil
from typing import Any, Callable, Dict, List, Optional

from jarvis_platform.permissions import Principal
from jarvis_platform.registry import Registry, RegistryEntry, RegistryError

_SKIP = {"dispatcher", "_common", "__init__"}
_KEYS = {"action", "tier", "scopes", "run", "description"}

# Scopes held by the daemon's own dispatcher principal. This is an EXPLICIT list and is
# never derived from the tool specs: a tool that declares a scope not listed here is
# refused at dispatch until someone adds the scope on purpose. It currently equals the
# scopes declared by today's tools (owner decision 2026-12-10); which of them the daemon
# really needs is a separate, still-open owner decision.
DAEMON_SCOPES = frozenset({
    "camera", "code.check", "communication.draft", "cto.read", "deploy.local", "deploy.ssh",
    "fs.read", "fs.workspace.write", "infra.read", "infra.write", "learning", "learning.apply",
    "memory.read", "messaging.email", "messaging.whatsapp", "mission.create", "net.fetch",
    "net.listen.local", "network", "proc.spawn", "proc.spawn.admin", "proc.spawn.read",
    "reflection", "schedule", "security.scan", "self_improve", "smarthome", "smarthome.secure",
    "sync", "vision", "voice",
    "desktop.control",  # tools/computer.py, all tier 3: owner decision 9 (Aditya, 2026-12-10)
    # tools/sandbox_test.py (sandbox_test_run): owner Decision 41 (Aditya, 2026-12-10), WP-09
    "proc.spawn.sandbox_test",
})


def daemon_principal() -> Principal:
    """The principal the production dispatcher runs as (scopes = DAEMON_SCOPES)."""
    return Principal(id="jarvis-daemon", scopes=DAEMON_SCOPES)


class ToolRefused(RuntimeError):
    pass


def _sandbox_test_binding_error(spec: dict) -> str:
    """WP-09 / owner Decision 41: the action `sandbox_test_run` is admitted below tier 3 ONLY
    because its implementation is the sandbox-only tool. Returns '' when `spec` is another action,
    or is that action bound to exactly that function at exactly the policy tier and scope;
    otherwise the reason it must be refused."""
    from jarvis_platform.permissions import sandboxed_test_run as policy
    if spec.get("action") != policy.SANDBOXED_TEST_ACTION:
        return ""
    from jarvis_platform.tools import sandbox_test
    if spec.get("run") is not sandbox_test.run_sandboxed_test:
        return "sandbox_test_run must be bound to tools.sandbox_test.run_sandboxed_test"
    tier = spec.get("tier")
    if isinstance(tier, bool) or tier != policy.SANDBOXED_TEST_TIER:
        return f"sandbox_test_run must be registered at tier {policy.SANDBOXED_TEST_TIER}"
    if list(spec.get("scopes") or []) != [policy.SANDBOXED_TEST_SCOPE]:
        return f"sandbox_test_run must require exactly the scope {policy.SANDBOXED_TEST_SCOPE!r}"
    return ""


def _validate(spec: Any, where: str) -> dict:
    if not isinstance(spec, dict) or not _KEYS <= set(spec):
        raise RegistryError(f"{where}: malformed tool spec")
    if not isinstance(spec["action"], str) or not spec["action"] or not callable(spec["run"]):
        raise RegistryError(f"{where}: bad action/run")
    scopes = spec["scopes"]
    if not isinstance(scopes, (list, tuple)) or not all(isinstance(x, str) and x for x in scopes):
        raise RegistryError(f"{where}: scopes must be a list of non-empty strings")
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
    """Dispatches a step to its tool. Scope enforcement is fail closed.

    `principal` is bound here, by trusted wiring code, and is never read from the step
    (a step is planner-controlled). A tool whose registry entry has required_scopes is
    refused unless this principal holds every one of them; with no principal, every
    scoped tool is refused.
    """

    def __init__(self, specs: Optional[List[dict]] = None, registry: Optional[Registry] = None,
                 principal: Optional[Principal] = None) -> None:
        if principal is not None and not isinstance(principal, Principal):
            raise RegistryError("principal must be a permissions.Principal")
        self.principal = principal
        self.registry = registry or Registry()
        self._tools: Dict[str, dict] = {}
        for s in (discover_tools() if specs is None else specs):
            _validate(s, "spec")
            name = s["action"]
            if name in self._tools:
                raise RegistryError(f"duplicate tool action {name!r}")
            bad = _sandbox_test_binding_error(s)   # WP-09 hook (Decision 41)
            if bad:
                raise RegistryError(bad)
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
        # JV-GOV-101: inside a queued mission only the fixed queued-mission action set may be
        # dispatched. The bound is read from trusted wiring state (task_wiring), never from the
        # step, and is checked before anything else, so no tool code runs for a refused action.
        from jarvis_platform import task_wiring
        bound = task_wiring.action_refusal(action)
        if bound:
            raise ToolRefused(f"{bound}: refused")
        spec = self._tools.get(action) if isinstance(action, str) else None
        if spec is None:
            raise ToolRefused(f"unknown action {action!r}: refused")
        bad = _sandbox_test_binding_error(spec)   # WP-09 hook (Decision 41): re-checked per call
        if bad:
            raise ToolRefused(f"{bad}: refused")
        declared = step.get("risk_tier")
        if isinstance(declared, int) and not isinstance(declared, bool) and declared < spec["tier"]:
            raise ToolRefused(f"{action}: step tier {declared} below tool tier {spec['tier']}")
        entry = self.registry.snapshot().get("tool", action)
        if entry is None:
            raise ToolRefused(f"{action}: no registry entry: refused")
        held = self.principal.scopes if isinstance(self.principal, Principal) else frozenset()
        missing = sorted(sc for sc in entry.required_scopes if sc not in held)
        if missing:
            who = self.principal.id if isinstance(self.principal, Principal) else "no principal"
            raise ToolRefused(f"{action}: missing required scopes {missing} ({who}): refused")
        args = step.get("args")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise ToolRefused("args must be a dict")
        return spec["run"](dict(args))

    def recovery(self, action: str, service: str) -> Any:
        raise ToolRefused("no recovery dispatch in the tool dispatcher: refused")


def build_production_daemon():
    """Daemon wired with the real ToolDispatcher (replaces RefusingDispatcher).

    One source of truth: the dispatcher is __main__.production_dispatcher() (tools + batch2 +
    tier3 ops + build tools, principal=daemon_principal()), the same one build_daemon() uses by
    default, so the two "production" wirings cannot drift apart (review 2026-12-10 problem 4)."""
    from jarvis_platform.__main__ import build_daemon, production_dispatcher
    return build_daemon(dispatcher=production_dispatcher())
