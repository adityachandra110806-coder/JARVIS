# Sync-Records-1210.ps1 (Claude, 2026-12-10): copy of Sync-Wave4-Records.ps1 extended to the
# proto-2026-12-09 folder (prototype tracker + audit-2026-12-10) and the 12-10 merge guide/session files.
# Same secret / personal-data scan; commits only if something changed; pushes the records branch only
# (never master). Owner rule: records go to JARVIS-GOVERNANCE, no personal details.
$ErrorActionPreference = 'Continue'
$w  = 'D:\jarvis-work\decision-prep'
$br = 'records/decision-prep-2026-11-28'
$d  = "$w\04-AUDIT-AND-VERIFICATION\decision-prep-2026-11-28"
$dl = 'C:\Users\DELL\Downloads'
$fu = "$dl\jarvis-audit-2026-09-25\followups"
if ((git -C $w rev-parse --abbrev-ref HEAD) -ne $br) { "ABORT: worktree not on $br"; exit 4 }
if (git -C $w status --porcelain) { "ABORT: records worktree has uncommitted changes"; exit 6 }
foreach ($sub in 'wave4-2026-12-06', 'wave5-2026-12-07', 'proto-2026-12-09') {
    if (Test-Path "$fu\$sub") {
        New-Item -ItemType Directory -Force "$d\$sub" | Out-Null
        Copy-Item "$fu\$sub\*" "$d\$sub\" -Recurse -Force
    }
}
New-Item -ItemType Directory -Force "$d\records" | Out-Null
foreach ($f in 'JARVIS-OPEN-DECISIONS-2026-11-27.md', 'JARVIS-ROADMAP-2026-12-06.md', 'JARVIS-MERGE-GUIDE-FOR-JAVED-2026-12-21.md',
               'JARVIS-MERGE-GUIDE-2026-12-10.md', 'JARVIS-MERGE-GUIDE-2026-12-21.md', 'JARVIS-PROTOTYPE-MASTER-CHECKLIST-2026-12-09.md') {
    if (Test-Path "$dl\$f") { Copy-Item "$dl\$f" "$d\records\" -Force }
}
$hit = Get-ChildItem -Recurse -File $d | Select-String -Pattern '(ghp_[A-Za-z0-9]{20,}|github_pat_|gho_|sk-[A-Za-z0-9]{20}|BEGIN (RSA|OPENSSH|PRIVATE)|password\s*[:=]|api[_-]?key\s*[:=]|@srmap|passphrase\s*[:=]|(?<![A-Za-z0-9._%+-])[A-Za-z0-9][A-Za-z0-9._%+-]*@(?!noreply\.)(?![A-Za-z0-9.%-]*\.(?:service|socket|timer|target|mount|path)\b)[A-Za-z0-9-]+\.[A-Za-z.]{2,}|\+91[ -]?[6-9]\d{9})'
# Placeholder-only lines (a literal ... value, e.g. documenting a scanner test case) are not secrets.
$hit = @($hit | Where-Object { $_.Line -notmatch "(=\s*['""]\.\.\.['""])|(ghp_\.\.\.)" -or
                               ($_.Line -replace "(=\s*['""]\.\.\.['""])|(ghp_\.\.\.)", '') -match '(ghp_[A-Za-z0-9]{20,}|password\s*[:=]\s*[^\s.''""]|@srmap|\+91)' })
if ($hit) {
    "ABORT: possible secret/personal data in:"
    $hit | Select-Object -First 15 | ForEach-Object { "  $($_.Path):$($_.LineNumber): $($_.Line.Trim().Substring(0, [Math]::Min(140, $_.Line.Trim().Length)))" }
    git -C $w checkout -- . 2>$null; git -C $w clean -fdq 2>$null
    exit 5
}
git -C $w add -A 2>$null
if (-not (git -C $w status --porcelain)) { "no changes"; exit 0 }
$mf = "$env:TEMP\sync-1210-msg.txt"
[IO.File]::WriteAllText($mf, "records: 2026-12-10 prototype tracker + platform audit (8-area audit, fixes, review, owner decisions 1-10)`n`nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`n", (New-Object Text.UTF8Encoding $false))
git -C $w commit -q -F $mf
git -C $w push -q governance "refs/heads/${br}:refs/heads/$br" 2>&1 | Out-Null
"pushed $(git -C $w log -1 --format=%h) to $br (exit $LASTEXITCODE)"
