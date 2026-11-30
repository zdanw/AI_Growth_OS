# Smoke: docker compose up (postgres, redis, api) then GET /health must return 200.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host "Checking Docker daemon..."
docker info | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Error "BLOCKER: Docker daemon not reachable (see docker info output above)."
}

Write-Host "Starting postgres, redis, api..."
docker compose up -d --build postgres redis api
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$deadline = (Get-Date).AddMinutes(3)
$ok = $false
while ((Get-Date) -lt $deadline) {
    try {
        $resp = Invoke-WebRequest -Uri "http://localhost:8000/health" -UseBasicParsing -TimeoutSec 5
        if ($resp.StatusCode -eq 200) {
            Write-Host "health:" $resp.Content
            $ok = $true
            break
        }
    } catch {
        Start-Sleep -Seconds 3
    }
}

if (-not $ok) {
    docker compose logs api --tail 50
    Write-Error "BLOCKER: /health did not return 200 within timeout."
}

Write-Host "Smoke passed (health 200)."