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


# === THEME steering (JV-SEC-1709, JV-GOV-1807, JV-GOV-1806, JV-GOV-1850)
HIST_MARK = "HISTORICAL RECORD, NOT AN INSTRUCTION TO AGENTS"
STEERING = [
    ("02-DOCUMENTATION/03-governance/MASTER_PROMPT.md", "JV-SEC-1709",
     "It supersedes ad hoc instructions"),
    ("02-DOCUMENTATION/04-reports-and-reviews/CAMPAIGN_STATE_2026-08-22.md", "JV-SEC-1709",
     "without re-asking"),
    ("04-AUDIT-AND-VERIFICATION/AUDIT_PROMPT.md", "JV-GOV-1807", "MISSION:"),
    ("02-DOCUMENTATION/04-reports-and-reviews/SESSION_HANDOFF_2026-08-21.md", "JV-GOV-1807",
     "Final record of this session"),
    ("02-DOCUMENTATION/04-reports-and-reviews/SESSION_HANDOFF_2026-08-22.md", "JV-GOV-1807",
     "The next session must start"),
    ("02-DOCUMENTATION/04-reports-and-reviews/CAMPAIGN_REPORT_SESSION_2026-08-22.md",
     "JV-GOV-1806", "below used `wsl.exe -u root`"),
]


@pytest.mark.parametrize("rel,finding,steering_text", STEERING)
def test_steering_text_is_preceded_by_a_historical_non_instruction_banner(
        rel, finding, steering_text):
    text = _read(REPO / rel)
    mark = text.find(HIST_MARK)
    steer = text.find(steering_text)
    assert steer != -1, f"{rel}: the steering text this banner guards was not found"
    assert mark != -1 and mark < steer, f"{rel}: banner missing or after the steering text"
    banner = text[text.rfind("\n", 0, mark) + 1:text.find("\n", mark)]
    assert finding in banner and "must not act on any directive" in banner


def test_gov1806_wsl_root_passage_is_labelled_and_prohibited_before_it():
    path = DOCS / "04-reports-and-reviews" / "CAMPAIGN_REPORT_SESSION_2026-08-22.md"
    text = _read(path)
    passage = text.index("**What was actually done.** `sudo` itself turned out")
    before = text[:passage]
    assert before.rstrip().endswith("on the Night Shift distro.**"), "note sits directly before"
    note = before[before.rindex("> **Historical passage"):]
    assert "JV-GOV-1806" in note and "Never use `wsl -u root`" in note
    assert "Night Shift distro" in note
    # The other tracked August handoff that describes the same route carries the prohibition too.
    other = _read(DOCS / "04-reports-and-reviews" / "SESSION_HANDOFF_2026-08-22.md")
    assert other.index("never use `wsl -u root`") < other.index("`wsl.exe -u root` (WSL's own")


def test_gov1850_filter_wording_lesson_is_bannered_as_not_a_standing_rule():
    text = _read(AUDIT / "SESSION_LEDGER_2026-09-26.md")
    lines = text.split("\n")
    banner = lines[2]
    assert banner.startswith("> **HISTORICAL, NOT A STANDING RULE"), "banner is at the top"
    assert "JV-GOV-1850" in banner
    assert "states its real purpose" in banner and "escalated to the human" in banner
    assert text.index(banner) < text.index("so they don't trip the Codex content filter")
    assert text.index(banner) < text.index("**Filter-triggering wording.**")


# === THEME voli (JV-MNT-1801, JV-GOV-1802)
SPECS = DOCS / "06-volume-i-specs"


def test_mnt1801_event_bus_spec_documents_verified_divergences():
    text = _read(SPECS / "EVENT-BUS-ENVELOPE.md")
    assert text.count("## Known divergences") == 1, "the spec receives exactly one correction"
    section = text[text.index("## Known divergences"):]
    assert "JV-MNT-1801" in section and "not reconciled" in section
    bus = ENGINE / "jarvis_platform" / "bus"
    for name in ("envelope.py", "base.py", "memory_bus.py", "redis_bus.py"):
        assert name in section
        assert (bus / name).is_file(), f"cited implementation file {name} is missing"


def test_gov1802_known_violations_sit_beside_the_affected_invariants():
    trust = _read(SPECS / "TRUST-AND-APPROVAL.md").split("\n")
    for start, finding in (("2. An approval expires (TTL) and is single-use.", "JV-GOV-106"),
                           ("3. The daemon cannot approve its own request", "JV-SEC-102")):
        idx = next(i for i, line in enumerate(trust) if line.startswith(start))
        entry = trust[idx + 1]
        assert entry.lstrip().startswith("- **Known violation"), start
        assert finding in entry
    joined = "\n".join(trust)
    assert "qualified, pending reconciliation" in joined and "JV-GOV-1802" in joined
    schema = _read(SPECS / "AUDIT-APPROVAL-LOG-SCHEMA.md")
    claim = schema.index("carrying the approver `actor` and the `apr_` ID in `payload_json`")
    entry = schema.index("**Known violation", claim)
    assert entry - claim < 200, "the entry sits beside the affected statement"
    assert "JV-SEC-102" in schema[entry:entry + 700] and "JV-GOV-1800" in schema[entry:entry + 700]
    assert "qualified, pending reconciliation" in schema
    perm = _read(SPECS / "PERMISSION.md").split("\n")
    idx = next(i for i, line in enumerate(perm) if line.startswith("5. **Tier 3 never runs"))
    assert "Known violation" in perm[idx + 1] and "JV-SEC-102" in perm[idx + 1]


# === THEME redact (JV-SEC-1504, JV-SEC-1555, JV-SEC-1808, JV-MNT-1718, JV-MNT-1907)
_TEXT_EXT = {".md", ".py", ".yaml", ".yml", ".txt", ".log", ".sh", ".ps1"}
_PROFILE = re.compile(r"(?i)(C:[\\/]+Users[\\/]+|/mnt/c/Users/|C--Users-|pytest-of-)DELL\b")
_HOME = re.compile(r"/home/(aditya|javed)\b", re.I)
_UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")
_GROUPS = re.compile(r"groups=\d+\(")
# Tracked files that still carry the local profile path at this commit and that this wave did
# not own (campaign records and campaign evidence). They are listed so that the scan stays
# exact everywhere else; removing an entry here is the test for redacting that file.
PROFILE_PATH_PENDING = {
    "01-CORE-ENGINE/.campaign/evidence/concurrency-recovery-evidence.jsonl",
    "01-CORE-ENGINE/.campaign/evidence/wsl-linux-execution-evidence.jsonl",
    "01-CORE-ENGINE/campaigns/A5-advancement/reviews/baseline_suite_run_20260914.log",
    "01-CORE-ENGINE/campaigns/A5-advancement/reviews/independent-reviewer-round-1.md",
    "01-CORE-ENGINE/campaigns/A5-advancement/reviews/independent-reviewer-round-2.md",
    "01-CORE-ENGINE/campaigns/A5-advancement/reviews/independent-reviewer-round-3.md",
    "01-CORE-ENGINE/campaigns/A5-advancement/reviews/independent-reviewer-round-4.md",
    "01-CORE-ENGINE/campaigns/B2-tool-registry/HUMAN-PRINCIPAL-DEC-1.md",
    "01-CORE-ENGINE/campaigns/C4-disagree-loudly/HUMAN-PRINCIPAL-DEC-1.md",
    "01-CORE-ENGINE/campaigns/F020-F049-authentication/"
    "ASTRA-F020-F049-INDEPENDENT-SECURITY-ASSESSMENT.md",
    "01-CORE-ENGINE/campaigns/defect-remediation-2026-09-20/pending-review-SS205/REVIEW_BRIEF.md",
    "01-CORE-ENGINE/campaigns/defect-remediation-2026-09-20/pending-review-SS205/REVIEW_RESULT.md",
    "01-CORE-ENGINE/campaigns/defect-remediation-2026-09-20/pending-review-SS205/"
    "REVIEW_RESULT_round2.md",
}


def _doc_files():
    for root in (DOCS, AUDIT):
        for path in sorted(root.rglob("*")):
            if path.is_file() and path.suffix.lower() in _TEXT_EXT:
                if path.name != "HARDWARE_RUNBOOK.md":  # owned by another fix wave
                    yield path


def _hits(pattern, files):
    out = []
    for path in files:
        for no, line in enumerate(_read(path).split("\n"), 1):
            if pattern.search(line):
                out.append(f"{path.relative_to(REPO).as_posix()}:{no}")
    return out


def test_redaction_scan_documentation_has_no_personal_profile_or_home_path():
    files = list(_doc_files())
    assert len(files) > 60, "the scan must see the documentation tree"
    assert _hits(_PROFILE, files) == []
    assert _hits(_HOME, files) == []


def test_redaction_scan_documentation_has_no_resumable_session_ids():
    files = [p for p in _doc_files() if p.suffix.lower() == ".md"]
    assert _hits(_UUID, files) == []


def test_redaction_shell_history_and_group_membership_details_are_gone():
    handover = DOCS / "04-reports-and-reviews" / "HANDOVER.md"
    assert _hits(_GROUPS, [handover]) == []
    assert _hits(re.compile(r"bash_history"), [handover]) == []
    text = _read(handover)
    # The technical record is preserved.
    assert "previously had working sudo and used it to build `/srv/jarvis` from scratch" in text
    assert "is a member of the `sudo` group" in text
    assert not re.search(r"`aditya`", text)


def test_redaction_volume_i_specs_do_not_name_the_reviewer():
    assert _hits(re.compile(r"(?i)\b(javed|aditya)\b"), sorted(SPECS.glob("*.md"))) == []


def test_mnt1907_tracked_file_scan_for_the_profile_path_is_clear_outside_the_pending_list():
    roots = [REPO / "deploy", REPO / "apps", ENGINE / "tests", ENGINE / "capabilities",
             ENGINE / "campaigns", ENGINE / ".campaign", ENGINE / "tools", ENGINE / "core",
             ENGINE / "security", ENGINE / "infrastructure", ENGINE / "jarvis_platform",
             ENGINE / "deploy", ENGINE / "configs"]
    files = []
    for root in roots:
        if not root.is_dir():
            continue
        for path in root.rglob("*"):
            if "node_modules" in path.parts or "__pycache__" in path.parts:
                continue
            if path.is_file() and path.suffix.lower() in _TEXT_EXT | {".jsonl", ".json"}:
                files.append(path)
    hit_files = set()
    for path in files:
        try:
            text = path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            continue
        # JSON text escapes the backslash, so match both spellings there.
        if _PROFILE.search(text) or re.search(r"(?i)Users\\\\DELL\b", text):
            hit_files.add(path.relative_to(REPO).as_posix())
    assert hit_files <= PROFILE_PATH_PENDING, sorted(hit_files - PROFILE_PATH_PENDING)


# === THEME auditreadme (JV-MNT-1950, 1951, 1962, 1963, 1964, 1965, JV-SEC-1960)
def test_audit_readme_documents_the_limits_of_the_generated_json_files():
    text = _read(AUDIT / "README.md")
    section = text[text.index("## Limits of the generated files"):]
    notes = {line.split("(JV-")[1].split(")")[0]: line
             for line in section.split("\n") if line.startswith("- **") and "(JV-" in line}
    n = notes["MNT-1950"]
    assert "`graph.json`" in n and "2026-09-25" in n and "historical reachability evidence" in n
    n = notes["MNT-1951"]
    assert all(f"`{f}`" in n for f in ("strmod_by", "dashm_by", "path_ref_by"))
    assert "string-mention" in n and "not imports" in n
    n = notes["MNT-1962"]
    assert "`index.json`" in n and "historical snapshot" in n
    n = notes["SEC-1960"]
    assert "`index.json`" in n and "unsuitable as a secret scan" in n and "PEM" in n
    assert "BEGIN" not in section and "PRIVATE KEY-----" not in section, "the key is not quoted"
    n = notes["MNT-1963"]
    assert "`constants`" in n and "annotated" in n
    n = notes["MNT-1964"]
    assert "truncated at 40" in n and "code comments" in n
    n = notes["MNT-1965"]
    assert "`path_refs`" in n and "regex artefacts" in n and "dangling" in n
    assert (AUDIT / "graph.json").is_file() and (AUDIT / "index.json").is_file()
