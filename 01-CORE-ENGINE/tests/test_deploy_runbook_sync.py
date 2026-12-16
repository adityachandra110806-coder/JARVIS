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
    # F-093 R1 (CONTRACT-B6-R1 WP-E): the state writer units (created by WP-B, mirrored here,
    # not edited) and the tripwire units. These four files ARE the install sources (Stage 5c
    # installs them from /srv/jarvis/app/deploy/state), so they carry no extraction header:
    # the whole file equals the runbook block byte for byte.
    "deploy/state/jarvis-state-writer.socket": "5c",
    "deploy/state/jarvis-state-writer.service": "5c",
    "deploy/state/jarvis-state-tripwire.service": "5c",
    "deploy/state/jarvis-state-tripwire.timer": "5c",
}
WHOLE_FILE_MIRRORS = frozenset(rel for rel in MIRRORS if rel.startswith("deploy/state/"))
MIRROR_DIRS = ("deploy/env", "deploy/systemd")
# deploy/state holds exactly these files: the four mirrored units, the two root scripts
# (tested by tests/test_verify_stopped.py and tests/test_tripwire.py) and the LF attributes file.
STATE_DIR_FILES = sorted(WHOLE_FILE_MIRRORS | {
    "deploy/state/.gitattributes",
    "deploy/state/jarvis-verify-stopped",
    "deploy/state/jarvis-state-tripwire",
})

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
    if rel in WHOLE_FILE_MIRRORS:
        return ""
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
    assert present == sorted(rel for rel in MIRRORS if rel not in WHOLE_FILE_MIRRORS)


def test_state_dir_holds_exactly_the_expected_files():
    present = sorted(p.relative_to(ENGINE).as_posix()
                     for p in (ENGINE / "deploy" / "state").rglob("*") if p.is_file())
    assert present == STATE_DIR_FILES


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
             if rel.endswith(".service") and rel not in WHOLE_FILE_MIRRORS}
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
                " /srv/jarvis-repos",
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
        " jarvis-reconciliation-sweep.timer \\\n"
        "            jarvis-state-writer.socket jarvis-state-writer.service; do",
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
        if rel in WHOLE_FILE_MIRRORS:
            # no header: a prepended line is a body difference
            altered = dict(files)
            altered[rel] = "# x\n" + files[rel]
            assert any("body differs" in p for p in sync_problems(runbook, altered)), rel
            continue
        altered = dict(files)
        altered[rel] = files[rel].replace("Do not install", "Do install", 1)
        assert any("header" in p for p in sync_problems(runbook, altered)), rel


# --- CONTRACT-B6-R1 WP-E: R1 unit and runbook gates (E-T1..E-T3, E-T7, E-T8, E-T11). -------------

STATE_UNITS = sorted(WHOLE_FILE_MIRRORS)
NIGHTSHIFT_UNIT = REPO / "deploy" / "nightshift" / "jarvis-nightshift.service"


def _directives(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if ln and not ln.startswith("#")]


def test_e_t1_state_units_equal_their_runbook_blocks_whole_file():
    blocks, problems = runbook_blocks(_runbook())
    assert problems == []
    for rel in STATE_UNITS:
        text = _lf((ENGINE / rel).read_bytes())
        assert expected_header(rel) == ""
        assert text == blocks[rel], rel
        assert "NOT AUTHORIZED for deployment" in text, rel
    # the writer units are WP-B's files, mirrored unchanged: the B-T23 fixture (when present on
    # this branch) must be byte-identical too.
    fixtures = ENGINE / "tests" / "fixtures" / "state_units"
    for name in ("jarvis-state-writer.socket", "jarvis-state-writer.service"):
        fixture = fixtures / name
        if fixture.is_file():
            assert _lf(fixture.read_bytes()) == _lf((ENGINE / "deploy" / "state" / name).read_bytes())


def test_e_t1_state_units_run_the_intended_programs():
    svc = _directives(_lf((ENGINE / "deploy/state/jarvis-state-writer.service").read_bytes()))
    assert ("ExecStart=/usr/bin/python3 -I -B -S -c \"import sys; sys.path.insert(0, '/srv/jarvis/app'); "
            "from core.state_writer import main; raise SystemExit(main())\"") in svc
    assert "User=jarvis-state" in svc and "ReadWritePaths=/srv/jarvis/state /srv/jarvis/safety" in svc
    assert not any(ln.startswith("ExecStartPre=") for ln in svc)   # serves SAFETY_STATUS/TRIP while halted
    if not (ENGINE / "core" / "state_writer.py").is_file():
        pytest.skip("core/state_writer.py (WP-B) is not on this branch; present after stacking")
    assert (ENGINE / "core" / "state_writer.py").is_file()


def test_e_t1_tripwire_units_shape():
    trip = _directives(_lf((ENGINE / "deploy/state/jarvis-state-tripwire.service").read_bytes()))
    assert "Type=oneshot" in trip and "[Install]" not in trip
    assert "ExecStart=/usr/bin/python3 -I -B /srv/jarvis/app/deploy/state/jarvis-state-tripwire" in trip
    assert not any(ln.startswith("User=") and ln != "User=root" for ln in trip)
    assert "StateDirectory=jarvis-tripwire" in trip and "StateDirectoryMode=0700" in trip
    assert (ENGINE / "deploy/state/jarvis-state-tripwire").is_file()
    timer = _directives(_lf((ENGINE / "deploy/state/jarvis-state-tripwire.timer").read_bytes()))
    assert "OnUnitActiveSec=60" in timer and "Unit=jarvis-state-tripwire.service" in timer


def test_e_t2_unit_of_record_is_r1_narrowed_and_ordered_after_the_writer_socket():
    lines = _platform_unit().splitlines()
    rwp = [ln for ln in lines if ln.startswith("ReadWritePaths=")]
    assert rwp == ["ReadWritePaths=/srv/jarvis/app/workspace /srv/jarvis/data /srv/jarvis/backups"
                   " /srv/jarvis-repos"]          # COUNCIL-m1-hostfix-r1 B1 (R1 form)
    assert "/srv/jarvis/safety" not in rwp[0] and "/srv/jarvis/state" not in rwp[0]
    # Council COUNCIL-b6r1-interlock-v2-r6: no interlock write path in the base unit (the
    # drop-in adds the shared parent); no legacy interlock or marker directory.
    assert "/var/lib/jarvis-interlock" not in rwp[0] and "/var/lib/jarvis-clean-exit" not in rwp[0]
    assert "# /var/lib/jarvis-interlock (cp0708 record dir, Decision 34/W8) must exist." not in lines
    assert lines.count("After=network-online.target jarvis-state-writer.socket") == 1
    assert lines.count("Wants=network-online.target jarvis-state-writer.socket") == 1
    assert "# NOT AUTHORIZED for deployment (F-093/F-094): do not install, enable or start." in lines


_SWEEP_DIRECTIVES = [
    "[Unit]",
    "Description=JARVIS reconciliation sweep (RecoveryGuard leg heartbeat)",
    "Wants=jarvis-state-writer.socket",
    "After=network-online.target jarvis-state-writer.socket",
    "[Service]", "Type=oneshot", "User=jarvis", "Group=jarvis",
    "EnvironmentFile=/etc/jarvis/jarvis.env", "WorkingDirectory=/srv/jarvis/app",
    "ExecStartPre=/bin/sh -c 'if test -f /etc/jarvis/HALT; then echo \"JARVIS-HALT-REFUSAL: "
    "/etc/jarvis/HALT present\" >&2; exit 3; fi'",
    "ExecStart=/srv/jarvis/venv/bin/python -m core.reconciliation_sweep",
    "NoNewPrivileges=true", "PrivateTmp=true", "ProtectSystem=strict", "ProtectHome=true",
    "ReadWritePaths=/srv/jarvis/data", "ProtectKernelTunables=true", "ProtectKernelModules=true",
    "ProtectControlGroups=true", "RestrictSUIDSGID=true", "LockPersonality=true",
    "CapabilityBoundingSet=", "MemoryMax=512M", "CPUQuota=50%", "TasksMax=32",
]


def test_e_t3_sweep_unit_changes_only_the_ordering_lines():
    # Every directive is pinned: the base unit plus exactly Wants= and the extended After=
    # (contract 8.7). The only other change is the stale F-094 comment (REVIEW-P1 note 4).
    text = _lf((ENGINE / "deploy/systemd/jarvis-reconciliation-sweep.service").read_bytes())
    body = text[len(expected_header("deploy/systemd/jarvis-reconciliation-sweep.service")):]
    assert _directives(body) == _SWEEP_DIRECTIVES
    assert "shared preflight also requires writable" not in body
    assert "the sweep preflight role (F-094/P1, Decision 48) does not require a" in body


def _nightshift_rwp():
    lines = _directives(_lf(NIGHTSHIFT_UNIT.read_bytes()))
    return lines, [ln for ln in lines if ln.startswith("ReadWritePaths=")]


@pytest.mark.xfail(strict=True, reason="JV-GOV-952")
def test_e_t7_e_t11_nightshift_unit_legacy_exact_rw_list_with_interlock_dir():
    """JV-GOV-1350: the legacy exact-list pin, isolated. COUNCIL-fix1215-w6a items 47/48 removed
    /var/lib/jarvis-interlock from the Night Shift unit (it never writes there)."""
    _, rwp = _nightshift_rwp()
    assert rwp == ["ReadWritePaths=/var/lib/jarvis-nightshift /srv/jarvis/app/workspace /srv/jarvis/data"
                   " /srv/jarvis/backups /var/lib/jarvis-interlock"]


def test_e_t7_e_t11_nightshift_unit_has_no_protected_state_writable():
    lines, rwp = _nightshift_rwp()
    # JV-GOV-952 (COUNCIL-fix1215-w6a items 47/48): the corrected effective list, no interlock path.
    assert rwp == ["ReadWritePaths=/var/lib/jarvis-nightshift /srv/jarvis/app/workspace /srv/jarvis/data"
                   " /srv/jarvis/backups"]
    paths = rwp[0].split("=", 1)[1].split()
    assert not any("jarvis-interlock" in p for p in paths)
    assert not any(p.startswith(("/srv/jarvis/safety", "/srv/jarvis/state", "/srv/jarvis-repos", "/etc"))
                   for p in paths)
    assert "ProtectSystem=strict" in lines and "ReadOnlyPaths=/etc/jarvis" in lines


def _stage(runbook: str, title_prefix: str) -> str:
    start = runbook.index(title_prefix)
    nxt = runbook.find("\n## STAGE ", start + 1)
    return runbook[start:nxt if nxt != -1 else len(runbook)]


def test_e_t8_runbook_text_gates():
    rb = _runbook()
    s2 = _stage(rb, "## STAGE 2 ")
    s5b = _stage(rb, "## STAGE 5b ")
    s5c = _stage(rb, "## STAGE 5c ")
    s6 = _stage(rb, "## STAGE 6 ")
    s9b = _stage(rb, "## STAGE 9b ")
    s12 = _stage(rb, "## STAGE 12 ")
    s15 = _stage(rb, "## STAGE 15 ")
    # Stage 5b STOP box (owner lift) still present; Stage 6 and 9b STOP boxes with the remedy pointer
    assert "> **STOP: deployment use needs a recorded owner lift" in s5b
    assert "> **STOP — [F-093](../04-reports-and-reviews/FINDINGS.md) remains OPEN until the R1 remedy" in s6
    assert "(CONTRACT-B6-R1: account split, state writer, K-2 safety status)" in s6
    assert "> **STOP — [F-094](../04-reports-and-reviews/FINDINGS.md) remains OPEN." in s9b
    assert "The remedy is built on branches: role-scoped preflight" in s9b
    assert "NOT AUTHORIZED for deployment until F-093/F-094 are reviewed, merged and verified." in s5c
    # REVIEW-E M-3: the exact writer journal formats replace the WP-B placeholder
    assert "STATE-WRITER-TRIP peer_uid=" in s5c and "STATE-WRITER-SWEEP peer_uid=" in s5c
    assert "WP-B-CONFIRM" not in rb
    # no HALT removal and no deletion loop in Stage 2 / 5b; the write checks are non-mutating
    for text in (s2, s5b, s5c, s6, s12):
        assert "rm -f /etc/jarvis/HALT" not in text
        assert not re.search(r"\brm\b[^\n]*HALT", text)
    assert 'if sudo -u "$a" test -w "$p"; then echo "STOP: $a can write $p"' in s2
    assert "PASS: neither jarvis nor jarvis-state can write /etc/jarvis or HALT" in s2
    # Stage 5b commands are the off-host streaming form (no tee)
    assert "| tee" not in s5b and "tee " not in s5b
    assert "> prepare.out 2> prepare.err" in s5b and "> commit.out 2> commit.err" in s5b
    assert "> verify.out 2> verify.err" in s5b
    assert ("PASS: jarvis cannot read or write the protected store; jarvis and jarvis-state are both denied "
            "writes to the protected anchor and flags; jarvis-state keeps its intended store writes") in s5b
    # Council COUNCIL-b6r1-verify-a27-r1 N-2 exact sentence after Step 4
    assert ("Run `verify` before Stage 5c, with verified HALT asserted and all C8 (B0) conditions satisfied. "
            "After writer activation, use this check only in the authorized offline Stage 12 restore "
            "procedure.") in s5b
    assert "(4) Restore requires the applicable HP authorization." in s12
    assert "jarvis-verify-stopped jarvis-state-writer.service" in s12
    # Stage 2 R1 layout and the ptrace gate
    assert "sudo install -d -o root -g jarvis-state -m 1771 /srv/jarvis/safety" in s2
    assert "sudo install -d -o jarvis-state -g jarvis-stateread -m 0710 /srv/jarvis/state" in s2
    assert 'case "$ps_scope" in 1|2|3) ;;' in s2
    # Stage 15: the owner removes HALT himself; the runbook never does it for him
    assert "The owner removes HALT himself" in s15
    assert "Enable `jarvis-state-writer.socket` and the tripwire timer before enabling any JARVIS service." in s15
