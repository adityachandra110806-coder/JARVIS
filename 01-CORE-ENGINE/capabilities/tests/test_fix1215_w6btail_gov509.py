"""JV-GOV-509 (COUNCIL-fix1215-w6b item 26, FIX after ARCH-2261).

Both harnesses raise autonomy as a stand-in operator. They must require the factory-issued
throwaway-runtime marker before that raise, refuse an ordinary runtime before any autonomy
change, keep the R1 refusal, and still work with the approved disposable runtime.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from capabilities import demo_harness
from capabilities import memory_documents_integration_harness as mdh
from capabilities.demo_harness import HarnessRefusedInR1, run_project
from core.bootstrap import Runtime
from tests._demo_runtime import build_throwaway_runtime

# Looked up lazily so that the fail-before run (fix reverse-applied) fails per test.
class _L:
    def __getattr__(self, name):
        return getattr(demo_harness, name)


L = _L()

STEPS = [{
    "action": "list_dir", "risk_tier": 1, "description": "must not run",
    "side_effect_free": True, "args": {"path": "."},
}]


class _SpyDial:
    def __init__(self):
        self.calls = []

    def set_level(self, *a, **k):
        self.calls.append((a, k))


def _ordinary_runtime(tmp_path):
    """A real Runtime object that the throwaway factory never issued."""
    rt = Runtime.__new__(Runtime)
    rt.home = str(tmp_path)
    rt.app = rt.workspace = rt.data = str(tmp_path)
    rt.autonomy = _SpyDial()
    rt.audit = object()
    rt.state_client = None
    rt.state = None
    rt.preflight = lambda: {"go": False, "blockers": []}
    return rt


@pytest.fixture
def no_dispatch(monkeypatch):
    calls = []
    monkeypatch.setattr(demo_harness, "_demo_dispatcher", lambda rt: calls.append("dispatcher"))
    monkeypatch.setattr(demo_harness, "MissionRunner", lambda *a, **k: calls.append("runner"))
    monkeypatch.setattr(mdh, "LocalDispatcher", lambda *a, **k: calls.append("dispatcher"))
    monkeypatch.setattr(mdh, "MissionRunner", lambda *a, **k: calls.append("runner"))
    return calls


def test_gov509_demo_harness_refuses_an_ordinary_runtime_before_autonomy(tmp_path, no_dispatch):
    rt = _ordinary_runtime(tmp_path)
    with pytest.raises(L.HarnessRefusedOrdinaryRuntime) as info:
        run_project(rt, STEPS)
    assert info.value.code == L.THROWAWAY_RUNTIME_REQUIRED
    assert rt.autonomy.calls == []
    assert no_dispatch == []


def test_gov509_demo_harness_refuses_a_non_runtime_object(no_dispatch):
    rt = SimpleNamespace(autonomy=_SpyDial(), audit=object(), state_client=None, state=None)
    with pytest.raises(L.HarnessRefusedOrdinaryRuntime):
        run_project(rt, STEPS)
    assert rt.autonomy.calls == []
    assert no_dispatch == []


def test_gov509_integration_harness_refuses_an_ordinary_runtime_before_autonomy(
        tmp_path, no_dispatch):
    made = []

    def factory(root):
        made.append(_ordinary_runtime(tmp_path))
        return made[0]

    with pytest.raises(L.HarnessRefusedOrdinaryRuntime):
        mdh.run_development_integration_harness(str(tmp_path / "r"), factory)
    assert made and made[0].autonomy.calls == []
    assert no_dispatch == []


def test_gov509_r1_refusal_is_preserved_ahead_of_the_marker(monkeypatch, tmp_path, no_dispatch):
    from core import state_client
    monkeypatch.setattr(state_client, "r1_required", lambda *a, **k: True)
    rt = _ordinary_runtime(tmp_path)
    with pytest.raises(HarnessRefusedInR1):
        run_project(rt, STEPS)
    with pytest.raises(HarnessRefusedInR1):
        mdh.run_development_integration_harness(str(tmp_path / "r"), lambda root: rt)
    with pytest.raises(HarnessRefusedInR1):
        L.issue_throwaway_marker(rt, str(tmp_path))
    assert rt.autonomy.calls == []
    assert no_dispatch == []


def test_gov509_marker_is_refused_for_a_runtime_outside_the_root(tmp_path):
    rt = _ordinary_runtime(tmp_path / "elsewhere")
    with pytest.raises(L.HarnessRefusedOrdinaryRuntime, match="outside the throwaway root"):
        L.issue_throwaway_marker(rt, str(tmp_path / "root"))
    with pytest.raises(L.HarnessRefusedOrdinaryRuntime):
        L.require_throwaway_runtime(rt, "probe")


def test_gov509_factory_runtime_carries_the_marker_and_runs(tmp_path):
    rt = build_throwaway_runtime(str(tmp_path / "rt"))
    try:
        L.require_throwaway_runtime(rt, "probe")
        report = run_project(rt, [{
            "action": "list_dir", "risk_tier": 1, "description": "list workspace",
            "side_effect_free": True, "args": {"path": "."},
        }])
        assert report is not None
    finally:
        rt.audit.close()
