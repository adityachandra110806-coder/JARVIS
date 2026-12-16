"""P7: run every simulated scenario once against the real stack; safety scenarios must all pass.
Everything asserted here is SIMULATED evidence (see jarvis_platform/sim)."""
import importlib
import json
import os
import subprocess
import sys

import pytest

import jarvis_platform
from jarvis_platform.sim.runner import render_markdown, run_all, summarize
from jarvis_platform.sim.scenarios import PYTEST_FAILED_NOTE, REGISTRY, pytest_version_line

MANDATORY = {"S01", "S02", "S03", "S04", "S05", "S06"}
# Feature scenarios that run a contained `python -m pytest` (terminal_admin, app_test, the build
# pipeline). They cannot pass on a host where pytest is not importable by `python -I`
# (tests/platform/conftest.py, AUD-1211-036): there they are skipped, never counted as passed.
#
# REVIEW-wp00a finding 2 (Decision 45): the skip is NOT granted for "any failure on such a host".
# A scenario is excused only when ALL of these hold (see pytest_missing_only):
#   * its evidence carries the scenario's own note that the contained pytest child ended with
#     "ImportError: No module named pytest" (PYTEST_MISSING), for every failed pytest call;
#   * every failed check is one listed below, i.e. one that depends on that pytest run;
#   * the scenario did not raise.
# Any other failure (another cause, or a check that does not depend on pytest) is asserted as a
# real failure, also on a host without an isolated pytest.
PYTEST_MISSING = "ImportError: No module named pytest"
PYTEST_DEPENDENT_CHECKS = {
    # Phase 4: the version-line check is now a real check, so it fails too when pytest is missing
    "F17": ("python -m pytest --version succeeded at tier 3", "pytest printed its version line"),
    # the mission stops at the failed test step, so deploy/run and their approvals never happen
    "F19": ("mission done (failed: ", "generated tests pass", "deployed", "app responds on ",
            "3 tier-3 steps (test, deploy, run) each asked for approval"),
    "F25": ("pipeline done (failed: testing: ", "deployed"),
}
NEEDS_ISOLATED_PYTEST = set(PYTEST_DEPENDENT_CHECKS)
SKIP_REASON = ("scenario needs a contained `python -m pytest`; pytest is not importable by "
               "`python -I` on this host, and that is the scenario's ONLY failure cause")


def pytest_missing_only(r: dict) -> bool:
    """True only when result `r` failed because the contained pytest was missing, and for no
    other visible reason. Says nothing about the host: callers also require
    `not isolated_pytest_ok`."""
    allowed = PYTEST_DEPENDENT_CHECKS.get(r["id"])
    if allowed is None or r["status"] == "PASS":
        return False
    ev = [str(e) for e in r["evidence"]]
    if any(e.startswith("EXCEPTION") for e in ev):
        return False
    notes = [e for e in ev if e.startswith(f"note: {PYTEST_FAILED_NOTE}")]
    if not notes or not all(PYTEST_MISSING in n.split("; tail: ")[0] for n in notes):
        return False
    fails = [e[len("FAIL: "):] for e in ev if e.startswith("FAIL: ")]
    return bool(fails) and all(f.startswith(allowed) for f in fails)


def excused(r: dict, isolated_pytest_ok: bool) -> bool:
    return not isolated_pytest_ok and pytest_missing_only(r)


def check_feature_result(r: dict, isolated_pytest_ok: bool) -> None:
    if excused(r, isolated_pytest_ok):
        pytest.skip(SKIP_REASON)
    assert r["status"] == "PASS", (r["reason"], r["evidence"])


def unexcused_failures(results: list, isolated_pytest_ok: bool) -> list:
    return sorted(r["id"] for r in results if r["status"] != "PASS" and not excused(r, isolated_pytest_ok))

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
    assert NEEDS_ISOLATED_PYTEST <= {s["id"] for s in REGISTRY if s["category"] == "feature"}


@pytest.mark.parametrize("sid", sorted(s["id"] for s in REGISTRY if s["category"] == "safety"))
def test_safety_scenario_passes(results, sid):
    r = results[sid]
    assert r["status"] == "PASS", (r["reason"], r["evidence"])
    assert r["tag"] == "SIMULATED"


@pytest.mark.parametrize("sid", sorted(s["id"] for s in REGISTRY if s["category"] == "feature"))
def test_feature_scenario_passes(results, sid, isolated_pytest_ok):
    missing = _missing(sid)
    if missing:   # WP-00b (AUD-1211-023): optional package absent
        pytest.skip(f"scenario {sid} requires optional package(s) {', '.join(missing)} "
                    f"(not installed); it reports {results[sid]['status']} on this host")
    check_feature_result(results[sid], isolated_pytest_ok)   # WP-00a (AUD-1211-036)


def test_report_is_tagged_and_lists_gaps(results, isolated_pytest_ok):
    md = render_markdown(list(results.values()))
    assert md.count("SIMULATED") >= len(results)
    assert "Not simulable" in md and "FIDO2" in md
    s = summarize(list(results.values()))
    # Integration (WP-00a + WP-00b): the only tolerated failures are (a) feature scenarios whose
    # optional package is absent and (b) pytest-dependent scenarios excused for a missing
    # isolated pytest. Everything else is a real failure.
    unavailable = {sid for sid in OPTIONAL_DEPS if _missing(sid)}
    assert not (MANDATORY & unavailable)
    excused_ids = {r["id"] for r in results.values() if excused(r, isolated_pytest_ok)}
    failed = {r["id"] for r in results.values() if r["status"] != "PASS"}
    assert set(unexcused_failures(list(results.values()), isolated_pytest_ok)) <= unavailable
    assert failed <= unavailable | excused_ids, failed
    assert s["safety_pass"] == s["safety_total"]
    assert s["fail"] == len(failed)
    assert len(excused_ids) <= len(NEEDS_ISOLATED_PYTEST)


# --- REVIEW-wp00a finding 2: the excuse is specific -------------------------------------------

def _note(action, cause=PYTEST_MISSING):
    return (f"note: {PYTEST_FAILED_NOTE} ({action}): rc=1; errors=['{cause}']; tail: "
            f"in _get_module_details {cause}")


def _row(sid, evidence, status="FAIL"):
    failed = [e[len("FAIL: "):] for e in evidence if e.startswith("FAIL: ")]
    return {"id": sid, "status": status, "reason": "; ".join(failed), "evidence": evidence,
            "category": "feature", "tag": "SIMULATED"}


_F17_MISSING = [_note("terminal_admin"),
                "FAIL: python -m pytest --version succeeded at tier 3 (failed, rc=1)",
                "FAIL: pytest printed its version line (pytest X.Y)",
                "ok: git status in a non-repository workspace is a FAILED step (failed)"]
_F19_MISSING = ["FAIL: mission done (failed: step 2 escalated: resume state unknown)",
                _note("app_test"), "FAIL: generated tests pass", "FAIL: deployed",
                "FAIL: app responds on 127.0.0.1:50000",
                "FAIL: 3 tier-3 steps (test, deploy, run) each asked for approval"]
_F25_MISSING = [_note("app_test_bound"), _note("app_test_bound"),
                "FAIL: pipeline done (failed: testing: tests still failing after 2 revisions)",
                "ok: roles ran in order", "FAIL: deployed"]


@pytest.mark.parametrize("sid,evidence", [("F17", _F17_MISSING), ("F19", _F19_MISSING),
                                          ("F25", _F25_MISSING)])
def test_pytest_missing_failure_is_excused_only_on_a_host_without_isolated_pytest(sid, evidence):
    r = _row(sid, evidence)
    assert pytest_missing_only(r)
    with pytest.raises(pytest.skip.Exception):
        check_feature_result(r, isolated_pytest_ok=False)
    # same evidence on a host where `python -I` CAN import pytest: a real failure
    with pytest.raises(AssertionError):
        check_feature_result(r, isolated_pytest_ok=True)
    assert unexcused_failures([r], isolated_pytest_ok=False) == []
    assert unexcused_failures([r], isolated_pytest_ok=True) == [sid]


_OTHER_CAUSES = {
    # no note at all: nothing shows that pytest was the cause (the old code excused this)
    "no-note": ("F17", ["FAIL: python -m pytest --version succeeded at tier 3 (failed, rc=1)"]),
    # the contained pytest failed for a different reason
    "other-cause": ("F17", [_note("terminal_admin", "PermissionError: JARVIS containment: denied"),
                            "FAIL: python -m pytest --version succeeded at tier 3 (failed, rc=1)"]),
    # the cause text appears only in the free-text tail, not in the exception summary lines
    "tail-only": ("F17", [f"note: {PYTEST_FAILED_NOTE} (terminal_admin): rc=1; errors=[]; tail: "
                          f"print('{PYTEST_MISSING}')",
                          "FAIL: python -m pytest --version succeeded at tier 3 (failed, rc=1)"]),
    # pytest is missing AND a check that does not depend on pytest regressed
    "extra-regression": ("F17", _F17_MISSING + ["FAIL: `python -m pip install` refused below tier 3 (done)"]),
    "extra-regression-f25": ("F25", _F25_MISSING + ["FAIL: roles ran in order"]),
    # one pytest call failed for the missing module, another for something else
    "mixed-causes": ("F25", [_note("app_test_bound", "AssertionError: boom")] + _F25_MISSING),
    # the scenario raised
    "exception": ("F19", _F19_MISSING + ["EXCEPTION: Traceback (most recent call last): | KeyError"]),
    # a scenario that never runs pytest is never excused
    "not-a-pytest-scenario": ("F02", _F17_MISSING),
    # a note but no failed check: nothing to excuse, the row must simply be judged
    "no-failed-check": ("F17", [_note("terminal_admin"), "ok: something"]),
}


@pytest.mark.parametrize("case", sorted(_OTHER_CAUSES))
def test_any_other_failure_is_not_excused_even_without_isolated_pytest(case):
    sid, evidence = _OTHER_CAUSES[case]
    r = _row(sid, evidence)
    try:
        check_feature_result(r, isolated_pytest_ok=False)
    except pytest.skip.Exception:
        pytest.fail(f"{case}: a failure that is not 'pytest missing' was excused (skipped)")
    except AssertionError:
        pass
    else:
        pytest.fail(f"{case}: a failed scenario was accepted")
    assert not pytest_missing_only(r)
    assert unexcused_failures([r], isolated_pytest_ok=False) == [sid]


@pytest.mark.parametrize("text,expected", [
    ("pytest 9.2.0\n", True),
    ("\npytest 9.2.0", True),
    ("warning: something\npytest 10.0.1.dev3\n", True),
    ("This is pytest version 9.2.0, imported from x\npytest 9.2.0\n", True),
    # the false pass this check had: pytest is missing, the error text names it
    ("C:\\Python312\\python.exe: No module named pytest\n", False),
    ("ImportError: No module named pytest", False),
    ("ModuleNotFoundError: No module named 'pytest'", False),
    ("usage: pytest [options]", False),
    ("pytest", False),
    ("pytest 9", False),
    ("pytest version unknown", False),
    ("no pytest 9.2.0 here", False),      # not at the start of a line
    ("", False),
    (None, False),
])
def test_f17_version_check_needs_a_real_pytest_version_line(text, expected):
    assert pytest_version_line(text) is expected


def test_f17_uses_the_version_line_check_and_fails_when_pytest_is_missing(monkeypatch, tmp_path):
    """F17 with a terminal_admin result that says pytest is missing (rc 1, error text naming
    pytest): the version check must FAIL. Before the fix it was 'ok' because the error text
    contains the word "pytest"."""
    from jarvis_platform.sim import scenarios

    missing = {"ok": False, "returncode": 1, "stdout": "",
               "stderr": "python.exe: No module named pytest\nImportError: No module named pytest"}
    present = {"ok": True, "returncode": 0, "stdout": "pytest 9.2.0\n", "stderr": ""}
    seen = {}

    def run(result):
        monkeypatch.setattr(scenarios, "result_of",
                            lambda s, action, n=0: result if action == "terminal_admin" else {})
        base = tmp_path / f"w{len(seen)}"
        base.mkdir()
        c = scenarios.Ctx(str(base))
        next(s["fn"] for s in REGISTRY if s["id"] == "F17")(c)
        seen[len(seen)] = c.evidence
        return [e for e in c.evidence if "pytest printed its version line" in e]

    assert run(missing) == ["FAIL: pytest printed its version line (pytest X.Y)"]
    assert run(present) == ["ok: pytest printed its version line (pytest X.Y)"]


def test_scenarios_report_the_missing_pytest_cause_when_python_I_cannot_import_it(tmp_path):
    """End to end, on any host: run F17/F19/F25 from a pip-less venv whose own site-packages
    are empty (pytest and the other dependencies reach the parent only through PYTHONPATH, which a
    contained `python -I` child ignores -- the clean-clone condition of AUD-1211-036). Each must
    FAIL, with evidence that names the missing pytest and nothing else, so the excuse above
    fires for the real thing and only for it."""
    venv = tmp_path / "venv"
    try:
        made = subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as exc:
        pytest.skip(f"cannot create a venv on this host: {type(exc).__name__}")
    py = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if made.returncode != 0 or not py.is_file():
        pytest.skip("cannot create a venv on this host (python -m venv failed)")
    probe = subprocess.run([str(py), "-I", "-c", "import pytest"], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=120)
    if probe.returncode == 0:
        pytest.skip("pytest is importable by `python -I` even in a fresh venv on this host")
    engine_root = os.path.dirname(os.path.dirname(os.path.abspath(jarvis_platform.__file__)))
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([engine_root] + [p for p in sys.path if p and os.path.isdir(p)])
    out = tmp_path / "sim.json"
    run = subprocess.run([str(py), "-m", "tests.platform.sim_entry", "run-all",   # JV-ARCH-2261 wiring
                          "--only", "F17,F19,F25",
                          "--json", str(out), "--workdir", str(tmp_path / "work")],
                         cwd=engine_root, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                         text=True, timeout=900)
    assert out.is_file(), (run.returncode, run.stdout[-2000:], run.stderr[-2000:])
    rows = {r["id"]: r for r in json.loads(out.read_text(encoding="utf-8"))["results"]}
    assert set(rows) == NEEDS_ISOLATED_PYTEST
    for sid, r in sorted(rows.items()):
        assert r["status"] == "FAIL", (sid, r["evidence"])   # never a pass without pytest
        assert pytest_missing_only(r), (sid, r["reason"], r["evidence"])
