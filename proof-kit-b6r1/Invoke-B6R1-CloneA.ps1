<#
.SYNOPSIS
  CONTRACT-B6-R1 (r2.3; kit aligned to the built WP branches 2026-12-11, see README) section 7.1 + 7.2 VM proof, Clone A `jarvis-b6r1-a-<yymmdd>`: HALT asserted from Stage 2
  to deletion. Linked clone of jarvis-cleanbase@clean-base only; never jarvis-gateb/-gateb2/-cleanbase.

.DESCRIPTION
  H1 protected-state records -> H2 linked clone, NAT 127.0.0.1:<Port>->22 on the clone only, headless boot ->
  H3 git archive of 01-CORE-ENGINE at -Commit (+ root platform unit + runbook, assumption A-04), sha256 on both
  sides -> guest kit (LF, no BOM, HALT-lint, sha256-verified on the guest) -> A0..A28 step groups as root via sudo,
  enrollment commands (A8, A9, A10, A13, A27) streamed to this controller (no tee on the guest) -> A29 teardown:
  guest log tar (sha256-verified), poweroff, unregistervm --delete, protected-state comparison.
  Stops at the first failing step group (remaining steps NOT-RUN); the clone is still collected and deleted
  (unless -KeepClone). No step removes, renames or moves /etc/jarvis/HALT (static lint + per-step H0 check).
  Outputs: <OutRoot>\<clone>-<utc>\out\ (RESULTS.md, results.tsv, steps\, enroll\, SHA256SUMS.txt, ...).

  STATUS: written 2026-12-11; only -DryRun has been executed. Runs only after: the integrated commit passed the
  integrated review (CQ-8/CQ-10), HP authorization is recorded, and the lead has resolved README assumptions.

.EXAMPLE
  .\Invoke-B6R1-CloneA.ps1 -DryRun
  .\Invoke-B6R1-CloneA.ps1 -Commit <sha> -ReviewedEnrollSha256 <64hex> -CustodySheet D:\...\custody.txt `
      -Authorization 'Owner Decision 47; HP-AUTH-B6R1-A-261212'
#>
[CmdletBinding()]
param(
  [string]$Commit = '',
  [string]$Repo = 'C:\Users\DELL\Downloads\jarvis-h0',
  [string]$CloneName = ('jarvis-b6r1-a-{0:yyMMdd}' -f (Get-Date)),
  [int]$Port = 2222,
  [string]$ReviewedEnrollSha256 = '',
  [string]$ReviewedHelperSha256 = 'c44a39ce63e60aa58ab564cbc1e1a49a7d50154730909457e2b9eadf1f784552',
  [string]$ReviewedInterlockSums = '',   # r12: interlock v2 review record (sha256sum format, 4 files; Condition 5)
  [string]$CustodySheet = '',
  [string]$Authorization = '',
  [string]$WheelDir = 'D:\jarvis-work\pins\proof-wheels',
  [string]$LockRev = '45430f1',
  [switch]$NoWheels,
  [switch]$SkipA28,
  [int]$CustodianWaitMinutes = 60,
[ValidateRange(0,8192)][int]$VmMemoryMB = 0,   # r7: resource-only clone memory override (0 = inherit 2048 MB)
  [string]$OutRoot = 'D:\jarvis-work\b6r1\vmproof\runs',
  [switch]$KeepClone,
  [switch]$DryRun
)
$ScriptDir = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Path }
. (Join-Path $ScriptDir 'lib\B6R1-Common.ps1')
$script:VmMemoryMB = $VmMemoryMB
$script:DryRun = [bool]$DryRun

# ---------------- name and parameter checks (before anything else) ----------------
Assert-NotForbidden $CloneName
if ($CloneName -notmatch '^jarvis-b6r1-a-[0-9]{6}$') { throw "REFUSED: Clone A name must be jarvis-b6r1-a-<yymmdd> (got '$CloneName')" }
if ($Port -ne 2222) { Write-Warning "non-default port $Port (contract 7.1 allows a free port; the runner convention is 2222, one run at a time)" }
$script:Clone = $CloneName; $script:Port = $Port
if (-not $DryRun) {
  if ($Commit -notmatch '^[0-9a-fA-F]{40}$') { throw "-Commit must be the full 40-hex recorded integrated commit (CQ-8)" }
  if ($ReviewedEnrollSha256 -notmatch '^[0-9a-f]{64}$') { throw "-ReviewedEnrollSha256 (from the review record, Stage 5b Step 0) is required" }
  if (-not (Test-Path $CustodySheet)) { throw "-CustodySheet (filled ceremony custody sheet) is required" }
  if ($Authorization -notmatch '^[A-Za-z0-9 ._:/-]{1,200}$') { throw "-Authorization: 1-200 chars of [A-Za-z0-9 ._:/-] (decision ref + HP record id)" }
  if (-not $ReviewedInterlockSums -or -not (Test-Path $ReviewedInterlockSums)) { throw "-ReviewedInterlockSums (interlock v2 review record, Condition 5) is required" }
}
if (-not $Commit) { $Commit = 'INTEGRATED_COMMIT_NOT_YET_RECORDED' }
$stamp = '{0:yyyyMMddTHHmmssZ}' -f (Get-Date).ToUniversalTime()
$script:Root = Join-Path $OutRoot ("{0}-{1}{2}" -f $CloneName, $stamp, $(if ($DryRun) { '-dryrun' } else { '' }))
$script:Out = Join-Path $script:Root 'out'; $script:Tmp = Join-Path $script:Root 'tmp'
New-Item -ItemType Directory -Force $script:Root, $script:Out, $script:Tmp, (Join-Path $script:Out 'steps'), (Join-Path $script:Out 'enroll') | Out-Null
$script:Log = Join-Path $script:Out 'runner.log'
$script:Commit = $Commit
Write-Log "=== Invoke-B6R1-CloneA clone=$CloneName port=$Port commit=$Commit dryrun=$DryRun root=$($script:Root)"

# r5 (COUNCIL-b6r1-a14-apparmor-r2 condition 5): census.py ships in the formal Clone A kit (g23 census checks).
$kitNames = @('lib.sh','proofclient.py','helpers.py','hbstate.py','census.py','g00-platform.sh','g01-stage2.sh','g02-install.sh','g03-prehash.sh',
  'g04-preenroll.sh','g07-lr-suites.sh','g08-postenroll.sh','g11-store.sh','g14-writer.sh','g17-preflight.sh','g20bc-sweep-peers.sh',
  'g18-units-halt.sh','g19-negatives.sh','g20-f094.sh','g22-stopverify.sh','g23-tripwire.sh','g24-autonomy.sh','g25-status-trip.sh',
  'g28-hermetic.sh','g29-collect.sh',
  # r12 (COUNCIL-b6r1-interlock-v2-r1 Condition 6): A27i interlock v2 steps + helpers (HALT-linted like every Clone A file)
  'il-lib.sh','ilj.py','ilfix.py','probe_daemon.py','g27i-interlock.sh',
  # r13 (COUNCIL-b6r1-interlock-v2-r2 Conditions 4, 8): admission-only fixture (hash-pinned), Linux interlock gates
  'jarvis-death-check-admit-fixture','g07i-interlock-linux.sh')
$kit = New-Kit $kitNames -CloneA

# ---------------- CQ-11 host verification (Clone A only) ----------------
$wheelsExpected = $null
if (-not $NoWheels) { $wheelsExpected = Get-VerifiedWheels $Repo $LockRev $WheelDir }
if ($wheelsExpected) { Add-Result 'CQ-11-host' 'PASS' "5 wheels match lock $LockRev before scp" ; $wheelArg = 'yes' }
else { Add-Result 'CQ-11-host' 'NOT-RUN' 'wheels not verified or -NoWheels: A7/A28 NOT RUN; sidecar/interruption checks UNVERIFIED'; $wheelArg = 'no' }

# ---------------- enrollment helpers ----------------
$U = '--daemon-user jarvis-state --reader-user jarvis'
$script:Prep = $null
# Get-PrepareFacts lives in lib\B6R1-Common.ps1 (A-05 resolved against the real prepare output format).
function Get-CommitArgs([string]$intent) {
  "commit $U --manifest-sha256 $($script:Prep.Manifest) --intent-utc $($script:Prep.Utc) --intent-sha256 $intent --custody-sha256 $($script:CustodySha) --continuous-custody-confirmed --no-prior-install --custodian-confirmation-sha256 $($script:CustConfSha) --authorization '$Authorization'"
}
function Wait-Custodian([string]$prepOut) {
  $h = if ($DryRun) { '<sha256(prepare.out)>' } else { Get-Sha256 $prepOut }
  $f = Join-Path $script:Root 'custodian-confirmation.txt'
  $instr = @("CUSTODIAN ACTION REQUIRED (CONTRACT-B6-R1 A8, Council CQ-10: before commit)", '',
    "1. Archive the controller copy of prepare.out off this machine. Its SHA-256 is:", "   $h", '',
    "2. Create $f with these lines (plain text):", "   prepare.out sha256: $h", "   archived at: <where the off-host copy is>",
    "   confirmed by: <custodian role>", "   date utc: <YYYY-MM-DDTHH:MM:SSZ>", '',
    "The driver waits up to $CustodianWaitMinutes minutes; the SHA-256 of that file becomes --custodian-confirmation-sha256.")
  Write-LF (Join-Path $script:Root 'CUSTODIAN-INSTRUCTIONS.txt') (($instr -join "`n") + "`n")
  Write-Log ("custodian instructions: " + (Join-Path $script:Root 'CUSTODIAN-INSTRUCTIONS.txt'))
  if ($DryRun) { Write-Log "DRYRUN wait for $f containing '$h'"; $script:CustConfSha = '<sha256(custodian-confirmation.txt)>'; return $true }
  $deadline = (Get-Date).AddMinutes($CustodianWaitMinutes)
  while ((Get-Date) -lt $deadline) {
    if ((Test-Path $f) -and (Select-String -Path $f -SimpleMatch "prepare.out sha256: $h" -Quiet)) {
      Start-Sleep 5   # let the editor finish writing
      $script:CustConfSha = Get-Sha256 $f
      Copy-Item $f (Join-Path $script:Out 'custodian-confirmation.txt')
      Add-Result 'A8-custodian' 'RECORDED' "custodian confirmation recorded before commit; sha256 $($script:CustConfSha)"
      return $true }
    Start-Sleep 15 }
  Add-Result 'A8-custodian' 'FAIL' "no custodian confirmation within $CustodianWaitMinutes min: commit NOT RUN"
  return $false
}
$script:CustodySha = if ($DryRun) { '<sha256(custody sheet)>' } else { Get-Sha256 $CustodySheet }

# ---------------- the plan (contract 7.2 order; A20b/A20c before A18) ----------------
$plan = @(
  @{ L='A0';  S='A0 platform record';                    R={ Invoke-Step 'A0' 'g00-platform.sh' '' 'A0' } },
  @{ L='A1';  S='A1 Stage 2 + H0';                       R={ Invoke-Step 'A1' 'g01-stage2.sh' '' 'A1' } },
  @{ L='A2';  S='A2 Stage 3, venv, wheels, Stage 5 env'; R={ Invoke-Step 'A2' 'g02-install.sh' "--wheels $wheelArg" 'A2' } },
  @{ L='A3';  S='A3 pre-run hash check';                 R={ Invoke-Step 'A3' 'g03-prehash.sh' "$ReviewedEnrollSha256 $ReviewedHelperSha256" 'A3' } },
  @{ L='A4-6';S='A4 preflight, A5 non-root, A6 B0';      R={ Invoke-Step 'A4-A6' 'g04-preenroll.sh' '' 'A4 A5 A6' } },
  @{ L='A7';  S='A7 LR suites (CQ-11 wheels)';           R={ Invoke-Step 'A7' 'g07-lr-suites.sh' '' 'A7' } },
  # r13 (COUNCIL-b6r1-interlock-v2-r2 Condition 8): the three test_lr_ interlock tests as root in A7, before A8
  @{ L='A7i'; S='A7 interlock LR gate (3 test_lr_)';      R={ Invoke-Step 'A7i' 'g07i-interlock-linux.sh' 'lr A7i-lr' 'A7 (interlock LR)' } },
  @{ L='A8';  S='A8 prepare (host-streamed) + custodian'; R={
        $r = Invoke-Enroll 'A8-prepare' "prepare $U"
        if ($DryRun) { $script:Prep = [pscustomobject]@{ Manifest='<manifest_sha256>'; Utc='<utc>'; Intent='<intent_sha256>'; Installation='<id>' } }
        else {
          $ok = ($r.Exit -eq 0) -and ($r.Out -match '(?m)^PREPARED')
          Add-Result 'A8-prepare' ($(if ($ok) { 'PASS' } else { 'FAIL' })) "exit $($r.Exit); PREPARED=$($r.Out -match '(?m)^PREPARED'); out sha256 $(Get-Sha256 $r.OutFile)"
          if (-not $ok) { return $false }
          $script:Prep = Get-PrepareFacts $r.Out
          Add-Result 'A8-facts' 'RECORDED' ("manifest_sha256 {0} utc {1} intent_sha256 {2} installation_id {3}" -f $script:Prep.Manifest, $script:Prep.Utc, $script:Prep.Intent, $script:Prep.Installation) }
        if (-not (Invoke-Step 'A8-guest' 'g08-postenroll.sh' "prepared $($script:Prep.Manifest)" 'A8')) { return $false }
        return (Wait-Custodian $r.OutFile) } },
  @{ L='A9';  S='A9 commit with wrong intent';           R={
        $bad = if ($DryRun) { '<flipped intent_sha256>' } else { $c0 = $script:Prep.Intent[0]; ($(if ($c0 -eq 'a') { 'b' } else { 'a' })) + $script:Prep.Intent.Substring(1) }
        $r = Invoke-Enroll 'A9-commit-wrong-intent' (Get-CommitArgs $bad)
        if (-not $DryRun) { Add-Result 'A9-exit' ($(if ($r.Exit -eq 1) { 'PASS' } else { 'FAIL' })) "exit $($r.Exit) (expect 1)" ; if ($r.Exit -ne 1) { return $false } }
        Invoke-Step 'A9-guest' 'g08-postenroll.sh' 'no-installed' 'A9' } },
  @{ L='A10'; S='A10 commit (host-streamed)';            R={
        $r = Invoke-Enroll 'A10-commit' (Get-CommitArgs $script:Prep.Intent)
        if (-not $DryRun) {
          $last = (($r.Out -split "`n") | Where-Object { $_.Trim() } | Select-Object -Last 1).TrimEnd("`r")
          $ok = ($r.Exit -eq 0) -and ($last -match '^ENROLLED installation_id=\S+ protocol=2 epoch=1 state=ACTIVE/ARMED witness=ARMED halted_by=HALT restart_block=PRESENT$')
          Add-Result 'A10' ($(if ($ok) { 'PASS' } else { 'FAIL' })) "exit $($r.Exit); last line: $last"
          if (-not $ok) { return $false } }
        Invoke-Step 'A10-guest' 'g08-postenroll.sh' 'enrolled' 'A10' } },
  @{ L='A11-12'; S='A11 listing, A12 Step 5 + CQ-1';     R={ Invoke-Step 'A11-A12' 'g11-store.sh' '' 'A11 A12' } },
  @{ L='A13'; S='A13 idempotency (host-streamed)';        R={
        if (-not (Invoke-Step 'A13-pre' 'g08-postenroll.sh' 'snapshot a13pre' 'A13')) { return $false }
        $r1 = Invoke-Enroll 'A13-commit-again' (Get-CommitArgs $script:Prep.Intent)
        $r2 = Invoke-Enroll 'A13-prepare-again' "prepare $U"
        $r3 = Invoke-Enroll 'A13-verify' "verify $U"
        if (-not $DryRun) {
          Add-Result 'A13-commit' ($(if ($r1.Exit -eq 0 -and $r1.Out -match 'ALREADY ENROLLED \(verified\)') { 'PASS' } else { 'FAIL' })) "exit $($r1.Exit)"
          Add-Result 'A13-prepare' ($(if ($r2.Exit -eq 1 -and ($r2.Out + $r2.Err) -match 'state Pb') { 'PASS' } else { 'FAIL' })) "exit $($r2.Exit) (expect 1, state Pb)"
          Add-Result 'A13-verify' ($(if ($r3.Exit -eq 0 -and $r3.Out -match 'VERIFIED') { 'PASS' } else { 'FAIL' })) "exit $($r3.Exit)" }
        if (-not (Invoke-Step 'A13-post' 'g08-postenroll.sh' 'snapshot a13post' 'A13')) { return $false }
        if (-not (Invoke-Step 'A13-compare' 'g08-postenroll.sh' 'compare a13pre a13post' 'A13')) { return $false }
        return -not (@($script:Results | Where-Object { $_.Step -like 'A13-*' -and $_.Status -eq 'FAIL' }).Count) } },
  @{ L='A14-16'; S='A14 Stage 5c, A15, A16 (CQ-2)';      R={ Invoke-Step 'A14-A16' 'g14-writer.sh' '' 'A14 A15 A16' } },
  @{ L='A17'; S='A17 preflight GO-READY';                R={ Invoke-Step 'A17' 'g17-preflight.sh' 'A17' 'A17' } },
  @{ L='A20bc'; S='A20b/A20c before A18';                R={ Invoke-Step 'A20b-A20c' 'g20bc-sweep-peers.sh' '' 'A20b A20c' } },
  @{ L='A18'; S='A18 real units under HALT';             R={ Invoke-Step 'A18' 'g18-units-halt.sh' '' 'A18' } },
  @{ L='A19'; S='A19 negative controls';                 R={ Invoke-Step 'A19' 'g19-negatives.sh' '' 'A19' } },
  @{ L='A20-21'; S='A20 F-094 under HALT, A21';          R={ Invoke-Step 'A20-A21' 'g20-f094.sh' '' 'A20 A21' } },
  @{ L='A22'; S='A22 stop verification';                 R={ Invoke-Step 'A22' 'g22-stopverify.sh' '' 'A22' } },
  @{ L='A23'; S='A23 tripwire';                          R={ Invoke-Step 'A23' 'g23-tripwire.sh' '' 'A23' } },
  @{ L='A24'; S='A24 operator raise';                    R={ Invoke-Step 'A24' 'g24-autonomy.sh' '' 'A24' } },
  @{ L='A25-27'; S='A25 HALT, A26 status, A27 trip';     R={
        if (-not (Invoke-Step 'A25-A27' 'g25-status-trip.sh' '' 'A25 A26 A27')) { return $false }
        # A27 per Council COUNCIL-b6r1-verify-a27-r1-RULING N-1 (amends 7.2 A27): verify exits 4; the identical commit
        # re-run with the writer socket still active exits 1 with prefix 'REFUSED: B0 writer/activation-route inventory:'
        # identifying jarvis-state-writer.socket (WP-D C8 runs before state detection, jarvis-safety-enroll:749-760,
        # unit finding format 'unit <name>: ActiveState=...' :591-592); the writer PID finding is recorded when present;
        # nothing is written by the re-run (snapshot compare).
        if (-not (Invoke-Step 'A27-pre' 'g08-postenroll.sh' 'snapshot a27pre' 'A27')) { return $false }
        $v = Invoke-Enroll 'A27-verify' "verify $U"
        $c = Invoke-Enroll 'A27-commit' (Get-CommitArgs $script:Prep.Intent)
        if (-not $DryRun) {
          Add-Result 'A27-enroll-verify' ($(if ($v.Exit -eq 4) { 'PASS' } else { 'FAIL' })) "exit $($v.Exit) (expect 4)"
          $line = (($c.Out -split "`n") | Where-Object { $_ -like 'REFUSED: B0 writer/activation-route inventory:*' } | Select-Object -First 1)
          $sock = ($line -match 'unit jarvis-state-writer\.socket: ActiveState=')
          $ok = ($c.Exit -eq 1) -and $line -and $sock
          Add-Result 'A27-enroll-commit' ($(if ($ok) { 'PASS' } else { 'FAIL' })) "exit $($c.Exit) (expect 1); B0 prefix=$([bool]$line); names jarvis-state-writer.socket=$sock"
          $pids = [regex]::Matches("$line", 'process (\d+): ') | ForEach-Object { $_.Groups[1].Value }
          Add-Result 'A27-enroll-commit-pid' 'RECORDED' ("process findings: " + ($(if ($pids) { $pids -join ',' } else { 'none' })) + "; full line in enroll\" + $c.Name + ".out (compare with writer MainPID in the A25-A27 step output)")
        }
        if (-not (Invoke-Step 'A27-post' 'g08-postenroll.sh' 'snapshot a27post' 'A27')) { return $false }
        if (-not (Invoke-Step 'A27-compare' 'g08-postenroll.sh' 'compare a27pre a27post' 'A27 (nothing written)')) { return $false }
        return $true } },
  # r12 (COUNCIL-b6r1-interlock-v2-r1 Condition 6): A27i AFTER all of A27 (incl. its enrollment re-runs), before
  # A28/A29. HALT (H0) and RESTART_BLOCK (R0) stay throughout; every guest step re-checks both identities.
  @{ L='A27i-0'; S='A27i-0 Stage 9i under both flags';     R={ Invoke-Step 'A27i-0' 'g27i-interlock.sh' "A27i-0 $CloneName" 'A27i-0' } },
  @{ L='A27i-1'; S='A27i-1 real platform: HALT status 3';  R={ Invoke-Step 'A27i-1' 'g27i-interlock.sh' "A27i-1 $CloneName" 'A27i-1' } },
  @{ L='A27i-2'; S='A27i-2 inert probe: status 4';         R={ Invoke-Step 'A27i-2' 'g27i-interlock.sh' "A27i-2 $CloneName" 'A27i-2' } },
  @{ L='A27i-3'; S='A27i-3 missing record -> incident';    R={ Invoke-Step 'A27i-3' 'g27i-interlock.sh' "A27i-3 $CloneName" 'A27i-3' } },
  @{ L='A27i-3b'; S='A27i-3 unresolved record -> incident'; R={ Invoke-Step 'A27i-3b' 'g27i-interlock.sh' "A27i-3b $CloneName" 'A27i-3' } },
  @{ L='A27i-4'; S='A27i-4 two clean cycles, zero TRIPs';  R={ Invoke-Step 'A27i-4' 'g27i-interlock.sh' "A27i-4 $CloneName" 'A27i-4' } },
  @{ L='A27i-5'; S='A27i-5 abnormal outcomes + forged markers'; R={ Invoke-Step 'A27i-5' 'g27i-interlock.sh' "A27i-5 $CloneName" 'A27i-5' } },
  @{ L='A27i-6'; S='A27i-6 marker tampering, interrupted receipt'; R={ Invoke-Step 'A27i-6' 'g27i-interlock.sh' "A27i-6 $CloneName" 'A27i-6' } },
  @{ L='A27i-6d'; S='A27i-6 orderly reboot';               R={
        if (-not (Invoke-Step 'A27i-6d-pre' 'g27i-interlock.sh' "A27i-6d-pre $CloneName" 'A27i-6')) { return $false }
        if (-not (Restart-ProofClone 'reboot')) { return $false }
        Invoke-Step 'A27i-6d-post' 'g27i-interlock.sh' "A27i-6d-post $CloneName" 'A27i-6' } },
  @{ L='A27i-6e'; S='A27i-6 abrupt reset';                 R={
        if (-not (Invoke-Step 'A27i-6e-pre' 'g27i-interlock.sh' "A27i-6e-pre $CloneName" 'A27i-6')) { return $false }
        if (-not (Restart-ProofClone 'reset')) { return $false }
        Invoke-Step 'A27i-6e-post' 'g27i-interlock.sh' "A27i-6e-post $CloneName" 'A27i-6' } },
  @{ L='A27i-7'; S='A27i-7 writer controls -> UNCONFIRMED'; R={ Invoke-Step 'A27i-7' 'g27i-interlock.sh' "A27i-7 $CloneName" 'A27i-7' } },
  @{ L='A27i-8'; S='A27i-8 alert faults, delivery, replay'; R={ Invoke-Step 'A27i-8' 'g27i-interlock.sh' "A27i-8 $CloneName" 'A27i-8' } },
  @{ L='A27i-9'; S='A27i-9 drain, uninstall, C8, verify exit 4'; R={
        if (-not (Invoke-Step 'A27i-9' 'g27i-interlock.sh' "A27i-9 $CloneName" 'A27i-9')) { return $false }
        # post-A27 verify expectation unchanged on the tripped clone: exit 4 (ruling Condition 6 A27i-9)
        $v = Invoke-Enroll 'A27i-9-verify' "verify $U"
        if (-not $DryRun) { Add-Result 'A27i-9-enroll-verify' ($(if ($v.Exit -eq 4) { 'PASS' } else { 'FAIL' })) "exit $($v.Exit) (expect 4 on the tripped clone, interlock uninstalled)"; if ($v.Exit -ne 4) { return $false } }
        return $true } },
  @{ L='A28'; S='A28 optional hermetic suite';           R={ if ($SkipA28) { Add-Result 'A28' 'NOT-RUN' '-SkipA28'; return $true }; [void](Invoke-Step 'A28' 'g28-hermetic.sh' '' 'A28'); return $true } }
)

if ($DryRun) {
  Write-Log "DRYRUN step map (contract 7.2 order; A20b/A20c run before A18):"
  foreach ($p in $plan) { Write-Log ("  {0,-8} {1}" -f $p.L, $p.S) }
}

# ---------------- H1 + preflight checks ----------------
if ($DryRun) {
  Write-Log "DRYRUN H1: showvminfo jarvis-cleanbase / jarvis-gateb2 (read-only) -> both VMState=poweroff required; record pre state"
  Write-Log "DRYRUN refuse if VM '$CloneName' already exists"
} else {
  $pre = Get-ProtectedState 'pre'
  foreach ($k in $pre.Keys) { if ($pre[$k] -ne 'poweroff') { throw "H1: $k VMState=$($pre[$k]) (must be poweroff); refusing" } }
  $vms = (& $script:VB list vms) | ForEach-Object { ($_ -split '"')[1] }
  if ($vms -contains $CloneName) { throw "VM $CloneName already exists; refusing to reuse" }
}
Assert-PortFree $Port

$failedAt = $null
try {
  if ($DryRun) {
    if ($Commit -match '^[0-9a-fA-F]{40}$') { $script:Commit = New-CommitArchives $Repo $Commit } else { Write-Log "DRYRUN H3: git archive --format=tar <commit> 01-CORE-ENGINE > app.tar; + deploy/systemd/jarvis-platform.service > units.tar; + apps deploy 02-DOCUMENTATION/03-governance/HARDWARE_RUNBOOK.md .github/workflows/hermetic-tests.yml > rootfiles.tar (A28 only); + runbook (commit not yet recorded)" }
  } else { $script:Commit = New-CommitArchives $Repo $Commit }
  $ilReview = Get-InterlockReview $Repo $script:Commit $ReviewedInterlockSums -WithFixture   # r12/r13: before any clone exists
  New-ProofClone
  Send-Kit $kit $kitNames
  Send-Payload $wheelsExpected $WheelDir
  Send-InterlockReview $ilReview
  foreach ($p in $plan) {
    Write-Log ">>> $($p.L): $($p.S)"
    $ok = & $p.R
    if ($ok -is [array]) { $ok = $ok[-1] }
    if (-not $ok) { $failedAt = $p.L; throw "STOP at $($p.L) ($($p.S)); remaining steps NOT-RUN" }
  }
  Write-Log "all Clone A step groups completed"
}
catch {
  Write-Log "ERROR/STOP: $_"
  $seen = $false
  foreach ($p in $plan) { if ($seen) { Add-Result $p.L 'NOT-RUN' "not run: stopped at $failedAt" }; if ($p.L -eq $failedAt) { $seen = $true } }
  if (-not $failedAt) { Add-Result 'driver' 'FAIL' "$_" }
}
finally {
  Add-Result 'NOT-RUN-by-contract' 'NOT-RUN' 'HALT-absent refusal (D-T4 only); R1 with protocol-1 manifest (C-T7 only); SWEEP_PASS HALT-during-pass and publication races (B-T13, B-T27 only)'
  Complete-Teardown -Keep:$KeepClone
  Write-Summary "CONTRACT-B6-R1 Clone A proof ($CloneName)"
  Write-HostSums
  Write-Log "=== end (outputs in $($script:Out))"
}
