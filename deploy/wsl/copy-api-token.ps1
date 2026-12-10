# Run on Windows (PowerShell). Copies the local API token from the WSL2 distro to the place the
# desktop app reads it (owner Decision 34, W1/W8; WSL2-KERNEL-DESIGN-1210 gap G5).
#
# Why a script: a PowerShell '>' redirect or Set-Content/Out-File can add a UTF-8 BOM and CRLF.
# The desktop app's read_token (apps/desktop/src-tauri/src/main.rs) trims whitespace but not
# U+FEFF, so a BOM makes it refuse the file. This script captures wsl.exe's raw stdout bytes,
# checks they are one token (32-128 chars of A-Z a-z 0-9 - _), and writes exactly those ASCII bytes
# with a FileStream: no BOM, no CR, no newline, and a protected ACL (you + SYSTEM only).
#
#   powershell -ExecutionPolicy Bypass -File deploy\wsl\copy-api-token.ps1
#   (then set the desktop app's Settings "Token file path" to %LOCALAPPDATA%\JARVIS\api_token)
#
# It reads /srv/jarvis/data/api_token (jarvis 0600) through 'wsl.exe -u root'. That is the same
# 'wsl -u root' gap disclosed in deploy/wsl/README.md: any process of your Windows user can do it.
# The copy is a Windows-side secret file readable by your Windows user's processes.
# -SourceFile reads a local file instead of WSL (offline use and tests); nothing else changes.
param(
    [string]$Distro = 'jarvis-kernel',
    [string]$Destination = '',
    [string]$SourceFile = ''
)
$ErrorActionPreference = 'Stop'
if (-not $Destination) { $Destination = Join-Path $env:LOCALAPPDATA 'JARVIS\api_token' }

function Get-TokenBytes([byte[]]$Raw) {
    # Strip only ASCII whitespace at the ends (a trailing LF/CRLF from cat or an editor).
    $start = 0; $end = $Raw.Length
    while ($start -lt $end -and @(9, 10, 13, 32) -contains $Raw[$start]) { $start++ }
    while ($end -gt $start -and @(9, 10, 13, 32) -contains $Raw[$end - 1]) { $end-- }
    $len = $end - $start
    if ($len -lt 32 -or $len -gt 128) { throw 'refused: the source does not contain an API token (length)' }
    $out = New-Object byte[] $len
    [Array]::Copy($Raw, $start, $out, 0, $len)
    foreach ($b in $out) {
        $ok = ($b -ge 48 -and $b -le 57) -or ($b -ge 65 -and $b -le 90) -or ($b -ge 97 -and $b -le 122) -or $b -eq 45 -or $b -eq 95
        if (-not $ok) { throw 'refused: the source does not contain an API token (a BOM or other non-token byte)' }
    }
    return ,$out
}

function Read-WslTokenBytes([string]$Name) {
    if ($Name -notmatch '^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$') { throw "refused: invalid distro name '$Name'" }
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = 'wsl.exe'
    $psi.Arguments = "-d $Name -u root -- cat /srv/jarvis/data/api_token"
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $p = [System.Diagnostics.Process]::Start($psi)
    $errTask = $p.StandardError.ReadToEndAsync()  # drained concurrently: a full stderr pipe cannot block
    $ms = New-Object System.IO.MemoryStream
    $p.StandardOutput.BaseStream.CopyTo($ms)     # raw bytes, no console decoding
    $p.WaitForExit()
    $null = $errTask.Result                       # never echoed: it could contain token text
    if ($p.ExitCode -ne 0) { throw "wsl.exe could not read the token (exit $($p.ExitCode)); has the daemon created /srv/jarvis/data/api_token?" }
    return ,$ms.ToArray()
}

# The token file gets a PROTECTED ACL: only the current user and SYSTEM, nothing inherited. So a
# destination under a shared folder (C:\Users\Public, C:\ProgramData) does not leak it to other
# local users. An existing destination is removed first (never written through, so its old ACL
# or a reparse point at that path is not reused); a reparse point or directory there is refused.
function New-PrivateFileSecurity {
    $sec = New-Object System.Security.AccessControl.FileSecurity
    $sec.SetAccessRuleProtection($true, $false)
    $me = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
    $system = New-Object System.Security.Principal.SecurityIdentifier 'S-1-5-18'
    foreach ($sid in @($me, $system)) {
        $rule = New-Object System.Security.AccessControl.FileSystemAccessRule($sid, 'FullControl', 'Allow')
        $sec.AddAccessRule($rule)
    }
    return $sec
}

function Write-PrivateFile([string]$Path, [byte[]]$Bytes) {
    if (Test-Path -LiteralPath $Path) {
        $item = Get-Item -LiteralPath $Path -Force
        if ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) { throw 'refused: the destination is a reparse point (link)' }
        if ($item.PSIsContainer) { throw 'refused: the destination is a directory' }
        Remove-Item -LiteralPath $Path -Force
    }
    $fs = New-Object System.IO.FileStream($Path, [System.IO.FileMode]::CreateNew,
        [System.Security.AccessControl.FileSystemRights]::Write, [System.IO.FileShare]::None, 4096,
        [System.IO.FileOptions]::None, (New-PrivateFileSecurity))
    try { $fs.Write($Bytes, 0, $Bytes.Length) } finally { $fs.Dispose() }
}

function Assert-PrivateAcl([string]$Path) {
    $acl = Get-Acl -LiteralPath $Path
    $allowed = @([System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value, 'S-1-5-18')
    $rules = $acl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier])
    if (-not $acl.AreAccessRulesProtected) { throw 'refused: the token file ACL still inherits' }
    foreach ($r in $rules) {
        if ($r.IsInherited -or ($allowed -notcontains $r.IdentityReference.Value)) {
            throw 'refused: the token file ACL grants someone other than you and SYSTEM'
        }
    }
}

try {
    if ((Split-Path -Leaf $Destination) -cne 'api_token') {
        throw 'refused: the destination file must be named api_token (the desktop app accepts only that name)'
    }
    if ($SourceFile) { $raw = [System.IO.File]::ReadAllBytes($SourceFile) } else { $raw = Read-WslTokenBytes $Distro }
    $bytes = Get-TokenBytes $raw
    $dir = Split-Path -Parent $Destination
    if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    Write-PrivateFile $Destination $bytes
    Assert-PrivateAcl $Destination
    $back = [System.IO.File]::ReadAllBytes($Destination)
    if ($back.Length -ne $bytes.Length -or ($back -contains 13) -or ($back -contains 10) -or ($back.Length -ge 3 -and $back[0] -eq 0xEF -and $back[1] -eq 0xBB -and $back[2] -eq 0xBF)) {
        throw 'refused: read-back check failed'
    }
    Write-Host "ok: wrote $($bytes.Length) token bytes (no BOM, no newline) to $Destination"
    Write-Host 'Set the desktop app Settings "Token file path" to that file.'
    exit 0
} catch {
    Write-Host $_.Exception.Message
    exit 1
}
