"""Infrastructure Agent, Cloud Manager and Health Monitor.

Reads are tier 1. provision / scale / heal are tier 3: the kernel's Tier-3 human approval
(recorded in the audit log with the approving principal) is the review, and it is the only
one. A step can NOT assert its own review: step args are written by the planner, so a
`reviewed_by` (or similar) argument is refused outright rather than trusted or ignored. The
tool body cannot read the kernel's approval record, so it does not pretend to check one.
Only services named in config are ever touched; anything else is refused.
"""
from __future__ import annotations

import re
import subprocess
from typing import Any, Callable, Dict, List, Optional, Sequence

from jarvis_platform.tools.batch2._common import fail, ok, safe, tool

_NAME = re.compile(r"^[A-Za-z0-9_.@-]{1,64}$")
Runner = Callable[[List[str]], Any]  # returns object with .returncode/.stdout


def _default_runner(argv: List[str]) -> Any:
    # JV-SEC-210: systemctl / docker get the allowlisted env (plus the engine / bus endpoint),
    # never the daemon's API key or other tokens
    from jarvis_platform.tools._common import CHILD_ENV_OPS, child_env
    return subprocess.run(argv, capture_output=True, text=True, timeout=30, shell=False,
                          env=child_env(CHILD_ENV_OPS))


class HealthMonitor:
    def __init__(self, systemd: Sequence[str] = (), docker: Sequence[str] = (),
                 runner: Optional[Runner] = None, platform_health: Optional[Callable[[], Dict[str, Any]]] = None):
        for n in list(systemd) + list(docker):
            if not _NAME.match(n):
                raise ValueError(f"bad service name {n!r}")
        self.systemd, self.docker = tuple(systemd), tuple(docker)
        self.run = runner or _default_runner
        self.platform_health = platform_health

    def _probe(self, argv: List[str]) -> Dict[str, Any]:
        try:
            p = self.run(argv)
            out = (getattr(p, "stdout", "") or "").strip()[:200]
            return {"ok": getattr(p, "returncode", 1) == 0, "detail": out}
        except FileNotFoundError:
            return {"ok": False, "detail": "tool not installed"}
        except Exception as exc:
            return {"ok": False, "detail": type(exc).__name__}

    def check(self) -> Dict[str, Any]:
        services: Dict[str, Any] = {}
        for s in self.systemd:
            r = self._probe(["systemctl", "is-active", s])
            r["ok"] = r["ok"] and r["detail"] == "active"
            services[f"systemd:{s}"] = r
        for d in self.docker:
            r = self._probe(["docker", "inspect", "-f", "{{.State.Status}}", d])
            r["ok"] = r["ok"] and r["detail"] == "running"
            services[f"docker:{d}"] = r
        infra: Dict[str, Any] = {}
        if self.platform_health is not None:
            try:
                infra = {k: {"status": getattr(v, "status", str(v)), "ok": bool(getattr(v, "ok", False))}
                         for k, v in self.platform_health().items()}
            except Exception as exc:
                infra = {"error": type(exc).__name__}
        unhealthy = [k for k, v in services.items() if not v["ok"]]
        return {"services": services, "infra": infra, "unhealthy": unhealthy,
                "healthy": not unhealthy}


class InfrastructureAgent:
    """Cloud Manager: provision/scale/heal (tier 3 tools), config-named services only."""

    def __init__(self, monitor: HealthMonitor, runner: Optional[Runner] = None,
                 provisioner: Optional[Callable[[str, Dict[str, Any]], Any]] = None) -> None:
        self.monitor = monitor
        self.run = runner or monitor.run
        self.provisioner = provisioner
        self.managed = set(monitor.systemd) | set(monitor.docker)
        self.audit: List[Dict[str, Any]] = []

    def _gate(self, action: str, service: str) -> None:
        if service not in self.managed:
            raise PermissionError(f"service {service!r} is not named in config: refused")

    def heal(self, service: str) -> Dict[str, Any]:
        self._gate("heal", service)
        if service in self.monitor.systemd:
            argv = ["systemctl", "restart", service]
        else:
            argv = ["docker", "restart", service]
        p = self.run(argv)
        res = {"action": "heal", "service": service, "ok": getattr(p, "returncode", 1) == 0}
        self.audit.append(res)
        return res

    def scale(self, service: str, replicas: int) -> Dict[str, Any]:
        self._gate("scale", service)
        if not isinstance(replicas, int) or isinstance(replicas, bool) or not 0 <= replicas <= 20:
            raise ValueError("replicas must be an int 0-20")
        if service not in self.monitor.docker:
            raise PermissionError("scale supports docker services only")
        p = self.run(["docker", "service", "scale", f"{service}={replicas}"])
        res = {"action": "scale", "service": service, "replicas": replicas,
               "ok": getattr(p, "returncode", 1) == 0}
        self.audit.append(res)
        return res

    def provision(self, name: str, spec: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(name, str) or not _NAME.match(name):
            raise ValueError("bad resource name")
        if self.provisioner is None:
            raise RuntimeError("no cloud provisioner configured: nothing provisioned")
        out = self.provisioner(name, dict(spec))
        res = {"action": "provision", "name": name, "result": str(out)[:200]}
        self.audit.append(res)
        return res


_A: Optional[InfrastructureAgent] = None


def configure(agent: Optional[InfrastructureAgent]) -> None:
    global _A
    _A = agent


def _a() -> InfrastructureAgent:
    if _A is None:
        raise RuntimeError("infrastructure agent not configured")
    return _A


@safe
def _health(p: dict) -> dict:
    return ok(**_a().monitor.check())


# Argument names a planner might use to claim that a human already reviewed the step.
_SELF_REVIEW_KEYS = frozenset({"reviewed_by", "reviewer", "approved_by", "approver", "approved",
                               "reviewed", "approval"})


def _no_self_review(p: dict) -> None:
    claimed = sorted(k for k in p if isinstance(k, str) and k.lower() in _SELF_REVIEW_KEYS)
    if claimed:
        raise PermissionError(
            f"step args may not assert their own review ({', '.join(claimed)}): refused. "
            "Review is the kernel's Tier-3 approval, not a step argument")


@safe
def _heal(p: dict) -> dict:
    _no_self_review(p)
    return ok(**_a().heal(str(p.get("service", ""))))


@safe
def _scale(p: dict) -> dict:
    _no_self_review(p)
    return ok(**_a().scale(str(p.get("service", "")), p.get("replicas")))


@safe
def _provision(p: dict) -> dict:
    _no_self_review(p)
    return ok(**_a().provision(p.get("name"), p.get("spec") or {}))


TOOLS = [
    tool("infra.health", 1, ["infra.read"], _health, "Health of configured services and platform deps."),
    tool("infra.heal", 3, ["infra.write"], _heal, "Restart a configured service (tier 3: needs the kernel's human approval)."),
    tool("infra.scale", 3, ["infra.write"], _scale, "Scale a configured docker service (tier 3: needs the kernel's human approval)."),
    tool("infra.provision", 3, ["infra.write"], _provision, "Provision a cloud resource (tier 3: needs the kernel's human approval)."),
]