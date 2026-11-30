"""PreToolUse hook (matcher: PowerShell|Bash). Reads the hook JSON on stdin; exit 2 + stderr message = block the call.
Blocks: (a) git checkout/restore/reset/stash touching HANDOVER.md, or a bare 'git checkout --' (no path);
(b) codex-companion.mjs 'task' without '--model gpt-6-sol'; (c) a PowerShell function named H (Get-History alias)."""
import json, re, sys

try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(0)
cmd = (data.get("tool_input") or {}).get("command") or ""
# Executable text: drop quoted string literals (data, e.g. notes being written), but keep the body of `cmd /c "..."`,
# which IS executed. Here-strings (@' '@ / @" "@) are data too.
_CMDC = re.compile(r'cmd(?:\.exe)?\s+/c\s+"((?:[^"]|"")*)"', re.I)
kept = " ; ".join(m.group(1).replace('""', '"') for m in _CMDC.finditer(cmd))
code = re.sub(r"@'.*?'@|@\".*?\"@", " ", cmd, flags=re.S)
code = re.sub(r"'[^'\n]*'|\"[^\"\n]*\"", " ", code) + " ; " + kept
problems = []
if re.search(r"git\b[^\n|;]*\b(checkout|restore|reset|stash)\b[^\n|;]*HANDOVER\.md", code, re.I):
    problems.append("git checkout/restore/reset/stash on HANDOVER.md is forbidden (mixed LF/CRLF, autocrlf=true; it rewrites or destroys the file)")
if re.search(r"git\s+checkout\s+--\s*($|[;|&])", code):
    problems.append("bare 'git checkout --' reverts uncommitted work; run git status first and name paths explicitly")
if re.search(r"codex-companion\.mjs\W*\s+task\s", code) and not re.search(r"--model\s+gpt-6-sol\b", cmd):
    problems.append("Codex task without '--model gpt-6-sol' (the user's rule since 2026-10-03)")
if re.search(r"\bfunction\s+H\s*[({]", code):
    problems.append("PowerShell function named 'H' resolves to the Get-History alias; use a descriptive name")
if problems:
    sys.stderr.write("BLOCKED by guard_commands.py: " + "; ".join(problems) + "\n")
    sys.exit(2)
sys.exit(0)
