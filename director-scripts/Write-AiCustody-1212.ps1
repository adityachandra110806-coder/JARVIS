param([Parameter(Mandatory)][string]$RunDir, [string]$UsbRoot = 'E:\jarvis-b6r1-custody')
# Owner Decision 53 (2026-12-12): AI-attested custody for diag, formal Clone A, Clone B V9 ONLY.
$ErrorActionPreference = 'Stop'
$instr = Join-Path $RunDir 'CUSTODIAN-INSTRUCTIONS.txt'
if (-not (Test-Path $instr)) { throw "no instructions file in $RunDir" }
$cands = @([regex]::Matches((Get-Content $instr -Raw), '\b[0-9a-f]{64}\b') | ForEach-Object { $_.Value } | Select-Object -Unique)
if ($cands.Count -ne 1) { throw "instructions must name exactly one 64-hex hash; found $($cands.Count)" }
$expected = $cands[0]
$prep = Get-ChildItem (Join-Path $RunDir 'out') -Recurse -File | Where-Object { $_.Name -match 'prepare\.out$' } | Where-Object { (Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower() -eq $expected } | Select-Object -First 1
if (-not $prep) { throw "no prepare.out matching $expected under $RunDir\out" }
$conf = Join-Path $RunDir 'custodian-confirmation.txt'
if (Test-Path $conf) { throw "confirmation already exists: $conf (not overwriting)" }
$runName = Split-Path $RunDir -Leaf
$dest = Join-Path $UsbRoot $runName
New-Item -ItemType Directory -Force $dest | Out-Null
$copy = Join-Path $dest $prep.Name
Copy-Item $prep.FullName $copy -Force
$usbHash = (Get-FileHash $copy -Algorithm SHA256).Hash.ToLower()
if ($usbHash -ne $expected) { throw "USB copy hash $usbHash != expected $expected; NOT confirming" }
$utc = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
$txt = "prepare.out sha256: $expected`n" +
       "archived at: owner's USB drive E: ($copy), copied and SHA-256-verified by Claude (AI)`n" +
       "confirmed by: Claude (AI), under Owner Decision 53 (owner overrule of CQ-10); custody AI-attested, NOT an independent human custodian`n" +
       "date utc: $utc`n"
[IO.File]::WriteAllText($conf, $txt, (New-Object Text.UTF8Encoding($false)))
"CONFIRMED $runName usb=$copy sha=$expected conf_sha256=$((Get-FileHash $conf -Algorithm SHA256).Hash.ToLower())"
