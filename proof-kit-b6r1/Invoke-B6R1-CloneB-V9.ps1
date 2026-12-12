<#
.SYNOPSIS
  CONTRACT-B6-R1 (r2.3; kit aligned to the built WP branches 2026-12-11, see README) section 7.3, Clone B `jarvis-b6r1-v9-<yymmdd>`: the single Owner Decision 50 clone,
  V9 only. THE ONLY PLACE ANYWHERE THAT HALT IS REMOVED (guest script v9-03-release.sh, under a trap that
  re-asserts HALT on any exit). Linked clone of jarvis-cleanbase@clean-base; never jarvis-gateb/-gateb2/-cleanbase.

.DESCRIPTION
  V9-pre: the HP authorization record (-HpAuthorizationRecord) must name this exact clone and Decision 50; the
  driver refuses any other VM name (host `showvminfo` Name check; guest marker written at V9-0 and re-checked by
  the release script). V9-0: H1-H3; A0-A3 (venv, no wheels: CQ-11 keeps them off Clone B), A8 + custodian, A10,
  A11, A14-A16; R0 = sha256 of RESTART_BLOCK. V9-1 sweep service + timer (timer not enabled). V9-2 GO-READY.
  V9-3..V9-8 in one guest script (release, authenticated fresh writer, GO, one sweep pass, rate/peer refusals,
  Codex-disabled, re-assert HALT). Afterwards the controller re-checks HALT itself and re-asserts it if needed.
  V9-9: teardown; the clone is deleted on completion OR failure (no keep option, Decision 50).

  STATUS: written 2026-12-11; only -DryRun has been executed.
#>
[CmdletBinding()]
param(
  [string]$Commit = '',
  [string]$Repo = 'C:\Users\DELL\Downloads\jarvis-h0',
  [string]$CloneName = ('jarvis-b6r1-v9-{0:yyMMdd}' -f (Get-Date)),
  [int]$Port = 2222,
  [string]$HpAuthorizationRecord = '',   # r5: default computed after param() ($PSScriptRoot is empty in param defaults under powershell -File)
  [string]$ReviewedEnrollSha256 = '',
  [string]$ReviewedHelperSha256 = 'c44a39ce63e60aa58ab564cbc1e1a49a7d50154730909457e2b9eadf1f784552',
  [string]$ReviewedInterlockSums = '',   # r12: interlock v2 review record (sha256sum format, 4 files; Condition 5)
  [string]$CustodySheet = '',
  [string]$Authorization = '',
  [int]$CustodianWaitMinutes = 60,
[ValidateRange(0,8192)][int]$VmMemoryMB = 0,   # r7: resource-only clone memory override (0 = inherit 2048 MB)
  [string]$OutRoot = 'D:\jarvis-work\b6r1\vmproof\runs',
  [switch]$DryRun
)
# r5: script directory from $PSScriptRoot, or from $MyInvocation when $PSScriptRoot is empty (powershell -File)
$ScriptDir = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Path }
if (-not $HpAuthorizationRecord) { $HpAuthorizationRecord = Join-Path $ScriptDir 'hp-records\HP-AUTH-B6R1-V9-261212.txt' }
. (Join-Path $ScriptDir 'lib\B6R1-Common.ps1')
$script:VmMemoryMB = $VmMemoryMB
$script:DryRun = [bool]$DryRun

Assert-NotForbidden $CloneName
if ($CloneName -notmatch '^jarvis-b6r1-v9-[0-9]{6}$') { throw "REFUSED: Clone B name must be exactly jarvis-b6r1-v9-<yymmdd> (got '$CloneName')" }
$script:Clone = $CloneName; $script:Port = $Port
$authOk = $false
# V9-pre HP record check: the record must live in vmproof\hp-records\, start with its id line
# HP-AUTH-B6R1-V9-<yymmdd>, name this exact clone as a whole word, cite Decision 50 and carry an owner approval line.
$recDir = (Resolve-Path (Join-Path $ScriptDir 'hp-records')).Path
if ($HpAuthorizationRecord -and (Test-Path $HpAuthorizationRecord)) {
  $recFull = (Resolve-Path $HpAuthorizationRecord).Path
  $recLines = @(Get-Content $recFull)
  $authOk = ((Split-Path $recFull) -eq $recDir) -and
            ($recLines.Count -ge 3) -and ($recLines[0].Trim() -match '^HP-AUTH-B6R1-V9[B-Z]?-[0-9]{6}$')   # r9 (director 2026-12-12, Decision 55): allow one suffix letter for a further owner-approved one-time record (V9B) -and
            (@($recLines | Where-Object { $_ -match ('(^|[^A-Za-z0-9-])' + [regex]::Escape($CloneName) + '([^A-Za-z0-9-]|$)') }).Count -ge 1) -and
            (@($recLines | Where-Object { $_ -match '\bDecision 50\b' }).Count -ge 1) -and
            (@($recLines | Where-Object { $_ -match '^Approved: .*\(owner\)' }).Count -ge 1)
}
if (-not $DryRun) {
  if (-not $authOk) { throw "REFUSED (V9-pre): the HP record in $recDir (default HP-AUTH-B6R1-V9-261212.txt) must start with its HP-AUTH-B6R1-V9 id, name '$CloneName', cite Decision 50 and carry the owner approval line" }
  if ($Commit -notmatch '^[0-9a-fA-F]{40}$') { throw "-Commit must be the full 40-hex recorded integrated commit (same as Clone A, CQ-8)" }
  if ($ReviewedEnrollSha256 -notmatch '^[0-9a-f]{64}$') { throw "-ReviewedEnrollSha256 is required" }
  if (-not (Test-Path $CustodySheet)) { throw "-CustodySheet is required" }
  if ($Authorization -notmatch '^[A-Za-z0-9 ._:/-]{1,200}$') { throw "-Authorization: 1-200 chars of [A-Za-z0-9 ._:/-]" }
  if (-not $ReviewedInterlockSums -or -not (Test-Path $ReviewedInterlockSums)) { throw "-ReviewedInterlockSums (interlock v2 review record, Condition 5) is required" }
}
if (-not $Commit) { $Commit = 'INTEGRATED_COMMIT_NOT_YET_RECORDED' }
$stamp = '{0:yyyyMMddTHHmmssZ}' -f (Get-Date).ToUniversalTime()
$script:Root = Join-Path $OutRoot ("{0}-{1}{2}" -f $CloneName, $stamp, $(if ($DryRun) { '-dryrun' } else { '' }))
$script:Out = Join-Path $script:Root 'out'; $script:Tmp = Join-Path $script:Root 'tmp'
New-Item -ItemType Directory -Force $script:Root, $script:Out, $script:Tmp, (Join-Path $script:Out 'steps'), (Join-Path $script:Out 'enroll') | Out-Null
$script:Log = Join-Path $script:Out 'runner.log'
$script:Commit = $Commit
Write-Log "=== Invoke-B6R1-CloneB-V9 clone=$CloneName port=$Port commit=$Commit dryrun=$DryRun HP-record-names-clone=$authOk"
if ($DryRun -and -not $authOk) { Write-Log "DRYRUN NOTE: a real run REFUSES here: no HP authorization record naming '$CloneName' and Decision 50 (V9-pre)" }
if ($HpAuthorizationRecord -and (Test-Path $HpAuthorizationRecord)) { Copy-Item $HpAuthorizationRecord (Join-Path $script:Out 'hp-authorization-record.txt'); Add-Result 'V9-pre-record' 'RECORDED' "HP record sha256 $(Get-Sha256 $HpAuthorizationRecord)" }

$kitNames = @('lib.sh','proofclient.py','helpers.py','hbstate.py','g00-platform.sh','g01-stage2.sh','g02-install.sh','g03-prehash.sh',
  'g08-postenroll.sh','g11-store.sh','g14-writer.sh','g17-preflight.sh','g29-collect.sh','v9-00-marker.sh','v9-01-units.sh','v9-03-release.sh','v9-reassert.sh',
  # r12 (COUNCIL-b6r1-interlock-v2-r1 Condition 6): V9-1 interlock install + the V9-3-interlock / V9-8 judge helpers
  # (HALT-linted with every other non-release file; no probe, no fixtures on Clone B)
  'il-lib.sh','ilj.py','v9-01i-interlock.sh')
$kit = New-Kit $kitNames
$nonRelease = $kitNames | Where-Object { $_ -notin @('v9-03-release.sh','v9-reassert.sh') } | ForEach-Object { Join-Path $kit $_ }
$bad = Test-HaltLint $nonRelease
if ($bad.Count -gt 0) { throw ("REFUSED: HALT lint failed outside the release script:`n" + ($bad -join "`n")) }
Write-Log "HALT lint PASS: only v9-03-release.sh (and the re-assert safety net) touch HALT"

$U = '--daemon-user jarvis-state --reader-user jarvis'
$script:CustodySha = if ($DryRun) { '<sha256(custody sheet)>' } else { Get-Sha256 $CustodySheet }
# Reuse the Clone A enrollment helpers verbatim (same commands, V9-0 "scripted (same commands)").
# Get-PrepareFacts lives in lib\B6R1-Common.ps1 (A-05 resolved against the real prepare output format).
function Get-CommitArgs([string]$intent) {
  "commit $U --manifest-sha256 $($script:Prep.Manifest) --intent-utc $($script:Prep.Utc) --intent-sha256 $intent --custody-sha256 $($script:CustodySha) --continuous-custody-confirmed --no-prior-install --custodian-confirmation-sha256 $($script:CustConfSha) --authorization '$Authorization'"
}
function Wait-Custodian([string]$prepOut) {
  $h = if ($DryRun) { '<sha256(prepare.out)>' } else { Get-Sha256 $prepOut }
  $f = Join-Path $script:Root 'custodian-confirmation.txt'
  $instr = @("CUSTODIAN ACTION REQUIRED (CONTRACT-B6-R1 V9-0 / A8, Council CQ-10: before commit)", '',
    "1. Archive the controller copy of prepare.out off this machine. SHA-256: $h", '',
    "2. Create $f with lines:", "   prepare.out sha256: $h", "   archived at: <where>", "   confirmed by: <custodian role>", "   date utc: <YYYY-MM-DDTHH:MM:SSZ>")
  Write-LF (Join-Path $script:Root 'CUSTODIAN-INSTRUCTIONS.txt') (($instr -join "`n") + "`n")
  if ($DryRun) { Write-Log "DRYRUN wait for $f containing '$h'"; $script:CustConfSha = '<sha256(custodian-confirmation.txt)>'; return $true }
  $deadline = (Get-Date).AddMinutes($CustodianWaitMinutes)
  while ((Get-Date) -lt $deadline) {
    if ((Test-Path $f) -and (Select-String -Path $f -SimpleMatch "prepare.out sha256: $h" -Quiet)) {
      Start-Sleep 5; $script:CustConfSha = Get-Sha256 $f; Copy-Item $f (Join-Path $script:Out 'custodian-confirmation.txt')
      Add-Result 'V9-0-custodian' 'RECORDED' "custodian confirmation sha256 $($script:CustConfSha)"; return $true }
    Start-Sleep 15 }
  Add-Result 'V9-0-custodian' 'FAIL' "no custodian confirmation within $CustodianWaitMinutes min"; return $false
}

$script:R0 = $null
$script:ReleaseAttempted = $false
$plan = @(
  @{ L='V9-pre'; S='host name check + guest marker'; R={
        if (-not $DryRun) {
          $nm = (((& $script:VB showvminfo $CloneName --machinereadable) | Select-String '^name=') -split '"')[1]
          if ($nm -ne $CloneName) { Add-Result 'V9-pre-host' 'FAIL' "showvminfo name '$nm' != '$CloneName'"; return $false }
          Add-Result 'V9-pre-host' 'PASS' "showvminfo name == $CloneName" }
        Invoke-Step 'V9-pre' 'v9-00-marker.sh' $CloneName 'V9-pre' } },
  @{ L='V9-0/A0'; S='A0'; R={ Invoke-Step 'A0' 'g00-platform.sh' '' 'V9-0 A0' } },
  @{ L='V9-0/A1'; S='A1 Stage 2 + H0'; R={ Invoke-Step 'A1' 'g01-stage2.sh' '' 'V9-0 A1' } },
  @{ L='V9-0/A2'; S='A2 (venv; NO wheels)'; R={ Invoke-Step 'A2' 'g02-install.sh' '--wheels no' 'V9-0 A2' } },
  @{ L='V9-0/A3'; S='A3 hash check'; R={ Invoke-Step 'A3' 'g03-prehash.sh' "$ReviewedEnrollSha256 $ReviewedHelperSha256" 'V9-0 A3' } },
  @{ L='V9-0/A8'; S='A8 prepare (host-streamed) + custodian'; R={
        $r = Invoke-Enroll 'V9-A8-prepare' "prepare $U"
        if ($DryRun) { $script:Prep = [pscustomobject]@{ Manifest='<manifest_sha256>'; Utc='<utc>'; Intent='<intent_sha256>'; Installation='<id>' } }
        else {
          $ok = ($r.Exit -eq 0) -and ($r.Out -match '(?m)^PREPARED')
          Add-Result 'V9-A8-prepare' ($(if ($ok) { 'PASS' } else { 'FAIL' })) "exit $($r.Exit)"
          if (-not $ok) { return $false }
          $script:Prep = Get-PrepareFacts $r.Out }
        if (-not (Invoke-Step 'V9-A8-guest' 'g08-postenroll.sh' "prepared $($script:Prep.Manifest)" 'V9-0 A8')) { return $false }
        return (Wait-Custodian $r.OutFile) } },
  @{ L='V9-0/A10'; S='A10 commit (host-streamed)'; R={
        $r = Invoke-Enroll 'V9-A10-commit' (Get-CommitArgs $script:Prep.Intent)
        if (-not $DryRun) {
          $last = (($r.Out -split "`n") | Where-Object { $_.Trim() } | Select-Object -Last 1).TrimEnd("`r")
          $ok = ($r.Exit -eq 0) -and ($last -match '^ENROLLED installation_id=\S+ protocol=2 epoch=1 state=ACTIVE/ARMED witness=ARMED halted_by=HALT restart_block=PRESENT$')
          Add-Result 'V9-A10' ($(if ($ok) { 'PASS' } else { 'FAIL' })) "exit $($r.Exit); last line: $last"
          if (-not $ok) { return $false } }
        Invoke-Step 'V9-A10-guest' 'g08-postenroll.sh' 'enrolled' 'V9-0 A10' } },
  @{ L='V9-0/A11'; S='A11 listing'; R={ Invoke-Step 'A11' 'g11-store.sh' '--a11-only' 'V9-0 A11' } },
  @{ L='V9-0/A14-16'; S='A14 Stage 5c, A15, A16'; R={ Invoke-Step 'A14-A16' 'g14-writer.sh' '' 'V9-0 A14 A15 (A16)' } },
  @{ L='V9-0/R0'; S='record R0 = sha256 RESTART_BLOCK'; R={
        $ok = Invoke-Step 'V9-0-R0' 'g08-postenroll.sh' 'snapshot v9r0' 'V9-0 R0'
        if ($DryRun) { $script:R0 = '<R0>'; return $true }
        $script:R0 = ($script:Results | Where-Object { $_.Step -eq 'SNAP-v9r0-RESTART_BLOCK' } | Select-Object -Last 1).Evidence
        if ($script:R0 -notmatch '^[0-9a-f]{64}$') { Add-Result 'V9-0-R0' 'FAIL' "R0 not captured ($($script:R0))"; return $false }
        Add-Result 'V9-0-R0' 'RECORDED' "R0 = $($script:R0)"; return $ok } },
  @{ L='V9-1'; S='sweep service + timer (timer not enabled)'; R={ Invoke-Step 'V9-1' 'v9-01-units.sh' '' 'V9-1' } },
  @{ L='V9-1i'; S='Stage 9 platform unit + Stage 9i interlock under HALT (not enabled)'; R={ Invoke-Step 'V9-1i' 'v9-01i-interlock.sh' '' 'V9-1 (interlock)' } },
  @{ L='V9-2'; S='A17 preflight GO-READY'; R={ Invoke-Step 'V9-2' 'g17-preflight.sh' 'V9-2' 'V9-2' } },
  @{ L='V9-3..8'; S='release under trap, GO, sweep, refusals, Codex-disabled, re-assert HALT'; R={
        $script:ReleaseAttempted = $true
        Invoke-Step 'V9-3-8' 'v9-03-release.sh' "$CloneName $($script:R0)" 'V9-3 V9-4 V9-5 V9-6 V9-7 V9-8' } }
)
if ($DryRun) { Write-Log "DRYRUN step map (contract 7.3):"; foreach ($p in $plan) { Write-Log ("  {0,-12} {1}" -f $p.L, $p.S) } }

if ($DryRun) {
  Write-Log "DRYRUN H1: showvminfo jarvis-cleanbase / jarvis-gateb2 (read-only) -> both poweroff; refuse if '$CloneName' exists"
} else {
  $pre = Get-ProtectedState 'pre'
  foreach ($k in $pre.Keys) { if ($pre[$k] -ne 'poweroff') { throw "H1: $k VMState=$($pre[$k]) (must be poweroff); refusing" } }
  $vms = (& $script:VB list vms) | ForEach-Object { ($_ -split '"')[1] }
  if ($vms -contains $CloneName) { throw "VM $CloneName already exists; refusing (Decision 50: ONE named clone)" }
}
Assert-PortFree $Port

$failedAt = $null
try {
  if ($Commit -match '^[0-9a-fA-F]{40}$') { $script:Commit = New-CommitArchives $Repo $Commit } else { Write-Log "DRYRUN H3: git archive <commit> 01-CORE-ENGINE (+ platform unit, rootfiles.tar A28 repo-root test inputs, runbook); commit not yet recorded" }
  $ilReview = Get-InterlockReview $Repo $script:Commit $ReviewedInterlockSums   # r12: before any clone exists
  New-ProofClone
  Send-Kit $kit $kitNames
  Send-Payload $null $null          # never any wheels on Clone B (CQ-11)
  Send-InterlockReview $ilReview
  foreach ($p in $plan) {
    Write-Log ">>> $($p.L): $($p.S)"
    $ok = & $p.R
    if ($ok -is [array]) { $ok = $ok[-1] }
    if (-not $ok) { $failedAt = $p.L; throw "STOP at $($p.L)" }
  }
}
catch {
  Write-Log "ERROR/STOP: $_"
  $seen = $false
  foreach ($p in $plan) { if ($seen) { Add-Result $p.L 'NOT-RUN' "not run: stopped at $failedAt" }; if ($p.L -eq $failedAt) { $seen = $true } }
  if (-not $failedAt) { Add-Result 'driver' 'FAIL' "$_" }
}
finally {
  # Controller-side HALT re-check after any release attempt (the guest trap is primary; this is the safety net).
  if ($script:ReleaseAttempted -and -not $DryRun) {
    $o = Join-Path $script:Out 'steps\98-halt-recheck.out'
    $c = Invoke-Guest 'ls -ln /etc/jarvis/HALT' $o "$o.err" -Sudo
    $s = (Get-Content $o -Raw)
    if ($c -ne 0 -or $s -notmatch '^-rw-r--r-- 1 0 0 ') {
      Write-Log "HALT not asserted after V9 ($s): running v9-reassert.sh from the controller"
      $o2 = Join-Path $script:Out 'steps\98-halt-reassert.out'
      [void](Invoke-Guest 'bash /opt/b6r1proof/v9-reassert.sh' $o2 "$o2.err" -Sudo)
      Add-Result 'V9-halt-recheck' 'FAIL' "HALT was not asserted after V9; controller re-asserted it: $(Get-Content $o2 -Raw)"
    } else { Add-Result 'V9-halt-recheck' 'PASS' "controller sees HALT $($s.Trim())" }
  } elseif ($DryRun) { Write-Log "DRYRUN after V9: controller stat of /etc/jarvis/HALT; if absent -> v9-reassert.sh" }
  # r12 (Condition 7 CQ-4): production-unit restart-block enforcement stays UNVERIFIED unless V9-3-interlock PASSed
  # on the reviewed candidate in this run (the guest verdict row V9-3-interlock PASS, judged inside the trap).
  $il = @($script:Results | Where-Object { $_.Step -eq 'V9-3-interlock' -and $_.Status -eq 'PASS' }).Count
  $ilFail = @($script:Results | Where-Object { $_.Step -like 'V9-3-interlock*' -and $_.Status -eq 'FAIL' }).Count
  if ($il -eq 1 -and $ilFail -eq 0) { Add-Result 'V9-interlock' 'RECORDED' "restart-block enforcement on jarvis-platform.service: V9-3-interlock PASS (commit $($script:Commit)); target deployment enforcement recorded separately" }
  else { Add-Result 'V9-interlock' 'UNVERIFIED' 'production-unit restart-block enforcement (CQ-4): V9-3-interlock not PASS in this run' }
  Complete-Teardown          # Decision 50: always deleted, on completion or failure
  Write-Summary "CONTRACT-B6-R1 Clone B V9 proof ($CloneName, Owner Decision 50)"
  Write-HostSums
  Write-Log "=== end (outputs in $($script:Out))"
}
