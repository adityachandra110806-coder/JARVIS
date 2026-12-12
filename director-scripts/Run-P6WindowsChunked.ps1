param([string]$Root = 'D:\jarvis-work\m1\integ\01-CORE-ENGINE',
      [string]$Out = 'D:\jarvis-work\m1\logs\p6w')
$ErrorActionPreference = 'Continue'
New-Item -ItemType Directory -Force $Out | Out-Null
$pt = 'D:\jarvis-work\m1\pt\p6w'
New-Item -ItemType Directory -Force $pt | Out-Null
$env:TMP = $pt; $env:TEMP = $pt
Set-Location $Root
$head = git -C $Root rev-parse --short HEAD
$chunks = [ordered]@{}
$chunks['kernel'] = @('tests', '--ignore=tests/platform')
$chunks['capabilities'] = @('capabilities/tests')
$topPlat = Get-ChildItem tests\platform -File -Filter 'test_*.py' | ForEach-Object { "tests/platform/$($_.Name)" }
if ($topPlat) { $chunks['platform-top'] = @($topPlat) }
Get-ChildItem tests\platform -Directory | Where-Object Name -ne '__pycache__' | ForEach-Object {
    $chunks["platform-$($_.Name)"] = @("tests/platform/$($_.Name)")
}
$summary = Join-Path $Out 'SUMMARY.txt'
"P6 Windows chunked run  head=$head  start=$(Get-Date -Format s)" | Set-Content $summary -Encoding utf8
foreach ($k in $chunks.Keys) {
    $log = Join-Path $Out "$k.txt"
    $free = '{0:N2}' -f ((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB)
    $t0 = Get-Date
    & python -m pytest -q -p no:cacheprovider --basetemp "$pt\bt-$k" @($chunks[$k]) *> $log
    $rc = $LASTEXITCODE
    $last = (Get-Content $log -Tail 3 | Where-Object { $_ -match 'passed|failed|error|no tests' } | Select-Object -Last 1)
    "{0,-24} rc={1} freeGB_before={2} secs={3:N0}  {4}" -f $k, $rc, $free, ((Get-Date) - $t0).TotalSeconds, $last | Add-Content $summary -Encoding utf8
    Remove-Item -Recurse -Force "$pt\bt-$k" -ErrorAction SilentlyContinue
}
"END $(Get-Date -Format s)" | Add-Content $summary -Encoding utf8
