$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not (Test-Path .env)) { Write-Error 'Missing .env. Copy .env.example to .env and set secrets.'; exit 1 }
# --wait blocks until every service with a healthcheck is healthy, and fails otherwise.
# A native exe's non-zero exit code does not stop Windows PowerShell 5.1, so it is checked here.
docker compose --env-file .env up -d --wait
$upExit = $LASTEXITCODE
docker compose --env-file .env ps
if ($upExit -ne 0) {
    [Console]::Error.WriteLine("docker compose up failed or a service did not become healthy (exit $upExit).")
    exit $upExit
}
exit 0
