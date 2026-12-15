"""Repository secret scan with one exact allowlist (JV-SEC-1905, JV-MNT-1906).

Council COUNCIL-fix1215-w10 item 6. The scan covers the tracked regular files under
``01-CORE-ENGINE/``. It reuses the product scanner (``jarvis_platform.tools.security.scan``,
not edited) and adds test-local detection for two fixture kinds its patterns miss (``sk-``
keys and ``Bearer`` tokens). A tracked input that is not scanned (a link, a file that resolves
outside the tree, a missing, unreadable or oversized file) is reported and fails the test: it
never counts as clean.

``secret_scan_allowlist.json`` beside this file is the single allowlist. An entry excuses a
verified synthetic finding by its exact repository-relative path, kind and the SHA-256 of the
line. An entry that matches no finding is stale and fails the test.

The module needs git and the repository checkout. A deployed JARVIS_APP tree has neither, so
the repository test skips there; the fixture tests below still run.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Iterable, List, Sequence, Tuple

import pytest

from jarvis_platform.tools import security as product_scanner
from tests._hermetic_git import hermetic_git_env

ENGINE = Path(__file__).resolve().parents[1]
REPO = ENGINE.parent
SCAN_PREFIX = "01-CORE-ENGINE"
ALLOWLIST = Path(__file__).with_name("secret_scan_allowlist.json")
REGULAR_MODES = ("100644", "100755")

# Test-local detection for fixture kinds the product patterns miss. The product scanner
# already reports AWS access keys, PEM private-key blocks, GitHub tokens and quoted
# assignments to a secret-like name.
LOCAL_PATTERNS = (
    ("sk_style_key", re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}")),
    ("bearer_token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/\-]{20,}=*")),
)
_ENTRY_KEYS = {"path", "kind", "line_sha256", "reason"}
_SHA = re.compile(r"^[0-9a-f]{64}$")


def line_sha256(line: str) -> str:
    return hashlib.sha256(line.rstrip("\r\n").encode("utf-8")).hexdigest()


def tracked_entries(repo: Path, prefix: str = SCAN_PREFIX) -> List[Tuple[str, str]]:
    """``(mode, repository-relative path)`` for every tracked entry under ``prefix``."""
    p = subprocess.run(["git", "ls-files", "-s", "-z", "--", prefix], cwd=str(repo),
                       env=hermetic_git_env(), capture_output=True, timeout=300)
    assert p.returncode == 0, p.stderr.decode("utf-8", "replace")
    out = []
    for record in p.stdout.decode("utf-8").split("\0"):
        if record:
            meta, rel = record.split("\t", 1)
            out.append((meta.split(" ")[0], rel))
    return out


def scan_tracked(root: Path, entries: Iterable[Tuple[str, str]], prefix: str = SCAN_PREFIX):
    """Scan the listed entries below ``root``.

    Returns ``(findings, not_scanned)``. A finding is ``{path, line, kind, line_sha256}`` with
    no excerpt. ``not_scanned`` lists every input that was not read in full, with the reason.
    """
    findings: List[dict] = []
    not_scanned: List[str] = []
    tree = os.path.realpath(str(root / prefix))
    for mode, rel in sorted(entries, key=lambda e: e[1]):
        full = root / rel
        if mode not in REGULAR_MODES:
            not_scanned.append(f"{rel}: not a regular file (git mode {mode}); links are not followed")
            continue
        if not os.path.lexists(str(full)):
            not_scanned.append(f"{rel}: missing from the working tree")
            continue
        if os.path.islink(str(full)) or not os.path.isfile(str(full)):
            not_scanned.append(f"{rel}: not a regular file in the working tree")
            continue
        real = os.path.realpath(str(full))
        if os.path.commonpath([tree, real]) != tree:
            not_scanned.append(f"{rel}: resolves outside {prefix}/")
            continue
        try:
            size = os.path.getsize(str(full))
            if size > product_scanner._MAX_FILE_BYTES:
                not_scanned.append(f"{rel}: {size} bytes is over the product scanner's size limit")
                continue
            # Read the way the product scanner reads, so line numbers agree.
            with open(str(full), "r", encoding="utf-8", errors="ignore") as fh:
                lines = list(fh)
        except OSError as exc:
            not_scanned.append(f"{rel}: unreadable ({type(exc).__name__})")
            continue
        seen = set()
        for hit in product_scanner.scan(str(full)):
            seen.add((hit["line"], hit["kind"]))
        for no, line in enumerate(lines, start=1):
            for kind, pattern in LOCAL_PATTERNS:
                if pattern.search(line):
                    seen.add((no, kind))
        for no, kind in sorted(seen):
            findings.append({"path": rel, "line": no, "kind": kind,
                             "line_sha256": line_sha256(lines[no - 1])})
    return findings, not_scanned


def load_allowlist(path: Path) -> List[dict]:
    """The allowlist entries, after checking each one is exact and well formed."""
    data = json.loads(path.read_bytes().decode("utf-8"))
    assert isinstance(data, dict) and isinstance(data.get("entries"), list), "allowlist shape"
    keys = set()
    for entry in data["entries"]:
        assert isinstance(entry, dict) and set(entry) == _ENTRY_KEYS, f"entry keys: {entry!r}"
        rel = entry["path"]
        assert isinstance(rel, str) and rel.startswith(SCAN_PREFIX + "/"), rel
        assert "\\" not in rel and ".." not in rel.split("/") and not any(c in rel for c in "*?["), rel
        assert isinstance(entry["kind"], str) and entry["kind"], rel
        assert isinstance(entry["line_sha256"], str) and _SHA.match(entry["line_sha256"]), rel
        assert isinstance(entry["reason"], str) and entry["reason"].strip(), f"{rel}: no reason"
        key = (rel, entry["kind"], entry["line_sha256"])
        assert key not in keys, f"duplicate allowlist entry: {key}"
        keys.add(key)
    return data["entries"]


def evaluate(findings: Sequence[dict], entries: Sequence[dict]):
    """``(unallowed findings, stale entries)`` for exact path + kind + line-hash matching."""
    allowed = {(e["path"], e["kind"], e["line_sha256"]) for e in entries}
    found = {(f["path"], f["kind"], f["line_sha256"]) for f in findings}
    unallowed = [f"{f['path']}:{f['line']} {f['kind']}" for f in findings
                 if (f["path"], f["kind"], f["line_sha256"]) not in allowed]
    stale = [f"{p} {k} {h[:12]}" for (p, k, h) in sorted(allowed - found)]
    return unallowed, stale


# --- the repository ------------------------------------------------------------------------
def test_tracked_files_have_no_secret_finding_outside_the_exact_allowlist():
    if shutil.which("git") is None or not (REPO / ".git").exists():
        pytest.skip("needs git and the repository checkout (not a deployed JARVIS_APP tree)")
    entries = tracked_entries(REPO)
    assert len(entries) > 300, "the scan must see the tracked tree"
    findings, not_scanned = scan_tracked(REPO, entries)
    assert not_scanned == [], "tracked inputs that were not scanned cannot count as clean"
    unallowed, stale = evaluate(findings, load_allowlist(ALLOWLIST))
    assert unallowed == [], "secret-like findings that are not in the allowlist"
    assert stale == [], "allowlist entries that match no finding (stale)"


def test_allowlist_is_one_file_and_only_names_tracked_paths():
    if shutil.which("git") is None or not (REPO / ".git").exists():
        pytest.skip("needs git and the repository checkout (not a deployed JARVIS_APP tree)")
    tracked = {rel for mode, rel in tracked_entries(REPO) if mode in REGULAR_MODES}
    for entry in load_allowlist(ALLOWLIST):
        assert entry["path"] in tracked, f"{entry['path']} is not a tracked regular file"
    others = sorted(rel for rel in tracked
                    if "allowlist" in rel.rsplit("/", 1)[-1].lower() and "secret" in rel.lower())
    assert others == [f"{SCAN_PREFIX}/tests/{ALLOWLIST.name}"], "exactly one scanner allowlist"


# --- fixtures: inert synthetic values, assembled at run time so this file stays clean -------
def _synthetic():
    filler = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcd"
    return {
        "private_key_block": "-----BEGIN " + "RSA PRIVATE KEY" + "-----",
        "aws_access_key": "aws = " + "AKIA" + "IOSFODNN7" + "EXAMPLE",
        "github_token": "t = " + "ghp" + "_" + filler[:36],
        "sk_style_key": "k = " + "sk" + "-" + filler[:32],
        "bearer_token": "Authorization: " + "Bearer" + " " + filler[:30],
    }


def _write_tree(root: Path, files: dict) -> List[Tuple[str, str]]:
    entries = []
    for rel, body in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(("# synthetic fixture\n" + body + "\nend = 1\n").encode("utf-8"))
        entries.append(("100644", rel))
    return entries


def _fixture_tree(root: Path):
    lines = _synthetic()
    files = {f"{SCAN_PREFIX}/tests/fixtures/{kind}.txt": line for kind, line in lines.items()}
    return _write_tree(root, files), lines


@pytest.mark.parametrize("kind", sorted(_synthetic()))
def test_each_unallowlisted_synthetic_fixture_kind_is_reported(tmp_path, kind):
    entries, lines = _fixture_tree(tmp_path)
    findings, not_scanned = scan_tracked(tmp_path, entries)
    assert not_scanned == []
    rel = f"{SCAN_PREFIX}/tests/fixtures/{kind}.txt"
    mine = [f for f in findings if f["path"] == rel]
    assert [(f["kind"], f["line"]) for f in mine] == [(kind, 2)]
    assert mine[0]["line_sha256"] == line_sha256(lines[kind])
    assert "excerpt" not in mine[0] and lines[kind] not in json.dumps(mine)
    unallowed, stale = evaluate(findings, [])
    assert f"{rel}:2 {kind}" in unallowed and stale == []


def _exact_entries(findings):
    return [{"path": f["path"], "kind": f["kind"], "line_sha256": f["line_sha256"],
             "reason": "synthetic fixture written by this test"} for f in findings]


def test_exact_exceptions_pass_and_a_clean_file_reports_nothing(tmp_path):
    entries, _ = _fixture_tree(tmp_path)
    entries += _write_tree(tmp_path, {f"{SCAN_PREFIX}/core/clean.py": "value = 1"})
    findings, not_scanned = scan_tracked(tmp_path, entries)
    assert not_scanned == [] and len(findings) == 5
    assert evaluate(findings, _exact_entries(findings)) == ([], [])


def test_an_equivalent_synthetic_finding_at_another_path_fails(tmp_path):
    entries, lines = _fixture_tree(tmp_path)
    allow = _exact_entries(scan_tracked(tmp_path, entries)[0])
    for kind, line in lines.items():
        other = f"{SCAN_PREFIX}/core/elsewhere_{kind}.py"
        findings, _ = scan_tracked(tmp_path, entries + _write_tree(tmp_path, {other: line}))
        unallowed, stale = evaluate(findings, allow)
        assert unallowed == [f"{other}:2 {kind}"], "same line and kind, different path"
        assert stale == []


def test_a_changed_line_or_kind_does_not_match_an_entry(tmp_path):
    entries, lines = _fixture_tree(tmp_path)
    allow = _exact_entries(scan_tracked(tmp_path, entries)[0])
    rel = f"{SCAN_PREFIX}/tests/fixtures/aws_access_key.txt"
    _write_tree(tmp_path, {rel: lines["aws_access_key"] + "  # edited"})
    unallowed, stale = evaluate(scan_tracked(tmp_path, entries)[0], allow)
    assert unallowed == [f"{rel}:2 aws_access_key"]
    assert len(stale) == 1 and stale[0].startswith(rel + " aws_access_key ")


def test_deleting_an_allowed_fixture_makes_its_entry_fail(tmp_path):
    entries, _ = _fixture_tree(tmp_path)
    allow = _exact_entries(scan_tracked(tmp_path, entries)[0])
    gone = f"{SCAN_PREFIX}/tests/fixtures/private_key_block.txt"
    (tmp_path / gone).unlink()
    # Deleted and no longer tracked: the entry is stale.
    findings, not_scanned = scan_tracked(tmp_path, [e for e in entries if e[1] != gone])
    unallowed, stale = evaluate(findings, allow)
    assert not_scanned == [] and unallowed == []
    assert len(stale) == 1 and stale[0].startswith(gone + " private_key_block ")
    # Deleted from the working tree but still tracked: reported as not scanned, and stale.
    findings, not_scanned = scan_tracked(tmp_path, entries)
    assert not_scanned == [f"{gone}: missing from the working tree"]
    assert len(evaluate(findings, allow)[1]) == 1


def test_links_oversized_and_outside_inputs_are_reported_not_counted_clean(tmp_path, monkeypatch):
    lines = _synthetic()
    root = tmp_path / "repo"
    entries = _write_tree(root, {f"{SCAN_PREFIX}/a/big.txt": lines["aws_access_key"],
                                 f"{SCAN_PREFIX}/a/ok.txt": "value = 1"})
    outside = tmp_path / "outside-secret.txt"
    outside.write_bytes((lines["github_token"] + "\n").encode("utf-8"))
    # A tracked link (git mode 120000) is reported from the index entry alone: never opened.
    entries.append(("120000", f"{SCAN_PREFIX}/a/link-to-outside"))
    # A submodule entry is not a regular file either.
    entries.append(("160000", f"{SCAN_PREFIX}/a/submodule"))
    # A path that leaves the scanned tree is refused, whatever it points at.
    entries.append(("100644", f"{SCAN_PREFIX}/../../outside-secret.txt"))
    monkeypatch.setattr(product_scanner, "_MAX_FILE_BYTES", 40)
    findings, not_scanned = scan_tracked(root, entries)
    assert findings == [], "nothing outside the tree, behind a link or over the limit was read"
    assert len(not_scanned) == 4
    joined = "\n".join(not_scanned)
    assert f"{SCAN_PREFIX}/a/link-to-outside: not a regular file (git mode 120000)" in joined
    assert f"{SCAN_PREFIX}/a/submodule: not a regular file (git mode 160000)" in joined
    assert "big.txt: " in joined and "over the product scanner's size limit" in joined
    assert "ok.txt" not in joined
    assert f"outside-secret.txt: resolves outside {SCAN_PREFIX}/" in joined


def test_a_working_tree_link_out_of_the_tree_is_not_followed(tmp_path):
    lines = _synthetic()
    root = tmp_path / "repo"
    entries = _write_tree(root, {f"{SCAN_PREFIX}/a/ok.txt": "value = 1"})
    outside = tmp_path / "outside-secret.txt"
    outside.write_bytes((lines["github_token"] + "\n").encode("utf-8"))
    link = root / SCAN_PREFIX / "a" / "looks-regular.txt"
    try:
        os.symlink(str(outside), str(link))
    except (OSError, NotImplementedError):
        pytest.skip("this host does not let the test create a symbolic link")
    findings, not_scanned = scan_tracked(
        root, entries + [("100644", f"{SCAN_PREFIX}/a/looks-regular.txt")])
    assert findings == []
    assert not_scanned == [f"{SCAN_PREFIX}/a/looks-regular.txt: not a regular file in the working tree"]


def test_an_unreadable_input_is_reported(tmp_path, monkeypatch):
    entries = _write_tree(tmp_path, {f"{SCAN_PREFIX}/a/locked.txt": _synthetic()["sk_style_key"]})
    import builtins
    real_open = builtins.open

    def refuse(file, *a, **k):
        if str(file).endswith("locked.txt"):
            raise PermissionError("denied")
        return real_open(file, *a, **k)

    monkeypatch.setattr(builtins, "open", refuse)
    findings, not_scanned = scan_tracked(tmp_path, entries)
    assert findings == []
    assert not_scanned == [f"{SCAN_PREFIX}/a/locked.txt: unreadable (PermissionError)"]


@pytest.mark.parametrize("bad", [
    {"path": "01-CORE-ENGINE/tests/*.py", "kind": "k", "line_sha256": "0" * 64, "reason": "r"},
    {"path": "tests/x.py", "kind": "k", "line_sha256": "0" * 64, "reason": "r"},
    {"path": "01-CORE-ENGINE/../x.py", "kind": "k", "line_sha256": "0" * 64, "reason": "r"},
    {"path": "01-CORE-ENGINE/x.py", "kind": "k", "line_sha256": "0" * 64, "reason": " "},
    {"path": "01-CORE-ENGINE/x.py", "kind": "k", "line_sha256": "ABC", "reason": "r"},
    {"path": "01-CORE-ENGINE/x.py", "kind": "k", "line_sha256": "0" * 64},
    {"path": "01-CORE-ENGINE/x.py", "kind": "k", "line_sha256": "0" * 64, "reason": "r", "line": 3},
])
def test_allowlist_refuses_patterns_missing_reasons_and_inexact_entries(tmp_path, bad):
    path = tmp_path / "allow.json"
    path.write_bytes(json.dumps({"entries": [bad]}).encode("utf-8"))
    with pytest.raises(AssertionError):
        load_allowlist(path)
    path.write_bytes(json.dumps({"entries": [
        {"path": "01-CORE-ENGINE/x.py", "kind": "k", "line_sha256": "0" * 64, "reason": "r"}] * 2
    }).encode("utf-8"))
    with pytest.raises(AssertionError):
        load_allowlist(path)
