# Director 2026-12-12: live test of the r10 V9-5 sweep-PID lines on a throwaway linked clone. No HALT change, no
# enrollment, no JARVIS install: only bash/grep on the real captured journal files. Clone deleted at the end.
$ErrorActionPreference = 'Continue'   # VBoxManage writes progress to stderr
$VB = 'C:\Program Files\Oracle\VirtualBox\VBoxManage.exe'
$Clone = 'jarvis-lnx-v9pidtest'; $Port = 2222; $W = 'D:\jarvis-work\b6r1\pt\v9pidtest'
$SSHO = '-i D:\jarvis-vm\access\id_ed25519 -o BatchMode=yes -o ConnectTimeout=10 -o UserKnownHostsFile=D:\jarvis-vm\access\known_hosts_cleanbase'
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
  cmd /c "ssh $SSHO -p $Port jarvisadmin@127.0.0.1 `"mkdir -p t`" < NUL"
  foreach ($f in 'snippet.sh','test.sh','v9-03-release.sh','run1-sweep.txt','run2-sweep.txt','run1-writer.cat','run2-writer.cat') {
    cmd /c "scp $SSHO -P $Port `"$W\$f`" jarvisadmin@127.0.0.1:t/$f > `"$W\scp.txt`" 2>&1 < NUL"; if ($LASTEXITCODE -ne 0) { throw "scp $f failed" } }
  cmd /c "ssh $SSHO -p $Port jarvisadmin@127.0.0.1 `"bash t/test.sh`" > `"$W\result.txt`" 2>&1 < NUL"
  "test exit $LASTEXITCODE"
  Get-Content "$W\result.txt"
} finally {
  & $VB controlvm $Clone poweroff 2>$null | Out-Null; Start-Sleep 4
  cmd /c "`"$VB`" unregistervm $Clone --delete > NUL 2>&1"
  $still = [bool]((& $VB list vms) -match [regex]::Escape($Clone))
  "deleted; still registered: $still"
}
