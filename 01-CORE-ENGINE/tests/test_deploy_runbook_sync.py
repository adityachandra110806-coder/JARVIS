"""Drift check: deploy/ unit and env files vs. HARDWARE_RUNBOOK.md (fix 13).

HARDWARE_RUNBOOK.md stays the authority. The files under deploy/systemd/ and
deploy/env/ are verbatim extracts of the runbook blocks wrapped in
``<!-- DEPLOY-SYNC-BEGIN <path> -->`` / ``<!-- DEPLOY-SYNC-END <path> -->``
marker pairs (the F046-POLKIT pattern). Each file is a fixed, test-defined
do-not-enable header followed by the runbook block, byte for byte. The only
normalization is CRLF -> LF on whole files (git checkouts on Windows use
CRLF); any other one-byte difference fails.

The daemon unit is different (Owner Decision 44, 2026-12-10): its file of
record is deploy/systemd/jarvis-platform.service at the REPOSITORY ROOT (not
under 01-CORE-ENGINE/), and the runbook's Stage 9 block between the
``UNIT-OF-RECORD`` markers must equal that whole file byte for byte (no
header, no key subset, no skip in the repository). The former mirror
01-CORE-ENGINE/deploy/systemd/jarvis.service is retired and must not exist.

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

# Owner Decision 24 (2026-12-10): the env template mirror already carries
# #83's B6 runbook text (safety DB in /srv/jarvis/safety); merge order is #83
# before #84. Until #83's runbook is present, exactly that comparison is
# expected to fail. (The jarvis.service mirror that was also listed here was
# retired by Owner Decision 44.) The xfail is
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
_B6_MIRRORS = ("deploy/env/jarvis.env.template",)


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
        "# The daemon unit of record is deploy/systemd/jarvis-platform.service at the\n"
        "# repository root (Owner Decision 44). Nothing here installs a unit.\n"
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
    """Bounds the xfail above: nothing except the B6 env mirror may drift."""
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
    # The drift is exactly #83's line, nothing else.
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


# --- AUD-1211-020: every unit runs a module that exists. --------------------

_EXEC_MODULE = re.compile(r"^ExecStart=/srv/jarvis/venv/bin/python -m (\S+)(.*)$", re.M)
PLATFORM_UNIT_REL = "deploy/systemd/jarvis-platform.service"      # relative to the REPO root
PLATFORM_UNIT = REPO / "deploy" / "systemd" / "jarvis-platform.service"
LEGACY_MIRROR = ENGINE / "deploy" / "systemd" / "jarvis.service"


def _exec_starts(text: str) -> list[tuple[str, str]]:
    return [(m.group(1), m.group(2).strip()) for m in _EXEC_MODULE.finditer(text)]


def _module_exists(module: str) -> bool:
    base = ENGINE.joinpath(*module.split("."))
    return base.with_suffix(".py").is_file() or (base / "__main__.py").is_file()


def _platform_unit() -> str:
    # No skip: in the repository a missing unit of record is a failure.
    assert PLATFORM_UNIT.is_file(), f"unit of record missing: {PLATFORM_UNIT}"
    return _lf(PLATFORM_UNIT.read_bytes())


def test_every_unit_runs_a_module_that_exists():
    units = {rel: _lf((ENGINE / rel).read_bytes()) for rel in sorted(MIRRORS)
             if rel.endswith(".service")}
    units[PLATFORM_UNIT_REL] = _platform_unit()
    seen = {}
    for rel, text in units.items():
        starts = _exec_starts(text)
        assert len(starts) == 1, rel
        seen[rel] = starts[0]
        assert _module_exists(starts[0][0]), f"{rel}: python -m {starts[0][0]} does not exist"
    assert seen[PLATFORM_UNIT_REL] == ("jarvis_platform", "daemon --api")
    assert not _module_exists("main")          # the old placeholder never existed
    assert "python -m main\n" not in _runbook()   # no unit line runs it (prose may name it)


# --- Owner Decision 44: deploy/systemd/jarvis-platform.service is the unit of record. ---

_UOR_BEGIN = f"<!-- UNIT-OF-RECORD-BEGIN {PLATFORM_UNIT_REL} -->\n"
_UOR_END = f"<!-- UNIT-OF-RECORD-END {PLATFORM_UNIT_REL} -->\n"
_UOR_BLOCK = re.compile(
    "^" + re.escape(_UOR_BEGIN) + r"```ini\n(.*?)^```\n" + re.escape(_UOR_END), re.M | re.S)


def unit_of_record_problems(runbook: str, unit: str) -> list[str]:
    """Every difference between the runbook's Stage 9 block and the unit of record."""
    if runbook.count(_UOR_BEGIN) != 1 or runbook.count(_UOR_END) != 1:
        return ["expected exactly one UNIT-OF-RECORD BEGIN and one END marker"]
    found = _UOR_BLOCK.findall(runbook)
    if len(found) != 1:
        return ["the UNIT-OF-RECORD markers must wrap exactly one ```ini fenced block"]
    if found[0] != unit:
        return ["runbook Stage 9 block differs from deploy/systemd/jarvis-platform.service"]
    return []


def test_runbook_stage9_block_equals_the_unit_of_record_byte_for_byte():
    # Whole file, comments included; the only normalization is CRLF -> LF (see module docstring).
    assert unit_of_record_problems(_runbook(), _platform_unit()) == []


def test_unit_of_record_check_detects_one_byte_changes_and_missing_markers():
    runbook, unit = _runbook(), _platform_unit()
    i = len(unit) // 2
    assert unit_of_record_problems(runbook, unit[:i] + chr(ord(unit[i]) ^ 1) + unit[i + 1:])
    assert unit_of_record_problems(runbook, unit + "\n")
    assert unit_of_record_problems(runbook, unit.replace("MemoryMax=4G\n", "", 1))
    j = runbook.index(_UOR_BEGIN) + len(_UOR_BEGIN) + len("```ini\n") + i
    assert unit_of_record_problems(runbook[:j] + chr(ord(runbook[j]) ^ 1) + runbook[j + 1:], unit)
    for marker in (_UOR_BEGIN, _UOR_END):
        assert unit_of_record_problems(runbook.replace(marker, "", 1), unit)
        assert unit_of_record_problems(runbook.replace(marker, marker * 2, 1), unit)


def test_unit_of_record_keeps_the_retired_units_confinement_and_does_not_loop():
    # Review wp00c finding 1c/1d: switching units must not drop the resource limits the retired
    # runbook unit had, and refusal/halt/usage/config exits are not restarted.
    lines = _platform_unit().splitlines()
    for key in ("MemoryMax=4G", "CPUQuota=200%", "TasksMax=256",
                "NoNewPrivileges=true", "PrivateTmp=true", "ProtectSystem=strict", "ProtectHome=true",
                "ProtectKernelTunables=true", "ProtectKernelModules=true",
                "ProtectControlGroups=true", "RestrictSUIDSGID=true", "LockPersonality=true",
                "CapabilityBoundingSet=", "User=jarvis", "Group=jarvis",
                "EnvironmentFile=/etc/jarvis/jarvis.env", "WorkingDirectory=/srv/jarvis/app",
                # Decision 44 change, COUNCIL-m1-hostfix-r1 B1: the Night Shift clone root.
                "ReadWritePaths=/srv/jarvis/app/workspace /srv/jarvis/data /srv/jarvis/backups"
                " /srv/jarvis/safety /var/lib/jarvis-interlock /srv/jarvis-repos",
                "ExecStartPre=/bin/sh -c 'if test -f /etc/jarvis/HALT; then echo "
                "\"JARVIS-HALT-REFUSAL: /etc/jarvis/HALT present\" >&2; exit 3; fi'",
                "Restart=on-failure", "RestartPreventExitStatus=2 3 64 78"):
        assert lines.count(key) == 1, key
    text = "\n".join(lines)
    # the open question is written down in the unit, not silently assumed
    assert "UNVERIFIED, needs a Gate-B VM check" in text
    assert "64 (bad command line) and 78 (configuration error" in text


_BARE_LEGACY = re.compile(r"(?<![\w-])jarvis\.service")
_LEGACY_NOTE = re.compile(r"^> \*\*Legacy `jarvis\.service` \(retired.*?^>\n", re.M | re.S)


def test_legacy_jarvis_service_is_retired_everywhere():
    assert not LEGACY_MIRROR.exists(), "retired mirror is back: deploy/systemd/jarvis.service"
    runbook = _runbook()
    assert "Create `/etc/systemd/system/jarvis.service`" not in runbook
    assert "DEPLOY-SYNC-BEGIN deploy/systemd/jarvis.service" not in runbook
    assert len(_LEGACY_NOTE.findall(runbook)) == 1
    # Outside the legacy note, the old name may appear only on a line that says "legacy"
    # (quiesce, Stage 9b check). No stage starts, stops, inspects or inhibits jarvis.service.
    rest = _LEGACY_NOTE.sub("", runbook)
    stray = [ln for ln in rest.splitlines()
             if _BARE_LEGACY.search(ln) and "legacy" not in ln.lower()]
    assert stray == []
    # the stages that act on the daemon unit name the unit of record
    for needed in (
        "sudo systemd-analyze verify /etc/systemd/system/jarvis-platform.service",
        "for u in jarvis-platform.service jarvis-reconciliation-sweep.service"
        " jarvis-reconciliation-sweep.timer; do",
        "for unit in jarvis-platform.service jarvis-reconciliation-sweep.service"
        " jarvis-reconciliation-sweep.timer; do",
        "sudo systemctl start jarvis-platform.service || start_rc=$?",
        "sudo journalctl -b -u jarvis-platform.service --no-pager",
    ):
        assert needed in runbook, needed
    # the mirrors' fixed header no longer points at the retired unit
    for rel in MIRRORS:
        assert not _BARE_LEGACY.search(expected_header(rel)), rel
        assert not _BARE_LEGACY.search(_lf((ENGINE / rel).read_bytes())), rel


def test_daemon_cli_accepts_exactly_what_the_unit_passes():
    # The unit's arguments must be a command line the entry point accepts (64 = usage error).
    src = (ENGINE / "jarvis_platform" / "__main__.py").read_text(encoding="utf-8")
    assert '"daemon": {"--api"}' in src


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
