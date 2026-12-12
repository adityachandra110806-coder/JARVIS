# B6R1-Common.ps1 -- shared host-side functions for the CONTRACT-B6-R1 section 7 VM proof drivers (r2.1).
# Dot-sourced by Invoke-B6R1-CloneA.ps1 and Invoke-B6R1-CloneB-V9.ps1. Windows PowerShell 5.1.
# Safety properties carried over from D:\jarvis-work\scripts\Invoke-CloneTests-Venv2.ps1 and the NTI r3 lib:
#   - forbidden VM names jarvis-gateb, jarvis-gateb2, jarvis-cleanbase: never started, modified or deleted
#     (only `clonevm jarvis-cleanbase --snapshot clean-base`, `showvminfo` and `list` may name them);
#   - linked clones of jarvis-cleanbase@clean-base only; host port 2222, one run at a time;
#   - native output captured with cmd /c redirection (no PowerShell re-encoding, no strings piped into ssh);
#   - every guest file written LF, no BOM; sha256 of every output; clone powered off and deleted.
# STATUS: written 2026-12-11; only the -DryRun paths have been executed by its author.

$ErrorActionPreference = 'Stop'
$script:VB        = 'C:\Program Files\Oracle\VirtualBox\VBoxManage.exe'
$script:BaseVM    = 'jarvis-cleanbase'
$script:BaseSnap  = 'clean-base'
$script:Forbidden = @('jarvis-gateb','jarvis-gateb2','jarvis-cleanbase')
$script:Key       = 'D:\jarvis-vm\access\id_ed25519'
$script:KnownHosts= 'D:\jarvis-vm\access\known_hosts_cleanbase'
$script:PwFile    = 'D:\jarvis-vm\access\vm-password-cleanbase.txt'
$script:UTF8NB    = New-Object System.Text.UTF8Encoding($false)
$script:KitSrc    = Join-Path $PSScriptRoot '..\guest'
$script:Results   = New-Object System.Collections.ArrayList
# $script:DryRun is the driver's -DryRun switch (same script scope; not initialized here on purpose)
$script:cloneCreated = $false
$script:StepNo    = 0
if (-not (Test-Path variable:script:VmMemoryMB)) { $script:VmMemoryMB = 0 }   # r7: set by the driver's -VmMemoryMB

function Write-Log($m) {
  $l = "{0:yyyy-MM-ddTHH:mm:ssK} {1}" -f (Get-Date), $m
  if ($script:Log) { Add-Content -Encoding UTF8 $script:Log $l }
  Write-Host $l
}
function Write-LF($path, $text) { [IO.File]::WriteAllText($path, ($text -replace "`r`n", "`n" -replace "`r", "`n"), $script:UTF8NB) }
function Get-Sha256($path) { (Get-FileHash -Algorithm SHA256 $path).Hash.ToLower() }

function Assert-NotForbidden([string]$name) {
  foreach ($f in $script:Forbidden) { if ($name -ieq $f) { throw "REFUSED: '$name' is a forbidden VM name (never started, modified or deleted)" } }
  if ($name -match '^jarvis-(gateb2?|cleanbase)$') { throw "REFUSED: '$name' matches a protected VM name" }
}

function Invoke-VB {
  param([Parameter(ValueFromRemainingArguments)]$a)
  $joined = $a -join ' '
  if ($script:DryRun) { Write-Log "DRYRUN VBoxManage $joined"; return @() }
  $readOnly = @('showvminfo','list')
  $touchesProtected = $false
  foreach ($x in $a) { if ("$x" -match '^jarvis-(gateb2?|cleanbase)$') { $touchesProtected = $true } }
  if ($touchesProtected -and $a[0] -notin $readOnly) {
    if (-not ($a[0] -eq 'clonevm' -and $a[1] -eq $script:BaseVM -and ($a -contains '--snapshot') -and ($a -contains $script:BaseSnap) -and ($a -contains 'link'))) {
      throw "REFUSED: VBoxManage $joined names a protected VM" } }
  if ($a[0] -eq 'clonevm' -and $a[1] -ne $script:BaseVM) { throw "REFUSED: clonevm only from $($script:BaseVM)" }
  if ($a[0] -in @('startvm','modifyvm','controlvm','unregistervm')) { Assert-NotForbidden ([string]$a[1]); if ($a[1] -ne $script:Clone) { throw "REFUSED: $($a[0]) on '$($a[1])', not this run's clone '$($script:Clone)'" } }
  $o = Join-Path $script:Tmp 'vb-last.txt'
  $q = ($a | ForEach-Object { if ("$_" -match '[\s,]') { '"' + $_ + '"' } else { $_ } }) -join ' '
  cmd /c "`"$($script:VB)`" $q > `"$o`" 2>&1"; $c = $LASTEXITCODE
  $r = Get-Content $o
  if ($a[0] -eq 'clonevm' -and $c -eq 0) { $script:cloneCreated = $true }
  Write-Log ("VBoxManage {0} -> exit {1}" -f $joined, $c)
  if ($c -ne 0) { Write-Log ($r | Out-String); throw "VBoxManage failed: $joined" }
  $r
}

function Get-ProtectedState($tag) {
  # H1 / A29: read-only records of jarvis-cleanbase and jarvis-gateb2 (showvminfo + file listing of the VM folder).
  $states = @{}
  foreach ($v in 'jarvis-cleanbase','jarvis-gateb2') {
    $f = Join-Path $script:Out "protected-$v-$tag.txt"
    $o = Join-Path $script:Tmp "vb-info-$v.txt"
    cmd /c "`"$($script:VB)`" showvminfo $v --machinereadable > `"$o`" 2> NUL"
    if ($LASTEXITCODE -ne 0) { throw "showvminfo $v failed" }
    $info = Get-Content $o
    $st = (($info | Select-String '^VMState=') -split '"')[1]
    $dir = Split-Path ((($info | Select-String '^CfgFile=') -split '"')[1] -replace '\\\\','\')
    $lines = @($info) + '--- files' + (Get-ChildItem -Recurse -File $dir | Where-Object { $_.FullName -notmatch '\\Logs\\' } | Sort-Object FullName | ForEach-Object { "{0} {1} {2:o}" -f $_.FullName, $_.Length, $_.LastWriteTimeUtc })
    Write-LF $f (($lines -join "`n") + "`n")
    Write-Log ("protected state {0} {1}: VMState={2} record sha256 {3}" -f $v, $tag, $st, (Get-Sha256 $f))
    $states[$v] = $st
  }
  return $states
}

function Assert-PortFree([int]$port) {
  if ($script:DryRun) { Write-Log "DRYRUN check host port $port free and no running VM forwards it"; return }
  if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) { throw "host port $port already listening; refusing (one run at a time)" }
  $running = (& $script:VB list runningvms) | ForEach-Object { ($_ -split '"')[1] }
  foreach ($r in $running) {
    $fw = & $script:VB showvminfo $r --machinereadable | Select-String '^Forwarding' | Where-Object { $_ -match ",$port," }
    if ($fw) { throw "running VM '$r' forwards host port $port; refusing" } }
  if ($running -contains $script:BaseVM) { throw "base VM $($script:BaseVM) is running; refusing" }
}

function Get-SshOpts { "-i $($script:Key) -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=30 -o ServerAliveCountMax=6 -o StrictHostKeyChecking=yes -o UserKnownHostsFile=$($script:KnownHosts)" }

function Assert-SafeArgs([string]$s) {
  if ($s -notmatch "^[A-Za-z0-9 ._:/=,'-]*$") { throw "REFUSED: guest argument contains characters outside the safe set: $s" }
}

# Run one remote command. -Sudo feeds the password file on stdin to `sudo -S -k -p ''` (NTI pattern).
# stdout and stderr land in separate host files (bytes as sent; cmd /c avoids PowerShell re-encoding).
function Invoke-Guest([string]$cmdline, [string]$outFile, [string]$errFile, [switch]$Sudo, [switch]$Trusted) {
  # -Trusted only for fixed strings written in this file (they contain && or *); everything else is checked.
  if (-not $Trusted) { Assert-SafeArgs $cmdline }
  if ($cmdline.Contains([string][char]34)) { throw "REFUSED: double quote in guest command" }
  $rc = if ($Sudo) { "sudo -S -k -p '' $cmdline" } else { $cmdline }
  if ($script:DryRun) { Write-Log ("DRYRUN ssh guest: {0}" -f $rc); return 0 }
  $in = if ($Sudo) { $script:PwFile } else { 'NUL' }
  if (-not $errFile) { $errFile = "$outFile.err" }
  cmd /c "ssh $(Get-SshOpts) -p $($script:Port) jarvisadmin@127.0.0.1 `"$rc`" > `"$outFile`" 2> `"$errFile`" < `"$in`""
  $c = $LASTEXITCODE
  Write-Log ("ssh {0} -> exit {1} (out {2})" -f $rc, $c, (Split-Path -Leaf $outFile))
  return $c
}
function Send-Guest($local, $remote) {
  if ($script:DryRun) { Write-Log "DRYRUN scp $local -> guest:$remote"; return }
  $o = Join-Path $script:Tmp 'scp-last.txt'
  cmd /c "scp $(Get-SshOpts) -P $($script:Port) `"$local`" jarvisadmin@127.0.0.1:$remote > `"$o`" 2>&1 < NUL"
  if ($LASTEXITCODE -ne 0) { Write-Log (Get-Content -Raw $o); throw "scp to guest failed: $local" }
  Write-Log "sent $local -> guest:$remote (sha256 $(Get-Sha256 $local))"
}
function Get-Guest($remote, $local) {
  if ($script:DryRun) { Write-Log "DRYRUN scp guest:$remote -> $local"; return }
  $o = Join-Path $script:Tmp 'scp-last.txt'
  cmd /c "scp $(Get-SshOpts) -P $($script:Port) jarvisadmin@127.0.0.1:$remote `"$local`" > `"$o`" 2>&1 < NUL"
  if ($LASTEXITCODE -ne 0) { Write-Log (Get-Content -Raw $o); throw "scp from guest failed: $remote" }
}

function Add-Result($step, $status, $evidence) {
  [void]$script:Results.Add([pscustomobject]@{ Step = $step; Status = $status; Evidence = $evidence })
}

# Run one guest step-group script as root. Verdict lines (VERDICT|step|status|evidence) are parsed into $Results.
# Returns $true only if the script exited 0.
function Invoke-Step([string]$label, [string]$script, [string]$guestArgs = '', [string]$contractSteps = '') {
  $script:StepNo++
  $n = '{0:D2}-{1}' -f $script:StepNo, $label
  $cmd = "bash /opt/b6r1proof/$script $guestArgs".Trim()
  Write-Log ("STEP {0} [{1}] guest: sudo {2}" -f $n, $contractSteps, $cmd)
  if ($script:DryRun) { Add-Result $label 'DRYRUN' "would run: sudo $cmd ($contractSteps)"; return $true }
  $o = Join-Path $script:Out "steps\$n.out"; $e = Join-Path $script:Out "steps\$n.err"
  $c = Invoke-Guest $cmd $o $e -Sudo
  foreach ($l in (Get-Content $o)) {
    if ($l -match '^VERDICT\|([^|]*)\|([^|]*)\|(.*)$') { Add-Result $Matches[1] $Matches[2] $Matches[3] }
    elseif ($l -match '^TRAP\|') { Add-Result "$label-trap" 'RECORDED' $l }
  }
  if ($c -ne 0) { Add-Result $label 'FAIL' "step group exit $c (see steps\$n.out/.err)" }
  return ($c -eq 0)
}

# Host-streamed enrollment command (CQ-10 / 4.5): stdout+stderr are written ONLY on the controller.
function Invoke-Enroll([string]$label, [string]$enrollArgs) {
  $script:StepNo++
  $n = '{0:D2}-{1}' -f $script:StepNo, $label
  $cmd = "/usr/bin/python3 -I /srv/jarvis/app/deploy/cp0708/jarvis-safety-enroll $enrollArgs"
  Write-Log ("ENROLL {0} (host-streamed, no tee): sudo {1}" -f $n, $cmd)
  if ($script:DryRun) { Add-Result $label 'DRYRUN' "would stream: sudo $cmd > $n.out 2> $n.err"; return [pscustomobject]@{ Exit = 0; Out = ''; Err = ''; OutFile = ''; Name = $n } }
  $o = Join-Path $script:Out "enroll\$n.out"; $e = Join-Path $script:Out "enroll\$n.err"
  $c = Invoke-Guest $cmd $o $e -Sudo
  Write-Log ("enroll {0}: exit {1}; out sha256 {2}; err sha256 {3}" -f $n, $c, (Get-Sha256 $o), (Get-Sha256 $e))
  return [pscustomobject]@{ Exit = $c; Out = (Get-Content -Raw $o); Err = (Get-Content -Raw $e); OutFile = $o; Name = $n }
}

# Parse the host-captured `prepare` stdout (resolved A-05 against b6r1/d-enroll e62e78f
# deploy/cp0708/jarvis-safety-enroll:1246-1252,1273): prepare prints, in this order,
#   manifest_bytes=<canonical manifest JSON>   manifest_sha256=<64hex>   installation_id=<id>
#   host_key=<machine-id>   utc=<YYYY-MM-DDTHH:MM:SSZ>   intent=<canonical INTENT JSON>
#   intent_sha256=<64hex>   PREPARED   next: ...
# binding.canonical() appends "\n" to the JSON (safety_binding.py:61-62 on b6r1/a-layout-v2), so every
# hash is sha256(<json after the '='> + "\n"). Every field is cross-checked; any mismatch throws.
function Get-PrepareFacts([string]$text) {
  $lines = @($text -split "`n" | ForEach-Object { $_.TrimEnd("`r") })
  function One([string]$key) {
    $m = @($lines | Where-Object { $_.StartsWith("$key=") })
    if ($m.Count -ne 1) { throw "prepare.out: expected exactly one '$key=' line, found $($m.Count)" }
    return $m[0].Substring($key.Length + 1)
  }
  $mb = One 'manifest_bytes'; $ms = One 'manifest_sha256'; $iid = One 'installation_id'
  $hk = One 'host_key'; $utc = One 'utc'; $intent = One 'intent'; $is = One 'intent_sha256'
  if (@($lines | Where-Object { $_ -eq 'PREPARED' }).Count -ne 1) { throw "prepare.out: no exact 'PREPARED' line" }
  foreach ($h in $ms, $is) { if ($h -notmatch '^[0-9a-f]{64}$') { throw "prepare.out: bad hash '$h'" } }
  if ($utc -notmatch '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$') { throw "prepare.out: bad utc '$utc'" }
  if ($hk -notmatch '^[0-9a-f]{32}$') { throw "prepare.out: bad host_key '$hk'" }
  $sha = [Security.Cryptography.SHA256]::Create()
  $hx = { param($s) (($sha.ComputeHash([Text.Encoding]::ASCII.GetBytes($s + "`n")) | ForEach-Object { $_.ToString('x2') }) -join '') }
  if ((& $hx $mb) -ne $ms) { throw "prepare.out: sha256(manifest_bytes + LF) != manifest_sha256" }
  if ((& $hx $intent) -ne $is) { throw "prepare.out: sha256(intent + LF) != intent_sha256" }
  $want = '{"event":"INTENT","operation":"P1","installation_id":"' + $iid + '","host_key":"' + $hk + '","utc":"' + $utc + '","manifest_sha256":"' + $ms + '"}'
  if ($intent -cne $want) { throw "prepare.out: intent line is not the canonical INTENT built from the printed fields" }
  $j = $mb | ConvertFrom-Json
  if ($j.protocol_version -ne 2 -or $j.installation_id -ne $iid -or $null -eq $j.reader_uid) { throw "prepare.out: manifest_bytes not protocol 2 with this installation_id and a reader_uid" }
  [pscustomobject]@{ Manifest = $ms; Utc = $utc; Intent = $is; Installation = $iid; HostKey = $hk }
}

# Static HALT lint: no Clone A file may remove, rename, move or truncate HALT.
function Test-HaltLint([string[]]$files) {
  $bad = @()
  foreach ($f in $files) {
    $i = 0
    foreach ($line in (Get-Content $f)) {
      $i++
      $code = ($line -replace '^\s*#.*$', '')
      if ($code -match 'HALT' -and $code -match '(\brm\b|\bmv\b|\bunlink\b|\brename\b|\btruncate\b|\bshred\b|os\.remove|os\.unlink|os\.replace|os\.rename|Remove-Item|>\s*"?\$HALT|>\s*/etc/jarvis/HALT)') {
        if ($code -notmatch 'sudo -u (jarvis|jarvis-state) test -w' -and $code -notmatch 'test ! -e') { $bad += "${f}:${i}: $line" } }
    } }
  return ,$bad
}

# Copy the guest kit for this clone into $Out\kit as LF/no-BOM, lint, and write kit.sha256 (sha256sum format).
function New-Kit([string[]]$names, [switch]$CloneA) {
  $kit = Join-Path $script:Root 'kit'
  New-Item -ItemType Directory -Force $kit | Out-Null
  $sums = @()
  foreach ($nm in $names) {
    $src = Join-Path $script:KitSrc $nm
    if (-not (Test-Path $src)) { throw "missing guest file $src" }
    $raw = [IO.File]::ReadAllBytes($src)
    if ($raw.Length -ge 3 -and $raw[0] -eq 0xEF -and $raw[1] -eq 0xBB -and $raw[2] -eq 0xBF) { throw "BOM in $src" }
    $txt = [IO.File]::ReadAllText($src, $script:UTF8NB)
    $dst = Join-Path $kit $nm
    Write-LF $dst $txt
    $b = [IO.File]::ReadAllBytes($dst); if ($b -contains 13) { throw "CR left in $dst" }
    $sums += ("{0}  {1}" -f (Get-Sha256 $dst), $nm)
  }
  if ($CloneA) {
    if ($names -contains 'v9-03-release.sh' -or $names -contains 'v9-reassert.sh') { throw "REFUSED: V9 release files must never be part of a Clone A kit" }
    $bad = Test-HaltLint ($names | ForEach-Object { Join-Path $kit $_ })
    if ($bad.Count -gt 0) { throw ("REFUSED: HALT lint failed (Clone A never removes/renames/moves HALT):`n" + ($bad -join "`n")) }
    Write-Log "HALT lint PASS on $($names.Count) Clone A kit files (no rm/mv/unlink/rename/truncate of HALT)"
  }
  Write-LF (Join-Path $kit 'kit.sha256') (($sums -join "`n") + "`n")
  Write-Log ("kit: {0} files, kit.sha256 {1}" -f $names.Count, (Get-Sha256 (Join-Path $kit 'kit.sha256')))
  return $kit
}

function Send-Kit($kit, [string[]]$names) {
  Invoke-Guest 'rm -rf b6r1kit && mkdir -m 0700 b6r1kit b6r1' (Join-Path $script:Tmp 'mk.out') $null -Trusted | Out-Null
  foreach ($nm in ($names + 'kit.sha256')) { Send-Guest (Join-Path $kit $nm) "b6r1kit/$nm" }
  $c = Invoke-Guest "bash -c 'test ! -e /opt/b6r1proof && install -d -o root -g root -m 0755 /opt/b6r1proof && install -o root -g root -m 0644 /home/jarvisadmin/b6r1kit/* /opt/b6r1proof/ && cd /opt/b6r1proof && sha256sum -c --strict kit.sha256'" (Join-Path $script:Out 'steps\00-kit-install.out') (Join-Path $script:Out 'steps\00-kit-install.err') -Sudo -Trusted
  if ($c -ne 0) { throw "kit install/verify on the guest failed (exit $c)" }
  Write-Log "kit installed at /opt/b6r1proof (root:root 0755/0644) and sha256-verified on the guest"
}

# Host side of CQ-11: pins from the lock at <LockRev>, re-verify every wheel, write wheels.expected.
function Get-VerifiedWheels([string]$repo, [string]$lockRev, [string]$wheelDir) {
  $lockOut = Join-Path $script:Tmp 'lock.txt'
  cmd /c "git -C `"$repo`" show $($lockRev):deploy/wsl/requirements-jarvis-kernel.txt > `"$lockOut`" 2> NUL"
  if ($LASTEXITCODE -ne 0) { Write-Log "CQ-11: cannot read lock at $lockRev"; return $null }
  $want = [ordered]@{ 'pytest'='9.2.0'; 'iniconfig'='2.3.1'; 'packaging'='26.4'; 'pluggy'='1.7.0'; 'pygments'='2.21.0' }
  $lines = @()
  foreach ($k in $want.Keys) {
    $pin = Get-Content $lockOut | Where-Object { $_ -match "^$k==$([regex]::Escape($want[$k])) " } | Select-Object -First 1
    if (-not $pin) { Write-Log "CQ-11: no pin for $k"; return $null }
    $hashes = [regex]::Matches($pin, 'sha256:([0-9a-f]{64})') | ForEach-Object { $_.Groups[1].Value }
    $w = Get-ChildItem $wheelDir -Filter "$k-$($want[$k])-py3-none-any.whl" -ErrorAction SilentlyContinue
    if (@($w).Count -ne 1) { Write-Log "CQ-11: wheel for $k==$($want[$k]) missing or ambiguous"; return $null }
    $h = Get-Sha256 $w.FullName
    if ($hashes -notcontains $h) { Write-Log "CQ-11: $($w.Name) sha256 $h does NOT match lock $lockRev"; return $null }
    Write-Log "CQ-11: $($w.Name) sha256 $h matches lock $lockRev"
    $lines += "$h  $($w.Name)"
  }
  $exp = Join-Path $script:Root 'wheels.expected'
  Write-LF $exp (($lines -join "`n") + "`n")
  return $exp
}

function Write-Summary([string]$title) {
  $tsv = Join-Path $script:Out 'results.tsv'
  $rows = $script:Results | ForEach-Object { "{0}`t{1}`t{2}" -f $_.Step, $_.Status, ($_.Evidence -replace "[\t\r\n]", ' ') }
  Write-LF $tsv ((@("step`tstatus`tevidence") + $rows) -join "`n")
  $md = @("# $title", '', ("Generated {0:yyyy-MM-ddTHH:mm:ssK} by the vmproof driver." -f (Get-Date)) + " Commit: $($script:Commit). Clone: $($script:Clone).", '',
          '| Step | Status | Evidence |', '|---|---|---|')
  $md += $script:Results | ForEach-Object { "| {0} | {1} | {2} |" -f $_.Step, $_.Status, (($_.Evidence -replace '\|', '/') -replace "[\r\n]", ' ') }
  $fails = @($script:Results | Where-Object { $_.Status -eq 'FAIL' }).Count
  $md += @('', "FAIL count: $fails")
  Write-LF (Join-Path $script:Out 'RESULTS.md') (($md -join "`n") + "`n")
  Write-Log "summary written: RESULTS.md / results.tsv (FAIL count $fails)"
}

function Write-HostSums {
  $files = Get-ChildItem $script:Out -File -Recurse | Where-Object Name -ne 'SHA256SUMS.txt' | Sort-Object FullName
  $base = (Resolve-Path $script:Out).Path.TrimEnd('\') + '\'
  $sums = $files | ForEach-Object { "{0}  {1}" -f (Get-Sha256 $_.FullName), ($_.FullName.Substring($base.Length) -replace '\\','/') }
  Write-LF (Join-Path $script:Out 'SHA256SUMS.txt') (($sums -join "`n") + "`n")
  Write-Log "host SHA256SUMS.txt written for $(@($files).Count) files"
}

# Clone creation, NAT rule (port 2222 only on the clone), headless boot, wait for SSH.
function New-ProofClone {
  Invoke-VB clonevm $script:BaseVM --snapshot $script:BaseSnap --options link --name $script:Clone --register | Out-Null
  $script:cloneCreated = $true
  if (-not $script:DryRun) {
    $info = & $script:VB showvminfo $script:Clone --machinereadable
    foreach ($l in ($info | Select-String '^Forwarding\(\d+\)="([^,]+),')) { Invoke-VB modifyvm $script:Clone --natpf1 delete $l.Matches[0].Groups[1].Value | Out-Null }
  } else { Write-Log "DRYRUN delete every inherited NAT rule of the clone (names from showvminfo)" }
  Invoke-VB modifyvm $script:Clone --natpf1 "$($script:Clone),tcp,127.0.0.1,$($script:Port),,22" | Out-Null
  # r7 (director 2026-12-12): optional resource-only VM memory override; 0 = inherit the base (2048 MB). Host RAM pressure.
  if ($script:VmMemoryMB -gt 0) { Invoke-VB modifyvm $script:Clone --memory $script:VmMemoryMB | Out-Null; Write-Log "clone memory set to $($script:VmMemoryMB) MB (r7 resource-only override)" }
  Invoke-VB startvm $script:Clone --type headless | Out-Null
  if ($script:DryRun) { Write-Log "DRYRUN wait for SSH (60 x 5 s)"; return }
  for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep 5
    if ((Invoke-Guest 'echo ssh-ok' (Join-Path $script:Tmp 'ssh-wait.out') (Join-Path $script:Tmp 'ssh-wait.err')) -eq 0) { Write-Log "SSH up after ~$((($i+1)*5)) s"; return } }
  throw "SSH did not come up"
}

# r11b: repo-root paths the hermetic suite (A28) reads from outside 01-CORE-ENGINE -> rootfiles.tar.
$script:RootFilesPaths = @('apps', 'deploy', '02-DOCUMENTATION/03-governance/HARDWARE_RUNBOOK.md', '.github/workflows/hermetic-tests.yml')
# H3: git archive of 01-CORE-ENGINE (+ the root platform unit and the runbook, ASSUMPTION A-04) at the commit.
function New-CommitArchives([string]$repo, [string]$commit) {
  if ($commit -notmatch '^[0-9a-fA-F]{7,40}$') { throw "commit must be a hex SHA (got '$commit')" }
  $full = (& git -C $repo rev-parse --verify "$commit^{commit}" 2>$null)
  if ($LASTEXITCODE -ne 0 -or -not $full) { throw "commit $commit not found in $repo" }
  $full = "$full".Trim()
  $app = Join-Path $script:Root 'app.tar'; $units = Join-Path $script:Root 'units.tar'; $rb = Join-Path $script:Root 'HARDWARE_RUNBOOK.md'
  & git -C $repo -c core.autocrlf=false -c core.eol=lf archive --format=tar -o $app $full 01-CORE-ENGINE; if ($LASTEXITCODE -ne 0) { throw "git archive 01-CORE-ENGINE failed" }
  & git -C $repo -c core.autocrlf=false -c core.eol=lf archive --format=tar -o $units $full deploy/systemd/jarvis-platform.service; if ($LASTEXITCODE -ne 0) { throw "git archive platform unit failed" }
  # r11b: every repo-root path (outside 01-CORE-ENGINE) that a test under tests/ or capabilities/tests/ reads
  # (inventory in RESULT-r11-a28.md), as a separate rootfiles.tar so app.tar stays byte-identical. A28 only:
  # extracted next to the private app.tar copy in /var/tmp/b6r1-hermetic, never into /srv/jarvis/app.
  $rootFiles = Join-Path $script:Root 'rootfiles.tar'
  & git -C $repo -c core.autocrlf=false -c core.eol=lf archive --format=tar -o $rootFiles $full $script:RootFilesPaths; if ($LASTEXITCODE -ne 0) { throw "git archive rootfiles (A28 repo-root test inputs) failed" }
  cmd /c "git -C `"$repo`" show $($full):02-DOCUMENTATION/03-governance/HARDWARE_RUNBOOK.md > `"$rb`""
  if ($LASTEXITCODE -ne 0) { throw "git show runbook failed" }
  Write-LF (Join-Path $script:Root 'COMMIT') "$full`n"
  Write-Log ("H3 commit {0}: app.tar sha256 {1}; units.tar {2}; runbook {3}" -f $full, (Get-Sha256 $app), (Get-Sha256 $units), (Get-Sha256 $rb))
  Write-Log ("H3 commit {0}: rootfiles.tar sha256 {1} ({2}; A28 only)" -f $full, (Get-Sha256 $rootFiles), ($script:RootFilesPaths -join ', '))
  return $full
}

function Send-Payload([string]$wheelsExpected, [string]$wheelDir) {
  foreach ($f in 'app.tar','units.tar','rootfiles.tar','HARDWARE_RUNBOOK.md','COMMIT') { Send-Guest (Join-Path $script:Root $f) "b6r1/$f" }
  $o = Join-Path $script:Out 'steps\00-H3-guest-sha.out'
  Invoke-Guest 'sha256sum b6r1/app.tar b6r1/units.tar b6r1/rootfiles.tar' $o "$o.err" | Out-Null
  if (-not $script:DryRun) {
    $g = (Get-Content $o | Where-Object { $_ -match 'b6r1/app\.tar$' }) -split '\s+' | Select-Object -First 1
    $h = Get-Sha256 (Join-Path $script:Root 'app.tar')
    if ($g -ne $h) { throw "H3: guest app.tar sha256 $g != host $h" }
    $gr = (Get-Content $o | Where-Object { $_ -match 'b6r1/rootfiles\.tar$' }) -split '\s+' | Select-Object -First 1
    $hr = Get-Sha256 (Join-Path $script:Root 'rootfiles.tar')
    if ($gr -ne $hr) { throw "H3: guest rootfiles.tar sha256 $gr != host $hr" }
    Add-Result 'H3' 'PASS' "app.tar sha256 $h and rootfiles.tar sha256 $hr equal on host and guest"
  }
  if ($wheelsExpected) {
    Invoke-Guest 'mkdir -m 0700 b6r1/wheels' (Join-Path $script:Tmp 'mkw.out') $null | Out-Null
    foreach ($l in (Get-Content $wheelsExpected)) { $nm = ($l -split '\s+')[1]; Send-Guest (Join-Path $wheelDir $nm) "b6r1/wheels/$nm" }
    Send-Guest $wheelsExpected 'b6r1/wheels.expected'
  }
}

# r12 (COUNCIL-b6r1-interlock-v2-r1 Condition 5: "install only the exact reviewed bytes. Compare source and installed
# hashes to the review record"). The review record is a sha256sum-format file (<64hex>  deploy/cp0708/<name>) for the
# four interlock files; the driver checks it against the commit's blobs on the host, before any clone exists, and
# ships a validated copy to the guest as b6r1/interlock.reviewed.sha256 (il-lib.sh il_install checks source and
# installed bytes against it). A dry run without a record shows the commit hashes and ships nothing.
$script:InterlockFiles = @('deploy/cp0708/jarvis-restart-block-check', 'deploy/cp0708/jarvis-death-check',
                           'deploy/cp0708/jarvis-halt-alert@.service', 'deploy/cp0708/10-cp0708-interlock.conf')
# r13 (COUNCIL-b6r1-interlock-v2-r2 Condition 4): with -WithFixture the record must also pin the kit's admission-only
# fixture ("<64hex>  kit/jarvis-death-check-admit-fixture"), compared with the kit file on the host.
function Get-InterlockReview([string]$repo, [string]$commit, [string]$sumsFile, [switch]$WithFixture) {
  $have = [ordered]@{}
  if ($commit -match '^[0-9a-fA-F]{40}$') {
    foreach ($rel in $script:InterlockFiles) {
      $tmp = Join-Path $script:Tmp ('il-commit-' + ($rel -replace '[^A-Za-z0-9.@-]', '_'))
      cmd /c "git -C `"$repo`" show $($commit):01-CORE-ENGINE/$rel > `"$tmp`" 2> NUL"
      $have[$rel] = if ($LASTEXITCODE -eq 0) { Get-Sha256 $tmp } else { '<missing at commit>' }
    }
  }
  $shown = ($have.Keys | ForEach-Object { "$_=$($have[$_])" }) -join '; '
  $dst = Join-Path $script:Root 'interlock.reviewed.sha256'
  if (-not $sumsFile) {
    if (-not $script:DryRun) { throw "-ReviewedInterlockSums (interlock review record, sha256sum format) is required" }
    $fx = if ($WithFixture) { "; kit admission fixture sha256 $(Get-Sha256 (Join-Path $script:KitSrc 'jarvis-death-check-admit-fixture'))" } else { '' }
    Add-Result 'IL-review' 'DRYRUN' "no interlock review record given; commit blob sha256: $shown$fx"
    return $null
  }
  if (-not (Test-Path $sumsFile)) { throw "-ReviewedInterlockSums file not found: $sumsFile" }
  $want = @{}
  foreach ($l in (Get-Content $sumsFile)) {
    if ($l -match '^([0-9a-f]{64})  (?:01-CORE-ENGINE/)?(deploy/cp0708/\S+|kit/jarvis-death-check-admit-fixture)$') { $want[$Matches[2]] = $Matches[1] }
    elseif ($l.Trim() -and -not $l.StartsWith('#')) { throw "interlock review record: unparsable line '$l'" }
  }
  $bad = @()
  foreach ($rel in $script:InterlockFiles) {
    if (-not $want.ContainsKey($rel)) { $bad += "$rel not in the review record" }
    elseif ($have.Count -and $have[$rel] -ne $want[$rel]) { $bad += "$rel commit $($have[$rel]) != reviewed $($want[$rel])" }
  }
  $fixRel = 'kit/jarvis-death-check-admit-fixture'
  if ($WithFixture) {
    $fixHave = Get-Sha256 (Join-Path $script:KitSrc 'jarvis-death-check-admit-fixture')
    if (-not $want.ContainsKey($fixRel)) { $bad += "$fixRel not in the review record (kit file sha256 $fixHave)" }
    elseif ($want[$fixRel] -ne $fixHave) { $bad += "$fixRel kit $fixHave != reviewed $($want[$fixRel])" }
  }
  if ($bad.Count) {
    if ($script:DryRun) { Add-Result 'IL-review' 'FAIL' ($bad -join '; '); return $null }
    throw ("REFUSED: interlock review record does not match the commit: " + ($bad -join '; ')) }
  $lines = @($script:InterlockFiles | ForEach-Object { "$($want[$_])  $_" })
  if ($WithFixture) { $lines += "$($want[$fixRel])  $fixRel" }
  Write-LF $dst (($lines -join "`n") + "`n")
  Add-Result 'IL-review' 'PASS' ("review record $sumsFile (sha256 $(Get-Sha256 $sumsFile)) == commit blobs: $shown")
  return $dst
}
function Send-InterlockReview([string]$path) {
  if (-not $path) { Write-Log "interlock review record: none shipped (dry run without -ReviewedInterlockSums)"; return }
  Send-Guest $path 'b6r1/interlock.reviewed.sha256'
}
# r12: orderly reboot (guest `systemctl reboot`) or abrupt reset (VBoxManage controlvm reset) of THIS run's clone, for
# A27i-6d/6e; waits for SSH to drop (reboot) and to return. Never touches any other VM (Invoke-VB name guard).
function Restart-ProofClone([ValidateSet('reboot', 'reset')][string]$mode) {
  if ($script:DryRun) { Write-Log "DRYRUN $mode clone $($script:Clone): $(if ($mode -eq 'reboot') { 'sudo systemctl reboot; wait SSH down' } else { 'VBoxManage controlvm <clone> reset' }); wait SSH up (72 x 5 s)"; Add-Result "IL-$mode" 'DRYRUN' "would $mode $($script:Clone)"; return $true }
  $w = Join-Path $script:Tmp 'ssh-wait.out'; $we = Join-Path $script:Tmp 'ssh-wait.err'
  if ($mode -eq 'reboot') {
    $o = Join-Path $script:Out 'steps\IL-reboot.out'
    [void](Invoke-Guest 'systemctl reboot' $o "$o.err" -Sudo)
    $down = $false
    for ($i = 0; $i -lt 60; $i++) { Start-Sleep 2; if ((Invoke-Guest 'echo ssh-ok' $w $we) -ne 0) { $down = $true; break } }
    if (-not $down) { Add-Result 'IL-reboot' 'FAIL' 'guest still answered SSH 120 s after systemctl reboot'; return $false }
  } else {
    Invoke-VB controlvm $script:Clone reset | Out-Null
    Start-Sleep 5
  }
  for ($i = 0; $i -lt 72; $i++) {
    Start-Sleep 5
    if ((Invoke-Guest 'echo ssh-ok' $w $we) -eq 0) { Add-Result "IL-$mode" 'RECORDED' "clone $($script:Clone) $mode complete; SSH back after ~$((($i+1)*5)) s"; return $true } }
  Add-Result "IL-$mode" 'FAIL' "SSH did not return within 360 s after $mode"
  return $false
}

# Teardown: collect the guest tar (sha256-verified), power off, delete the clone, re-record protected state.
function Complete-Teardown([switch]$Keep) {
  if ($script:DryRun) {
    Write-Log "DRYRUN g29-collect.sh; scp guest tar + sha256 check; controlvm poweroff; unregistervm --delete; list vms; protected-state diff"
    return }
  try {
    if ($script:cloneCreated) {
      $o = Join-Path $script:Out 'steps\99-collect.out'
      $c = Invoke-Guest 'bash /opt/b6r1proof/g29-collect.sh' $o "$o.err" -Sudo
      if ($c -eq 0 -or (Test-Path $o)) {
        try {
          Get-Guest 'b6r1-guest-logs.tar' (Join-Path $script:Out 'b6r1-guest-logs.tar')
          Get-Guest 'b6r1-guest-logs.tar.sha256' (Join-Path $script:Out 'b6r1-guest-logs.tar.sha256')
          $g = (Get-Content (Join-Path $script:Out 'b6r1-guest-logs.tar.sha256') -Raw).Trim()
          $h = Get-Sha256 (Join-Path $script:Out 'b6r1-guest-logs.tar')
          if ($g -eq $h) { Add-Result 'A29-guest-tar' 'PASS' "guest log tar sha256 $h verified on the host" } else { Add-Result 'A29-guest-tar' 'FAIL' "guest $g != host $h" }
        } catch { Add-Result 'A29-guest-tar' 'FAIL' "collect failed: $_" } }
    }
  } finally {
    if ($script:cloneCreated) {
      $st = ((& $script:VB showvminfo $script:Clone --machinereadable) | Select-String '^VMState=').ToString()
      if ($st -notmatch 'poweroff') { Invoke-VB controlvm $script:Clone poweroff | Out-Null; Start-Sleep 5 }
      if (-not $Keep) {
        Invoke-VB unregistervm $script:Clone --delete | Out-Null
        $still = (& $script:VB list vms) -match "`"$($script:Clone)`""
        Write-Log ("DELETED clone {0}; still registered: {1}" -f $script:Clone, [bool]$still)
        Add-Result 'A29-deleted' ($(if ($still) { 'FAIL' } else { 'PASS' })) "unregistervm --delete; still registered: $([bool]$still)"
      } else { Write-Log "clone $($script:Clone) KEPT (-KeepClone)"; Add-Result 'A29-deleted' 'NOT-RUN' 'clone kept by -KeepClone' }
      cmd /c "`"$($script:VB)`" list vms > `"$(Join-Path $script:Out 'list-vms-post.txt')`" 2>&1"
      [void](Get-ProtectedState 'post')
      $a = Join-Path $script:Out 'protected-jarvis-gateb2-pre.txt'; $b = Join-Path $script:Out 'protected-jarvis-gateb2-post.txt'
      if ((Get-Sha256 $a) -eq (Get-Sha256 $b)) { Add-Result 'A29-gateb2' 'PASS' 'gateb2 state record byte-identical pre/post' } else { Add-Result 'A29-gateb2' 'FAIL' 'gateb2 state record changed' }
      $d = Compare-Object (Get-Content (Join-Path $script:Out 'protected-jarvis-cleanbase-pre.txt')) (Get-Content (Join-Path $script:Out 'protected-jarvis-cleanbase-post.txt')) | ForEach-Object { "{0} {1}" -f $_.SideIndicator, $_.InputObject }
      Write-LF (Join-Path $script:Out 'cleanbase-diff.txt') (($d -join "`n") + "`n")
      Add-Result 'A29-cleanbase' 'RECORDED' "cleanbase showvminfo/listing diff ($(@($d).Count) lines) in cleanbase-diff.txt: must be linked-clone media churn only (reviewer)"
    }
  }
}
