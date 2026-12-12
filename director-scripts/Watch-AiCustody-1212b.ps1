# Owner Decision 53/54 (2026-12-12): auto-run Write-AiCustody-1212.ps1 for each NEW real (non-dryrun) custodian request.
param([int]$Hours = 14)
$start = Get-Date; $deadline = $start.AddHours($Hours); $done = @{}
$log = 'D:\jarvis-work\b6r1\AI-CUSTODY-LOG.txt'
while ((Get-Date) -lt $deadline) {
  $reqs = Get-ChildItem D:\jarvis-work\b6r1\vmproof\runs -Directory -ErrorAction SilentlyContinue | ForEach-Object { Get-Item (Join-Path $_.FullName 'CUSTODIAN-INSTRUCTIONS.txt') -ErrorAction SilentlyContinue } |
    Where-Object { $_.LastWriteTime -gt $start -and $_.FullName -notmatch 'dryrun' }
  foreach ($r in $reqs) {
    $dir = $r.DirectoryName
    if ($done[$dir] -or (Test-Path (Join-Path $dir 'custodian-confirmation.txt'))) { $done[$dir] = $true; continue }
    try { $out = & D:\jarvis-work\scripts\Write-AiCustody-1212.ps1 -RunDir $dir } catch { $out = "FAILED $dir : $($_.Exception.Message)" }
    Add-Content $log -Encoding utf8 -Value "$(Get-Date -Format s) $out"
    $out
    $done[$dir] = $true
  }
  Start-Sleep 10
}
'WATCH END'
