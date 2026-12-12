# Director 2026-12-12: live run of the systemd-255 probe (sdprobe.sh) for restart interlock v2 on a throwaway linked
# clone. Dummy sdprobe-* units only: no JARVIS install, no HALT change, no enrollment. sudo as in B6R1-Common.ps1
# Invoke-Guest -Sudo (sudo -S -k -p '' with the password file on stdin; never printed). Clone deleted at the end.
# Checks are described in D:\jarvis-work\b6r1\RESULT-sdprobe.md.
$ErrorActionPreference = 'Continue'   # VBoxManage writes progress to stderr
$VB = 'C:\Program Files\Oracle\VirtualBox\VBoxManage.exe'
$Clone = 'jarvis-lnx-sdprobe'; $Port = 2222; $W = 'D:\jarvis-work\b6r1\pt\sdprobe'
$PwFile = 'D:\jarvis-vm\access\vm-password-cleanbase.txt'
$SSHO = '-i D:\jarvis-vm\access\id_ed25519 -o BatchMode=yes -o ConnectTimeout=10 -o UserKnownHostsFile=D:\jarvis-vm\access\known_hosts_cleanbase'
if (-not (Test-Path $PwFile)) { throw 'password file missing' }
foreach ($f in 'sdprobe.sh','run.sh') { if (-not (Test-Path "$W\$f")) { throw "$W\$f missing" } }
if ((& $VB list runningvms)) { throw 'a VM is running; refusing' }
if ((& $VB list vms) -match "`"$Clone`"") { throw "$Clone exists; refusing" }
foreach ($f in 'result.txt','sdprobe-evidence.txt') { if (Test-Path "$W\$f") { Remove-Item "$W\$f" } }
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
  foreach ($f in 'sdprobe.sh','run.sh') {
    cmd /c "scp $SSHO -P $Port `"$W\$f`" jarvisadmin@127.0.0.1:t/$f > `"$W\scp.txt`" 2>&1 < NUL"; if ($LASTEXITCODE -ne 0) { throw "scp $f failed" } }
  # stdin = password file: consumed by sudo -S inside run.sh, never echoed (sudo -p '').
  cmd /c "ssh $SSHO -p $Port jarvisadmin@127.0.0.1 `"bash t/run.sh`" > `"$W\result.txt`" 2>&1 < `"$PwFile`""
  "test exit $LASTEXITCODE"
  cmd /c "scp $SSHO -P $Port jarvisadmin@127.0.0.1:t/sdprobe-evidence.txt `"$W\sdprobe-evidence.txt`" > `"$W\scp.txt`" 2>&1 < NUL"
  "evidence fetch exit $LASTEXITCODE ($W\sdprobe-evidence.txt)"
  Get-Content "$W\result.txt"
  ''
  'SUMMARY:'
  foreach ($m in (Select-String -Path "$W\result.txt" -Pattern '^SDPROBE\|([^|]*)\|([^|]*)\|')) { '{0,-34} {1}' -f $m.Matches[0].Groups[1].Value, $m.Matches[0].Groups[2].Value }
} finally {
  & $VB controlvm $Clone poweroff 2>$null | Out-Null; Start-Sleep 4
  cmd /c "`"$VB`" unregistervm $Clone --delete > NUL 2>&1"
  $still = [bool]((& $VB list vms) -match [regex]::Escape($Clone))
  "deleted; still registered: $still"
}
