"""Documentation and records checks for fix1215 wave W6c (Council COUNCIL-fix1215-w6c).

Read-only checks that the ruled banners, notes, corrections and redactions are present in
the repository's documentation. They run only in the repository: a deployed JARVIS_APP tree
holds only the contents of 01-CORE-ENGINE/, so the module skips there (same rule as
tests/test_deploy_runbook_sync.py).
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parents[1]
REPO = ENGINE.parent
DOCS = REPO / "02-DOCUMENTATION"
AUDIT = REPO / "04-AUDIT-AND-VERIFICATION"
STATUS_NAME = "CURRENT-STATUS-2026-12-15.md"
STATUS = REPO / STATUS_NAME
AUDITED_COMMIT = "5eaf45d"

if not DOCS.is_dir():
    pytest.skip(
        "02-DOCUMENTATION/ absent (deployed JARVIS_APP layout); the documentation checks "
        "run only in the repository",
        allow_module_level=True,
    )


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def _link_targets(path: Path, text: str):
    for target in re.findall(r"\]\(([^)#]+)\)", text):
        if "://" not in target:
            yield (path.parent / target).resolve()


# === THEME status (JV-MNT-614)
def test_mnt614_current_status_file_is_dated_and_cites_the_audited_commit():
    assert (REPO / "CLAUDE.md").is_file() and STATUS.is_file(), "status file sits beside CLAUDE.md"
    text = _read(STATUS)
    assert "**Status date:** 2026-12-15" in text
    assert f"**Audited commit:** `{AUDITED_COMMIT}`" in text
    assert "REVIEW-FULL-AUDIT-2026-12-15.md" in text, "cites the audit evidence"
    assert "REQUEST CHANGES" in text


def test_mnt614_handover_links_the_status_file_near_the_top():
    handover = DOCS / "04-reports-and-reviews" / "HANDOVER.md"
    with handover.open("rb") as fh:
        head = fh.read(4000).decode("utf-8", "replace").replace("\r\n", "\n")
    top = "\n".join(head.split("\n")[:6])
    assert STATUS_NAME in top and AUDITED_COMMIT in top and "2026-12-15" in top
    assert STATUS in list(_link_targets(handover, top)), "the link resolves to the status file"


# === THEME stale (JV-*-1505..1852 stale-document rule)
STALE_DOCS = [
    *(f"02-DOCUMENTATION/02-capabilities/{n}.md" for n in (
        "C11A-IMAGE-1.0", "C12A-VIDEO-1.0", "C2-CODEEXEC-1.0", "C3-PROJECTEXEC-1.0",
        "C4-MESSAGING-1.0", "C5-FS-1.0", "C6-RESEARCH-1.0", "C9-SCHEDULING-1.0")),
    "02-DOCUMENTATION/01-contracts/ORCHESTRATION_BOUNDARY.md",
    "02-DOCUMENTATION/03-governance/GOVERNANCE_MAP.md",
    "02-DOCUMENTATION/03-governance/VERIFICATION.md",
    "02-DOCUMENTATION/03-governance/VERIFICATION_2.md",
    "02-DOCUMENTATION/04-reports-and-reviews/SESSION_HANDOFF_2026-08-22.md",
    "02-DOCUMENTATION/04-reports-and-reviews/TRUTH_FIRST_CAMPAIGN_REPORT_2026-08-23.md",
    "02-DOCUMENTATION/04-reports-and-reviews/REVIEW_INDEX.md",
    *(f"02-DOCUMENTATION/05-council-requests/CR-{n}.md" for n in (1, 2, 3, 4)),
    "04-AUDIT-AND-VERIFICATION/REPO_MAP.md",
    "04-AUDIT-AND-VERIFICATION/IMPORT_GRAPH.md",
    "04-AUDIT-AND-VERIFICATION/ENTRY_POINTS.md",
]


def test_stale_doc_inventory_covers_every_capability_spec_and_council_request():
    listed = {Path(rel).name for rel in STALE_DOCS}
    for folder in ("02-capabilities", "05-council-requests"):
        for path in (DOCS / folder).glob("*.md"):
            assert path.name in listed, f"{path.name} is not in the stale-document inventory"
    for path in (DOCS / "03-governance").glob("VERIFICATION*.md"):
        assert path.name in listed


@pytest.mark.parametrize("rel", STALE_DOCS)
def test_stale_doc_carries_superseded_banner_linking_current_status(rel):
    path = REPO / rel
    lines = _read(path).split("\n")
    assert lines[0].startswith("# ")
    # Directly under the title; a file that also carries the historical banner has both there.
    banner = next((line for line in lines[1:6]
                   if line.startswith("> **SUPERSEDED as a statement of current status")), "")
    assert banner, f"{rel}: no SUPERSEDED banner directly under the title"
    assert "2026-12-15" in banner and "JV-MNT-614" in banner
    assert STATUS in list(_link_targets(path, banner)), f"{rel}: banner link does not resolve"
