# Run on Windows (PowerShell). Copies the local API token from the WSL2 distro to the place the
# desktop app reads it (owner Decision 34, W1/W8; WSL2-KERNEL-DESIGN-1210 gap G5).
#
# Why a script: a PowerShell '>' redirect or Set-Content/Out-File can add a UTF-8 BOM and CRLF.
# The desktop app's read_token (apps/desktop/src-tauri/src/main.rs) trims whitespace but not
# U+FEFF, so a BOM makes it refuse the file. This script captures wsl.exe's raw stdout bytes,
# checks they are one token (32-128 chars of A-Z a-z 0-9 - _), and writes exactly those ASCII bytes
# with [IO.File]::WriteAllBytes: no BOM, no CR, no newline.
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
    $ms = New-Object System.IO.MemoryStream
    $p.StandardOutput.BaseStream.CopyTo($ms)     # raw bytes, no console decoding
    $null = $p.StandardError.ReadToEnd()          # never echoed: it could contain token text
    $p.WaitForExit()
    if ($p.ExitCode -ne 0) { throw "wsl.exe could not read the token (exit $($p.ExitCode)); has the daemon created /srv/jarvis/data/api_token?" }
    return ,$ms.ToArray()
}

try {
    if ((Split-Path -Leaf $Destination) -cne 'api_token') {
        throw 'refused: the destination file must be named api_token (the desktop app accepts only that name)'
    }
    if ($SourceFile) { $raw = [System.IO.File]::ReadAllBytes($SourceFile) } else { $raw = Read-WslTokenBytes $Distro }
    $bytes = Get-TokenBytes $raw
    $dir = Split-Path -Parent $Destination
    if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    [System.IO.File]::WriteAllBytes($Destination, $bytes)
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
