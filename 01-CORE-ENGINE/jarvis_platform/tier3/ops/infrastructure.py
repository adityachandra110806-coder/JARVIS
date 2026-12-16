"""Infrastructure Agent, Cloud Manager and Health Monitor.

Reads are tier 1. provision / scale / heal are tier 3: the kernel's Tier-3 human approval
(recorded in the audit log with the approving principal) is the review, and it is the only
one. A step can NOT assert its own review: step args are written by the planner, so a
`reviewed_by` (or similar) argument is refused outright rather than trusted or ignored. The
tool body cannot read the kernel's approval record, so it does not pretend to check one.
Only services named in config are ever touched; anything else is refused.

JV-GOV-206 (COUNCIL-fix1215-w3 item 11, option b): service restarts here bypassed the kernel's
RecoveryAuthorizer and BlastRadius. `infra.heal` and `infra.scale` are therefore STRUCTURALLY
REFUSED (nothing is run, whatever the approval) until a recovery dispatch design is ruled; this
matches the F-132 "service mutation disabled" hold and the GOV-2262 `/route` refusal. Every
infrastructure mutation also refuses a name on the kernel's permanent recovery deny list and any
`jarvis` / `jarvis-*` unit (core.recovery_authorization, Decision 46). `infra.health` (read-only
`systemctl is-active` / `docker inspect`) is unchanged.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Sequence

from core.recovery_authorization import RecoveryAuthorizer, RecoveryVerdict
from jarvis_platform.tools.batch2._common import fail, ok, safe, tool

_NAME = re.compile(r"^[A-Za-z0-9_.@-]{1,64}$")
Runner = Callable[[List[str]], Any]  # returns object with .returncode/.stdout
MUTATION_DISABLED = ("service mutation is disabled pending an approved recovery dispatch design "
                     "(JV-GOV-206, F-132): refused, nothing was run")


def _refuse_protected(action: str, name: str) -> None:
    """PermissionError for a name the kernel's permanent recovery deny list (or the `jarvis*`
    self-unit rule) forbids, or a name it cannot parse. Read-only use of the kernel authorizer:
    the FORBIDDEN verdict is decided before any blast-radius accounting."""
    if RecoveryAuthorizer().authorize(name).verdict is RecoveryVerdict.FORBIDDEN:
        raise PermissionError(f"{action} {name!r}: on the permanent recovery deny list (or a "
                              "JARVIS unit): refused")


def _mutation_disabled(action: str) -> None:
    raise PermissionError(f"{action}: {MUTATION_DISABLED}")


def _default_runner(argv: List[str]) -> Any:
    """JV-REL-205 (COUNCIL-fix1215-w3 item 17): through daemon.procs.run, so the child is
    registered to the current task (the halt watcher's kill_all and kill_task reach it) and a
    timeout kills its whole tree. Same text output, 30 s timeout and exit code as before.
    JV-SEC-210: systemctl / docker get the allowlisted env (plus the engine / bus endpoint),
    never the daemon's API key or other tokens."""
    from jarvis_platform.daemon import procs
    from jarvis_platform.tools._common import CHILD_ENV_OPS, child_env
    return procs.run(argv, timeout=30, env=child_env(CHILD_ENV_OPS))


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
        _refuse_protected(action, service)

    def heal(self, service: str) -> Dict[str, Any]:
        """JV-GOV-206: structurally refused (no restart code path exists); config, deny-list
        and `jarvis*` refusals are reported first."""
        self._gate("heal", service)
        _mutation_disabled("infra.heal")
        raise AssertionError("unreachable")              # pragma: no cover

    def scale(self, service: str, replicas: int) -> Dict[str, Any]:
        """JV-GOV-206: structurally refused (no scale code path exists)."""
        self._gate("scale", service)
        if not isinstance(replicas, int) or isinstance(replicas, bool) or not 0 <= replicas <= 20:
            raise ValueError("replicas must be an int 0-20")
        _mutation_disabled("infra.scale")
        raise AssertionError("unreachable")              # pragma: no cover

    def provision(self, name: str, spec: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(name, str) or not _NAME.match(name):
            raise ValueError("bad resource name")
        _refuse_protected("provision", name)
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
    tool("infra.heal", 3, ["infra.write"], _heal, "Restart a configured service: DISABLED, always refused (JV-GOV-206, pending a recovery dispatch design)."),
    tool("infra.scale", 3, ["infra.write"], _scale, "Scale a configured docker service: DISABLED, always refused (JV-GOV-206, pending a recovery dispatch design)."),
    tool("infra.provision", 3, ["infra.write"], _provision, "Provision a cloud resource (tier 3: needs the kernel's human approval)."),
]