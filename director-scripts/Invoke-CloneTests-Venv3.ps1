# Invoke-CloneTests-Venv3.ps1 -- copy of Invoke-CloneTests-Venv2.ps1 (2026-12-11, Council pr84-linux-r1).
# VENV3 ADDITION: -ExtraWheelDir <folder of Linux wheels> [-ExtraPackages <names>]. The wheels are
# tarred on the host (sha256 of every wheel logged), copied with scp, and installed OFFLINE into the
# clone's venv: pip is bootstrapped from the pip wheel in that folder (python pip.whl/pip install
# --no-index), then `~/lrvenv/bin/python -I -m pip install --no-index --find-links ~/wheels <names>`.
# Setup fails closed unless every named package then imports. Still no network, no sudo; all
# safety properties of Venv2 below are unchanged.
# Invoke-CloneTests-Venv.ps1 -- copy of Invoke-CloneTests-UserSite.ps1 (M1 Phase 4 lane F4, Decision 45).
# THE ONE DIFFERENCE: inside the disposable clone, pytest runs from a Python VENV, not from the
# system python3 with PYTHONPATH / the user site.
#   - UserSite variant: pydeps go to ~/pydeps (PYTHONPATH) and ~/.local (user site). A contained child
#     runs as `python -I`, and isolated mode ignores BOTH, so 14 contained-pytest tests skip on Linux
#     (REVIEW-wp00a finding 1: tier3build x8, build_tools, containment x2, sim F17/F19/F25).
#   - This variant: `python3 -I -m venv --without-pip [--system-site-packages] ~/lrvenv`, the same
#     offline pydeps.tar is extracted into the venv's OWN site-packages, and every pytest run uses
#     ~/lrvenv/bin/python. `python -I` children of that interpreter can import pytest, so those 14
#     tests must RUN (pass or fail) instead of skipping. Setup stops unless
#     `~/lrvenv/bin/python -I -c "import pytest"` works. PYTHONPATH is unset; nothing goes to ~/.local.
#   - Still no network and no pip: the venv is made --without-pip and the packages are a tar extract.
#   - -IsolatedVenv drops --system-site-packages (closest to runbook Stage 4; default keeps the system
#     packages visible so results stay comparable with the earlier UserSite runs).
# Every safety property of the original is unchanged: forbidden VM names, linked clone of the
# jarvis-cleanbase snapshot only, base never started, host port 2222 (one run at a time), -Memory,
# sha256 verification of the outputs, clone powered off and deleted, no sudo.
# STATUS: written 2026-12-11, NOT RUN by its author (the lead runs Linux).
<#
.SYNOPSIS
  [Venv variant: pytest runs from a venv made inside the clone (pydeps extracted into the venv's own site-packages), so contained `python -I` children can import pytest] Offline Linux pytest runner on a disposable VirtualBox linked clone of jarvis-cleanbase.

.DESCRIPTION
  1. Linked-clones jarvis-cleanbase @ snapshot clean-base -> jarvis-lnx-<Label>, (re)sets NAT rule
     ssh tcp 127.0.0.1:2222 -> :22 on the CLONE only, starts it headless, waits for SSH.
     The base VM is never started or modified.
  2. Copies pytest OFFLINE: tars the pure-Python packages pytest, _pytest, py.py, pluggy, iniconfig,
     packaging, pygments (+ dist-info) from a local Python 3.12 site-packages; in the clone creates
     ~/lrvenv (python3 -I -m venv --without-pip) and extracts the tar into that venv's site-packages;
     checks `~/lrvenv/bin/python -I -c "import pytest"`. No network installs, no PYTHONPATH.
  3. For each tree in the spec: git archive <commit> -> tar under D:\jarvis-work\linux-runs\<Label>\,
     scp, extract, run each requested pytest command from 01-CORE-ENGINE
     (~/lrvenv/bin/python -m pytest -q -p no:cacheprovider -rfE <args>), with wall-clock timing.
  4. Copies outputs back to ...\<Label>\out\, verifies sha256 (guest sha256sum vs host Get-FileHash),
     writes SHA256SUMS.txt, then powers off and DELETES the clone (unregistervm --delete) unless
     -KeepClone. Every step is logged to ...\<Label>\runner.log.

  No sudo is used, so the VM password file is never touched.

.PARAMETER SpecFile
  JSON file:
  { "label": "f102s1",
    "trees": [ { "name": "master", "repo": "C:\\Users\\DELL\\Downloads\\jarvis-h0", "commit": "aec1c87",
                 "runs": [ { "name": "full", "args": "" },
                           { "name": "focus", "args": "tests/test_x.py" } ] } ] }
  Tree and run names must match ^[A-Za-z0-9_.-]+$. "args" is appended verbatim to the pytest
  command inside the guest (sh syntax, no double quotes).
#>
[CmdletBinding()]
param(
  [Parameter(Mandatory)] [string]$SpecFile,
  [string]$SitePackages = 'C:\Users\DELL\Downloads\jarvis-h0\.venv\Lib\site-packages',
  [int]$RunTimeoutSec = 7200,
  [int]$Memory = 0,
  [int]$Cpus = 0,
  [switch]$IsolatedVenv,
  [switch]$KeepClone,
  [string]$ExtraWheelDir = '',
  [string[]]$ExtraPackages = @('pytest==9.2.0','pytest-cov','Pillow==12.3.0','opencv-python-headless==5.0.0.93','numpy==2.5.2','playwright==1.62.0'),
  [string[]]$ImportCheck = @('pytest','pytest_cov','PIL','cv2','numpy','playwright')
)
$ErrorActionPreference = 'Stop'
$VB      = 'C:\Program Files\Oracle\VirtualBox\VBoxManage.exe'
$BaseVM  = 'jarvis-cleanbase'
$BaseSnap= 'clean-base'
$Forbidden = @('jarvis-gateb','jarvis-gateb2','jarvis-cleanbase')
$Port    = 2222
$SSHO    = '-i D:\jarvis-vm\access\id_ed25519 -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=30 -o UserKnownHostsFile=D:\jarvis-vm\access\known_hosts_cleanbase'
$UTF8NB  = New-Object System.Text.UTF8Encoding($false)

$spec  = Get-Content -Raw $SpecFile | ConvertFrom-Json
$Label = [string]$spec.label
if ($Label -notmatch '^[A-Za-z0-9_.-]+$') { throw "bad label '$Label'" }
$Clone = "jarvis-lnx-$Label"
if ($Forbidden -contains $Clone) { throw "refusing clone name $Clone" }
$Root  = "D:\jarvis-work\linux-runs\$Label"
$Out   = "$Root\out"
$Tmp   = "$Root\tmp"
if (Test-Path $Out) { throw "$Out already exists; use a new label" }
New-Item -ItemType Directory -Force $Root,$Out,$Tmp | Out-Null
$Log = "$Root\runner.log"

function Write-Log($m) { $l = "{0:yyyy-MM-ddTHH:mm:ssK} {1}" -f (Get-Date), $m; Add-Content -Encoding UTF8 $Log $l; Write-Host $l }
function Invoke-VB { param([Parameter(ValueFromRemainingArguments)]$a)
  if ($a -match '^jarvis-(gateb2?|cleanbase)$' -and $a[0] -ne 'clonevm' -and $a[0] -ne 'showvminfo' -and $a[0] -ne 'snapshot') { throw "refusing VBoxManage $($a -join ' ') on protected VM" }
  $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'   # VBoxManage writes progress to stderr
  try { $r = & $VB @a 2>&1; $c = $LASTEXITCODE } finally { $ErrorActionPreference = $eap }
  if ($a[0] -eq 'clonevm' -and $c -eq 0) { $script:cloneCreated = $true }
  Write-Log ("VBoxManage {0} -> exit {1}" -f ($a -join ' '), $c)
  if ($c -ne 0) { Write-Log ($r | Out-String); throw "VBoxManage failed: $($a -join ' ')" }; $r }
function Write-LF($path, $text) { [IO.File]::WriteAllText($path, ($text -replace "`r`n", "`n"), $UTF8NB) }
function Invoke-Guest($cmdline, $outFile) {
  cmd /c "ssh $SSHO -p $Port jarvisadmin@127.0.0.1 `"$cmdline`" > `"$outFile`" 2>&1 < NUL"; $c = $LASTEXITCODE
  return $c }
function Send-Guest($local, $remote) {
  $o = "$Tmp\scp-last.txt"; cmd /c "scp $SSHO -P $Port `"$local`" jarvisadmin@127.0.0.1:$remote > `"$o`" 2>&1 < NUL"
  if ($LASTEXITCODE -ne 0) { Write-Log (Get-Content -Raw $o); throw "scp to guest failed: $local" }; Write-Log "sent $local -> $remote" }
function Get-Guest($remote, $local) {
  $o = "$Tmp\scp-last.txt"; cmd /c "scp $SSHO -P $Port jarvisadmin@127.0.0.1:$remote `"$local`" > `"$o`" 2>&1 < NUL"
  if ($LASTEXITCODE -ne 0) { Write-Log (Get-Content -Raw $o); throw "scp from guest failed: $remote" } }

Write-Log "=== Invoke-CloneTests-Venv label=$Label clone=$Clone spec=$SpecFile isolatedVenv=$([bool]$IsolatedVenv)"

# ---------- 0. preflight ----------
$vms = (& $VB list vms) | ForEach-Object { ($_ -split '"')[1] }
if ($vms -contains $Clone) { throw "VM $Clone already exists; refusing to reuse" }
$running = (& $VB list runningvms) | ForEach-Object { ($_ -split '"')[1] }
foreach ($r in $running) {
  $fw = & $VB showvminfo $r --machinereadable | Select-String '^Forwarding' | Where-Object { $_ -match ",$Port," }
  if ($fw) { throw "running VM '$r' forwards host port $Port; refusing" } }
if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) { throw "host port $Port already listening; refusing" }
$configured = foreach ($v in $vms) { if (& $VB showvminfo $v --machinereadable | Select-String '^Forwarding' | Where-Object { $_ -match ",$Port," }) { $v } }
Write-Log ("preflight: running VMs=[{0}]; VMs with a (dormant) $Port rule configured=[{1}]; port free" -f ($running -join ','), ($configured -join ','))
if ($running -contains $BaseVM) { throw "base VM is running; refusing" }

# ---------- 2a. offline pytest bundle (host side, before any VM work) ----------
$pkgs = @('pytest','_pytest','py.py','pluggy','iniconfig','packaging','pygments')
$items = @()
foreach ($p in $pkgs) { if (-not (Test-Path "$SitePackages\$p")) { throw "missing $p in $SitePackages" }; $items += $p }
$items += (Get-ChildItem $SitePackages -Directory | Where-Object { $_.Name -match '^(pytest|pluggy|iniconfig|packaging|pygments)-[0-9].*\.dist-info$' }).Name
$compiled = Get-ChildItem ($items | ForEach-Object { "$SitePackages\$_" }) -Recurse -Include *.pyd,*.so,*.dll -ErrorAction SilentlyContinue
if ($compiled) { throw "non-pure files in bundle: $($compiled.FullName -join ', ')" }
$depTar = "$Root\pydeps.tar"
& tar.exe -cf $depTar --exclude __pycache__ -C $SitePackages @items; if ($LASTEXITCODE -ne 0) { throw "tar pydeps failed" }
Write-Log ("pydeps.tar items: {0}; sha256 {1}" -f ($items -join ' '), (Get-FileHash $depTar -Algorithm SHA256).Hash)

# ---------- 2c. Venv3: extra Linux wheels (host side) ----------
$wheelTar = $null; $pipWhl = $null
if ($ExtraWheelDir) {
  if (-not (Test-Path -LiteralPath $ExtraWheelDir -PathType Container)) { throw "ExtraWheelDir not found: $ExtraWheelDir" }
  $whls = Get-ChildItem -LiteralPath $ExtraWheelDir -File -Filter *.whl | Sort-Object Name
  if (-not $whls) { throw "no wheels in $ExtraWheelDir" }
  foreach ($w in $whls) {
    if ($w.Name -notmatch '^[A-Za-z0-9_.+-]+\.whl$') { throw "bad wheel name $($w.Name)" }
    if ($w.Name -match 'win32|win_amd64|macosx') { throw "non-Linux wheel $($w.Name)" }
    Write-Log ("wheel {0} sha256 {1}" -f $w.Name, (Get-FileHash $w.FullName -Algorithm SHA256).Hash) }
  $pipWhl = ($whls | Where-Object Name -match '^pip-[0-9][^-]*-py3-none-any\.whl$' | Select-Object -First 1).Name
  if (-not $pipWhl) { throw "no pip wheel in $ExtraWheelDir" }
  foreach ($p in $ExtraPackages + $ImportCheck) { if ($p -notmatch '^[A-Za-z0-9_.=-]+$') { throw "bad package/import name $p" } }
  $wheelTar = "$Root\wheels.tar"
  & tar.exe -cf $wheelTar -C $ExtraWheelDir @($whls.Name); if ($LASTEXITCODE -ne 0) { throw "tar wheels failed" }
  Write-Log ("wheels.tar: {0} wheels; sha256 {1}; pip bootstrap {2}; install {3}" -f $whls.Count, (Get-FileHash $wheelTar -Algorithm SHA256).Hash, $pipWhl, ($ExtraPackages -join ' '))
}

# ---------- 3a. git archives (host side) ----------
foreach ($t in $spec.trees) {
  if ($t.name -notmatch '^[A-Za-z0-9_.-]+$') { throw "bad tree name $($t.name)" }
  $full = (& git -C $t.repo rev-parse --verify "$($t.commit)^{commit}").Trim(); if ($LASTEXITCODE -ne 0) { throw "bad commit $($t.commit)" }
  $t | Add-Member -NotePropertyName fullsha -NotePropertyValue $full -Force
  $tar = "$Root\tree-$($t.name).tar"
  & git -C $t.repo archive --format=tar -o $tar $full; if ($LASTEXITCODE -ne 0) { throw "git archive failed for $($t.name)" }
  Write-Log ("tree {0}: {1} @ {2}; tar sha256 {3}" -f $t.name, $t.repo, $full, (Get-FileHash $tar -Algorithm SHA256).Hash)
  foreach ($r in $t.runs) { if ($r.name -notmatch '^[A-Za-z0-9_.-]+$' -or ([string]$r.args).Contains('"')) { throw "bad run $($r.name)" } }
}

# ---------- guest driver ----------
$sh = @"
#!/bin/sh
# generated by Invoke-CloneTests-Venv.ps1 (label $Label)
set -u
L=`$HOME/lr; mkdir -p `$L/out
exec > `$L/out/driver.log 2>&1
echo "start `$(date -u +%FT%TZ)"
uname -a; cat /etc/os-release | head -2; nproc; free -m | head -2
unset PYTHONPATH PYTHONHOME
export PYTHONDONTWRITEBYTECODE=1
VPY=`$HOME/lrvenv/bin/python
`$VPY --version; `$VPY -m pytest --version
`$VPY -I -c "import pytest, sys; print('isolated import ok: pytest', pytest.__version__, 'prefix', sys.prefix, 'base_prefix', sys.base_prefix)"
echo "isolated_import_rc=`$?"
echo venv-cfg: && cat `$HOME/lrvenv/pyvenv.cfg
"@
# Guest venv setup (its own LF file, so no quoting goes through cmd/ssh). Fails closed: any error
# stops the run before a test starts.
$sysSite = if ($IsolatedVenv) { '' } else { '--system-site-packages ' }
$venvSh = @"
#!/bin/sh
# generated by Invoke-CloneTests-Venv.ps1 (label $Label)
set -eu
cd "`$HOME"
unset PYTHONPATH PYTHONHOME || true
rm -rf pydeps lr lrvenv
echo "system python3: `$(python3 --version 2>&1)"
if python3 -I -c "import pytest" 2>/dev/null; then echo "note: system python3 -I already imports pytest"; else echo "system python3 -I cannot import pytest (expected on the clean base)"; fi
python3 -I -m venv --without-pip $sysSite"`$HOME/lrvenv"
VPY="`$HOME/lrvenv/bin/python"
SP=`$("`$VPY" -I -c "import sysconfig; print(sysconfig.get_paths()['purelib'])")
case "`$SP" in "`$HOME/lrvenv/"*) ;; *) echo "REFUSED: venv purelib is outside the venv: `$SP"; exit 1 ;; esac
[ -d "`$SP" ] || { echo "REFUSED: venv site-packages missing: `$SP"; exit 1; }
tar -xf "`$HOME/pydeps.tar" -C "`$SP"
echo "venv site-packages: `$SP"; ls "`$SP"
cat "`$HOME/lrvenv/pyvenv.cfg"
$(if ($wheelTar) { @"
# Venv3: offline wheel install
export PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_INPUT=1 PIP_CONFIG_FILE=/dev/null
rm -rf "`$HOME/wheels"; mkdir -p "`$HOME/wheels"; tar -xf "`$HOME/wheels.tar" -C "`$HOME/wheels"
ls -l "`$HOME/wheels"
"`$VPY" "`$HOME/wheels/$pipWhl/pip" install --no-index --find-links "`$HOME/wheels" "`$HOME/wheels/$pipWhl"
"`$VPY" -I -m pip --version
"`$VPY" -I -m pip install --no-index --find-links "`$HOME/wheels" $($ExtraPackages -join ' ')
"`$VPY" -I -m pip list
"`$VPY" -I -c "import $($ImportCheck -join ', '); print('extra imports ok')"
echo EXTRA-WHEELS-OK
"@ })
"`$VPY" -I -c "import pytest, sys; print('isolated import ok: pytest', pytest.__version__, 'prefix', sys.prefix, 'base_prefix', sys.base_prefix)"
"`$VPY" -I -m pytest --version
"`$VPY" --version
echo VENV-SETUP-OK
"@
Write-LF "$Root\venv-setup.sh" $venvSh
foreach ($t in $spec.trees) {
  $sh += "`n`necho `"== tree $($t.name) $($t.fullsha)`"`nrm -rf `$L/$($t.name); mkdir -p `$L/$($t.name); tar -xf `$HOME/tree-$($t.name).tar -C `$L/$($t.name)`n"
  foreach ($r in $t.runs) {
    $f = "$($t.name)-$($r.name).txt"
    $sh += @"
cd `$L/$($t.name)/01-CORE-ENGINE
echo "tree=$($t.name) commit=$($t.fullsha) run=$($r.name)" > `$L/out/$f
echo "cmd: `$VPY -m pytest -q -p no:cacheprovider -rfE $($r.args)" >> `$L/out/$f
s=`$(date +%s.%N)
timeout $RunTimeoutSec `$VPY -m pytest -q -p no:cacheprovider -rfE $($r.args) >> `$L/out/$f 2>&1
rc=`$?
e=`$(date +%s.%N)
echo "exit=`$rc wall_seconds=`$(echo "`$e - `$s" | bc 2>/dev/null || python3 -c "print(`$e-`$s)")" >> `$L/out/$f
echo "done $f rc=`$rc `$(date -u +%FT%TZ)"

"@
  }
}
$sh += "`necho `"ALLDONE `$(date -u +%FT%TZ)`"`ncd `$L/out && sha256sum driver.log *.txt > guest-SHA256SUMS 2>/dev/null`ntouch `$L/ALLDONE`n"
Write-LF "$Root\driver.sh" $sh

# ---------- 1. clone + boot ----------
$cloneCreated = $false
try {
  Invoke-VB clonevm $BaseVM --snapshot $BaseSnap --options link --name $Clone --register | Out-Null
  $cloneCreated = $true
  $info = & $VB showvminfo $Clone --machinereadable
  foreach ($l in ($info | Select-String '^Forwarding\(\d+\)="([^,]+),')) { $n = $l.Matches[0].Groups[1].Value; Invoke-VB modifyvm $Clone --natpf1 delete $n | Out-Null }
  Invoke-VB modifyvm $Clone --natpf1 "ssh,tcp,127.0.0.1,$Port,,22" | Out-Null
  if ($Memory -gt 0) { Invoke-VB modifyvm $Clone --memory $Memory | Out-Null }
  if ($Cpus -gt 0)   { Invoke-VB modifyvm $Clone --cpus $Cpus | Out-Null }
  Write-Log ("clone config: " + ((& $VB showvminfo $Clone --machinereadable | Select-String '^(memory|cpus|Forwarding|CfgFile|"SATA-0-0")') -join ' | '))
  Invoke-VB startvm $Clone --type headless | Out-Null
  $ok = $false
  for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep 5
    if ((Invoke-Guest 'echo ssh-ok' "$Tmp\ssh-wait.txt") -eq 0) { $ok = $true; break } }
  if (-not $ok) { Write-Log (Get-Content -Raw "$Tmp\ssh-wait.txt"); throw "SSH did not come up" }
  Write-Log "SSH up after ~$((($i+1)*5)) s"

  # ---------- 2b/3b. upload + launch ----------
  Send-Guest $depTar 'pydeps.tar'
  if ($wheelTar) { Send-Guest $wheelTar 'wheels.tar' }
  foreach ($t in $spec.trees) { Send-Guest "$Root\tree-$($t.name).tar" "tree-$($t.name).tar" }
  Send-Guest "$Root\driver.sh" 'lr-driver.sh'
  Send-Guest "$Root\venv-setup.sh" 'lr-venv-setup.sh'
  if ((Invoke-Guest 'sh lr-venv-setup.sh' "$Out\venv-setup.txt") -ne 0) { throw "venv setup failed in guest: $(Get-Content -Raw "$Out\venv-setup.txt")" }
  if (-not (Select-String -Path "$Out\venv-setup.txt" -Pattern '^VENV-SETUP-OK$' -Quiet)) { throw "venv setup did not report VENV-SETUP-OK: $(Get-Content -Raw "$Out\venv-setup.txt")" }
  if ($wheelTar -and -not (Select-String -Path "$Out\venv-setup.txt" -Pattern '^EXTRA-WHEELS-OK$' -Quiet)) { throw "extra wheel install did not report EXTRA-WHEELS-OK: $(Get-Content -Raw "$Out\venv-setup.txt")" }
  Write-Log ("guest venv: " + ((Get-Content "$Out\venv-setup.txt") -join ' / '))
  Invoke-Guest 'nohup setsid sh lr-driver.sh > /dev/null 2>&1 < /dev/null &' "$Tmp\launch.txt" | Out-Null
  Write-Log "driver launched"
  $deadline = (Get-Date).AddSeconds($RunTimeoutSec * (@($spec.trees | ForEach-Object { @($_.runs) }).Count) + 600)  # Venv2: @() fixes PS5.1 .Count on a single run (was 600 s)
  while ($true) {
    Start-Sleep 30
    $c = Invoke-Guest 'test -f lr/ALLDONE && echo yes; tail -1 lr/out/driver.log' "$Tmp\poll.txt"
    $p = Get-Content -Raw "$Tmp\poll.txt"
    if ($p -match '(?m)^yes') { Write-Log "driver ALLDONE"; break }
    if ((Get-Date) -gt $deadline) { throw "driver did not finish before deadline; clone kept for inspection" } }

  # ---------- 4a. fetch + verify ----------
  Invoke-Guest 'cd lr/out && ls -1' "$Tmp\ls.txt" | Out-Null
  $files = Get-Content "$Tmp\ls.txt" | Where-Object { $_ -match '^[A-Za-z0-9_.-]+$' }
  foreach ($f in $files) { Get-Guest "lr/out/$f" "$Out\$f" }
  $guest = @{}
  foreach ($l in (Get-Content "$Out\guest-SHA256SUMS")) { $h, $n = $l -split '\s+\*?', 2; $guest[$n.Trim()] = $h.ToUpper() }
  $bad = @()
  foreach ($n in $guest.Keys) { $hh = (Get-FileHash "$Out\$n" -Algorithm SHA256).Hash; if ($hh -ne $guest[$n]) { $bad += $n } }
  if ($bad -or $guest.Count -eq 0) { throw "hash verification FAILED for: $($bad -join ', ') (clone kept)" }
  Write-Log "hash verification PASS for $($guest.Count) guest output files"
  $sums = Get-ChildItem $Out -File | Where-Object Name -ne 'SHA256SUMS.txt' | Sort-Object Name | ForEach-Object { "{0}  {1}" -f (Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower(), $_.Name }
  Write-LF "$Out\SHA256SUMS.txt" (($sums -join "`n") + "`n")
  $verified = $true
}
catch { Write-Log "ERROR: $_"; $verified = $false; throw }
finally {
  if ($cloneCreated) {
    $st = (& $VB showvminfo $Clone --machinereadable | Select-String '^VMState=').ToString()
    if ($st -notmatch 'poweroff') { Invoke-VB controlvm $Clone poweroff | Out-Null; Write-Log "clone $Clone powered off (was $st)"; Start-Sleep 5 }
    if ($verified -and -not $KeepClone) {
      Invoke-VB unregistervm $Clone --delete | Out-Null
      $still = (& $VB list vms) -match "`"$Clone`""
      Write-Log ("DELETED clone $Clone (unregistervm --delete); still registered: {0}; base $BaseVM untouched" -f [bool]$still)
    } else { Write-Log "clone $Clone KEPT (verified=$verified, KeepClone=$KeepClone)" }
  }
  Write-Log "=== end"
}
