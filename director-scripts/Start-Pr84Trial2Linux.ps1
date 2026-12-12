# Start-Pr84Trial2Linux.ps1 (2026-12-11): waits for free RAM >= 3 GB and no running VM (60 s steps,
# 60 min cap), then runs Invoke-CloneTests-Venv3.ps1 for spec pr84-trial2-deps with the cap wheels.
$VB = 'C:\Program Files\Oracle\VirtualBox\VBoxManage.exe'
$deadline = (Get-Date).AddMinutes(60)
while ($true) {
  $run = @(& $VB list runningvms)
  $free = (Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB
  Write-Host ("{0:HH:mm:ss} running VMs={1} freeGB={2:N2}" -f (Get-Date), $run.Count, $free)
  if ($run.Count -eq 0 -and $free -ge 3) { break }
  if ((Get-Date) -gt $deadline) { Write-Host "GATE TIMEOUT"; exit 3 }
  Start-Sleep 60
}
& D:\jarvis-work\scripts\Invoke-CloneTests-Venv3.ps1 -SpecFile D:\jarvis-work\linux-runs\specs\pr84-trial2-deps.json -Memory 2048 -IsolatedVenv -ExtraWheelDir D:\jarvis-work\pins\cap-wheels
exit $LASTEXITCODE
