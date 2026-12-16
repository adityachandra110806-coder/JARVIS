"""REVIEW-wp00b finding 2 (AUD-1211-032): one pytest pin, in three places.

``requirements-dev.txt`` must pin the same pytest release as the CI workflow
and HARDWARE_RUNBOOK Stage 4 (the release the Stage 8 baseline was proven on).
A change to the pin has to be made in all three, deliberately.

The workflow and the runbook live outside ``01-CORE-ENGINE/``. On a deployed
host (``/srv/jarvis/app`` is this folder's contents only) they do not exist,
so the comparison tests skip there with a reason; the pin-format test always
runs.
"""
import re
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parents[1]
REQUIREMENTS = ENGINE / "requirements-dev.txt"
WORKFLOW = ENGINE.parent / ".github" / "workflows" / "hermetic-tests.yml"
RUNBOOK = (ENGINE.parent / "02-DOCUMENTATION" / "03-governance"
           / "HARDWARE_RUNBOOK.md")

_PIN = re.compile(r"(?<![\w-])pytest==([0-9][0-9A-Za-z.]*)")


def _requirement_lines() -> list[str]:
    lines = []
    for raw in REQUIREMENTS.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            lines.append(line)
    return lines


def _dev_pytest_pin() -> str:
    pins = [m.group(1) for line in _requirement_lines()
            for m in [_PIN.match(line)] if m]
    assert len(pins) == 1, f"expected exactly one pytest== line, found {pins}"
    return pins[0]


def _install_pins(path: Path) -> set[str]:
    """Every ``pytest==X`` on a ``pip install`` line of the file."""
    return {m.group(1)
            for line in path.read_text(encoding="utf-8").splitlines()
            if "pip install" in line
            for m in _PIN.finditer(line)}


def _need(path: Path) -> None:
    if not path.is_file():
        pytest.skip(f"{path.name} is not present (deployed layout holds only "
                    "01-CORE-ENGINE/); the pin comparison runs in the repository")


def test_every_dev_requirement_is_an_exact_pin():
    lines = _requirement_lines()
    assert lines, "requirements-dev.txt has no requirement lines"
    for line in lines:
        requirement = line.split(";", 1)[0].strip()
        assert re.fullmatch(r"[A-Za-z0-9_.\-]+==[0-9][0-9A-Za-z.]*", requirement), line


def test_dev_pytest_pin_matches_ci_workflow():
    _need(WORKFLOW)
    pins = _install_pins(WORKFLOW)
    assert pins, "hermetic-tests.yml no longer pins pytest on a pip install line"
    assert pins == {_dev_pytest_pin()}


@pytest.mark.xfail(strict=True, reason="JV-SEC-1712: Stage 4 no longer names pytest==X on an "
                   "unhashed `pip install` line; it installs the hash-locked "
                   "deploy/wsl/requirements-jarvis-kernel.txt. The pin comparison now lives in "
                   "tests/test_runbook_supply_chain_lint_sec1700.py::"
                   "test_dev_pytest_pin_matches_the_hash_locked_file_stage4_installs")
def test_dev_pytest_pin_matches_runbook_stage_4():
    _need(RUNBOOK)
    pins = _install_pins(RUNBOOK)
    assert pins, "HARDWARE_RUNBOOK.md no longer pins pytest on a pip install line"
    assert pins == {_dev_pytest_pin()}


def test_ci_workflow_does_not_claim_collection_needs_optional_packages():
    # REVIEW-wp00b finding 3: since AUD-1211-023 collection works without the
    # optional packages; the workflow comment must not say otherwise.
    _need(WORKFLOW)
    text = " ".join(WORKFLOW.read_text(encoding="utf-8").split())
    assert "collection imports Pillow" not in text
    assert "OPTIONAL for collection" in text


def test_hashes_are_labelled_pending_until_they_exist():
    # Honest label: while no line carries a hash, the file must say so.
    text = REQUIREMENTS.read_text(encoding="utf-8")
    if "--hash=" not in text:
        assert "HASHES PENDING" in text
