# Sync-Wave4-Records.ps1 (Claude, 2026-12-06): copy the wave4 followups folder and the 12-06 roadmap /
# open-decisions files into the JARVIS-GOVERNANCE records branch worktree, run the same secret / personal-data
# scan as Sync-RecordsBranch-Private.ps1, commit only if something changed, and push that branch (never master).
# Owner-approved wave4 plan 2026-12-06 (WP5/WP6 records sync).
$ErrorActionPreference = 'Continue'
$w  = 'D:\jarvis-work\decision-prep'
$br = 'records/decision-prep-2026-11-28'
$d  = "$w\04-AUDIT-AND-VERIFICATION\decision-prep-2026-11-28"
$dl = 'C:\Users\DELL\Downloads'
$src = "$dl\jarvis-audit-2026-09-25\followups\wave4-2026-12-06"
if ((git -C $w rev-parse --abbrev-ref HEAD) -ne $br) { "ABORT: worktree not on $br"; exit 4 }
New-Item -ItemType Directory -Force "$d\wave4-2026-12-06" | Out-Null
Copy-Item "$src\*" "$d\wave4-2026-12-06\" -Recurse -Force
$src5 = "$dl\jarvis-audit-2026-09-25\followups\wave5-2026-12-07"; if (Test-Path $src5) { New-Item -ItemType Directory -Force "$d\wave5-2026-12-07" | Out-Null; Copy-Item "$src5\*" "$d\wave5-2026-12-07\" -Recurse -Force }
foreach ($f in 'JARVIS-OPEN-DECISIONS-2026-11-27.md','JARVIS-ROADMAP-2026-12-06.md','JARVIS-MERGE-GUIDE-FOR-JAVED-2026-12-21.md') { if (Test-Path "$dl\$f") { Copy-Item "$dl\$f" "$d\records\" -Force } }
$hit = Get-ChildItem -Recurse -File $d | Select-String -Pattern '(ghp_|github_pat_|gho_|sk-[A-Za-z0-9]{20}|BEGIN (RSA|OPENSSH|PRIVATE)|password\s*[:=]|api[_-]?key\s*[:=]|@srmap|passphrase\s*[:=]|(?<![A-Za-z0-9._%+-])[A-Za-z0-9][A-Za-z0-9._%+-]*@(?!noreply\.)(?![A-Za-z0-9.%-]*\.(?:service|socket|timer|target|mount|path)\b)[A-Za-z0-9-]+\.[A-Za-z.]{2,}|\+91[ -]?[6-9]\d{9})'
if ($hit) { "ABORT: possible secret in $($hit[0].Path):$($hit[0].LineNumber)"; exit 5 }
git -C $w add -A 2>$null
if (-not (git -C $w status --porcelain)) { "no changes"; exit 0 }
$mf = "$env:TEMP\sync-wave4-msg.txt"
[IO.File]::WriteAllText($mf, "records: wave4 2026-12-06 (Claude-only wave: tracker, F-093 NTI proposal r1/r2/r2a + Council rulings, record corrections)`n`nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`n", (New-Object Text.UTF8Encoding $false))
git -C $w commit -q -F $mf
git -C $w push -q governance "refs/heads/${br}:refs/heads/$br" 2>&1 | Out-Null
"pushed $(git -C $w log -1 --format=%h) to $br (exit $LASTEXITCODE)"
