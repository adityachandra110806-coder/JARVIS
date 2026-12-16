"""Check every `path:line[-line]` citation in the Council-facing drafts against the current repo."""
import glob
import os
import re

REPO = r"C:\Users\<user>\Downloads\jarvis-h0"
A = r"C:\Users\<user>\Downloads\jarvis-audit-2026-09-25"
docs = glob.glob(os.path.join(A, "followups", "prep", "*.md")) + glob.glob(os.path.join(A, "followups", "review", "*.md"))
pat = re.compile(r"`?((?:core|security|infrastructure|capabilities|tools|tests|configs)/[\w./-]+\.(?:py|json|ini)|[A-Z_]+\.md):(\d+)(?:[-,](\d+))?")
bad, ok = [], 0
for d in sorted(docs):
    text = open(d, encoding="utf-8").read()
    for m in pat.finditer(text):
        path, a, b = m.group(1), int(m.group(2)), m.group(3)
        full = os.path.join(REPO, path.replace("/", os.sep))
        if not os.path.exists(full):
            bad.append((os.path.basename(d), m.group(0), "FILE MISSING"))
            continue
        n = sum(1 for _ in open(full, encoding="utf-8", errors="replace"))
        hi = int(b) if b and int(b) > a else a
        if a < 1 or hi > n:
            bad.append((os.path.basename(d), m.group(0), f"LINE OUT OF RANGE (file has {n})"))
        else:
            ok += 1
print(f"citations checked: {ok + len(bad)}  ok: {ok}  bad: {len(bad)}")
for x in bad:
    print("  ", x)
