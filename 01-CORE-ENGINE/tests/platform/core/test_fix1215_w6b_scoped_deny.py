"""fix1215 W6b item 41 (COUNCIL-fix1215-w6b-RULING), JV-GOV-1062: a matching explicit deny applies
whether or not the principal holds the deny grant's scope. Scope filtering is for allows only."""
from jarvis_platform.permissions.model import Action, Grant, Principal, Role, check


def test_scoped_deny_overrides_a_valid_allow_for_a_principal_without_that_scope():
    role = Role("worker", (Grant(Action.EXECUTE, "tool:*"),
                           Grant(Action.EXECUTE, "tool:deploy_ssh", effect="deny", scope="prod")))
    unscoped = Principal("p1", roles=(role,))
    d = check(unscoped, Action.EXECUTE, "tool:deploy_ssh", risk_tier=1)
    assert not d and d.reason == "explicit deny by role worker"      # was: allowed by role worker
    # the allow still works for everything the deny does not match
    assert check(unscoped, Action.EXECUTE, "tool:code_run", risk_tier=1)
    # and the deny also holds for a principal that does have the scope (unchanged)
    scoped = Principal("p2", roles=(role,), scopes=frozenset({"prod"}))
    assert not check(scoped, Action.EXECUTE, "tool:deploy_ssh", risk_tier=1)


def test_deny_in_a_second_role_is_not_skipped_either():
    allow = Role("allow", (Grant(Action.WRITE, "memory:*"),))
    deny = Role("deny", (Grant(Action.WRITE, "memory:secret", effect="deny", scope="tenant-b"),))
    p = Principal("p", roles=(allow, deny), scopes=frozenset({"tenant-a"}))
    d = check(p, Action.WRITE, "MEMORY:Secret")
    assert not d and "explicit deny by role deny" in d.reason
    assert check(p, Action.WRITE, "memory:notes")


def test_scoped_allow_needs_the_scope_with_and_without_membership():
    role = Role("scoped", (Grant(Action.READ, "report:*", scope="reports"),))
    without = Principal("a", roles=(role,))
    with_scope = Principal("b", roles=(role,), scopes=frozenset({"reports"}))
    d = check(without, Action.READ, "report:q3")
    assert not d and d.reason == "default deny: no matching grant"
    assert check(with_scope, Action.READ, "report:q3").reason == "allowed by role scoped"
