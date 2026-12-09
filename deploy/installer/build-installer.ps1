<#
 JARVIS Windows installer build (UNVERIFIED BUILD, never executed).
 Owner rule: the installer is built ONLY from a commit reachable from origin/master (after merges).
#>
[CmdletBinding()]
param(
  [string]$Repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path,
  [string]$OutDir = (Join-Path $Repo 'dist'),
  [ValidateSet('pyinstaller','embeddable')][string]$Bundle = 'pyinstaller',
  [string]$CertThumbprint = $env:JARVIS_SIGN_CERT_THUMBPRINT   # PLACEHOLDER: owner's code-signing certificate
)
$ErrorActionPreference = 'Stop'

# --- Gate: HEAD must be reachable from origin/master -------------------------
git -C $Repo fetch origin master | Out-Null
$head = (git -C $Repo rev-parse HEAD).Trim()
git -C $Repo merge-base --is-ancestor $head origin/master
if ($LASTEXITCODE -ne 0) { throw "REFUSED: $head is not reachable from origin/master. Build installers only after merge." }
$dirty = git -C $Repo status --porcelain
if ($dirty) { throw "REFUSED: working tree not clean." }

New-Item -ItemType Directory -Force $OutDir | Out-Null
$core = Join-Path $Repo '01-CORE-ENGINE'

# --- Step 1: Python runtime bundle -------------------------------------------
if ($Bundle -eq 'pyinstaller') {
  python -m pip install pyinstaller
  Push-Location $core
  try { python -m PyInstaller --noconfirm --name jarvis-platform --distpath (Join-Path $OutDir 'runtime') `
        --paths . --collect-submodules jarvis_platform --collect-submodules core `
        --collect-submodules security --collect-submodules infrastructure jarvis_platform\__main__.py }
  finally { Pop-Location }
} else {
  # embeddable: download python-3.12.x-embed-amd64.zip, unpack to $OutDir\runtime\python, copy $core
  # sources beside it, and add a jarvis.cmd launcher running: python -m jarvis_platform api
  throw "embeddable bundle: fill in the pinned download URL + SHA-256 first (not implemented)."
}

# --- Step 2: Tauri NSIS installer (apps/desktop, built by the desktop track) ---
Push-Location (Join-Path $Repo 'apps\desktop')
try { npm ci; npx tauri build --bundles nsis } finally { Pop-Location }
$nsis = Get-ChildItem (Join-Path $Repo 'apps\desktop\src-tauri\target\release\bundle\nsis') -Filter *.exe | Select-Object -First 1
if (-not $nsis) { throw 'Tauri build produced no NSIS installer.' }
Copy-Item $nsis.FullName $OutDir

# --- Step 3: signing (placeholder) -------------------------------------------
if ($CertThumbprint) {
  & signtool.exe sign /sha1 $CertThumbprint /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 (Join-Path $OutDir $nsis.Name)
} else {
  Write-Warning 'UNSIGNED: set JARVIS_SIGN_CERT_THUMBPRINT to the owner certificate thumbprint. Do not distribute unsigned.'
}
Get-FileHash (Join-Path $OutDir $nsis.Name) -Algorithm SHA256 | Format-List
"Built from $head"
