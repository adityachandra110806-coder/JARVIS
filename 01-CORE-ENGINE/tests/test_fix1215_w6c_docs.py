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
