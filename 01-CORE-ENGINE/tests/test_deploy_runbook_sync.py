"""Drift check: deploy/ unit and env files vs. HARDWARE_RUNBOOK.md (fix 13).

HARDWARE_RUNBOOK.md stays the authority. The files under deploy/systemd/ and
deploy/env/ are verbatim extracts of the runbook blocks wrapped in
``<!-- DEPLOY-SYNC-BEGIN <path> -->`` / ``<!-- DEPLOY-SYNC-END <path> -->``
marker pairs (the F046-POLKIT pattern). Each file is a fixed, test-defined
do-not-enable header followed by the runbook block, byte for byte. The only
normalization is CRLF -> LF on whole files (git checkouts on Windows use
CRLF); any other one-byte difference fails.

The existing F046 polkit block is also compared with the governed copy in
campaigns/H0-recovery-privilege/policy/50-jarvis-recovery.rules, read-only.

This test grants no deployment authority: F-093/F-094 still block
installation, enablement and start of every unit.

In a deployed JARVIS_APP tree (only the contents of 01-CORE-ENGINE/, Stage 3)
the 02-DOCUMENTATION/ folder does not exist, so the module skips there. In the
repository the folder exists, and a missing runbook is a failure.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parents[1]
REPO = ENGINE.parent
DOCS = REPO / "02-DOCUMENTATION"
RUNBOOK = DOCS / "03-governance" / "HARDWARE_RUNBOOK.md"
POLKIT_RULES = (
    ENGINE / "campaigns" / "H0-recovery-privilege" / "policy" / "50-jarvis-recovery.rules"
)

# Mirrored path (relative to 01-CORE-ENGINE/) -> runbook stage it comes from.
MIRRORS = {
    "deploy/env/jarvis.env.template": "5",
    "deploy/systemd/jarvis.service": "9",
    "deploy/systemd/jarvis-reconciliation-sweep.service": "9b",
    "deploy/systemd/jarvis-reconciliation-sweep.timer": "9b",
}
MIRROR_DIRS = ("deploy/env", "deploy/systemd")

HEADER_END = "# --- END OF EXTRACTION HEADER; runbook text follows verbatim ---\n"

if not DOCS.is_dir():
    pytest.skip(
        "02-DOCUMENTATION/ absent (deployed JARVIS_APP layout); the runbook "
        "sync check runs only in the repository",
        allow_module_level=True,
    )

# Owner Decision 24 (2026-12-10): the env template and jarvis.service mirrors
# already carry #83's B6 runbook text (safety DB in /srv/jarvis/safety, the
# store in ReadWritePaths); merge order is #83 before #84. Until #83's runbook
# is present, exactly those comparisons are expected to fail. The xfail is
# strict and keyed to #83's Stage 5 line: once that line is in the runbook the
# marker switches off and the comparisons are hard assertions again; a
# comparison that passes while the line is absent fails (XPASS strict).
_B6_STAGE5_LINE = "\nJARVIS_SAFETY_DB=/srv/jarvis/safety/jarvis_safety.db\n"
_AWAITING_83 = RUNBOOK.is_file() and _B6_STAGE5_LINE not in RUNBOOK.read_bytes().decode(
    "utf-8"
).replace("\r\n", "\n")
_NEEDS_83 = pytest.mark.xfail(
    _AWAITING_83,
    reason="needs #83 runbook (Decision 24); merge #83 first",
    strict=True,
)
_B6_MIRRORS = ("deploy/env/jarvis.env.template", "deploy/systemd/jarvis.service")


def expected_header(rel: str) -> str:
    stage = MIRRORS[rel]
    return (
        "# EXTRACTED COPY - NOT THE AUTHORITY. Do not install, enable or start.\n"
        f"# Source: 02-DOCUMENTATION/03-governance/HARDWARE_RUNBOOK.md, Stage {stage},\n"
        f"# the block between the DEPLOY-SYNC markers for {rel}.\n"
        "# The runbook stays authoritative. tests/test_deploy_runbook_sync.py fails\n"
        "# if the text after this header differs from that block by one byte.\n"
        "# Deployment is blocked by F-093/F-094 (FINDINGS.md): do not install,\n"
        "# enable or start any JARVIS unit, including registration for future boots.\n"
        "# jarvis.service's ExecStart (python -m main) is a placeholder (G5 hold):\n"
        "# no daemon entry point exists. No installer exists, by design.\n"
        + HEADER_END
    )


def _lf(data: bytes) -> str:
    return data.decode("utf-8").replace("\r\n", "\n")


_MARKER = re.compile(r"^<!-- DEPLOY-SYNC-(BEGIN|END) (\S+) -->$", re.M)


def runbook_blocks(runbook: str) -> tuple[dict[str, str], list[str]]:
    """Return ({path: block body}, [problems]) for the DEPLOY-SYNC markers."""
    problems: list[str] = []
    markers = _MARKER.findall(runbook)
    for kind, rel in markers:
        if rel not in MIRRORS:
            problems.append(f"unknown DEPLOY-SYNC marker path {rel!r}")
    blocks: dict[str, str] = {}
    for rel in MIRRORS:
        begins = markers.count(("BEGIN", rel))
        ends = markers.count(("END", rel))
        if begins != 1 or ends != 1:
            problems.append(f"{rel}: expected 1 BEGIN and 1 END marker, got {begins}/{ends}")
            continue
        pattern = re.compile(
            r"^<!-- DEPLOY-SYNC-BEGIN " + re.escape(rel) + r" -->\n```ini\n"
            r"(.*?)^```\n<!-- DEPLOY-SYNC-END " + re.escape(rel) + r" -->$",
            re.M | re.S,
        )
        found = pattern.findall(runbook)
        if len(found) != 1:
            problems.append(
                f"{rel}: markers must wrap exactly one ```ini fenced block "
                "(BEGIN line, opening fence, body, closing fence, END line)"
            )
            continue
        blocks[rel] = found[0]
    return blocks, problems


def sync_problems(runbook: str, files: dict[str, str]) -> list[str]:
    """Every difference between the runbook blocks and the mirrored files."""
    blocks, problems = runbook_blocks(runbook)
    for rel, block in blocks.items():
        text = files.get(rel)
        if text is None:
            problems.append(f"{rel}: mirrored file missing")
            continue
        header = expected_header(rel)
        if not text.startswith(header):
            problems.append(f"{rel}: fixed do-not-enable header missing or altered")
            continue
        if text[len(header):] != block:
            problems.append(f"{rel}: body differs from its runbook block")
    return problems


def _read_files() -> dict[str, str]:
    return {
        rel: _lf((ENGINE / rel).read_bytes())
        for rel in MIRRORS
        if (ENGINE / rel).is_file()
    }


def _runbook() -> str:
    assert RUNBOOK.is_file(), f"runbook missing: {RUNBOOK}"
    return _lf(RUNBOOK.read_bytes())


def test_runbook_markers_wrap_one_block_each():
    blocks, problems = runbook_blocks(_runbook())
    assert problems == []
    assert sorted(blocks) == sorted(MIRRORS)


@pytest.mark.parametrize(
    "rel",
    [
        pytest.param(rel, marks=_NEEDS_83) if rel in _B6_MIRRORS else rel
        for rel in sorted(MIRRORS)
    ],
)
def test_mirrored_file_matches_runbook_block(rel):
    blocks, problems = runbook_blocks(_runbook())
    assert problems == []
    text = _lf((ENGINE / rel).read_bytes())
    header = expected_header(rel)
    assert text.startswith(header), f"{rel}: header missing or altered"
    assert text[len(header):] == blocks[rel], f"{rel}: body differs from runbook"


def test_no_unmirrored_files_in_deploy_dirs():
    present = sorted(
        p.relative_to(ENGINE).as_posix()
        for d in MIRROR_DIRS
        for p in (ENGINE / d).rglob("*")
        if p.is_file()
    )
    assert present == sorted(MIRRORS)


@_NEEDS_83
def test_whole_set_is_in_sync():
    assert sync_problems(_runbook(), _read_files()) == []


def test_only_the_decision_24_mirrors_are_out_of_sync():
    """Bounds the xfail above: nothing except the two B6 mirrors may drift."""
    problems = sync_problems(_runbook(), _read_files())
    allowed = (
        {f"{rel}: body differs from its runbook block" for rel in _B6_MIRRORS}
        if _AWAITING_83
        else set()
    )
    assert set(problems) <= allowed, problems
    if not _AWAITING_83:
        return
    assert set(problems) == allowed, problems
    # The drift is exactly #83's two lines, nothing else.
    blocks, _ = runbook_blocks(_runbook())
    files = _read_files()
    for rel, (old, new) in _DECISION_24_EDITS.items():
        assert blocks[rel].count(old) == 1, rel
        expected = blocks[rel].replace(old, new)
        assert files[rel][len(expected_header(rel)):] == expected, rel


_DECISION_24_EDITS = {
    "deploy/env/jarvis.env.template": (
        "JARVIS_SAFETY_DB=/srv/jarvis/data/jarvis_safety.db\n",
        "JARVIS_SAFETY_DB=/srv/jarvis/safety/jarvis_safety.db\n",
    ),
    "deploy/systemd/jarvis.service": (
        "ReadWritePaths=/srv/jarvis/app/workspace /srv/jarvis/data /srv/jarvis/backups\n",
        "ReadWritePaths=/srv/jarvis/app/workspace /srv/jarvis/data /srv/jarvis/backups"
        " /srv/jarvis/safety /var/lib/jarvis-interlock\n",
    ),
}


def test_polkit_block_matches_governed_rules_file_read_only():
    runbook = _runbook()
    assert runbook.count("<!-- F046-POLKIT-BEGIN -->") == 1
    assert runbook.count("<!-- F046-POLKIT-END -->") == 1
    match = re.search(
        r"^<!-- F046-POLKIT-BEGIN -->\n```javascript\n(.*?)^```\n<!-- F046-POLKIT-END -->$",
        runbook,
        re.M | re.S,
    )
    assert match is not None
    assert match.group(1) == _lf(POLKIT_RULES.read_bytes())


# --- The check itself must catch drift (in-memory mutations only). ---------


def test_check_detects_one_byte_change_in_a_file():
    runbook, files = _runbook(), _read_files()
    for rel in MIRRORS:
        mutated = dict(files)
        text = files[rel]
        i = len(expected_header(rel)) + len(text[len(expected_header(rel)):]) // 2
        mutated[rel] = text[:i] + chr(ord(text[i]) ^ 1) + text[i + 1:]
        assert any("body differs" in p for p in sync_problems(runbook, mutated)), rel


def test_check_detects_one_byte_change_in_the_runbook_block():
    runbook, files = _runbook(), _read_files()
    blocks, _ = runbook_blocks(runbook)
    for rel, block in blocks.items():
        start = runbook.index(block)
        i = start + len(block) // 2
        mutated = runbook[:i] + chr(ord(runbook[i]) ^ 1) + runbook[i + 1:]
        assert any(rel in p for p in sync_problems(mutated, files)), rel


def test_check_detects_missing_marker_and_altered_header():
    runbook, files = _runbook(), _read_files()
    for rel in MIRRORS:
        for kind in ("BEGIN", "END"):
            line = f"<!-- DEPLOY-SYNC-{kind} {rel} -->\n"
            assert line in runbook
            problems = sync_problems(runbook.replace(line, "", 1), files)
            assert any(rel in p and "marker" in p for p in problems), (rel, kind)
        altered = dict(files)
        altered[rel] = files[rel].replace("Do not install", "Do install", 1)
        assert any("header" in p for p in sync_problems(runbook, altered)), rel
