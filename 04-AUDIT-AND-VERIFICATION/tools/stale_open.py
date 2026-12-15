"""For each OPEN FINDINGS row: when was it added, which files does it cite, and which later commits touched them."""
import os
import re
import subprocess

REPO = r"C:\Users\<user>\Downloads\jarvis-h0"
env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")


def git(*a):
    return subprocess.run(["git", *a], cwd=REPO, capture_output=True, text=True, encoding="utf-8", env=env).stdout


tracked = set(git("ls-files").split("\n"))
rows = [l for l in open(os.path.join(REPO, "FINDINGS.md"), encoding="utf-8").read().splitlines() if re.match(r"^\| F-\d+", l)]
out = []
for l in rows:
    parts = [p.strip() for p in l.split("|")]
    fid, status = parts[1], parts[-2]
    if "OPEN" not in status or "FIXED" in status:
        continue
    added = git("log", "--reverse", "--format=%h %ad", "--date=short", "-S", f"| {fid} |", "--", "FINDINGS.md").split("\n")[0]
    added_hash = added.split(" ")[0] if added else ""
    cited = sorted({m for m in re.findall(r"`?((?:core|security|infrastructure|capabilities|tools|tests|configs)/[\w./-]+\.(?:py|json|ini|md))", l) if m in tracked})
    later = []
    if added_hash and cited:
        log = git("log", "--format=%h %ad %s", "--date=short", f"{added_hash}..HEAD", "--", *cited)
        later = [x for x in log.split("\n") if x]
    mentions = git("log", "--format=%h", f"{added_hash}..HEAD", "--grep", fid).split() if added_hash else []
    out.append((fid, added, cited, later, mentions))

for fid, added, cited, later, mentions in out:
    print(f"{fid}  added={added}  cited={len(cited)}  later_commits_touching_cited={len(later)}  commits_mentioning_id={len(mentions)}")
    for c in later[:4]:
        print("      ", c[:110])
