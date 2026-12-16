"""COUNCIL-fix1215-w6a K1 deploy items (owner Decision 68): static regressions for the Night Shift
and WSL deploy scripts. Nothing here runs a script on a host (UNVERIFIED-ON-HOST)."""
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[3]
pytestmark = pytest.mark.skipif(not (ROOT / "deploy" / "nightshift").is_dir(),
                                reason="root deploy/nightshift absent (deployed JARVIS_APP layout)")
NS = ROOT / "deploy" / "nightshift"
WSL = ROOT / "deploy" / "wsl"


def _text(path):
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def _function(text, name):
    start = text.index(f"\n{name}() {{")
    end = text.index("\n}\n", start)
    return text[start:end + 3]


# --------------------------------------------------------------------------- item 46: JV-SEC-951


def test_sec951_every_fingerprint_git_call_carries_ac7_hardening():
    body = _function(_text(NS / "run-acceptance.sh"), "fingerprint")
    gits = [ln for ln in body.splitlines() if re.search(r"\bgit\s+(-c|\"|-C)", ln)
            and not ln.lstrip().startswith("#")]   # every git INVOCATION (not prose)
    assert len(gits) == 2, gits                 # rev-parse HEAD and status --porcelain
    for ln in gits:
        assert 'ns_as_jarvis git "${AC7_HARD[@]}" -C "$REPO" ' in ln, ln
        assert "safe.directory" not in ln, ln   # it comes from AC7_HARD now
    assert any("rev-parse HEAD" in ln for ln in gits) and any("status --porcelain=v1" in ln for ln in gits)


def test_sec951_fingerprint_failure_handling_is_preserved():
    body = _function(_text(NS / "run-acceptance.sh"), "fingerprint")
    # the hardening is computed for $REPO first and a failure fails the fingerprint (fail closed)
    first = body.index('ac7_hardening "$REPO"')
    assert first < body.index("ns_as_jarvis git ")
    assert re.search(r'ac7_hardening "\$REPO" \|\| \{[^}]*return 1; \}', body), body
    assert body.count("|| return 1") >= 3      # python fingerprint, rev-parse and status
    assert '} > "$1" 2>&1' in body
