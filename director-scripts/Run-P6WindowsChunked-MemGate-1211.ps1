param([Parameter(Mandatory)][string]$Root,
      [Parameter(Mandatory)][string]$Out,
      [Parameter(Mandatory)][string]$Label,
      [double]$MinFreeGB = 2.5,
      [int]$MaxWaitMin = 90)
# Copy of Run-P6WindowsChunked.ps1 (2026-12-11): per-label pytest temp dir + memory/VM gate before each chunk.
$ErrorActionPreference = 'Continue'
New-Item -ItemType Directory -Force $Out | Out-Null
$pt = "D:\jarvis-work\m1\pt\$Label"
New-Item -ItemType Directory -Force $pt | Out-Null
$env:TMP = $pt; $env:TEMP = $pt
$vbox = 'C:\Program Files\Oracle\VirtualBox\VBoxManage.exe'
Set-Location $Root
$head = git -C $Root rev-parse HEAD
$chunks = [ordered]@{}
$chunks['kernel'] = @('tests', '--ignore=tests/platform')
$chunks['capabilities'] = @('capabilities/tests')
$topPlat = Get-ChildItem tests\platform -File -Filter 'test_*.py' | ForEach-Object { "tests/platform/$($_.Name)" }
if ($topPlat) { $chunks['platform-top'] = @($topPlat) }
Get-ChildItem tests\platform -Directory | Where-Object Name -ne '__pycache__' | ForEach-Object {
    $chunks["platform-$($_.Name)"] = @("tests/platform/$($_.Name)")
}
$summary = Join-Path $Out 'SUMMARY.txt'
"P6 Windows chunked run  label=$Label  head=$head  start=$(Get-Date -Format s)" | Set-Content $summary -Encoding utf8

function Test-MemGate {
    $vms = @()
    if (Test-Path $vbox) { $vms = @(& $vbox list runningvms | Where-Object { $_.Trim() }) }
    $freeGB = (Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB
    return [pscustomobject]@{ Ok = (($vms.Count -eq 0) -and ($freeGB -ge $MinFreeGB)); Vms = ($vms -join '; '); FreeGB = $freeGB }
}

foreach ($k in $chunks.Keys) {
    $deadline = (Get-Date).AddMinutes($MaxWaitMin)
    $g = Test-MemGate
    $waited = 0
    while (-not $g.Ok) {
        if ((Get-Date) -ge $deadline) {
            ("{0,-24} GATE-TIMEOUT after {1} min: freeGB={2:N2} vms=[{3}] -- run stopped" -f $k, $MaxWaitMin, $g.FreeGB, $g.Vms) | Add-Content $summary -Encoding utf8
            "END(GATE-TIMEOUT) $(Get-Date -Format s)" | Add-Content $summary -Encoding utf8
            exit 3
        }
        if ($waited -eq 0) { ("{0,-24} waiting: freeGB={1:N2} vms=[{2}] at {3}" -f $k, $g.FreeGB, $g.Vms, (Get-Date -Format s)) | Add-Content $summary -Encoding utf8 }
        Start-Sleep 60
        $waited++
        $g = Test-MemGate
    }
    $log = Join-Path $Out "$k.txt"
    $free = '{0:N2}' -f $g.FreeGB
    $t0 = Get-Date
    & python -m pytest -q -p no:cacheprovider -rfE --basetemp "$pt\bt-$k" @($chunks[$k]) *> $log
    $rc = $LASTEXITCODE
    $last = (Get-Content $log -Tail 3 | Where-Object { $_ -match 'passed|failed|error|no tests' } | Select-Object -Last 1)
    "{0,-24} rc={1} freeGB_before={2} waitedMin={3} secs={4:N0}  {5}" -f $k, $rc, $free, $waited, ((Get-Date) - $t0).TotalSeconds, $last | Add-Content $summary -Encoding utf8
    Remove-Item -Recurse -Force "$pt\bt-$k" -ErrorAction SilentlyContinue
}
"END $(Get-Date -Format s)" | Add-Content $summary -Encoding utf8
