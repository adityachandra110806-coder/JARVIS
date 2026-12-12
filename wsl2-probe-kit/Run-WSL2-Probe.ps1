<#
.SYNOPSIS
  Runs the READ-ONLY CONTRACT-B6-R1 section 7.4 probe (probe-74.sh) inside a WSL2 distro.

.DESCRIPTION
  - Refuses to run without -Distro (lists `wsl -l -v` and stops).
  - Refuses if the named distro does not exist (creating it is a separate owner-approved step).
  - Refuses to run as root: never passes `-u root`; checks `id -u` of the user it will run as.
  - Copies probe-74.sh into the distro with an in-distro `cp` from /mnt/d (no string piping).
  - Runs it as the normal distro user, captures stdout+stderr to
    D:\jarvis-work\wsl2\out\probe-<distro>-<UTC>.txt via cmd /c redirection, writes <file>.sha256,
    and prints a summary table of the ITEM lines.
  The probe itself writes nothing in the distro except stdout. The only distro-side writes made by
  this runner are the copy to /tmp/probe-74-<UTC>.sh and its removal afterwards.

.PARAMETER Distro
  WSL distro name (expected: jarvis-kernel). Required.

.PARAMETER User
  Optional non-root distro user to run as. Default: the distro's default user. 'root' is refused.
#>
[CmdletBinding()]
param(
    [string]$Distro,
    [string]$User
)

$ErrorActionPreference = 'Stop'
$ExpectedDistro = 'jarvis-kernel'
$KitDir   = 'D:\jarvis-work\wsl2'
$ProbeWin = Join-Path $KitDir 'probe-74.sh'
$ProbeMnt = '/mnt/d/jarvis-work/wsl2/probe-74.sh'
$OutDir   = Join-Path $KitDir 'out'

# wsl.exe prints UTF-16 by default; ask for UTF-8 and strip NULs defensively.
$env:WSL_UTF8 = '1'
function Get-WslText {
    param([string[]]$WslArgs)
    # PS 5.1 turns native stderr into ErrorRecords; do not let that throw under 'Stop'.
    $ErrorActionPreference = 'Continue'
    $raw = & wsl.exe @WslArgs 2>&1
    $code = $LASTEXITCODE
    $text = (($raw | ForEach-Object { "$_" }) -join "`n") -replace "`0", ''
    return [pscustomobject]@{ Code = $code; Text = $text }
}

if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
    Write-Host 'wsl.exe not found. WSL2 is not available on this host yet (Hyper-V reboot pending?). Nothing was run.'
    exit 2
}

$list = Get-WslText -WslArgs @('-l', '-v')
if ([string]::IsNullOrWhiteSpace($Distro)) {
    Write-Host 'REFUSED: -Distro is required. Installed distros (wsl -l -v):'
    Write-Host $list.Text
    Write-Host "Expected distro: '$ExpectedDistro'. Creating it is a separate owner-approved step; this kit never creates, imports or configures a distro."
    exit 2
}
if ($Distro -notmatch '^[A-Za-z0-9._-]+$') {
    Write-Host "REFUSED: distro name '$Distro' contains characters outside [A-Za-z0-9._-]."
    exit 2
}
if ($User -and ($User -notmatch '^[a-z_][a-z0-9_-]*$')) {
    Write-Host "REFUSED: user name '$User' is not a plain POSIX user name."
    exit 2
}
if ($User -eq 'root') {
    Write-Host 'REFUSED: the probe never runs as root (-u root is not allowed).'
    exit 2
}

$names = Get-WslText -WslArgs @('-l', '-q')
$installed = @($names.Text -split "`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ })
if ($installed -notcontains $Distro) {
    Write-Host "REFUSED: distro '$Distro' is not installed. wsl -l -v says:"
    Write-Host $list.Text
    Write-Host "Creating '$Distro' is a separate owner-approved step; this kit does not do it."
    exit 2
}
if ($Distro -ne $ExpectedDistro) {
    Write-Host "NOTE: '$Distro' is not the contract's expected distro '$ExpectedDistro'; results apply to '$Distro' only."
}
# WSL version column check (must be 2).
$verLine = @($list.Text -split "`n" | Where-Object { $_ -match "(^|\s)\*?\s*$([regex]::Escape($Distro))\s" }) | Select-Object -First 1
if ($verLine -and ($verLine -notmatch '\s2\s*$')) {
    Write-Host "REFUSED: '$Distro' does not appear to be WSL version 2: '$verLine'"
    exit 2
}

if (-not (Test-Path -LiteralPath $ProbeWin)) {
    Write-Host "REFUSED: $ProbeWin not found."
    exit 2
}
$bytes = [IO.File]::ReadAllBytes($ProbeWin)
if ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF) {
    Write-Host 'REFUSED: probe-74.sh has a UTF-8 BOM; rewrite it LF/no-BOM.'
    exit 2
}
if ([Array]::IndexOf($bytes, [byte]13) -ge 0) {
    Write-Host 'REFUSED: probe-74.sh contains CR bytes; rewrite it LF/no-BOM.'
    exit 2
}
$hostHash = (Get-FileHash -LiteralPath $ProbeWin -Algorithm SHA256).Hash.ToLowerInvariant()

$base = @('-d', $Distro)
if ($User) { $base += @('-u', $User) }

# Who will the probe run as? Refuse uid 0.
$uid = Get-WslText -WslArgs ($base + @('--', 'id', '-u'))
if ($uid.Code -ne 0) {
    Write-Host "REFUSED: could not run 'id -u' in '$Distro' (rc=$($uid.Code)): $($uid.Text)"
    exit 2
}
if ($uid.Text.Trim() -eq '0') {
    Write-Host "REFUSED: '$Distro' would run the probe as uid 0. Set a normal default user (owner step) or pass -User <name>."
    exit 2
}

$stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
$tmpSh = "/tmp/probe-74-$stamp.sh"

# Copy inside the distro from the /mnt/d automount (no string is piped into wsl).
$cp = Get-WslText -WslArgs ($base + @('--', 'cp', '--', $ProbeMnt, $tmpSh))
if ($cp.Code -ne 0) {
    Write-Host "REFUSED: copy from $ProbeMnt failed (rc=$($cp.Code)): $($cp.Text)"
    Write-Host 'If /mnt/d automount is disabled, copy via Explorer to \\wsl$\<distro>\tmp\ instead and re-run.'
    exit 2
}
$inHash = Get-WslText -WslArgs ($base + @('--', 'sha256sum', '--', $tmpSh))
$inHashVal = ($inHash.Text.Trim() -split '\s+')[0]
if ($inHashVal -ne $hostHash) {
    Write-Host "REFUSED: in-distro copy hash $inHashVal != host hash $hostHash"
    [void](Get-WslText -WslArgs ($base + @('--', 'rm', '-f', '--', $tmpSh)))
    exit 2
}

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$outFile = Join-Path $OutDir "probe-$Distro-$stamp.txt"
$userPart = ''
if ($User) { $userPart = "-u $User " }
$cmdLine = "wsl.exe -d $Distro $userPart-- bash $tmpSh > `"$outFile`" 2>&1"
Write-Host "Running: $cmdLine"
& cmd.exe /d /c $cmdLine
$runRc = $LASTEXITCODE

[void](Get-WslText -WslArgs ($base + @('--', 'rm', '-f', '--', $tmpSh)))

if (-not (Test-Path -LiteralPath $outFile)) {
    Write-Host "Probe produced no output file (rc=$runRc)."
    exit 3
}
$outHash = (Get-FileHash -LiteralPath $outFile -Algorithm SHA256).Hash.ToLowerInvariant()
$shaLine = "$outHash  $(Split-Path -Leaf $outFile)`n"
[IO.File]::WriteAllText("$outFile.sha256", $shaLine, (New-Object System.Text.UTF8Encoding($false)))

$items = Get-Content -LiteralPath $outFile | Where-Object { $_ -match '^ITEM\|' } | ForEach-Object {
    $f = $_ -split '\|', 4
    [pscustomobject]@{ Item = $f[1]; Status = $f[2]; Evidence = $f[3] }
}
Write-Host ''
Write-Host "Distro: $Distro   probe sha256: $hostHash   run rc: $runRc"
Write-Host "Output: $outFile"
Write-Host "SHA256: $outHash ($outFile.sha256)"
$items | Format-Table -AutoSize -Wrap Item, Status, Evidence | Out-String -Width 220 | Write-Host
$counts = $items | Group-Object Status | ForEach-Object { "$($_.Name)=$($_.Count)" }
Write-Host ("Counts: " + ($counts -join ' '))
if (-not $items) { Write-Host 'WARNING: no ITEM lines found; inspect the output file.'; exit 3 }
exit 0
