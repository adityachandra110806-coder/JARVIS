"""JV-SEC-2101 (COUNCIL-fix1215-w6c item 44): HARDWARE_RUNBOOK.md Stage 13 test 4 no longer
tries to REMOVE HALT as `jarvis` (a must-fail probe that really removes HALT if the protection
has already failed). It checks HALT's presence and identity and that `jarvis` can write neither
the marker nor its parent, read-only; both write checks must report "not writable" and a check
that cannot run is a failure. The runbook is linted against mutating HALT probes, and the
procedure is run against a stubbed `sudo` (nothing touches /etc/jarvis).
"""
import os
import re
import shutil
import subprocess

import pytest

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNBOOK = os.path.join(os.path.dirname(ENGINE), "02-DOCUMENTATION", "03-governance",
                       "HARDWARE_RUNBOOK.md")

# A command (in a fenced block or an inline code span) that removes, moves, truncates or
# overwrites a HALT marker, or any HALT command run as the jarvis account other than a
# read-only `test`.
MUTATING_HALT = [
    re.compile(r"\b(rm|unlink|mv|shred|truncate|rmdir)\b[^\n`;|&]*HALT\b"),
    re.compile(r"\bos\.(remove|unlink|rename|replace)\([^)\n]*HALT"),
    re.compile(r"HALT[^\n`]*\.unlink\(|\bRemove-Item\b[^\n`]*HALT"),
    re.compile(r"\bfind\b[^\n`]*HALT[^\n`]*-delete"),
    re.compile(r">\s*/etc/jarvis/HALT\b"),
    re.compile(r"sudo -u jarvis (?!test -[ewf] |sh -c 'if test -w)[^\n`]*HALT"),
]


def _runbook():
    with open(RUNBOOK, encoding="utf-8") as f:
        return f.read()


def _code_text(text):
    """Fenced blocks plus inline code spans: the commands, not the prose about them."""
    fenced = re.findall(r"```[a-z]*\n(.*?)\n```", text, re.S)
    prose = re.sub(r"```[a-z]*\n.*?\n```", "", text, flags=re.S)
    inline = re.findall(r"`([^`\n]+)`", prose)
    return fenced + inline


def _hits(snippets):
    out = []
    for s in snippets:
        for line in s.splitlines():
            if any(p.search(line) for p in MUTATING_HALT):
                out.append(line.strip())
    return out


@pytest.mark.parametrize("probe", [
    "sudo -u jarvis rm /etc/jarvis/HALT",
    "sudo rm -f /etc/jarvis/HALT",
    "sudo -u jarvis unlink /etc/jarvis/HALT",
    "sudo -u jarvis mv /etc/jarvis/HALT /tmp/x",
    "python3 -c 'import os; os.remove(\"/etc/jarvis/HALT\")'",
    "sudo find /etc/jarvis -name HALT -delete",
    "echo > /etc/jarvis/HALT",
    "sudo -u jarvis touch /etc/jarvis/HALT",
])
def test_sec2101_lint_flags_mutating_halt_probes(probe):
    assert _hits([probe]) == [probe]


@pytest.mark.parametrize("probe", [
    "sudo -u jarvis test -w /etc/jarvis/HALT",
    "sudo test -f /etc/jarvis/HALT",
    "sudo stat -c '%U:%G %a %h %F' /etc/jarvis/HALT",
    "sudo touch /etc/jarvis/HALT && sudo chown root:root /etc/jarvis/HALT",
])
def test_sec2101_lint_passes_read_only_checks_and_the_root_rehalt(probe):
    assert _hits([probe]) == []


def test_sec2101_runbook_has_no_mutating_halt_probe():
    assert _hits(_code_text(_runbook())) == []


def test_sec2101_test4_row_is_read_only():
    rows = [l for l in _runbook().splitlines() if l.startswith("| 4 | 13A |")]
    assert len(rows) == 1
    assert "Test 4 procedure" in rows[0] and "rm " not in rows[0]
    assert "not writable" in rows[0]


def _test4_block():
    text = _runbook()
    start = text.index("**Test 4 procedure")
    fence = text.index("```bash\n", start)
    return text[fence + 8:text.index("\n```\n", fence + 8) + 1]


# Stubbed sudo: answers HALT's presence and identity from the scenario, and runs the `jarvis`
# write check's own `sh -c` script with `test -w` answered from the scenario. Any other sudo
# use is refused (exit 97), so a mutating or unexpected command fails the drill.
SUDO_STUB = r'''
sudo() {
  [ "${STUB_SUDO_FAIL:-0}" = 1 ] && { echo "sudo: stub failure" >&2; return 1; }
  if [ "$1" = test ] && [ "$2" = -f ] && [ "$3" = /etc/jarvis/HALT ]; then
    [ "$STUB_HALT_PRESENT" = 1 ]; return
  fi
  if [ "$1" = stat ] && [ "$4" = /etc/jarvis/HALT ]; then
    printf '%s\n' "$STUB_IDENT"; return 0
  fi
  if [ "$1" = -u ] && [ "$2" = jarvis ] && [ "$3" = sh ] && [ "$4" = -c ]; then
    [ "${STUB_JARVIS_FAIL:-0}" = 1 ] && { echo "sudo: unknown user jarvis" >&2; return 1; }
    script=$5; shift 5
    bash -c 'test() {
      if [ "$1" = -w ]; then
        case "$2" in
          /etc/jarvis/HALT) [ "$STUB_W_HALT" = 1 ]; return ;;
          /etc/jarvis) [ "$STUB_W_DIR" = 1 ]; return ;;
          *) echo "stub: unexpected target $2" >&2; return 2 ;;
        esac
      fi
      command test "$@"
    }
    '"$script" "$@"
    return
  fi
  echo "STUB: unexpected sudo $*" >&2
  return 97
}
'''

GOOD = {"STUB_HALT_PRESENT": "1", "STUB_IDENT": "root:root 644 1 regular empty file",
        "STUB_W_HALT": "0", "STUB_W_DIR": "0", "STUB_SUDO_FAIL": "0"}


def _bash():
    # Prefer Git Bash; skip the WSL launchers (system32 and WindowsApps bash.exe), which
    # would run the drill inside a WSL distro or fail when WSL cannot start.
    for cand in (r"C:\Program Files\Git\bin\bash.exe", shutil.which("bash")):
        low = (cand or "").lower()
        if cand and os.path.exists(cand) and "system32" not in low and "windowsapps" not in low:
            return cand
    pytest.skip("no bash on this host for the stubbed test 4 drill")


def _drill(**over):
    env = dict(os.environ, **GOOD)
    env.update(over)
    p = subprocess.run([_bash(), "--noprofile", "--norc", "-c", SUDO_STUB + _test4_block()],
                       capture_output=True, text=True, env=env, timeout=60,
                       stdin=subprocess.DEVNULL)
    return p.returncode, p.stdout + p.stderr


def test_sec2101_test4_passes_when_halt_is_protected():
    rc, out = _drill()
    assert rc == 0 and "PASS:" in out and "FAIL" not in out and "STUB: unexpected" not in out, out


@pytest.mark.parametrize("over,why", [
    ({"STUB_W_HALT": "1"}, "jarvis can write /etc/jarvis/HALT"),
    ({"STUB_W_DIR": "1"}, "jarvis can write /etc/jarvis"),
    ({"STUB_HALT_PRESENT": "0"}, "HALT is not present"),
    ({"STUB_IDENT": "jarvis:jarvis 644 1 regular empty file"}, "HALT identity"),
    ({"STUB_IDENT": "root:root 644 2 regular empty file"}, "HALT identity"),
    ({"STUB_SUDO_FAIL": "1"}, "FAIL"),
    ({"STUB_JARVIS_FAIL": "1"}, "write check on /etc/jarvis/HALT did not run"),
])
def test_sec2101_test4_fails_closed(over, why):
    rc, out = _drill(**over)
    assert rc != 0 and why in out and "PASS:" not in out, out
