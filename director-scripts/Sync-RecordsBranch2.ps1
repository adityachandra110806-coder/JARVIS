# Sync-RecordsBranch.ps1 (Claude, 2026-11-28): copy the current decision-prep drafts and session records
# into the records branch worktree, commit only if something changed, and push that branch (never master).
# Owner request 2026-11-28: "push everything into Git, not into the main ... on time ... organized".
$ErrorActionPreference = 'Continue'   # git prints CRLF warnings on stderr; not errors
$w   = 'D:\jarvis-work\decision-prep'
$br  = 'records/decision-prep-2026-11-28'
$d   = "$w\04-AUDIT-AND-VERIFICATION\decision-prep-2026-11-28"
$dl  = 'C:\Users\DELL\Downloads'
$fu  = "$dl\jarvis-audit-2026-09-25\followups"
if ((git -C $w rev-parse --abbrev-ref HEAD) -ne $br) { "ABORT: worktree not on $br"; exit 4 }
Copy-Item "$fu\wave1-2026-11-28\*" "$d\wave1-drafts\" -Force
New-Item -ItemType Directory -Force "$d\wave2-2026-12-03" | Out-Null; Get-ChildItem "$fu\wave2-2026-12-03" -Directory | ForEach-Object { New-Item -ItemType Directory -Force "$d\wave2-2026-12-03\$($_.Name)" | Out-Null; Get-ChildItem $_.FullName -File -Include PROMPT.md,RESULT.md -Recurse | Copy-Item -Destination "$d\wave2-2026-12-03\$($_.Name)\" -Force }; Copy-Item "$fu\wave2-2026-12-03\*.ps1" "$d\wave2-2026-12-03\" -Force
$rec = 'JARVIS-DECISION-PACKS-2026-11-27.md','JARVIS-OPEN-DECISIONS-2026-11-27.md','JARVIS-RESUME-2026-11-28.md',
       'JARVIS-PROGRESS-LOG-2026-11-28.md','JARVIS-G6-ROUTE-SKILL-PROPOSED-TEXT-2026-11-28.md',
       'JARVIS-H0-LETTER-TO-REVIEWER-REDRAFT-2026-11-28.md','JARVIS-I8-MOOT-CHECK-2026-11-28.md',
       'JARVIS-F6-DOCS-CHAIN-ASSESSMENT-2026-11-28.md','JARVIS-HOW-TO-NOTES-2026-11-28.md','JARVIS-MERGE-GUIDE-FOR-JAVED-2026-11-29.md','JARVIS-MESSAGE-TO-JAVED-2026-11-29.md'
foreach ($f in $rec) { if (Test-Path "$dl\$f") { Copy-Item "$dl\$f" "$d\records\" -Force } }
Get-ChildItem $dl -Filter 'JARVIS-RESUME-*.md' | Where-Object { $_.LastWriteTime -gt (Get-Date).Date } | Copy-Item -Destination "$d\records\" -Force
Copy-Item "$fu\DRAFT-DECISION-SS183-F132-SCOPE-r7-2026-11-28.md" "$d\records\" -Force
# Secret scan before anything is committed.
$hit = Select-String -Path (Get-ChildItem $d -Recurse -File).FullName -Pattern '(ghp_|github_pat_|sk-[A-Za-z0-9]{20}|BEGIN (RSA|OPENSSH|PRIVATE)|password\s*[:=]|api[_-]?key\s*[:=]|@srmap|passphrase\s*[:=])'
if ($hit) { "ABORT: possible secret in $($hit[0].Filename):$($hit[0].LineNumber)"; exit 5 }
git -C $w add -A 2>$null
if (-not (git -C $w status --porcelain)) { "$(Get-Date -Format HH:mm) no changes"; exit 0 }
$mf = "$env:TEMP\sync-records-msg.txt"
[IO.File]::WriteAllText($mf, "records: refresh decision prep + wave2 snapshot ($(Get-Date -Format 'HH:mm'))`n`nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`n", (New-Object Text.UTF8Encoding $false))
git -C $w commit -q -F $mf
git -C $w push -q origin "refs/heads/${br}:refs/heads/$br" 2>&1 | Out-Null
"$(Get-Date -Format HH:mm) pushed $(git -C $w log -1 --format=%h) to $br (exit $LASTEXITCODE)"
