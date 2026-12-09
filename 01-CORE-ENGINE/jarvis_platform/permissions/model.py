"""Permission model: default deny, explicit deny wins, tier 3 never unattended."""
from __future__ import annotations

import fnmatch
from dataclasses import dataclass, field
from enum import Enum
from typing import FrozenSet, Iterable, Optional, Tuple


class Action(str, Enum):
    READ = "read"
    WRITE = "write"
    EXECUTE = "execute"
    DELETE = "delete"
    APPROVE = "approve"
    ADMIN = "admin"


# resources are "kind:name" strings, grants may use fnmatch wildcards ("tool:*").
PERMANENT_DENY_PREFIXES = ("audit:", "auth:", "database:", "vault:", "jarvis:", "governance:")


@dataclass(frozen=True)
class Grant:
    action: Action
    resource: str  # pattern
    effect: str = "allow"  # allow | deny
    scope: Optional[str] = None  # grant applies only if principal holds this scope

    def matches(self, action: Action, resource: str) -> bool:
        return self.action == action and fnmatch.fnmatchcase(resource, self.resource)


@dataclass(frozen=True)
class Role:
    name: str
    grants: Tuple[Grant, ...] = ()


@dataclass(frozen=True)
class Principal:
    id: str
    roles: Tuple[Role, ...] = ()
    scopes: FrozenSet[str] = frozenset()
    operator: bool = False
    attended: bool = False


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str

    def __bool__(self) -> bool:
        return self.allowed


def deny(reason: str) -> Decision:
    return Decision(False, reason)


def check(principal: Principal, action: Action, resource: str,
          risk_tier: Optional[int] = None, required_scopes: Iterable[str] = ()) -> Decision:
    """Allow/deny with a reason. Anything not affirmatively granted is denied."""
    if not isinstance(principal, Principal) or not isinstance(action, Action) or not resource:
        return deny("malformed request")
    if resource.startswith(PERMANENT_DENY_PREFIXES) and not (principal.operator and action == Action.READ):
        return deny(f"permanent deny list: {resource}")
    missing = [s for s in required_scopes if s not in principal.scopes]
    if missing:
        return deny(f"missing scopes: {sorted(missing)}")
    allow_hit = None
    for role in principal.roles:
        for g in role.grants:
            if not g.matches(action, resource):
                continue
            if g.scope is not None and g.scope not in principal.scopes:
                continue
            if g.effect == "deny":
                return deny(f"explicit deny by role {role.name}")
            allow_hit = allow_hit or role.name
    if allow_hit is None:
        return deny("default deny: no matching grant")
    if action == Action.EXECUTE:
        if risk_tier is None:
            return deny("undeclared risk tier is not tier 0")
        if risk_tier >= 3 and not principal.attended:
            return deny("tier 3 never runs unattended")
    if action == Action.ADMIN and not principal.operator:
        return deny("admin requires operator")
    return Decision(True, f"allowed by role {allow_hit}")


OBSERVER = Role("observer", (Grant(Action.READ, "*"),))
OPERATOR = Role("operator", (Grant(Action.READ, "*"), Grant(Action.WRITE, "*"),
                             Grant(Action.EXECUTE, "*"), Grant(Action.APPROVE, "*"),
                             Grant(Action.ADMIN, "*")))
AGENT = Role("agent", (Grant(Action.READ, "*"), Grant(Action.WRITE, "memory:*"),
                       Grant(Action.EXECUTE, "tool:*")))