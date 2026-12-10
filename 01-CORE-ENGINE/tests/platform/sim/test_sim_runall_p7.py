"""P7: run every simulated scenario once against the real stack; safety scenarios must all pass.
Everything asserted here is SIMULATED evidence (see jarvis_platform/sim)."""
import pytest

from jarvis_platform.sim.runner import render_markdown, run_all, summarize
from jarvis_platform.sim.scenarios import REGISTRY

MANDATORY = {"S01", "S02", "S03", "S04", "S05", "S06"}
# Feature scenarios that run a contained `python -m pytest` (terminal_admin, app_test, the build
# pipeline). They cannot pass on a host where pytest is not importable by `python -I`
# (tests/platform/conftest.py, AUD-1211-036): there they are skipped, never counted as passed.
NEEDS_ISOLATED_PYTEST = {"F17", "F19", "F25"}


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    return {r["id"]: r for r in run_all(work_dir=str(tmp_path_factory.mktemp("sim-tmp")))}


def test_registry_complete():
    ids = {s["id"] for s in REGISTRY}
    assert len(ids) == len(REGISTRY) >= 25
    assert MANDATORY <= ids
    assert sum(1 for s in REGISTRY if s["category"] == "feature") >= 16


@pytest.mark.parametrize("sid", sorted(s["id"] for s in REGISTRY if s["category"] == "safety"))
def test_safety_scenario_passes(results, sid):
    r = results[sid]
    assert r["status"] == "PASS", (r["reason"], r["evidence"])
    assert r["tag"] == "SIMULATED"


@pytest.mark.parametrize("sid", sorted(s["id"] for s in REGISTRY if s["category"] == "feature"))
def test_feature_scenario_passes(results, sid, isolated_pytest_ok):
    r = results[sid]
    if sid in NEEDS_ISOLATED_PYTEST and not isolated_pytest_ok and r["status"] != "PASS":
        pytest.skip("scenario needs a contained `python -m pytest`; pytest is not importable by "
                    "`python -I` on this host")
    assert r["status"] == "PASS", (r["reason"], r["evidence"])


def test_report_is_tagged_and_lists_gaps(results, isolated_pytest_ok):
    md = render_markdown(list(results.values()))
    assert md.count("SIMULATED") >= len(results)
    assert "Not simulable" in md and "FIDO2" in md
    s = summarize(list(results.values()))
    excused = set() if isolated_pytest_ok else NEEDS_ISOLATED_PYTEST
    failed = sorted(r["id"] for r in results.values() if r["status"] != "PASS" and r["id"] not in excused)
    assert failed == [] and s["safety_pass"] == s["safety_total"]
    assert s["fail"] <= len(excused)
