# Run on Windows (PowerShell). Checks the prerequisites for the dedicated WSL2 distro that runs the
# JARVIS daemon and safety kernel (owner Decision 34: W1 target picture, W2 second boot entry,
# W3 dedicated distro "jarvis-kernel" on D:\wsl\jarvis-kernel).
#
# What it does by default: READ-ONLY checks (wsl.exe present, hypervisor running, distro registered)
# and prints the next steps. It never enables a Windows feature, never runs bcdedit or dism, never
# downloads an image, and never reuses another distro (such as Ubuntu-24.04).
# The only change it can make: with -Import -ImageTar <path you give>, it runs
# 'wsl.exe --import' for the dedicated distro, after asking.
#
#   powershell -ExecutionPolicy Bypass -File deploy\wsl\setup-wsl.ps1 -CheckOnly
#   powershell -ExecutionPolicy Bypass -File deploy\wsl\setup-wsl.ps1 -Import -ImageTar D:\images\ubuntu-24.04-wsl.tar
param(
    [string]$Distro = 'jarvis-kernel',
    [string]$Location = 'D:\wsl\jarvis-kernel',
    [switch]$Import,
    [string]$ImageTar = '',
    [switch]$CheckOnly
)
$ErrorActionPreference = 'Stop'

function Confirm-Run([string]$cmd) {
    Write-Host "COMMAND: $cmd"
    $a = Read-Host 'Run this? (y/N)'
    return ($a -eq 'y' -or $a -eq 'Y')
}

# Read-only: Win32_ComputerSystem.HypervisorPresent is what 'systeminfo' reports as
# "A hypervisor has been detected". WSL2 cannot start without a running hypervisor.
function Test-HypervisorRunning {
    try { return [bool](Get-CimInstance -ClassName Win32_ComputerSystem).HypervisorPresent }
    catch { return $false }
}

# Read-only: registered distros from the per-user Lxss key (does not start WSL or any distro).
function Get-RegisteredDistro {
    $key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss'
    if (-not (Test-Path $key)) { return @() }
    Get-ChildItem $key | ForEach-Object {
        $p = Get-ItemProperty $_.PSPath
        if ($p.DistributionName) {
            [pscustomobject]@{ Name = [string]$p.DistributionName; BasePath = [string]$p.BasePath; Version = $p.Version }
        }
    }
}

$SecondBootEntryAdvice = @(
    'No hypervisor is running, so WSL2 cannot start (this is the expected state while VirtualBox is in use).',
    'Owner Decision 34 (W2): use a SECOND BOOT ENTRY with the hypervisor on, and keep the default entry off',
    'for VirtualBox (VirtualBox guests froze under the Windows hypervisor on this laptop, 2026-12-01).',
    'This script does NOT run any of the commands below. If you choose to, run them yourself in an',
    'ELEVATED PowerShell, one at a time (see WSL2-KERNEL-DESIGN-1210.md section 4, steps 1-4):',
    '   bcdedit /enum "{current}"                                   (read-only: note hypervisorlaunchtype)',
    '   bcdedit /copy "{current}" /d "Windows 11 - WSL2 (hypervisor on)"   (prints the new {GUID})',
    '   bcdedit /set "{GUID}" hypervisorlaunchtype auto',
    '   bcdedit /set "{current}" hypervisorlaunchtype off',
    '   bcdedit /timeout 10',
    'Undo: bcdedit /delete "{GUID}". Virtual Machine Platform must be enabled (check with',
    'dism /online /get-featureinfo /featurename:VirtualMachinePlatform); the Hyper-V role is not needed.',
    'Then reboot, pick "Windows 11 - WSL2 (hypervisor on)", and run this script again.'
)

if ($Distro -notmatch '^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$') { Write-Host "REFUSED: invalid distro name '$Distro'"; exit 1 }
if ($Distro -ne 'jarvis-kernel') {
    Write-Host "WARNING: '$Distro' is not the dedicated distro name of owner Decision 34 (W3: jarvis-kernel)."
}
if (@('Ubuntu', 'Ubuntu-24.04', 'Ubuntu-22.04') -contains $Distro) {
    Write-Host "REFUSED: '$Distro' is a general-purpose distro; W3 requires a NEW dedicated distro (fresh install, no earlier JARVIS state)."
    exit 1
}
# W3: an already-registered distro has earlier history; only the dedicated 'jarvis-kernel' itself
# may be found registered (read-only registry check, before anything else).
$all = @(Get-RegisteredDistro)
if ($Distro -cne 'jarvis-kernel' -and ($all | Where-Object { $_.Name -ieq $Distro })) {
    Write-Host "REFUSED: '$Distro' is already registered and is not 'jarvis-kernel'; W3 requires a NEW dedicated distro (fresh install, no earlier JARVIS state)."
    exit 1
}

# 1. wsl.exe
if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
    Write-Host 'wsl.exe not found. This script does not enable Windows features; install/enable WSL yourself and re-run.'
    exit 1
}
Write-Host 'ok: wsl.exe found'

# 2. hypervisor (read-only)
if (-not (Test-HypervisorRunning)) {
    $SecondBootEntryAdvice | ForEach-Object { Write-Host $_ }
    exit 2
}
Write-Host 'ok: a hypervisor is running'

# 3. dedicated distro (read-only)
$mine = $all | Where-Object { $_.Name -eq $Distro } | Select-Object -First 1
if ($mine) {
    Write-Host "ok: $Distro is registered (WSL version $($mine.Version), $($mine.BasePath))"
    if ($mine.Version -ne 2) { Write-Host "WARNING: $Distro is not WSL version 2. Fix it yourself: wsl.exe --set-version $Distro 2" }
    if ($mine.BasePath -and ($mine.BasePath.TrimEnd('\') -ne $Location.TrimEnd('\'))) {
        Write-Host "WARNING: $Distro lives at $($mine.BasePath), not at $Location (W3)."
    }
} elseif ($Import) {
    if ($CheckOnly) { Write-Host 'REFUSED: -Import and -CheckOnly together'; exit 1 }
    if (-not $ImageTar) { Write-Host 'REFUSED: -Import needs -ImageTar <path of an image you already have>; nothing is downloaded.'; exit 1 }
    if (-not (Test-Path -LiteralPath $ImageTar -PathType Leaf)) { Write-Host "REFUSED: image not found: $ImageTar"; exit 1 }
    if (Test-Path -LiteralPath (Join-Path $Location 'ext4.vhdx')) { Write-Host "REFUSED: $Location already holds an ext4.vhdx"; exit 1 }
    $cmd = "wsl.exe --import $Distro `"$Location`" `"$ImageTar`" --version 2"
    if (Confirm-Run $cmd) {
        New-Item -ItemType Directory -Force -Path $Location | Out-Null
        & wsl.exe --import $Distro $Location $ImageTar --version 2
        if ($LASTEXITCODE -ne 0) { Write-Host "wsl.exe --import failed (exit $LASTEXITCODE)"; exit 1 }
        Write-Host "Imported $Distro at $Location. It is NOT hardened or provisioned. Note: New-JarvisKernelDistro.ps1 (the supported setup, NEXT STEPS below) does its own import and needs a free distro name."
    } else {
        Write-Host 'Skipped import.'
    }
} else {
    Write-Host "NOT REGISTERED: $Distro. This script downloads nothing. Either:"
    Write-Host "  (a) download once yourself (owner Decision 34 W3 allows one Ubuntu 24.04 image download):"
    Write-Host "        wsl.exe --install Ubuntu-24.04 --name $Distro --location $Location"
    Write-Host "      (check 'wsl.exe --help' lists --name and --location first), or"
    Write-Host "  (b) import an image you already have:"
    Write-Host "        powershell -File deploy\wsl\setup-wsl.ps1 -Import -ImageTar <path-to-rootfs.tar>"
}
if ($CheckOnly) { Write-Host 'CheckOnly: no changes were made.' }

Write-Host @"

NEXT STEPS (yours, by hand; the ordered list is deploy\nightshift\OWNER-CHECKLIST.md):
 1. Create and harden the dedicated distro, on Windows (prints every step; -DryRun changes nothing):
      powershell -NoProfile -ExecutionPolicy Bypass -File deploy\wsl\New-JarvisKernelDistro.ps1 -RootfsTar <rootfs.tar.gz> -RepoPath <repo> -Commit <reviewed-commit> -DryRun
    It imports a NEW distro, stages the reviewed commit root-owned inside it and writes /etc/wsl.conf
    (systemd on, interop off, automount off).
 2. Provision inside the distro, as root:
      wsl.exe -d $Distro -u root -- bash /root/jarvis-stage/src/deploy/wsl/provision-jarvis-kernel.sh --dry-run
      wsl.exe -d $Distro -u root -- bash /root/jarvis-stage/src/deploy/wsl/provision-jarvis-kernel.sh
    It lays out /etc/jarvis + /srv/jarvis, copies the app root-owned, and builds the venv ONLY from the
    hash-locked deploy/wsl/requirements-jarvis-kernel.txt (pip --require-hashes --only-binary=:all:).
    It STOPS before runbook Stage 5b (B6 enrollment is a STOP, owner Decision 20): the kernel stays HALTED.
    deploy/wsl/bootstrap-in-wsl.sh is RETIRED (JV-SEC-950: it installed unhashed packages as root);
    it now refuses and changes nothing.
 3. Check inside the distro:  ps -p 1 -o comm=   prints systemd;  ls /mnt  is empty;  cmd.exe  is not found.
 4. Then run:  bash deploy/check/enforcement-check.sh   (expect ADVISORY: halted, binding unverified)
 5. Token for the desktop app (once the daemon has created it):  deploy\wsl\copy-api-token.ps1
Kernel enforcement (root-owned HALT, file ownership) holds only inside Linux/WSL2, and only on the
Linux filesystem (not /mnt/c). It binds the Linux 'jarvis' account only: any Windows process of
your user can run 'wsl -u root' and remove HALT (see README.md).
"@
