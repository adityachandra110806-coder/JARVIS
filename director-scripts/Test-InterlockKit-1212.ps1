# Test-InterlockKit-1212.ps1 - throwaway-clone LIVE TEST of the interlock v2 proof kit's new shell and parsing
# (COUNCIL-b6r1-interlock-v2-r1 Condition 6: "Live-test the exact packaged shell and its failure paths on a separately
# authorized throwaway clone before the HALT-removal run"). Modelled on Test-V9Pid-1212.ps1 / Test-WSL2Probe-1212.ps1.
# Part 1 (t-static.sh, as jarvisadmin): bash -n on every new/changed guest script, python compile, the judge's 32
#   pure-parsing cases, il-lib pure functions, runbook Stage 9i / Stage 12 block extraction with the guest awk.
# r13: also the admission-only fixture (refusal paths, anchor observations, late flag), the Condition 2 inventory rule,
#   the Condition 6 strace claim-point harness and the Condition 3 stop-order proof (gd-stoporder.sh) on real systemd.
# Part 2 (t-live.sh, root via sudo): the EXACT packaged lib.sh + il-lib.sh functions against REAL systemd 255 journal
#   output, with a stand-in guarded unit (unit of record's HALT line + the commit's REVIEWED drop-in and alert template)
#   and two tiny fake helpers; failure paths included. NO JARVIS install, NO enrollment, NO writer. On the throwaway
#   clone it creates /etc/jarvis/RESTART_BLOCK and /etc/jarvis/HALT as plain files and never removes them.
# The clone (jarvis-lnx-iltest) is a linked clone of jarvis-cleanbase@clean-base and is deleted at the end.
# Director runs this; the author did not start any VM.
param(
  [string]$Repo = 'D:\jarvis-work\b6r1\final',
  [string]$Commit = '',                 # default: current tip of b6r1/integration-final
  [switch]$StaticOnly
)
$ErrorActionPreference = 'Continue'   # VBoxManage writes progress to stderr
$VB = 'C:\Program Files\Oracle\VirtualBox\VBoxManage.exe'
$Clone = 'jarvis-lnx-iltest'; $Port = 2222
$In = 'D:\jarvis-work\scripts\interlockkit-1212'
$Kit = 'D:\jarvis-work\b6r1\vmproof\guest'
$W = 'D:\jarvis-work\b6r1\pt\iltest'
$Pw = 'D:\jarvis-vm\access\vm-password-cleanbase.txt'
$SSHO = '-i D:\jarvis-vm\access\id_ed25519 -o BatchMode=yes -o ConnectTimeout=10 -o UserKnownHostsFile=D:\jarvis-vm\access\known_hosts_cleanbase'
$U8 = New-Object System.Text.UTF8Encoding($false)
if (-not $Commit) { $Commit = (& git -C $Repo rev-parse b6r1/integration-final).Trim() }
if ($Commit -notmatch '^[0-9a-f]{40}$') { throw "bad commit $Commit" }
New-Item -ItemType Directory -Force $W, "$W\kit" | Out-Null
# inputs: kit files (LF/no-BOM checked), the commit's runbook, reviewed drop-in, alert template, unit of record
$kitFiles = 'lib.sh','il-lib.sh','ilj.py','ilfix.py','probe_daemon.py','g27i-interlock.sh','v9-01i-interlock.sh','v9-03-release.sh',
  'jarvis-death-check-admit-fixture','g07i-interlock-linux.sh','gd-stoporder.sh','gd-alertctx.sh','il_alertctx.py'   # r13
foreach ($f in $kitFiles) { $b = [IO.File]::ReadAllBytes("$Kit\$f"); if ($b -contains 13 -or ($b.Length -ge 3 -and $b[0] -eq 0xEF)) { throw "CR/BOM in $f" }; Copy-Item "$Kit\$f" "$W\kit\$f" -Force }
foreach ($f in 't-static.sh','t-live.sh','t_ilj_cases.py') { $b = [IO.File]::ReadAllBytes("$In\$f"); if ($b -contains 13) { throw "CR in $f" }; Copy-Item "$In\$f" "$W\$f" -Force }
cmd /c "git -C `"$Repo`" show $($Commit):02-DOCUMENTATION/03-governance/HARDWARE_RUNBOOK.md > `"$W\runbook.md`"" ; if ($LASTEXITCODE) { throw 'runbook' }
cmd /c "git -C `"$Repo`" show $($Commit):01-CORE-ENGINE/deploy/cp0708/10-cp0708-interlock.conf > `"$W\10-cp0708-interlock.conf`"" ; if ($LASTEXITCODE) { throw 'drop-in' }
cmd /c "git -C `"$Repo`" show `"$($Commit):01-CORE-ENGINE/deploy/cp0708/jarvis-halt-alert@.service`" > `"$W\jarvis-halt-alert@.service`"" ; if ($LASTEXITCODE) { throw 'alert unit' }
cmd /c "git -C `"$Repo`" show $($Commit):deploy/systemd/jarvis-platform.service > `"$W\unit-of-record.service`"" ; if ($LASTEXITCODE) { throw 'unit of record' }
$sums = Get-ChildItem -Recurse -File $W | Where-Object { $_.Name -notmatch '^(result|ssh|scp|live-)' } | ForEach-Object { "{0}  {1}" -f (Get-FileHash -Algorithm SHA256 $_.FullName).Hash.ToLower(), $_.FullName.Substring($W.Length + 1) }
[IO.File]::WriteAllText("$W\inputs.sha256", (($sums -join "`n") + "`n"), $U8)
"commit $Commit; inputs in $W (inputs.sha256)"
if ((& $VB list runningvms)) { throw 'a VM is running; refusing' }
if ((& $VB list vms) -match "`"$Clone`"") { throw "$Clone exists; refusing" }
cmd /c "`"$VB`" clonevm jarvis-cleanbase --snapshot clean-base --options link --name $Clone --register > NUL 2>&1"; if (-not ((& $VB list vms) -match [regex]::Escape($Clone))) { throw 'clone not created' }
try {
  $info = & $VB showvminfo $Clone --machinereadable
  foreach ($l in ($info | Select-String '^Forwarding\(\d+\)="([^,]+),')) { & $VB modifyvm $Clone --natpf1 delete $l.Matches[0].Groups[1].Value | Out-Null }
  & $VB modifyvm $Clone --natpf1 "$Clone,tcp,127.0.0.1,$Port,,22" | Out-Null
  & $VB modifyvm $Clone --memory 1024 | Out-Null
  & $VB startvm $Clone --type headless | Out-Null
  $up = $false; for ($i = 0; $i -lt 60; $i++) { Start-Sleep 5; cmd /c "ssh $SSHO -p $Port jarvisadmin@127.0.0.1 echo ok > `"$W\ssh.txt`" 2>&1 < NUL"; if ($LASTEXITCODE -eq 0) { $up = $true; break } }
  if (-not $up) { throw 'SSH did not come up' }
  cmd /c "ssh $SSHO -p $Port jarvisadmin@127.0.0.1 `"rm -rf t && mkdir -p t/kit`" < NUL"
  foreach ($f in @('t-static.sh','t-live.sh','t_ilj_cases.py','runbook.md','10-cp0708-interlock.conf','jarvis-halt-alert@.service','unit-of-record.service','inputs.sha256')) {
    cmd /c "scp $SSHO -P $Port `"$W\$f`" jarvisadmin@127.0.0.1:t/$f > `"$W\scp.txt`" 2>&1 < NUL"; if ($LASTEXITCODE -ne 0) { throw "scp $f failed" } }
  foreach ($f in $kitFiles) { cmd /c "scp $SSHO -P $Port `"$W\kit\$f`" jarvisadmin@127.0.0.1:t/kit/$f > `"$W\scp.txt`" 2>&1 < NUL"; if ($LASTEXITCODE -ne 0) { throw "scp kit/$f failed" } }
  cmd /c "ssh $SSHO -p $Port jarvisadmin@127.0.0.1 `"bash t/t-static.sh`" > `"$W\result-static.txt`" 2>&1 < NUL"
  "static exit $LASTEXITCODE"
  Get-Content "$W\result-static.txt" | Select-String '^(RESULT|INFO|STATIC-DONE|CASE .*MISMATCH|SUMMARY)'
  if (-not $StaticOnly) {
    # the kit as the drivers install it: /opt/b6r1proof root:root 0755/0644
    cmd /c "ssh $SSHO -p $Port jarvisadmin@127.0.0.1 `"sudo -S -k -p '' bash -c 'install -d -o root -g root -m 0755 /opt/b6r1proof && install -o root -g root -m 0644 /home/jarvisadmin/t/kit/* /opt/b6r1proof/'`" > `"$W\install.txt`" 2>&1 < `"$Pw`""
    "kit install exit $LASTEXITCODE"
    cmd /c "ssh $SSHO -p $Port jarvisadmin@127.0.0.1 `"sudo -S -k -p '' bash /home/jarvisadmin/t/t-live.sh`" > `"$W\result-live.txt`" 2>&1 < `"$Pw`""
    "live exit $LASTEXITCODE"
    Get-Content "$W\result-live.txt" | Select-String '^(RESULT|INFO|LIVE-DONE)'
    foreach ($f in 'live-verdicts.tsv','live-out.tar') { cmd /c "scp $SSHO -P $Port jarvisadmin@127.0.0.1:t/$f `"$W\$f`" > `"$W\scp.txt`" 2>&1 < NUL" }
  }
} finally {
  & $VB controlvm $Clone poweroff 2>$null | Out-Null; Start-Sleep 4
  cmd /c "`"$VB`" unregistervm $Clone --delete > NUL 2>&1"
  $still = [bool]((& $VB list vms) -match [regex]::Escape($Clone))
  "deleted; still registered: $still"
}
