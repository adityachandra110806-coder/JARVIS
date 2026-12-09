$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not (Test-Path .env)) { Write-Error 'Missing .env. Copy .env.example to .env and set secrets.'; exit 1 }
docker compose --env-file .env up -d
docker compose ps