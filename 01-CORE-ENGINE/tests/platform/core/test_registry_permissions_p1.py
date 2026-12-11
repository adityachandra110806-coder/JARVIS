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

# --- audit P1 issues 6 and 7 -------------------------------------------------
@pytest.mark.parametrize("res", ["AUDIT:log", " audit:log", "audit:log ", "\taudit:log", "Vault:k",
                                 "JARVIS:self", "GoVeRnAnCe:x", "\uff21udit:log", "audit :log"])
def test_permanent_deny_ignores_case_and_whitespace(res):
    d = check(P(OPERATOR, operator=True), Action.WRITE, res)
    assert not d and ("permanent" in d.reason or "malformed" in d.reason)
    assert not check(P(OPERATOR, operator=True), Action.EXECUTE, res, risk_tier=0)


def test_operator_read_of_permanent_resource_still_allowed():
    assert check(P(OPERATOR, operator=True), Action.READ, "AUDIT:log")
    assert not check(P(OBSERVER), Action.READ, " Audit:log")


def test_explicit_deny_grant_ignores_case():
    role = Role("r", (Grant(Action.WRITE, "memory:*"), Grant(Action.WRITE, "memory:secret", "deny")))
    assert "explicit deny" in check(P(role), Action.WRITE, "MEMORY:Secret").reason
    assert "explicit deny" in check(P(role), Action.WRITE, " memory:secret").reason


@pytest.mark.parametrize("tier", [-1, True, False, 4, "3", 2.0, [1]])
def test_invalid_risk_tier_denied(tier):
    d = check(P(AGENT, attended=True), Action.EXECUTE, "tool:x", risk_tier=tier)
    assert not d and "risk tier" in d.reason
    assert not check(P(OBSERVER), Action.READ, "memory:x", risk_tier=tier)


@pytest.mark.parametrize("res", [None, 5, "", "   ", ["audit:log"], b"audit:log"])
def test_malformed_resource_denied(res):
    d = check(P(OPERATOR, operator=True), Action.READ, res)
    assert not d and "malformed" in d.reason


def test_required_scopes_given_as_one_string():
    role = Role("r", (Grant(Action.WRITE, "memory:*"),))
    assert "missing scopes: ['admin']" in check(P(role), Action.WRITE, "memory:a", required_scopes="admin").reason
    assert check(P(role, scopes=frozenset({"admin"})), Action.WRITE, "memory:a", required_scopes="admin")