"""ToolDispatcher enforces a tool's required_scopes (audit P1 issue 5), fail closed."""
import pytest

from jarvis_platform.permissions import Principal
from jarvis_platform.registry import RegistryError
from jarvis_platform.tools import dispatcher as disp_mod
from jarvis_platform.tools.dispatcher import ToolDispatcher, ToolRefused


def spec(action="p1_tool", scopes=("needs.admin",), tier=0):
    return {"action": action, "tier": tier, "scopes": list(scopes),
            "run": lambda args: {"ran": True}, "description": "t"}


def test_scoped_tool_refused_without_principal():
    d = ToolDispatcher([spec()])
    with pytest.raises(ToolRefused, match="needs.admin"):
        d({"action": "p1_tool"})


def test_scoped_tool_refused_when_principal_lacks_scope():
    d = ToolDispatcher([spec(scopes=("a", "b"))], principal=Principal("p", scopes=frozenset({"a"})))
    with pytest.raises(ToolRefused, match="'b'"):
        d({"action": "p1_tool"})


def test_scoped_tool_runs_when_principal_holds_all_scopes():
    d = ToolDispatcher([spec(scopes=("a", "b"))], principal=Principal("p", scopes=frozenset({"a", "b", "c"})))
    assert d({"action": "p1_tool"}) == {"ran": True}


def test_unscoped_tool_runs_without_principal():
    d = ToolDispatcher([spec(scopes=())])
    assert d({"action": "p1_tool"}) == {"ran": True}


def test_step_cannot_assert_its_own_principal_or_scopes():
    """The step is planner-controlled: nothing in it can grant scopes."""
    d = ToolDispatcher([spec()])
    step = {"action": "p1_tool", "principal": Principal("evil", scopes=frozenset({"needs.admin"})),
            "scopes": ["needs.admin"], "args": {"scopes": ["needs.admin"]}}
    with pytest.raises(ToolRefused):
        d(step)


def test_non_principal_object_is_refused():
    class Fake:
        scopes = frozenset({"needs.admin"})
    with pytest.raises(RegistryError):
        ToolDispatcher([spec()], principal=Fake())


@pytest.mark.parametrize("bad", ["proc.spawn", [""], [1], None, {"a": 1}])
def test_malformed_scopes_spec_rejected(bad):
    s = spec()
    s["scopes"] = bad
    with pytest.raises(RegistryError):
        ToolDispatcher([s])


def test_daemon_principal_is_an_explicit_list_covering_todays_tools():
    from jarvis_platform.tier3.build.tools import TOOLS as BUILD_TOOLS
    from jarvis_platform.tier3.ops import ops_specs
    declared = {s for t in disp_mod.discover_tools() + ops_specs() + list(BUILD_TOOLS) for s in t["scopes"]}
    p = disp_mod.daemon_principal()
    assert isinstance(p, Principal) and isinstance(disp_mod.DAEMON_SCOPES, frozenset)
    assert p.scopes == disp_mod.DAEMON_SCOPES
    assert declared == set(disp_mod.DAEMON_SCOPES)
    # a NEW scope is not held: the tool is refused until the scope is added on purpose
    d = ToolDispatcher([spec(scopes=("brand.new.scope",))], principal=p)
    with pytest.raises(ToolRefused, match="brand.new.scope"):
        d({"action": "p1_tool"})


def test_production_dispatchers_hold_the_daemon_principal():
    from jarvis_platform.__main__ import production_dispatcher
    from jarvis_platform.tier3.build.tools import build_dispatcher
    from jarvis_platform.tools import memory_recall
    for d in (production_dispatcher(), build_dispatcher()):
        assert d.principal == disp_mod.daemon_principal()
    memory_recall.configure(store_factory=lambda: type("S", (), {"search": lambda self, *a: []})())
    try:
        out = production_dispatcher()({"action": "memory_recall", "risk_tier": 0,
                                       "args": {"namespace": "n", "query": "q"}})
    finally:
        memory_recall.configure(None)
    assert out == {"ok": True, "items": []}
