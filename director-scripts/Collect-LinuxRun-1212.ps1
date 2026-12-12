param([string]$Label = 'b6r1-final-3dd8b5b', [switch]$Collect)
# Director 2026-12-12: the Venv2 host poller was reaped for low memory; the guest driver (nohup setsid) keeps running.
# Same steps as Invoke-CloneTests-Venv2.ps1 lines 231-260, run in the foreground. Only touches the jarvis-lnx-<label> clone.
$ErrorActionPreference = 'Stop'
$VB = 'C:\Program Files\Oracle\VirtualBox\VBoxManage.exe'
$Port = 2222
$SSHO = '-i D:\jarvis-vm\access\id_ed25519 -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=30 -o UserKnownHostsFile=D:\jarvis-vm\access\known_hosts_cleanbase'
$Clone = "jarvis-lnx-$Label"
if ($Clone -notmatch '^jarvis-lnx-') { throw 'refusing: not a jarvis-lnx clone' }
$Root = "D:\jarvis-work\linux-runs\$Label"; $Out = "$Root\out"; $Tmp = "$Root\tmp"
$log = "$Root\runner.log"
function Write-Log($m) { $l = "$(Get-Date -Format o) $m"; Add-Content $log -Encoding utf8 -Value $l; $l }
function Invoke-Guest($cmdline, $outFile) { cmd /c "ssh $SSHO -p $Port jarvisadmin@127.0.0.1 `"$cmdline`" > `"$outFile`" 2>&1 < NUL"; $LASTEXITCODE }
function Get-Guest($remote, $local) { $o = "$Tmp\scp-last.txt"; cmd /c "scp $SSHO -P $Port jarvisadmin@127.0.0.1:$remote `"$local`" > `"$o`" 2>&1 < NUL"; if ($LASTEXITCODE -ne 0) { throw "scp from guest failed: $remote" } }
Invoke-Guest 'test -f lr/ALLDONE && echo yes; tail -2 lr/out/driver.log' "$Tmp\poll.txt" | Out-Null
$p = Get-Content -Raw "$Tmp\poll.txt"
if ($p -notmatch '(?m)^yes') { "NOT DONE: $p"; return }
if (-not $Collect) { "DONE (run again with -Collect): $p"; return }
Write-Log "driver ALLDONE (collected by Collect-LinuxRun-1212.ps1 after the host poller was reaped for low memory)"
Invoke-Guest 'cd lr/out && ls -1' "$Tmp\ls.txt" | Out-Null
$files = Get-Content "$Tmp\ls.txt" | Where-Object { $_ -match '^[A-Za-z0-9_.-]+$' }
foreach ($f in $files) { Get-Guest "lr/out/$f" "$Out\$f" }
$guest = @{}
foreach ($l in (Get-Content "$Out\guest-SHA256SUMS")) { $h, $n = $l -split '\s+\*?', 2; $guest[$n.Trim()] = $h.ToUpper() }
$bad = @(); foreach ($n in $guest.Keys) { if ((Get-FileHash "$Out\$n" -Algorithm SHA256).Hash -ne $guest[$n]) { $bad += $n } }
if ($bad -or $guest.Count -eq 0) { Write-Log "hash verification FAILED for: $($bad -join ', ') (clone kept)"; throw 'hash verification failed' }
Write-Log "hash verification PASS for $($guest.Count) guest output files"
$sums = Get-ChildItem $Out -File | Where-Object Name -ne 'SHA256SUMS.txt' | Sort-Object Name | ForEach-Object { "{0}  {1}" -f (Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower(), $_.Name }
[IO.File]::WriteAllText("$Out\SHA256SUMS.txt", (($sums -join "`n") + "`n"), (New-Object Text.UTF8Encoding($false)))
$st = (& $VB showvminfo $Clone --machinereadable | Select-String '^VMState=').ToString()
if ($st -notmatch 'poweroff') { & $VB controlvm $Clone poweroff | Out-Null; Write-Log "clone $Clone powered off (was $st)"; Start-Sleep 5 }
& $VB unregistervm $Clone --delete | Out-Null
Write-Log ("DELETED clone $Clone; still registered: {0}" -f [bool]((& $VB list vms) -match "`"$Clone`""))
Write-Log "=== end (collector)"
