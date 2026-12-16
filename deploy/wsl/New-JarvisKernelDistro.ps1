# New-JarvisKernelDistro.ps1 - run on Windows (PowerShell 5.1+), as your normal user.
#
# Creates the ONE dedicated WSL2 distro "jarvis-kernel" at D:\wsl\jarvis-kernel from an
# Ubuntu 24.04 rootfs tar and hardens its /etc/wsl.conf (owner Decision 34: W1, W3, W4;
# Decision 40: the kernel and the sandbox engine run inside this distro; Decision 45:
# ready-to-run host scripts).
#
# STATUS: UNVERIFIED-ON-HOST. The builder host had no hypervisor and no WSL2, so only the
# -DryRun path and the refusals have ever executed. Read OWNER-CHECKLIST.md first.
#
# What it does, in order (every step is printed; -DryRun prints them and changes nothing):
#   1. Read-only checks: wsl.exe present, a hypervisor is running, the distro name is free.
#      If virtualization or WSL2 is not available it REFUSES (exit 2) and changes nothing.
#   2. Rootfs: uses the tar you give with -RootfsTar, which needs -RootfsSha256 (JV-SEC-957:
#      no rootfs is imported without a matching SHA-256). It downloads NOTHING unless you pass
#      -AllowDownload together with -RootfsSha256 (W3: one Ubuntu 24.04 image download).
#   3. Imports the rootfs as a NEW distro (WSL version 2) into -Location.
#   4. Optional (-RepoPath): makes a tar of the reviewed commit and unpacks it root-owned into
#      /root/jarvis-stage/src inside the distro (before automount goes off).
#   5. Creates a normal admin user (no password is set: you set it yourself, see the end text).
#   6. Installs the hardened /etc/wsl.conf (W4) from wsl.conf.template: systemd on, Windows
#      interop off, automount off, non-root default user. The file is staged with LF line
#      endings and no BOM and copied with 'install'; no text is piped into wsl.exe.
#   7. Stops ONLY this distro so wsl.conf applies, then runs read-only checks.
#
# What it never does: it never changes or removes another distro, never stops the whole WSL VM,
# never changes boot settings or Windows features, never talks to VirtualBox (the Gate B VMs
# jarvis-gateb2 / jarvis-cleanbase are out of scope), and never clears or creates a HALT file.
#
# KNOWN GAP, NOT FIXABLE HERE (W4): any process of your Windows user can become root in the
# distro with 'wsl -u root'. Protection inside the distro is against the Linux 'jarvis'
# account, not against software in your Windows session (deploy/wsl/README.md).
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\wsl\New-JarvisKernelDistro.ps1 -RootfsTar D:\wsl\images\ubuntu-24.04-wsl.rootfs.tar.gz -RootfsSha256 <sha256> -DryRun
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\wsl\New-JarvisKernelDistro.ps1 -RootfsTar D:\wsl\images\ubuntu-24.04-wsl.rootfs.tar.gz -RootfsSha256 <sha256> -RepoPath C:\path\to\repo -Commit <sha>
#
# Exit codes: 0 done (or dry run printed), 1 refused (bad input / unsafe state),
#             2 refused (virtualization or WSL2 not available), 3 not confirmed, 4 a step failed.
[CmdletBinding()]
param(
    [string]$RootfsTar = '',
    [string]$RootfsSha256 = '',
    [switch]$AllowDownload,
    # UNVERIFIED-ON-HOST: check this URL and take the SHA-256 from the publisher's SHA256SUMS page.
    [string]$DownloadUrl = 'https://cloud-images.ubuntu.com/wsl/releases/24.04/current/ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz',
    [string]$Distro = 'jarvis-kernel',
    [string]$Location = 'D:\wsl\jarvis-kernel',
    [string]$AdminUser = 'jadmin',
    [string]$RepoPath = '',
    [string]$Commit = 'HEAD',
    [switch]$DryRun,
    [switch]$AssumeYes
)
$ErrorActionPreference = 'Stop'

$DedicatedName = 'jarvis-kernel'
$StageDir = ($Location.TrimEnd('\') + '-staging')
$LinuxStage = '/root/jarvis-stage'
$script:StepNo = 0
$script:Refusals = New-Object System.Collections.Generic.List[string]
$script:RefusalCode = 0

function Write-Line([string]$Text) { Write-Host $Text }

# A refusal ends a real run at once. In a dry run it is recorded and the plan is still printed,
# so the owner sees every step AND every reason a real run would stop.
function Stop-Refused([string]$Message, [int]$Code = 1) {
    if ($DryRun) {
        Write-Line "DRY-RUN: a real run REFUSES here (exit $Code): $Message"
        $script:Refusals.Add($Message)
        if ($script:RefusalCode -eq 0) { $script:RefusalCode = $Code }
        return
    }
    Write-Line "REFUSED: $Message"
    Write-Line 'Nothing was changed by this refusal.'
    exit $Code
}

function Invoke-Step([string]$Title, [string]$Display, [scriptblock]$Action) {
    $script:StepNo++
    if ($DryRun) {
        Write-Line "DRY-RUN step $($script:StepNo): $Title"
        Write-Line "    would run: $Display"
        return
    }
    Write-Line "STEP $($script:StepNo): $Title"
    Write-Line "    + $Display"
    & $Action
}

# D:\a\b -> /mnt/d/a/b (the automount path inside a freshly imported distro).
function ConvertTo-WslPath([string]$WindowsPath) {
    if ($WindowsPath -notmatch '^([A-Za-z]):\\([A-Za-z0-9._\-\\]*)$') {
        throw "path '$WindowsPath' is not a plain drive path (letters, digits, . _ - only; no spaces)"
    }
    $drive = $Matches[1].ToLowerInvariant()
    $rest = $Matches[2].Replace('\', '/').TrimEnd('/')
    if ($rest) { return "/mnt/$drive/$rest" }
    return "/mnt/$drive"
}

# Read-only. Win32_ComputerSystem.HypervisorPresent is what systeminfo reports as
# "A hypervisor has been detected". WSL2 cannot start without it.
function Test-HypervisorRunning {
    # Test hook, RESTRICTIVE ONLY: it can force the refusal, never skip it.
    if ($env:JARVIS_NIGHTSHIFT_TEST_FORCE_NO_HYPERVISOR -eq '1') { return $false }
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
            [pscustomobject]@{ Name = [string]$p.DistributionName; BasePath = [string]$p.BasePath }
        }
    }
}

function Get-NormalPath([string]$PathText) {
    $t = $PathText
    if ($t.StartsWith('\\?\')) { $t = $t.Substring(4) }
    return $t.TrimEnd('\').ToLowerInvariant()
}

function Test-PathOverlap([string]$A, [string]$B) {
    $x = Get-NormalPath $A
    $y = Get-NormalPath $B
    if (-not $x -or -not $y) { return $false }
    return ($x -eq $y) -or $x.StartsWith($y + '\') -or $y.StartsWith($x + '\')
}

# Runs one command inside the new distro as root. Arguments go as an argv array: no shell
# string and nothing piped. Returns the exit code; -Must throws on a non-zero exit.
function Invoke-InDistro([string[]]$LinuxArgs, [switch]$Must) {
    $all = @('-d', $Distro, '-u', 'root', '--') + $LinuxArgs
    & wsl.exe @all | ForEach-Object { Write-Line "    | $_" }
    $code = $LASTEXITCODE
    if ($Must -and $code -ne 0) { throw "inside ${Distro}: '$($LinuxArgs -join ' ')' failed (exit $code)" }
    return $code
}

function Write-LfFile([string]$Path, [string]$Text) {
    $lf = $Text.Replace("`r`n", "`n").Replace("`r", "`n")
    [System.IO.File]::WriteAllText($Path, $lf, (New-Object System.Text.UTF8Encoding($false)))
}

Write-Line "New-JarvisKernelDistro: distro '$Distro' at '$Location' (UNVERIFIED-ON-HOST script)"
if ($DryRun) { Write-Line 'DRY-RUN: nothing will be changed; every step is printed.' }

# ---------------------------------------------------------------- 1. virtualization / WSL2
Write-Line 'CHECK: wsl.exe present, hypervisor running (read-only)'
$wslFound = [bool](Get-Command wsl.exe -ErrorAction SilentlyContinue)
if (-not $wslFound) {
    Stop-Refused 'wsl.exe was not found: WSL is not installed on this Windows. This script does not enable Windows features. See OWNER-CHECKLIST.md step 1.' 2
} else {
    Write-Line '    ok: wsl.exe found'
}
if (-not (Test-HypervisorRunning)) {
    Stop-Refused ('no hypervisor is running, so WSL2 cannot start. Virtualization is off in this boot ' +
        '(expected while VirtualBox is in use). Owner Decision 34 (W2): boot the second boot entry with the ' +
        'hypervisor on, then run this script again. This script changes no boot setting and no Windows ' +
        'feature: the exact owner steps are in deploy\nightshift\OWNER-CHECKLIST.md step 1.') 2
} else {
    Write-Line '    ok: a hypervisor is running'
}

# ---------------------------------------------------------------- input checks (no changes)
if ($Distro -cne $DedicatedName) {
    Stop-Refused "the distro name must be exactly '$DedicatedName' (owner Decision 34, W3); got '$Distro'. Existing distros are never reused or touched."
}
if ($AdminUser -cnotmatch '^[a-z_][a-z0-9_-]{0,31}$' -or @('root', 'jarvis') -contains $AdminUser) {
    Stop-Refused "admin user '$AdminUser' must be a plain lower-case account name, and not root or jarvis"
}
$locationOk = $true
try { [void](ConvertTo-WslPath $Location); [void](ConvertTo-WslPath $StageDir) }
catch { $locationOk = $false; Stop-Refused "location: $($_.Exception.Message)" }
if ($Location -match '(?i)jarvis-vm|VirtualBox') {
    Stop-Refused "location '$Location' looks like a VirtualBox VM folder; the Gate B VMs are never touched"
}
if ($RootfsSha256 -and $RootfsSha256 -notmatch '^[0-9A-Fa-f]{64}$') {
    Stop-Refused '-RootfsSha256 must be 64 hex characters'
}
if ($AllowDownload -and $RootfsTar) { Stop-Refused 'give either -RootfsTar or -AllowDownload, not both' }
# JV-SEC-957 (COUNCIL-fix1215-w6a item 52): a supplied tar is imported only after its SHA-256 matches.
if ($RootfsTar -and -not $RootfsSha256) {
    Stop-Refused '-RootfsTar needs -RootfsSha256 (the SHA-256 of that exact file, from its publisher); an unverified rootfs is not imported'
}
if ($AllowDownload -and -not $RootfsSha256) {
    Stop-Refused '-AllowDownload needs -RootfsSha256 (take it from the publisher SHA256SUMS page); an unverified download is not imported'
}
if ($AllowDownload -and $DownloadUrl -notmatch '^https://') { Stop-Refused '-DownloadUrl must be https' }
if (-not $AllowDownload -and -not $RootfsTar) {
    Stop-Refused 'no rootfs: give -RootfsTar <path to an Ubuntu 24.04 WSL rootfs tar>. Nothing is downloaded unless you pass -AllowDownload -RootfsSha256 <sha256>.'
}
if ($RootfsTar -and -not (Test-Path -LiteralPath $RootfsTar -PathType Leaf)) {
    Stop-Refused "rootfs tar not found: $RootfsTar"
}
if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'wsl.conf.template') -PathType Leaf)) {
    Stop-Refused "wsl.conf.template not found next to this script ($PSScriptRoot)"
}

# ---------------------------------------------------------------- existing distros (read-only)
Write-Line 'CHECK: existing distros are left alone (read-only registry check)'
$registered = @(Get-RegisteredDistro)
foreach ($d in $registered) {
    if ($d.Name -ieq $Distro) {
        Stop-Refused "a distro named '$($d.Name)' is already registered at '$($d.BasePath)'. This script only creates a NEW distro and never changes an existing one."
    }
    if ($locationOk -and $d.BasePath -and (Test-PathOverlap $Location $d.BasePath)) {
        Stop-Refused "location '$Location' overlaps the existing distro '$($d.Name)' at '$($d.BasePath)'"
    }
}
Write-Line "    registered distros seen: $(@($registered | ForEach-Object { $_.Name }) -join ', ') (none is changed)"
if (Test-Path -LiteralPath (Join-Path $Location 'ext4.vhdx')) {
    Stop-Refused "'$Location' already holds an ext4.vhdx; refusing to import over it"
}

# ---------------------------------------------------------------- reviewed source (read-only)
$sourceSha = ''
if ($RepoPath) {
    if (-not (Test-Path -LiteralPath (Join-Path $RepoPath '.git'))) {
        Stop-Refused "-RepoPath '$RepoPath' is not a git checkout"
    } else {
        $rev = "$Commit^{commit}"
        $sourceSha = [string](& git.exe -C $RepoPath rev-parse --verify $rev 2>$null)
        if ($LASTEXITCODE -ne 0 -or $sourceSha -notmatch '^[0-9a-f]{40}$') {
            $sourceSha = ''
            Stop-Refused "cannot resolve commit '$Commit' in '$RepoPath'"
        } else {
            Write-Line "CHECK: reviewed commit to stage: $sourceSha"
        }
    }
}

if (-not $DryRun -and -not $AssumeYes) {
    Write-Line "About to create the NEW WSL2 distro '$Distro' at '$Location' and harden its wsl.conf."
    $answer = Read-Host 'Type YES to continue'
    if ($answer -cne 'YES') { Write-Line 'Not confirmed. Nothing was changed.'; exit 3 }
}

try {
    # ------------------------------------------------------------ 2. rootfs
    Invoke-Step 'create the staging folder (Windows side)' "New-Item -ItemType Directory -Force '$StageDir'" {
        New-Item -ItemType Directory -Force -Path $StageDir | Out-Null
    }
    $tarToImport = $RootfsTar
    if ($AllowDownload) {
        $tarToImport = Join-Path $StageDir 'ubuntu-24.04-wsl.rootfs.tar.gz'
        Invoke-Step 'download the Ubuntu 24.04 rootfs (W3: the one allowed image download)' "Invoke-WebRequest -UseBasicParsing -Uri '$DownloadUrl' -OutFile '$tarToImport'" {
            Invoke-WebRequest -UseBasicParsing -Uri $DownloadUrl -OutFile $tarToImport
        }
    } else {
        Write-Line "NOTE: no download: using the rootfs you gave ($RootfsTar)"
    }
    if ($RootfsSha256) {
        Invoke-Step 'verify the rootfs SHA-256' "Get-FileHash -Algorithm SHA256 '$tarToImport' must equal $RootfsSha256" {
            $got = (Get-FileHash -Algorithm SHA256 -LiteralPath $tarToImport).Hash
            if ($got -ine $RootfsSha256) { throw "rootfs SHA-256 mismatch: got $got" }
            Write-Line '    ok: SHA-256 matches'
        }
    } else {
        Stop-Refused 'no -RootfsSha256: the rootfs is not imported without a matching SHA-256 (JV-SEC-957)'
    }

    # ------------------------------------------------------------ 3. import
    Invoke-Step "create the distro folder" "New-Item -ItemType Directory -Force '$Location'" {
        New-Item -ItemType Directory -Force -Path $Location | Out-Null
    }
    Invoke-Step "import the rootfs as the NEW distro '$Distro' (WSL version 2)" "wsl.exe --import $Distro `"$Location`" `"$tarToImport`" --version 2" {
        & wsl.exe --import $Distro $Location $tarToImport --version 2
        if ($LASTEXITCODE -ne 0) { throw "wsl.exe --import failed (exit $LASTEXITCODE)" }
    }
    Invoke-Step 'check the imported system is Ubuntu 24.04 (read-only)' "wsl.exe -d $Distro -u root -- grep -x VERSION_ID=`"24.04`" /etc/os-release" {
        [void](Invoke-InDistro @('grep', '-x', 'VERSION_ID="24.04"', '/etc/os-release') -Must)
    }

    # ------------------------------------------------------------ 4. reviewed source (optional)
    $stageMnt = ''
    if ($locationOk) { $stageMnt = ConvertTo-WslPath $StageDir }
    if ($RepoPath) {
        $shaShown = $sourceSha
        if (-not $shaShown) { $shaShown = '<sha>' }
        $srcTar = Join-Path $StageDir "jarvis-src-$shaShown.tar"
        $shaFile = Join-Path $StageDir 'SOURCE_COMMIT'
        Invoke-Step 'archive the reviewed commit (LF line endings, from the commit, not the working tree)' "git.exe -C `"$RepoPath`" -c core.autocrlf=false -c core.eol=lf archive --format=tar --output `"$srcTar`" $shaShown" {
            & git.exe -C $RepoPath -c core.autocrlf=false -c core.eol=lf archive --format=tar --output $srcTar $sourceSha
            if ($LASTEXITCODE -ne 0) { throw "git archive failed (exit $LASTEXITCODE)" }
            Write-LfFile $shaFile ($sourceSha + "`n")
        }
        Invoke-Step 'unpack it root-owned inside the distro' "wsl.exe -d $Distro -u root -- install -d -o root -g root -m 0700 $LinuxStage $LinuxStage/src ; tar -x -f $stageMnt/jarvis-src-$shaShown.tar -C $LinuxStage/src --no-same-owner ; install -o root -g root -m 0644 $stageMnt/SOURCE_COMMIT $LinuxStage/src/SOURCE_COMMIT" {
            [void](Invoke-InDistro @('install', '-d', '-o', 'root', '-g', 'root', '-m', '0700', $LinuxStage, "$LinuxStage/src") -Must)
            [void](Invoke-InDistro @('tar', '-x', '-f', "$stageMnt/jarvis-src-$sourceSha.tar", '-C', "$LinuxStage/src", '--no-same-owner') -Must)
            [void](Invoke-InDistro @('install', '-o', 'root', '-g', 'root', '-m', '0644', "$stageMnt/SOURCE_COMMIT", "$LinuxStage/src/SOURCE_COMMIT") -Must)
        }
    } else {
        Write-Line "NOTE: no -RepoPath: copy the reviewed code in yourself (for example through \\wsl.localhost\$Distro\tmp) before provisioning."
    }

    # ------------------------------------------------------------ 5. admin user
    Invoke-Step "create the normal admin user '$AdminUser' (no password is set here)" "wsl.exe -d $Distro -u root -- useradd --create-home --shell /bin/bash --groups sudo $AdminUser   (skipped if the account exists)" {
        $exists = Invoke-InDistro @('id', '-u', $AdminUser)
        if ($exists -ne 0) {
            [void](Invoke-InDistro @('useradd', '--create-home', '--shell', '/bin/bash', '--groups', 'sudo', $AdminUser) -Must)
        } else {
            Write-Line "    keep: account $AdminUser already exists"
        }
    }

    # ------------------------------------------------------------ 6. hardened wsl.conf (W4)
    $template = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'wsl.conf.template')
    if ($template -notmatch '__DEFAULT_USER__') { throw 'wsl.conf.template has no __DEFAULT_USER__ placeholder' }
    $conf = $template.Replace('__DEFAULT_USER__', $AdminUser).Replace("`r`n", "`n").Replace("`r", "`n")
    foreach ($needed in @("[boot]`nsystemd=true", "appendWindowsPath=false", "default=$AdminUser")) {
        if (-not $conf.Contains($needed)) { throw "wsl.conf.template lost a hardening line: $needed" }
    }
    Write-Line '---- /etc/wsl.conf to install (W4) ----'
    $conf.Split("`n") | Where-Object { $_ -and -not $_.StartsWith('#') } | ForEach-Object { Write-Line "    $_" }
    Write-Line '---- end of wsl.conf ----'
    $confFile = Join-Path $StageDir 'wsl.conf'
    Invoke-Step 'stage wsl.conf on Windows (UTF-8, LF line endings, no BOM)' "[System.IO.File]::WriteAllText('$confFile', <text above>, UTF8 without BOM)" {
        Write-LfFile $confFile $conf
        $bytes = [System.IO.File]::ReadAllBytes($confFile)
        if ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF) { throw 'staged wsl.conf has a BOM' }
        if ($bytes -contains 13) { throw 'staged wsl.conf has a CR' }
    }
    Invoke-Step 'install it root:root 0644 inside the distro (a file copy; nothing is piped)' "wsl.exe -d $Distro -u root -- install -o root -g root -m 0644 $stageMnt/wsl.conf /etc/wsl.conf" {
        [void](Invoke-InDistro @('install', '-o', 'root', '-g', 'root', '-m', '0644', "$stageMnt/wsl.conf", '/etc/wsl.conf') -Must)
    }

    # ------------------------------------------------------------ 7. apply + read-only checks
    Invoke-Step "stop ONLY '$Distro' so wsl.conf applies (other distros keep running)" "wsl.exe --terminate $Distro" {
        & wsl.exe --terminate $Distro
        if ($LASTEXITCODE -ne 0) { throw "wsl.exe --terminate failed (exit $LASTEXITCODE)" }
        Start-Sleep -Seconds 10
    }
    Invoke-Step 'check: PID 1 is systemd; Windows drives are not mounted; interop is off (read-only)' "wsl.exe -d $Distro -u root -- ps -p 1 -o comm=   |   test -d /mnt/c   |   test -e /proc/sys/fs/binfmt_misc/WSLInterop" {
        [void](Invoke-InDistro @('ps', '-p', '1', '-o', 'comm='))
        Write-Line '    (expected above: systemd)'
        if ((Invoke-InDistro @('test', '-d', '/mnt/c')) -eq 0) { Write-Line 'WARNING: /mnt/c still exists: automount is NOT off yet. Check /etc/wsl.conf and stop the distro again.' }
        else { Write-Line '    ok: /mnt/c is not there (automount off)' }
        if ((Invoke-InDistro @('test', '-e', '/proc/sys/fs/binfmt_misc/WSLInterop')) -eq 0) { Write-Line 'WARNING: Windows interop is still registered.' }
        else { Write-Line '    ok: Windows interop is not registered' }
    }
} catch {
    Write-Line "FAILED at step $($script:StepNo): $($_.Exception.Message)"
    Write-Line "The distro '$Distro' may be partly created. This script does not remove it; decide yourself."
    exit 4
}

Write-Line ''
Write-Line 'NEXT STEPS (yours, by hand; see deploy\nightshift\OWNER-CHECKLIST.md):'
Write-Line "  a. Set the admin password:   wsl.exe -d $Distro -u root -- passwd $AdminUser"
Write-Line "  b. Provision (inside, as root):"
Write-Line "       wsl.exe -d $Distro -u root -- bash $LinuxStage/src/deploy/wsl/provision-jarvis-kernel.sh --dry-run"
Write-Line "       wsl.exe -d $Distro -u root -- bash $LinuxStage/src/deploy/wsl/provision-jarvis-kernel.sh"
Write-Line '  c. JARVIS starts HALTED and stays halted until you, the operator, decide otherwise.'
Write-Line "LIMIT (W4): any process of your Windows user can run 'wsl -u root' and become root in this distro."
Write-Line 'STATUS: UNVERIFIED-ON-HOST until you have run it and checked each line above.'

if ($DryRun) {
    Write-Line ''
    if ($script:Refusals.Count -gt 0) {
        Write-Line "DRY-RUN RESULT: a real run would be REFUSED (exit $($script:RefusalCode)) for $($script:Refusals.Count) reason(s):"
        $script:Refusals | ForEach-Object { Write-Line "  - $_" }
    } else {
        Write-Line 'DRY-RUN RESULT: no refusal found; a real run would start after you type YES.'
    }
    Write-Line 'DRY-RUN: nothing was changed.'
}
exit 0
