<#
 JARVIS Windows installer build (UNVERIFIED BUILD: the build steps have never been executed).
 Owner rule: the installer is built ONLY from a commit reachable from origin/master (after merges).

 What this can build today: a UI-ONLY installer (the Tauri desktop app). It does NOT contain the
 Python backend (daemon + local API): bundling the backend is not implemented. An installed app
 therefore shows OFFLINE until a backend is started separately. See README.md.

 The script checks its prerequisites FIRST and stops with the full list of what is missing.
   -CheckOnly   only run the prerequisite check (exit 0 = all present, 1 = something missing)
   -UiOnly      acknowledge that the installer will not contain the backend (required to build)
#>
[CmdletBinding()]
param(
  [string]$Repo = '',      # default: the repository this script lives in
  [string]$OutDir = '',    # default: <Repo>\dist
  [switch]$CheckOnly,
  [switch]$UiOnly,
  [string]$CertThumbprint = $env:JARVIS_SIGN_CERT_THUMBPRINT   # PLACEHOLDER: owner's code-signing certificate
)
$ErrorActionPreference = 'Stop'
# Resolved here, not in param(): Windows PowerShell 5.1 leaves $PSScriptRoot empty inside
# parameter defaults, which made the original script fail on its first line.
if (-not $Repo) { $Repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path }
if (-not $OutDir) { $OutDir = Join-Path $Repo 'dist' }

function Get-MissingPrerequisite {
  param([string]$RepoRoot, [bool]$AcceptUiOnly)
  $missing = @()
  $desktop = Join-Path $RepoRoot 'apps\desktop'
  $icon = Join-Path $desktop 'src-tauri\icons\icon.ico'
  if (-not (Test-Path -LiteralPath $icon -PathType Leaf)) {
    $missing += "ICON: $icon does not exist. tauri.conf.json needs it and 'tauri build' fails without it. " +
                "The owner must supply the artwork (for example: npx tauri icon <your-logo.png> in apps\desktop). " +
                "This script does not invent one."
  }
  foreach ($tool in 'cargo', 'rustc') {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
      $missing += "RUST: '$tool' is not on PATH. Install the Rust MSVC toolchain (rustup) and the Visual Studio C++ build tools."
    }
  }
  foreach ($tool in 'node', 'npm') {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
      $missing += "NODE: '$tool' is not on PATH. Install Node.js LTS."
    }
  }
  if (-not (Test-Path -LiteralPath (Join-Path $desktop 'node_modules') -PathType Container)) {
    $missing += "NODE_MODULES: $desktop\node_modules does not exist. Run 'npm ci' in apps\desktop first " +
                "(needs network; this script installs nothing)."
  }
  if (-not $AcceptUiOnly) {
    $missing += "BACKEND: bundling the Python backend into the installer is NOT IMPLEMENTED. The installer " +
                "would contain only the desktop UI, which shows OFFLINE without a backend. Re-run with -UiOnly " +
                "to build that UI-only installer knowingly."
  }
  return ,$missing
}

$missing = Get-MissingPrerequisite -RepoRoot $Repo -AcceptUiOnly:$UiOnly.IsPresent
if ($missing.Count -gt 0) {
  Write-Host "REFUSED: $($missing.Count) installer prerequisite(s) missing. Nothing was built."
  $n = 0
  foreach ($m in $missing) { $n++; Write-Host "  $n. $m" }
  exit 1
}
if ($CheckOnly) { Write-Host 'Prerequisites present (UI-only installer). Nothing was built (-CheckOnly).'; exit 0 }

# --- Gate: HEAD must be reachable from origin/master -------------------------
git -C $Repo fetch origin master | Out-Null
$head = (git -C $Repo rev-parse HEAD).Trim()
git -C $Repo merge-base --is-ancestor $head origin/master
if ($LASTEXITCODE -ne 0) { throw "REFUSED: $head is not reachable from origin/master. Build installers only after merge." }
$dirty = git -C $Repo status --porcelain
if ($dirty) { throw "REFUSED: working tree not clean." }

New-Item -ItemType Directory -Force $OutDir | Out-Null

# --- Step 1: Python backend bundle: NOT IMPLEMENTED ----------------------------
# An earlier draft ran PyInstaller here, but its output was never put into the installer, so it
# was removed rather than left looking like a feature. Open work: build the backend (pinned
# PyInstaller or pinned embeddable Python + SHA-256), register it as a Tauri sidecar, start it
# from the app, and give it Windows paths (the runtime defaults are /srv/jarvis and /etc/jarvis/HALT).
Write-Warning 'UI-ONLY installer: the Python backend (daemon + API) is NOT included.'

# --- Step 2: Tauri NSIS installer (apps/desktop) -------------------------------
Push-Location (Join-Path $Repo 'apps\desktop')
try { npx tauri build --bundles nsis; if ($LASTEXITCODE -ne 0) { throw "tauri build failed (exit $LASTEXITCODE)." } }
finally { Pop-Location }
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
"Built from $head (UI-only installer; backend not included)"
