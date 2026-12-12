<#
.SYNOPSIS
  DIAG ONLY: disposable linked diagnostic clone (default jarvis-b6r1-diag-261212) of jarvis-cleanbase@clean-base.
  DIAGNOSTIC - not proof evidence; custody AI-attested (Decision 53). NOT a formal Clone A proof.
  HALT asserted from Stage 2 (A1) through teardown; nothing here removes it.

.DESCRIPTION
  Same host library and guest kit as Invoke-B6R1-CloneA.ps1 (lib\B6R1-Common.ps1, guest\g*.sh; Clone A HALT lint).
  Phase 1 = the Clone A plan A0..A13 unchanged except A7 (LR suites) is skipped (no wheels; not needed for the
  diagnosis). The custodian confirmation before commit is a HUMAN step: the driver writes CUSTODIAN-INSTRUCTIONS.txt and
  D:\jarvis-work\b6r1\DIAG-NEEDS-CUSTODIAN.txt and waits (default 600 min, Council COUNCIL-b6r1-diag-custody-r1) for
  custodian-confirmation.txt in the run folder. The driver never writes that file.

  -Pass2 (r5; Council COUNCIL-b6r1-a14-apparmor-r2 condition 6, second diagnostic pass on the exact integrated
  candidate, end to end, no cmd files): after phase 1 it runs, each in its own marked + scanned journal window:
     printk ratelimit off (diag clone only), boot record;
     A14-A16 (g14-writer.sh = cold start 1) + probe c1 (SAFETY_STATUS, PING both with creds) + coldstart c2;
     A17; A20b/A20c (before A18); A18; A19; A20/A21; A22; A23 (single intentional exec denial allowed in its window);
     A24; A25/A26/A27 (g25) + the host A27 enrollment block (verify exit 4, commit exit 1) LAST; final boot record;
  then teardown. Every scan is strict: zero jarvis-state DENIED records except the single A23 exec denial, zero
  audit-loss/suppression notices, invalid capture = FAIL (any of these invalidates the pass). Steps continue after a
  failure (diagnostic evidence); the P2-verdict row is FAIL if any pass-2 row failed.

  Without -Pass2: phase 2 = command loop (operator drops <Root>\cmd\NNN.cmd files; one line each, whitelisted):
     step <kit script> [safe args] | send <kit file> | profile <host path> | enroll-verify | a27 | summary | done

.EXAMPLE
  .\Invoke-B6R1-Diag.ps1 -DryRun -Pass2
  .\Invoke-B6R1-Diag.ps1 -Pass2 -Commit <40hex> -ReviewedEnrollSha256 <64hex> -CustodySheet <file> -Authorization '<text>'
#>
[CmdletBinding()]
param(
  [string]$Commit = '',
  [string]$Repo = 'C:\Users\DELL\Downloads\jarvis-h0',
  [string]$CloneName = 'jarvis-b6r1-diag-261212',
  [string]$ReviewedEnrollSha256 = '',
  [string]$ReviewedHelperSha256 = 'c44a39ce63e60aa58ab564cbc1e1a49a7d50154730909457e2b9eadf1f784552',
  [string]$CustodySheet = '',
  [string]$Authorization = '',
  [int]$CustodianWaitMinutes = 600,
  [int]$LoopIdleMinutes = 240,
  [string]$OutRoot = 'D:\jarvis-work\b6r1\vmproof\runs',
  [switch]$Pass2,
  [switch]$InterlockRehearsal,          # r12: rehearse ONLY the interlock v2 steps (see Invoke-ILRehearsal)
  [string]$ReviewedInterlockSums = '',  # r12: interlock v2 review record (sha256sum format, 4 files; Condition 5)
  [string]$WheelDir = 'D:\jarvis-work\pins\proof-wheels',   # r13: CQ-11 wheels for the rehearsal's Linux interlock gates
  [string]$LockRev = '45430f1',
[int]$VmMemoryMB = 0,
  [switch]$DryRun
)
$ScriptDir = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Path }
. (Join-Path $ScriptDir 'lib\B6R1-Common.ps1')
$script:DryRun = [bool]$DryRun
$Label = 'DIAGNOSTIC - not proof evidence; custody AI-attested (Decision 53)'
$Port = 2222
Assert-NotForbidden $CloneName
if ($CloneName -notmatch '^jarvis-b6r1-diag-[0-9]{6}[a-z]?$') { throw "REFUSED: diag clone name must be jarvis-b6r1-diag-<yymmdd>[a-z] (got '$CloneName')" }
$script:Clone = $CloneName; $script:Port = $Port
if ($Pass2 -and $InterlockRehearsal) { throw "REFUSED: -Pass2 and -InterlockRehearsal are separate diagnostic runs" }
if (-not $DryRun) {
  if ($InterlockRehearsal -and (-not $ReviewedInterlockSums -or -not (Test-Path $ReviewedInterlockSums))) { throw "-ReviewedInterlockSums (interlock v2 review record) is required for -InterlockRehearsal" }
  if ($Commit -notmatch '^[0-9a-fA-F]{40}$') { throw "-Commit must be 40 hex" }
  if ($ReviewedEnrollSha256 -notmatch '^[0-9a-f]{64}$') { throw "-ReviewedEnrollSha256 64 hex" }
  if (-not (Test-Path $CustodySheet)) { throw "-CustodySheet missing" }
  if ($Authorization -notmatch '^[A-Za-z0-9 ._:/-]{1,200}$') { throw "-Authorization charset" }
}
if (-not $Commit) { $Commit = 'INTEGRATED_COMMIT_NOT_YET_RECORDED' }
if (-not $ReviewedEnrollSha256) { $ReviewedEnrollSha256 = '0' * 64 }
# preconditions: no running VM, free RAM >= 2.3 GB (director 2026-12-12, same VM ran at 2.5-2.9 GB in Clone A runs 4-5)
$freeGB = (Get-Counter '\Memory\Available MBytes').CounterSamples[0].CookedValue / 1KB
if ($DryRun) {
  $running = @((& $script:VB list runningvms) | Where-Object { $_ })
  Write-Host ("DRYRUN preconditions: running VMs now: {0}; free RAM now {1:N2} GB (gate: refuse if any VM runs or free RAM < 2.3 GB)" -f $running.Count, $freeGB)
} else {
  $running = @((& $script:VB list runningvms) | Where-Object { $_ })
  if ($running.Count) { throw "REFUSED: a VM is running: $($running -join '; ')" }
  $gateGB = if ($VmMemoryMB -gt 0) { [math]::Round($VmMemoryMB / 1024 + 0.3, 2) } else { 2.3 }
  if ($freeGB -lt $gateGB) { throw ("REFUSED: free RAM {0:N2} GB < {1} GB" -f $freeGB, $gateGB) }  # director 2026-12-12: 2048 MB VM -> 2.3 GB; smaller diag VM -> its size + 0.3 GB
}

$stamp = '{0:yyyyMMddTHHmmssZ}' -f (Get-Date).ToUniversalTime()
$script:Root = Join-Path $OutRoot ("{0}-{1}{2}" -f $CloneName, $stamp, $(if ($DryRun) { '-dryrun' } else { '' }))
$script:Out = Join-Path $script:Root 'out'; $script:Tmp = Join-Path $script:Root 'tmp'
$CmdDir = Join-Path $script:Root 'cmd'
New-Item -ItemType Directory -Force $script:Root, $script:Out, $script:Tmp, $CmdDir, (Join-Path $script:Out 'steps'), (Join-Path $script:Out 'enroll') | Out-Null
$script:Log = Join-Path $script:Out 'runner.log'
$script:Commit = $Commit
$Title = "${Label}: $CloneName" + $(if ($Pass2) { ' (COUNCIL-b6r1-a14-apparmor-r2 condition 6 second diagnostic pass)' } else { ' (COUNCIL-b6r1-a14-apparmor-r1)' })
Write-Log ("=== Invoke-B6R1-Diag clone=$CloneName port=$Port commit=$Commit pass2=$Pass2 dryrun=$DryRun root=$($script:Root) freeRAM={0:N2}GB" -f $freeGB)
Write-Log "label: $Label"
if (-not $DryRun) { Write-LF (Join-Path $OutRoot 'DIAG-CURRENT-ROOT.txt') "$($script:Root)`n" }

$kitNames = @('lib.sh','proofclient.py','helpers.py','hbstate.py','census.py','g00-platform.sh','g01-stage2.sh','g02-install.sh',
  'g03-prehash.sh','g04-preenroll.sh','g08-postenroll.sh','g11-store.sh','g14-writer.sh','g17-preflight.sh','g20bc-sweep-peers.sh',
  'g18-units-halt.sh','g19-negatives.sh','g20-f094.sh','g22-stopverify.sh','g23-tripwire.sh','g24-autonomy.sh','g25-status-trip.sh',
  'g28-hermetic.sh','g29-collect.sh','gd-census.sh','gd-enforce.sh','gd-syntax.sh')
# r12: the interlock rehearsal adds exactly the Clone A interlock files (same HALT lint); other modes keep the r11 kit.
if ($InterlockRehearsal) { $kitNames += @('il-lib.sh','ilj.py','ilfix.py','probe_daemon.py','g27i-interlock.sh',
  'jarvis-death-check-admit-fixture','g07i-interlock-linux.sh','gd-stoporder.sh','gd-alertctx.sh','il_alertctx.py') }   # r13
$kit = New-Kit $kitNames -CloneA
Copy-Item (Join-Path $kit 'kit.sha256') (Join-Path $script:Out 'kit.sha256')
Add-Result 'P0-kit' 'RECORDED' ("kit.sha256 sha256 {0} ({1} files, HALT lint PASS)" -f (Get-Sha256 (Join-Path $kit 'kit.sha256')), $kitNames.Count)

$U = '--daemon-user jarvis-state --reader-user jarvis'
$script:Prep = $null
function Get-CommitArgs([string]$intent) {
  "commit $U --manifest-sha256 $($script:Prep.Manifest) --intent-utc $($script:Prep.Utc) --intent-sha256 $intent --custody-sha256 $($script:CustodySha) --continuous-custody-confirmed --no-prior-install --custodian-confirmation-sha256 $($script:CustConfSha) --authorization '$Authorization'"
}
function Wait-Custodian([string]$prepOut) {
  $h = if ($DryRun) { '<sha256(prepare.out)>' } else { Get-Sha256 $prepOut }
  $f = Join-Path $script:Root 'custodian-confirmation.txt'
  $instrPath = Join-Path $script:Root 'CUSTODIAN-INSTRUCTIONS.txt'
  $instr = @("CUSTODIAN ACTION REQUIRED (DIAGNOSTIC clone $($script:Clone); $Label; before commit)", '',
    "1. Archive the controller copy of prepare.out off this machine:", "   $prepOut", "   Its SHA-256 is:", "   $h", '',
    "2. Create $f with these lines (plain text):", "   prepare.out sha256: $h", "   archived at: <where the off-host copy is>",
    "   confirmed by: <custodian role>", "   date utc: <YYYY-MM-DDTHH:MM:SSZ>", '',
    "The driver waits up to $CustodianWaitMinutes minutes; the SHA-256 of that file becomes --custodian-confirmation-sha256.")
  Write-LF $instrPath (($instr -join "`n") + "`n")
  if ($DryRun) { Write-Log "DRYRUN write D:\jarvis-work\b6r1\DIAG-NEEDS-CUSTODIAN.txt; wait up to $CustodianWaitMinutes min for $f containing '$h'"; $script:CustConfSha = '<sha256(custodian-confirmation.txt)>'; return $true }
  $when = "written {0:yyyy-MM-ddTHH:mm:ssK}" -f (Get-Date)
  $need = @("DIAG clone $($script:Clone) is waiting for the owner custodian confirmation (human step).", "instructions: $instrPath",
    "prepare.out: $prepOut", "prepare.out sha256: $h", "confirmation file to create: $f", $when)
  Write-LF 'D:\jarvis-work\b6r1\DIAG-NEEDS-CUSTODIAN.txt' (($need -join "`n") + "`n")
  Write-Log "custodian instructions: $instrPath (DIAG-NEEDS-CUSTODIAN.txt written)"
  $deadline = (Get-Date).AddMinutes($CustodianWaitMinutes)
  while ((Get-Date) -lt $deadline) {
    if ((Test-Path $f) -and (Select-String -Path $f -SimpleMatch "prepare.out sha256: $h" -Quiet)) {
      Start-Sleep 5
      $script:CustConfSha = Get-Sha256 $f
      Copy-Item $f (Join-Path $script:Out 'custodian-confirmation.txt')
      Add-Result 'A8-custodian' 'RECORDED' "custodian confirmation recorded before commit; sha256 $($script:CustConfSha) ($Label)"
      return $true }
    Start-Sleep 15 }
  Add-Result 'A8-custodian' 'FAIL' "no custodian confirmation within $CustodianWaitMinutes min: commit NOT RUN"
  return $false
}
$script:CustodySha = if ($DryRun) { '<sha256(custody sheet)>' } else { Get-Sha256 $CustodySheet }

$plan = @(
  @{ L='A0';  R={ Invoke-Step 'A0' 'g00-platform.sh' '' 'A0' } },
  @{ L='A1';  R={ Invoke-Step 'A1' 'g01-stage2.sh' '' 'A1' } },
  @{ L='A2';  R={ Invoke-Step 'A2' 'g02-install.sh' "--wheels $(if ($InterlockRehearsal) { 'yes' } else { 'no' })" 'A2' } },   # r13: the rehearsal needs the CQ-11 wheels (Linux interlock gates)
  @{ L='A3';  R={ Invoke-Step 'A3' 'g03-prehash.sh' "$ReviewedEnrollSha256 $ReviewedHelperSha256" 'A3' } },
  @{ L='A4-6';R={ Invoke-Step 'A4-A6' 'g04-preenroll.sh' '' 'A4 A5 A6' } },
  @{ L='A8';  R={
        $r = Invoke-Enroll 'A8-prepare' "prepare $U"
        if ($DryRun) { $script:Prep = [pscustomobject]@{ Manifest='<manifest_sha256>'; Utc='<utc>'; Intent='<intent_sha256>'; Installation='<id>' } }
        else {
          $ok = ($r.Exit -eq 0) -and ($r.Out -match '(?m)^PREPARED')
          Add-Result 'A8-prepare' ($(if ($ok) { 'PASS' } else { 'FAIL' })) "exit $($r.Exit); out sha256 $(Get-Sha256 $r.OutFile)"
          if (-not $ok) { return $false }
          $script:Prep = Get-PrepareFacts $r.Out
          Add-Result 'A8-facts' 'RECORDED' ("manifest_sha256 {0} utc {1} intent_sha256 {2} installation_id {3}" -f $script:Prep.Manifest, $script:Prep.Utc, $script:Prep.Intent, $script:Prep.Installation) }
        if (-not (Invoke-Step 'A8-guest' 'g08-postenroll.sh' "prepared $($script:Prep.Manifest)" 'A8')) { return $false }
        return (Wait-Custodian $r.OutFile) } },
  @{ L='A9';  R={
        $bad = if ($DryRun) { '<flipped intent_sha256>' } else { $c0 = $script:Prep.Intent[0]; ($(if ($c0 -eq 'a') { 'b' } else { 'a' })) + $script:Prep.Intent.Substring(1) }
        $r = Invoke-Enroll 'A9-commit-wrong-intent' (Get-CommitArgs $bad)
        if (-not $DryRun) { Add-Result 'A9-exit' ($(if ($r.Exit -eq 1) { 'PASS' } else { 'FAIL' })) "exit $($r.Exit) (expect 1)" ; if ($r.Exit -ne 1) { return $false } }
        Invoke-Step 'A9-guest' 'g08-postenroll.sh' 'no-installed' 'A9' } },
  @{ L='A10'; R={
        $r = Invoke-Enroll 'A10-commit' (Get-CommitArgs $script:Prep.Intent)
        if (-not $DryRun) {
          $last = (($r.Out -split "`n") | Where-Object { $_.Trim() } | Select-Object -Last 1).TrimEnd("`r")
          $ok = ($r.Exit -eq 0) -and ($last -match '^ENROLLED installation_id=\S+ protocol=2 epoch=1 state=ACTIVE/ARMED witness=ARMED halted_by=HALT restart_block=PRESENT$')
          Add-Result 'A10' ($(if ($ok) { 'PASS' } else { 'FAIL' })) "exit $($r.Exit); last line: $last"
          if (-not $ok) { return $false } }
        Invoke-Step 'A10-guest' 'g08-postenroll.sh' 'enrolled' 'A10' } },
  @{ L='A11-12'; R={ Invoke-Step 'A11-A12' 'g11-store.sh' '' 'A11 A12' } },
  @{ L='A13'; R={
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
        return -not (@($script:Results | Where-Object { $_.Step -like 'A13-*' -and $_.Status -eq 'FAIL' }).Count) } }
)

function Invoke-A27Block {
  if (-not (Invoke-Step 'A27-pre' 'g08-postenroll.sh' 'snapshot a27pre' 'A27')) { return $false }
  $v = Invoke-Enroll 'A27-verify' "verify $U"
  $c = Invoke-Enroll 'A27-commit' (Get-CommitArgs $script:Prep.Intent)
  if (-not $script:DryRun) {
    Add-Result 'A27-enroll-verify' ($(if ($v.Exit -eq 4) { 'PASS' } else { 'FAIL' })) "exit $($v.Exit) (expect 4)"
    $line = (($c.Out -split "`n") | Where-Object { $_ -like 'REFUSED: B0 writer/activation-route inventory:*' } | Select-Object -First 1)
    $sock = ($line -match 'unit jarvis-state-writer\.socket: ActiveState=')
    $ok = ($c.Exit -eq 1) -and $line -and $sock
    Add-Result 'A27-enroll-commit' ($(if ($ok) { 'PASS' } else { 'FAIL' })) "exit $($c.Exit) (expect 1); B0 prefix=$([bool]$line); names jarvis-state-writer.socket=$sock"
    $pids = [regex]::Matches("$line", 'process (\d+): ') | ForEach-Object { $_.Groups[1].Value }
    Add-Result 'A27-enroll-commit-pid' 'RECORDED' ("process findings: " + ($(if ($pids) { $pids -join ',' } else { 'none' })) + "; full line in enroll\" + $c.Name + ".out")
  }
  if (-not (Invoke-Step 'A27-post' 'g08-postenroll.sh' 'snapshot a27post' 'A27')) { return $false }
  return (Invoke-Step 'A27-compare' 'g08-postenroll.sh' 'compare a27pre a27post' 'A27 (nothing written)')
}

# r5: condition-6 second diagnostic pass, end to end (no cmd files). Each entry: label, kit script (or '@a27' for the
# host A27 enrollment block), guest args, contract steps. mark/scan bracket every window; A27 is the last proof step.
$pass2Seq = @(
  @('P2-ratelimit',   'gd-enforce.sh',        'ratelimit off',  'audit capture: printk ratelimit 0 (diag clone only)'),
  @('P2-boot-start',  'gd-enforce.sh',        'boot p2start',   'boot id, loaded profile, profile/unit hashes'),
  @('P2-mark-a14',    'gd-enforce.sh',        'mark a14',       'window a14'),
  @('A14-A16',        'g14-writer.sh',        '',               'A14 A15 A16 (cold start 1)'),
  @('P2-c1',          'gd-enforce.sh',        'probe c1',       'cold start 1: SAFETY_STATUS, PING both, A15, A16 both'),
  @('P2-c2',          'gd-enforce.sh',        'coldstart c2',   'cold start 2: SAFETY_STATUS, PING both, A15, A16 both'),
  @('P2-scan-a14',    'gd-enforce.sh',        'scan a14',       'window a14: zero DENIED, zero loss'),
  @('P2-mark-a17',    'gd-enforce.sh',        'mark a17',       'window a17'),
  @('A17',            'g17-preflight.sh',     'A17',            'A17'),
  @('P2-scan-a17',    'gd-enforce.sh',        'scan a17',       'window a17'),
  @('P2-mark-a20bc',  'gd-enforce.sh',        'mark a20bc',     'window a20bc'),
  @('A20b-A20c',      'g20bc-sweep-peers.sh', '',               'A20b A20c (before A18)'),
  @('P2-scan-a20bc',  'gd-enforce.sh',        'scan a20bc',     'window a20bc'),
  @('P2-mark-a18',    'gd-enforce.sh',        'mark a18',       'window a18'),
  @('A18',            'g18-units-halt.sh',    '',               'A18'),
  @('P2-scan-a18',    'gd-enforce.sh',        'scan a18',       'window a18'),
  @('P2-mark-a19',    'gd-enforce.sh',        'mark a19',       'window a19'),
  @('A19',            'g19-negatives.sh',     '',               'A19'),
  @('P2-scan-a19',    'gd-enforce.sh',        'scan a19',       'window a19'),
  @('P2-mark-a20',    'gd-enforce.sh',        'mark a20',       'window a20'),
  @('A20-A21',        'g20-f094.sh',          '',               'A20 A21'),
  @('P2-scan-a20',    'gd-enforce.sh',        'scan a20',       'window a20'),
  @('P2-mark-a22',    'gd-enforce.sh',        'mark a22',       'window a22'),
  @('A22',            'g22-stopverify.sh',    '',               'A22'),
  @('P2-scan-a22',    'gd-enforce.sh',        'scan a22',       'window a22'),
  @('P2-mark-a23',    'gd-enforce.sh',        'mark a23',       'window a23'),
  @('A23',            'g23-tripwire.sh',      '',               'A23'),
  @('P2-scan-a23',    'gd-enforce.sh',        'scan a23',       'window a23: exactly the single intentional exec denial'),
  @('P2-mark-a24',    'gd-enforce.sh',        'mark a24',       'window a24'),
  @('A24',            'g24-autonomy.sh',      '',               'A24'),
  @('P2-scan-a24',    'gd-enforce.sh',        'scan a24',       'window a24'),
  @('P2-mark-a25',    'gd-enforce.sh',        'mark a25',       'window a25-a27'),
  @('A25-A27',        'g25-status-trip.sh',   '',               'A25 A26 A27'),
  @('A27-host',       '@a27',                 '',               'A27 enrollment block (verify 4, commit 1) - last'),
  @('P2-scan-a25',    'gd-enforce.sh',        'scan a25',       'window a25-a27'),
  @('P2-boot-end',    'gd-enforce.sh',        'boot p2end',     'boot id unchanged, whole-boot loss notices recorded')
)
function Invoke-Pass2 {
  $first = $script:Results.Count
  Add-Result 'P2-candidate' 'RECORDED' ("candidate commit $($script:Commit); app.tar sha256 " + $(if (Test-Path (Join-Path $script:Root 'app.tar')) { Get-Sha256 (Join-Path $script:Root 'app.tar') } else { '<not built in dry run>' }) + "; installed profile/unit hashes: P2-boot rows; $Label")
  foreach ($e in $pass2Seq) {
    Write-Log (">>> pass2 {0}: {1}" -f $e[0], $e[3])
    if ($e[1] -eq '@a27') { $ok = Invoke-A27Block } else { $ok = Invoke-Step $e[0] $e[1] $e[2] $e[3] }
    if ($ok -is [array]) { $ok = $ok[-1] }
    if (-not $ok) { Write-Log "pass2 $($e[0]) FAILED (continuing: diagnostic evidence; the pass is invalid)" }
  }
  $rows = @($script:Results | Select-Object -Skip $first)
  $fails = @($rows | Where-Object { $_.Status -eq 'FAIL' })
  if ($script:DryRun) { Add-Result 'P2-verdict' 'DRYRUN' "would require zero FAIL rows across pass 2 ($($pass2Seq.Count) entries)" }
  elseif ($fails.Count) { Add-Result 'P2-verdict' 'FAIL' ("second diagnostic pass INVALID/FAILED: {0} FAIL rows: {1}" -f $fails.Count, (($fails | Select-Object -First 12 | ForEach-Object { $_.Step }) -join ', ')) }
  else { Add-Result 'P2-verdict' 'PASS' "second diagnostic pass: every applicable outcome PASS, zero DENIED except the single A23 exec denial, zero loss ($Label)" }
}

# r12 (COUNCIL-b6r1-interlock-v2-r1 Conditions 5 + 6): rehearsal of ONLY the new interlock steps on this disposable
# diag clone, HALT asserted from A1 to teardown. Prerequisites: phase 1 (enrollment), A14-A16 (writer, untripped,
# ARMED) and A18 (Stage 9 platform unit + /var/lib/jarvis-interlock). Then, in this order:
#   Stage 9i install; Stage 12 on the enrolled, UNTRIPPED, quiescent fixture: uninstall -> verify exit 0 VERIFIED ->
#   residual-file detection (verify exit 1 naming it) -> reinstall; the exact V9-3-interlock judge (inert probe,
#   status 4) and V9-8 judge (real platform, status 3) + the live positive control of the execution capture;
#   the first persisted transition from ARMED (D-IL-ARMED, the first interlock TRIP on this clone); then every
#   A27i row as on Clone A (re-TRIP), incl. the orderly reboot and abrupt reset; A27i-9 + verify exit 4.
# Steps continue after a failure (diagnostic evidence); IL-verdict is FAIL if any rehearsal row failed.
$ilSeq = @(
  @('A14-A16',          'g14-writer.sh',       '',                  'prerequisite: writer (cold start), ARMED'),
  @('A18',              'g18-units-halt.sh',   '',                  'prerequisite: Stage 9 platform unit + interlock dir'),
  @('D-IL-LIN-L',       'g07i-interlock-linux.sh', 'l D-IL-LIN-L',  'r2 C8: named non-root Linux interlock cases (cgroup v2, systemd 255)'),
  @('D-IL-LIN-LR',      'g07i-interlock-linux.sh', 'lr D-IL-LIN-LR','r2 C8: the three test_lr_ tests as root, JARVIS_INTERLOCK_LR=1'),
  @('D-IL-STOPORDER',   'gd-stoporder.sh',     '3',                 'r2 C3: stop-order proof (one transaction, edge + negative control)'),
  @('A27i-0',           'g27i-interlock.sh',   'A27i-0',            'Stage 9i under both flags'),
  @('D-IL-S12-stop',    'g27i-interlock.sh',   'D-IL-S12-stop',     'Stage 12: uninstall, writer stopped + verified, C8 absent'),
  @('D-IL-S12-verify',  '@verify',             '0',                 'Stage 12: verify exit 0 VERIFIED (untripped fixture)'),
  @('D-IL-S12-residual','g27i-interlock.sh',   'D-IL-S12-residual', 'plant one residual interlock file'),
  @('D-IL-S12-detect',  '@verify',             '1',                 'verify exit 1 naming the residual file'),
  @('D-IL-S12-clean',   'g27i-interlock.sh',   'D-IL-S12-clean',    'remove residual, writer back, reinstall (no release record)'),
  @('D-IL-V9',          'g27i-interlock.sh',   'D-IL-V9',           'V9-3-interlock + V9-8 judges, positive control'),
  @('D-IL-ARMED',       'g27i-interlock.sh',   'D-IL-ARMED',        'first persisted transition from ARMED (admission fixture)'),
  @('D-IL-ALERTCTX',    'gd-alertctx.sh',      'D-IL-ALERTCTX',     'r2 C1: exact alert properties: --status, pins, real TRIP child'),
  @('D-IL-INTEGRATION', 'g07i-interlock-linux.sh', 'ti D-IL-INTEGRATION', 'r2 C1: code integration tests (sandbox --status, pins, real TRIP child, literal OnFailure)'),
  @('A27i-3hc',         'g27i-interlock.sh',   'A27i-3hc',          'stock initial HALT refusal; check-error control under a flag'),
  @('A27i-3d',          'g27i-interlock.sh',   'A27i-3d',           'deterministic late flag at the final boundary'),
  @('A27i-1',           'g27i-interlock.sh',   'A27i-1',            'real platform: HALT status 3'),
  @('A27i-2',           'g27i-interlock.sh',   'A27i-2',            'inert probe: status 4'),
  @('A27i-3b',          'g27i-interlock.sh',   'A27i-3b',           'unresolved record -> incident'),
  @('A27i-4',           'g27i-interlock.sh',   'A27i-4',            'two clean cycles'),
  @('A27i-5',           'g27i-interlock.sh',   'A27i-5',            'abnormal outcomes, forged markers'),
  @('A27i-6',           'g27i-interlock.sh',   'A27i-6',            'marker tampering, interrupted receipt'),
  @('A27i-6d-pre',      'g27i-interlock.sh',   'A27i-6d-pre',       'orderly reboot: before'),
  @('IL-reboot',        '@restart',            'reboot',            'guest systemctl reboot'),
  @('A27i-6d-post',     'g27i-interlock.sh',   'A27i-6d-post',      'orderly reboot: after'),
  @('A27i-6e-pre',      'g27i-interlock.sh',   'A27i-6e-pre',       'abrupt reset: before'),
  @('IL-reset',         '@restart',            'reset',             'VBoxManage controlvm reset (this clone)'),
  @('A27i-6e-post',     'g27i-interlock.sh',   'A27i-6e-post',      'abrupt reset: after'),
  @('A27i-7',           'g27i-interlock.sh',   'A27i-7',            'writer controls'),
  @('A27i-8',           'g27i-interlock.sh',   'A27i-8',            'alert faults, delivery, replay'),
  @('A27i-9',           'g27i-interlock.sh',   'A27i-9',            'drain, uninstall, C8 absence'),
  @('A27i-9-verify',    '@verify',             '4',                 'verify exit 4 (tripped clone)')
)
function Invoke-ILRehearsal {
  $first = $script:Results.Count
  Add-Result 'IL-candidate' 'RECORDED' ("candidate commit $($script:Commit); $Label")
  foreach ($e in $ilSeq) {
    Write-Log (">>> interlock rehearsal {0}: {1}" -f $e[0], $e[3])
    if ($e[1] -eq '@verify') {
      $v = Invoke-Enroll $e[0] "verify $U"
      if (-not $script:DryRun) {
        $want = [int]$e[2]; $ok = ($v.Exit -eq $want)
        if ($want -eq 0) { $ok = $ok -and ($v.Out -match 'VERIFIED') }
        if ($want -eq 1) { $ok = $ok -and (($v.Out + $v.Err) -match [regex]::Escape('/usr/local/libexec/jarvis-restart-block-check')) }
        Add-Result $e[0] ($(if ($ok) { 'PASS' } else { 'FAIL' })) "verify exit $($v.Exit) (expect $want$(if ($want -eq 1) { ', naming the residual file' }))"
        $ok = $ok }
      else { $ok = $true }
    } elseif ($e[1] -eq '@restart') { $ok = Restart-ProofClone $e[2] }
    else { $ga = if ($e[1] -eq 'g27i-interlock.sh') { "$($e[2]) $CloneName" } else { $e[2] }; $ok = Invoke-Step $e[0] $e[1] $ga $e[3] }
    if ($ok -is [array]) { $ok = $ok[-1] }
    if (-not $ok) { Write-Log "interlock rehearsal $($e[0]) FAILED (continuing: diagnostic evidence)" }
  }
  $rows = @($script:Results | Select-Object -Skip $first)
  $fails = @($rows | Where-Object { $_.Status -eq 'FAIL' })
  if ($script:DryRun) { Add-Result 'IL-verdict' 'DRYRUN' "would require zero FAIL rows across the interlock rehearsal ($($ilSeq.Count) entries)" }
  elseif ($fails.Count) { Add-Result 'IL-verdict' 'FAIL' ("interlock rehearsal: {0} FAIL rows: {1}" -f $fails.Count, (($fails | Select-Object -First 15 | ForEach-Object { $_.Step }) -join ', ')) }
  else { Add-Result 'IL-verdict' 'PASS' "interlock rehearsal: every row PASS ($Label)" }
}

function Invoke-CommandLoop {
  if ($script:DryRun) { Write-Log "DRYRUN command loop: would wait up to $LoopIdleMinutes min for $CmdDir\NNN.cmd files (not waited in a dry run)"; return }
  $idleUntil = (Get-Date).AddMinutes($LoopIdleMinutes)
  Write-LF (Join-Path $script:Root 'READY-FOR-COMMANDS.txt') ("phase 1 complete; drop NNN.cmd files in $CmdDir`n")
  Write-Log "command loop: waiting for $CmdDir\NNN.cmd"
  while ((Get-Date) -lt $idleUntil) {
    $next = Get-ChildItem $CmdDir -Filter '*.cmd' | Where-Object { -not (Test-Path ($_.FullName -replace '\.cmd$', '.done')) } | Sort-Object Name | Select-Object -First 1
    if (-not $next) { Start-Sleep 3; continue }
    Start-Sleep 1
    $line = ((Get-Content $next.FullName -Raw) -replace "[\r\n]+$", '').Trim()
    $id = $next.BaseName
    Write-Log "CMD $id : $line"
    $res = 'ERROR'
    try {
      $parts = $line -split '\s+', 2
      switch ($parts[0]) {
        'step' {
          $sp = $parts[1] -split '\s+', 2
          if ($sp[0] -notmatch '^[a-z0-9-]+\.sh$' -or $kitNames -notcontains $sp[0]) { throw "unknown kit script $($sp[0])" }
          $a = if ($sp.Count -gt 1) { $sp[1] } else { '' }
          Assert-SafeArgs $a
          $res = "exit_ok=" + (Invoke-Step "D$id" $sp[0] $a "diag $id") }
        'send' {
          $nm = $parts[1]
          if ($nm -notmatch '^[a-z0-9-]+\.(sh|py)$' -or $kitNames -notcontains $nm) { throw "not a kit file: $nm" }
          $dst = Join-Path $kit $nm
          Write-LF $dst ([IO.File]::ReadAllText((Join-Path $script:KitSrc $nm), $script:UTF8NB))
          $bad = Test-HaltLint @($dst); if ($bad.Count -gt 0) { throw "HALT lint failed: $($bad -join '; ')" }
          Send-Guest $dst "b6r1kit/$nm"
          $o = Join-Path $script:Out "steps\resend-$id-$nm.out"
          $c = Invoke-Guest "install -o root -g root -m 0644 /home/jarvisadmin/b6r1kit/$nm /opt/b6r1proof/$nm" $o "$o.err" -Sudo
          $res = "exit=$c sha256=$(Get-Sha256 $dst)"; Add-Result "D$id-resend" 'RECORDED' "re-sent kit file $nm sha256 $(Get-Sha256 $dst) install exit $c" }
        'profile' {
          $p = $parts[1]
          if (-not ($p -like 'D:\jarvis-work\b6r1\*') -or -not (Test-Path $p)) { throw "profile path must exist under D:\jarvis-work\b6r1: $p" }
          $raw = [IO.File]::ReadAllBytes($p); if ($raw -contains 13) { throw "CR in profile $p" }
          Send-Guest $p 'b6r1/jarvis-state.candidate'
          $res = "sent sha256=$(Get-Sha256 $p)"; Add-Result "D$id-profile" 'RECORDED' "candidate profile $p sha256 $(Get-Sha256 $p)" }
        'enroll-verify' { $r = Invoke-Enroll "D$id-verify" "verify $U"; $res = "exit=$($r.Exit)"; Add-Result "D$id-verify" 'RECORDED' "enroll verify exit $($r.Exit)" }
        'a27' { $res = "ok=" + (Invoke-A27Block) }
        'summary' { Write-Summary $Title; $res = 'ok' }
        'done' { Write-LF ($next.FullName -replace '\.cmd$', '.done') "done`n"; Write-Log "CMD done: leaving loop"; return }
        default { throw "unknown command $($parts[0])" }
      }
    } catch { $res = "ERROR: $_"; Write-Log "CMD $id error: $_" }
    Write-LF ($next.FullName -replace '\.cmd$', '.done') "$res`n"
    Write-Log "CMD $id -> $res"
    $idleUntil = (Get-Date).AddMinutes($LoopIdleMinutes)
  }
  Write-Log "command loop idle limit reached: teardown"
}

if ($DryRun) {
  Write-Log "DRYRUN phase 1: A0 A1 A2 A3 A4-6 A8(+custodian, human) A9 A10 A11-12 A13 (A7 skipped: no wheels)"
  if ($Pass2) { Write-Log "DRYRUN pass 2 sequence:"; foreach ($e in $pass2Seq) { Write-Log ("  {0,-14} {1,-22} {2,-14} {3}" -f $e[0], $e[1], $e[2], $e[3]) } }
  elseif ($InterlockRehearsal) { Write-Log "DRYRUN interlock rehearsal sequence:"; foreach ($e in $ilSeq) { Write-Log ("  {0,-17} {1,-20} {2,-18} {3}" -f $e[0], $e[1], $e[2], $e[3]) } }
  else { Write-Log "DRYRUN phase 2: command loop (cmd files)" }
  Write-Log "DRYRUN H1: showvminfo jarvis-cleanbase / jarvis-gateb2 (read-only) -> both VMState=poweroff required; refuse if VM '$CloneName' exists"
} else {
  $pre = Get-ProtectedState 'pre'
  foreach ($k in $pre.Keys) { if ($pre[$k] -ne 'poweroff') { throw "H1: $k VMState=$($pre[$k]) (must be poweroff); refusing" } }
  $vms = (& $script:VB list vms) | ForEach-Object { ($_ -split '"')[1] }
  if ($vms -contains $CloneName) { throw "VM $CloneName already exists; refusing to reuse" }
}
Assert-PortFree $Port

# Director 2026-12-12 ~05:50 (diag only; B6R1-Common.ps1 left byte-identical for the formal kit): host RAM stuck at
# ~1.9-2.0 GB free, so the DIAGNOSTIC clone may get a smaller VM (-VmMemoryMB). Pass 2 runs no A7 pytest.
# Shadows Common's New-ProofClone with the same steps plus one modifyvm --memory before startvm.
if ($VmMemoryMB -gt 0) {
  function New-ProofClone {
    Invoke-VB clonevm $script:BaseVM --snapshot $script:BaseSnap --options link --name $script:Clone --register | Out-Null
    $script:cloneCreated = $true
    if (-not $script:DryRun) {
      $info = & $script:VB showvminfo $script:Clone --machinereadable
      foreach ($l in ($info | Select-String '^Forwarding\(\d+\)="([^,]+),')) { Invoke-VB modifyvm $script:Clone --natpf1 delete $l.Matches[0].Groups[1].Value | Out-Null }
    } else { Write-Log "DRYRUN delete every inherited NAT rule of the clone (names from showvminfo)" }
    Invoke-VB modifyvm $script:Clone --natpf1 "$($script:Clone),tcp,127.0.0.1,$($script:Port),,22" | Out-Null
    Invoke-VB modifyvm $script:Clone --memory $VmMemoryMB | Out-Null
    Write-Log "DIAG clone memory set to $VmMemoryMB MB (director, host RAM pressure)"
    Invoke-VB startvm $script:Clone --type headless | Out-Null
    if ($script:DryRun) { Write-Log "DRYRUN wait for SSH (60 x 5 s)"; return }
    for ($i = 0; $i -lt 60; $i++) {
      Start-Sleep 5
      if ((Invoke-Guest 'echo ssh-ok' (Join-Path $script:Tmp 'ssh-wait.out') (Join-Path $script:Tmp 'ssh-wait.err')) -eq 0) { Write-Log "SSH up after ~$((($i+1)*5)) s"; return } }
    throw "SSH did not come up"
  }
}

$failedAt = $null
try {
  if ($Commit -match '^[0-9a-fA-F]{40}$') { $script:Commit = New-CommitArchives $Repo $Commit }
  else { Write-Log "DRYRUN H3: git archive <commit> (commit not given)" }
  $ilReview = $null
  if ($InterlockRehearsal) { $ilReview = Get-InterlockReview $Repo $script:Commit $ReviewedInterlockSums -WithFixture }   # r12: before any clone exists
  New-ProofClone
  Send-Kit $kit $kitNames
  $wx = $null
  if ($InterlockRehearsal) {   # r13 (r2 Condition 8): CQ-11 wheels, host-verified against the lock, for the Linux interlock gates
    $wx = Get-VerifiedWheels $Repo $LockRev $WheelDir
    if ($wx) { Add-Result 'CQ-11-host' 'PASS' "5 wheels match lock $LockRev before scp" } else { Add-Result 'CQ-11-host' 'FAIL' 'wheels not verified: the rehearsal Linux interlock gates cannot run' } }
  if ($wx) { Send-Payload $wx $WheelDir } else { Send-Payload $null '' }
  if ($InterlockRehearsal) { Send-InterlockReview $ilReview }
  foreach ($p in $plan) {
    Write-Log ">>> $($p.L)"
    $ok = & $p.R
    if ($ok -is [array]) { $ok = $ok[-1] }
    if (-not $ok) { $failedAt = $p.L; throw "STOP at $($p.L)" }
  }
  Add-Result 'A7' 'NOT-RUN' 'DIAG: LR suites skipped (no wheels); not needed for the diagnostic pass'
  Write-Summary $Title
  if ($Pass2) {
    # r6 (REVIEW-r2-kit F3): any exception inside pass 2 still leaves a P2-verdict FAIL row; teardown runs in finally.
    try { Invoke-Pass2 }
    catch { Write-Log "pass2 exception: $_"; Add-Result 'P2-verdict' 'FAIL' "second diagnostic pass aborted by exception: $_ ($Label)" }
  } elseif ($InterlockRehearsal) {
    try { Invoke-ILRehearsal }
    catch { Write-Log "interlock rehearsal exception: $_"; Add-Result 'IL-verdict' 'FAIL' "interlock rehearsal aborted by exception: $_ ($Label)" }
  } else { Invoke-CommandLoop }
}
catch {
  Write-Log "ERROR/STOP: $_"
  Add-Result 'driver' 'FAIL' "$_"
  Write-LF (Join-Path $script:Root 'STOPPED.txt') "$_`n"
}
finally {
  Complete-Teardown
  Add-Result 'label' 'RECORDED' $Label
  Write-Summary $Title
  Write-HostSums
  Write-LF (Join-Path $script:Root 'TEARDOWN-DONE.txt') "teardown complete`n"
  Write-Log "=== end (outputs in $($script:Out))"
}
