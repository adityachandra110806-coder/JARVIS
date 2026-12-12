# Log-Progress-5min.ps1 (Claude, 2026-11-28) - appends a state snapshot to the progress log every 5 minutes.
# Read-only on all repos. Runs as its own process so it works while the Claude session is busy.
# Stop: create D:\jarvis-work\scripts\STOP-PROGRESS-LOG (or kill the process).
param([string]$Log = 'C:\Users\DELL\Downloads\JARVIS-PROGRESS-LOG-2026-11-28.md', [int]$Minutes = 5)
$stop = 'D:\jarvis-work\scripts\STOP-PROGRESS-LOG'
$cx   = 'C:\Users\DELL\Downloads\jarvis-audit-2026-09-25\followups\codex-2026-11'
$utf8 = New-Object System.Text.UTF8Encoding($false)
$startedAt = Get-Date
while (-not (Test-Path $stop)) {
  $wts = Get-ChildItem 'D:\jarvis-work' -Directory | Where-Object { Test-Path (Join-Path $_.FullName '.git') }  # rescanned each cycle (2026-11-28)
  $sb = New-Object System.Text.StringBuilder
  [void]$sb.AppendLine("")
  [void]$sb.AppendLine("## $(Get-Date -Format 'yyyy-MM-dd HH:mm') - auto snapshot")
  foreach ($w in $wts) {
    $p = $w.FullName
    $head = git -C $p log -1 --format='%h %s' 2>$null
    $dirty = (git -C $p status --porcelain 2>$null | Measure-Object).Count
    $br = git -C $p rev-parse --abbrev-ref HEAD 2>$null
    $up = git -C $p rev-parse --abbrev-ref '@{u}' 2>$null
    $track = if ($up) { (git -C $p rev-list --left-right --count "$up...HEAD" 2>$null) -replace '\s+', ' behind/ahead ' } else { 'no upstream (unpushed)' }
    [void]$sb.AppendLine("- $($w.Name) [$br] $head | dirty files: $dirty | $track")
  }
  Get-ChildItem $cx -Directory | Where-Object { $_.LastWriteTime -gt $startedAt.AddHours(-1) } | ForEach-Object {
    $log = Join-Path $_.FullName 'run.log'
    $last = if (Test-Path $log) { Get-Content $log -Tail 1 } else { '' }
    $st = if ($last -like 'RUNNER: DONE*') { $last + ' :: ' + ((Get-Content (Join-Path $_.FullName 'RESULT.md') -Tail 1 -EA SilentlyContinue) -join '') } else { 'RUNNING' }
    [void]$sb.AppendLine("- codex $($_.Name): $st")
  }
  Get-ChildItem 'D:\jarvis-work\logs-2026-11-28' -File -EA SilentlyContinue | Where-Object { $_.LastWriteTime -gt (Get-Date).AddMinutes(-$Minutes - 1) } | ForEach-Object {
    [void]$sb.AppendLine("- test log $($_.Name): $((Get-Content $_.FullName -Tail 1) -join '')")
  }
  [IO.File]::AppendAllText($Log, $sb.ToString(), $utf8)
  Start-Sleep -Seconds ($Minutes * 60)
}
[IO.File]::AppendAllText($Log, "`r`n## $(Get-Date -Format 'yyyy-MM-dd HH:mm') - auto snapshot loop stopped (stop file)`r`n", $utf8)
