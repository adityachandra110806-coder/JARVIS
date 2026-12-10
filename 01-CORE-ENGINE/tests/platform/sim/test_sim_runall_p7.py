"""P7: run every simulated scenario once against the real stack; safety scenarios must all pass.
Everything asserted here is SIMULATED evidence (see jarvis_platform/sim)."""
import importlib

import pytest

from jarvis_platform.sim.runner import render_markdown, run_all, summarize
from jarvis_platform.sim.scenarios import REGISTRY

MANDATORY = {"S01", "S02", "S03", "S04", "S05", "S06"}

# AUD-1211-023: these FEATURE scenarios build their fixtures with optional packages
# (jarvis_platform/sim/services.py make_image_bytes / write_test_video). On a host without them
# the scenario itself reports FAIL (nothing is simulated away); the test is skipped with the
# reason. No safety scenario depends on an optional package.
OPTIONAL_DEPS = {"F02": ("PIL",), "F03": ("cv2", "numpy"), "F04": ("PIL",)}


def _missing(sid):
    missing = []
    for name in OPTIONAL_DEPS.get(sid, ()):
        try:
            importlib.import_module(name)
        except ImportError:
            missing.append(name)
    return missing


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
def test_feature_scenario_passes(results, sid):
    missing = _missing(sid)
    if missing:
        pytest.skip(f"scenario {sid} requires optional package(s) {', '.join(missing)} "
                    f"(not installed); it reports {results[sid]['status']} on this host")
    r = results[sid]
    assert r["status"] == "PASS", (r["reason"], r["evidence"])


def test_report_is_tagged_and_lists_gaps(results):
    md = render_markdown(list(results.values()))
    assert md.count("SIMULATED") >= len(results)
    assert "Not simulable" in md and "FIDO2" in md
    s = summarize(list(results.values()))
    # The only tolerated failures are feature scenarios whose optional package is absent.
    unavailable = {sid for sid in OPTIONAL_DEPS if _missing(sid)}
    failed = {r["id"] for r in results.values() if r["status"] != "PASS"}
    assert not (MANDATORY & unavailable)
    assert failed <= unavailable, failed
    assert s["fail"] == len(failed) and s["safety_pass"] == s["safety_total"]
