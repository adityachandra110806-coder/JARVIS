param([string[]]$Names = @('CUSTODIAN-INSTRUCTIONS.txt','READY-FOR-COMMANDS.txt','STOPPED.txt','TEARDOWN-DONE.txt'), [string]$DoneFile = '', [int]$Minutes = 30)
# DIAG helper: wait until one of the named files exists in the current diag run root (or a cmd .done file).
$deadline = (Get-Date).AddMinutes($Minutes)
while ((Get-Date) -lt $deadline) {
  $rf = 'D:\jarvis-work\b6r1\vmproof\runs\DIAG-CURRENT-ROOT.txt'
  if (Test-Path $rf) {
    $root = (Get-Content $rf -Raw).Trim()
    if ($DoneFile -and (Test-Path (Join-Path $root "cmd\$DoneFile"))) { "DONE $DoneFile : $(Get-Content (Join-Path $root "cmd\$DoneFile") -Raw)"; exit 0 }
    foreach ($n in $Names) { if (Test-Path (Join-Path $root $n)) { "EVENT $n in $root"; exit 0 } }
  }
  Start-Sleep 10
}
"TIMEOUT"
