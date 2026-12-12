"""Count open findings in FINDINGS.md (Claude, 2026-11-28) to check the triage table's numbers.

Usage: python -I count_open_findings.py <FINDINGS.md>
Rows: '| F-NNN | summary | severity | evidence | disposition |' (disposition = last cell).
P0 sections: headings containing an F-NNN id with a '**Current disposition**' field.
"""
import collections
import re
import sys

OPEN_PREFIXES = ("OPEN", "WAITING_FOR_COUNCIL", "WAITING_FOR_INDEPENDENT_REVIEW", "PARTIALLY ADDRESSED")


def clean(cell):
    return re.sub(r"^[\s*_`]+", "", cell).strip()


text = open(sys.argv[1], encoding="utf-8").read()
rows = {}
for line in text.splitlines():
    m = re.match(r"^\|\s*(F-\d{3})\s*\|", line)
    if not m:
        continue
    cells = [c for c in line.strip().strip("|").split("|")]
    if len(cells) < 5:
        continue
    fid = m.group(1)
    rows.setdefault(fid, (clean(cells[2]), clean(cells[-1])))

p0 = {}
for m in re.finditer(r"^#+[^\n]*?(F-\d{3})[^\n]*\n(.*?)(?=^#+ |\Z)", text, re.S | re.M):
    fid, body = m.group(1), m.group(2)
    d = re.search(r"\*\*Current disposition[^*]*\*\*\s*:?\s*(.+)", body)
    if d and fid not in rows:
        p0[fid] = ("P0", clean(d.group(1)))

allrows = {**rows, **p0}
opened = {k: v for k, v in allrows.items() if v[1].upper().startswith(OPEN_PREFIXES)}
by_disp = collections.Counter()
for k, (sev, disp) in opened.items():
    up = disp.upper()
    key = next(p for p in OPEN_PREFIXES if up.startswith(p))
    if key == "OPEN":
        key = "OPEN candidate" if up.startswith("OPEN CANDIDATE") else "OPEN (plain)"
    by_disp[key] += 1


def sev_bin(s):
    s2 = s.lower()
    for b in ("p0", "high", "medium", "low", "informational", "unknown", "pending review", "pending"):
        if s2.startswith(b):
            return b
    return "other:" + s[:30]


by_sev = collections.Counter(sev_bin(v[0]) for v in opened.values())
print("table rows parsed:", len(rows), "| P0 sections parsed:", len(p0))
print("OPEN-family total:", len(opened))
for k, v in sorted(by_disp.items()):
    print("  disposition", k, v)
for k, v in sorted(by_sev.items()):
    print("  severity", k, v)
print("P0 ids:", sorted(p0))
print("WAITING/PARTIAL ids:", sorted(k for k, v in opened.items() if not v[1].upper().startswith("OPEN")))
