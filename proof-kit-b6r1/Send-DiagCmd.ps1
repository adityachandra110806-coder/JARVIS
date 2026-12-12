param([Parameter(Mandatory)][string]$Id, [Parameter(Mandatory)][string]$Line, [double]$Minutes = 2.6)
# DIAG helper: drop <root>\cmd\<Id>.cmd (LF, no BOM) and wait for <Id>.done; print the result and the step's VERDICT/CENSUS lines.
$root = (Get-Content 'D:\jarvis-work\b6r1\vmproof\runs\DIAG-CURRENT-ROOT.txt' -Raw).Trim()
$c = Join-Path $root "cmd\$Id.cmd"; $d = Join-Path $root "cmd\$Id.done"
if (-not (Test-Path $c)) { [IO.File]::WriteAllText($c, "$Line`n", (New-Object Text.UTF8Encoding($false))) }
$deadline = (Get-Date).AddMinutes($Minutes)
while ((Get-Date) -lt $deadline -and -not (Test-Path $d)) { Start-Sleep 2 }
if (-not (Test-Path $d)) { "PENDING $Id"; exit 0 }
"DONE $Id : $((Get-Content $d -Raw).Trim())"
$o = Get-ChildItem (Join-Path $root 'out\steps') -Filter "*-D$Id.out" | Select-Object -First 1
if ($o) { Get-Content $o.FullName | Where-Object { $_ -match '^(VERDICT|CENSUS|STEPGROUP|SHOW)' } | ForEach-Object { $_.Substring(0, [Math]::Min(330, $_.Length)) } }
