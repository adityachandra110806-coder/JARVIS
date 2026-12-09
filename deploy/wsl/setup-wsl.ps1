# Run on Windows (PowerShell). Checks for / installs an Ubuntu-24.04 WSL2 distro.
# Echoes every command and asks before running it. Makes no silent system changes.
$ErrorActionPreference = 'Stop'
$Distro = 'Ubuntu-24.04'

function Confirm-Run([string]$cmd) {
    Write-Host "COMMAND: $cmd"
    $a = Read-Host 'Run this? (y/N)'
    return ($a -eq 'y' -or $a -eq 'Y')
}

if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
    Write-Host 'wsl.exe not found. Enable WSL first (Windows feature) and re-run.'
    exit 1
}
$installed = (wsl.exe -l -q) -replace "`0", '' | ForEach-Object { $_.Trim() } | Where-Object { $_ }
if ($installed -contains $Distro) {
    Write-Host "$Distro is already installed."
} else {
    if (Confirm-Run "wsl.exe --install -d $Distro") {
        wsl.exe --install -d $Distro
    } else {
        Write-Host 'Skipped install.'
    }
}
$ver = (wsl.exe -l -v) -replace "`0", ''
Write-Host $ver
Write-Host @"

NEXT STEPS (manual):
 1. Ensure the distro runs as WSL version 2:  wsl.exe --set-version $Distro 2
 2. Enable systemd inside it: add [boot] / systemd=true to /etc/wsl.conf, then: wsl.exe --shutdown
 3. In the distro, run:  bash deploy/wsl/bootstrap-in-wsl.sh <path-to-repo-checkout>
 4. Then run:  bash deploy/check/enforcement-check.sh
Kernel enforcement (root-owned HALT, file ownership) holds only inside Linux/WSL2,
and only on the Linux filesystem (not /mnt/c). It binds the Linux 'jarvis' account only:
any Windows process of your user can run 'wsl -u root' and remove HALT (see README.md).
"@