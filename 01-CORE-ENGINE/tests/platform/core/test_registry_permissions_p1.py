import pytest
from jarvis_platform.registry import Registry, RegistryEntry, RegistryError
from jarvis_platform.permissions import Action, Principal, Role, Grant, check, OBSERVER, OPERATOR, AGENT


def test_tier_floor_from_kernel():
    r = Registry()
    with pytest.raises(RegistryError):
        r.register(RegistryEntry("run_python", "tool", "1", 1))
    r.register(RegistryEntry("run_python", "tool", "1", 3, ("code",), ("exec",)))
    r.register(RegistryEntry("my_tool", "tool", "1", 0))
    r.register(RegistryEntry("planner", "agent", "1", 2))
    with pytest.raises(RegistryError):
        r.register(RegistryEntry("my_tool", "tool", "2", 0))
    with pytest.raises(RegistryError):
        RegistryEntry("x", "tool", "1", 4)
    with pytest.raises(RegistryError):
        RegistryEntry("x", "tool", "1", None)


def test_snapshot_frozen():
    r = Registry(); r.register(RegistryEntry("a", "tool", "1", 1, ("c",)))
    s = r.snapshot(); r.register(RegistryEntry("b", "tool", "1", 1))
    assert len(s) == 1 and s.tier("a") == 1 and s.by_capability("c")[0].name == "a"
    with pytest.raises(TypeError):
        s.entries[("tool", "z")] = None
    with pytest.raises(Exception):
        s.get("tool", "a").risk_tier = 0


def P(*roles, **kw): return Principal("p1", tuple(roles), **kw)


def test_default_deny():
    d = check(P(), Action.READ, "memory:x")
    assert not d and "default deny" in d.reason
    assert not check(P(OBSERVER), Action.WRITE, "memory:x")
    assert check(P(OBSERVER), Action.READ, "memory:x")


def test_explicit_deny_and_scopes():
    role = Role("r", (Grant(Action.WRITE, "memory:*"), Grant(Action.WRITE, "memory:secret", "deny")))
    assert check(P(role), Action.WRITE, "memory:a")
    assert "explicit deny" in check(P(role), Action.WRITE, "memory:secret").reason
    assert "missing scopes" in check(P(role), Action.WRITE, "memory:a", required_scopes=["s"]).reason
    assert check(P(role, scopes=frozenset({"s"})), Action.WRITE, "memory:a", required_scopes=["s"])


def test_tier3_and_undeclared_and_permanent():
    assert not check(P(AGENT), Action.EXECUTE, "tool:x")  # undeclared tier
    assert check(P(AGENT), Action.EXECUTE, "tool:x", risk_tier=2)
    assert "tier 3" in check(P(AGENT), Action.EXECUTE, "tool:x", risk_tier=3).reason
    assert check(P(AGENT, attended=True), Action.EXECUTE, "tool:x", risk_tier=3)
    assert "permanent" in check(P(OPERATOR, operator=True), Action.WRITE, "audit:log").reason
    assert not check(P(OPERATOR), Action.ADMIN, "tool:x")
    assert not check("nope", Action.READ, "x")