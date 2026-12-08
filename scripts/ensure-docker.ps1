# GROZIA: make sure the database is up.
#
# The GROZIA database (container grozia-db-1) runs in Docker Desktop. When Docker Desktop is not running (after the
# laptop sleeps, Docker's engine can stop), every API request that needs the database, including /api/login, answers
# 503 "Database is unavailable". This script starts Docker Desktop if needed and waits until the database accepts
# connections. It never stops, removes or changes containers or volumes.
#
# Run:   powershell -ExecutionPolicy Bypass -File scripts\ensure-docker.ps1
# Check: http://127.0.0.1:8000/api/health  ->  "database": "ok"

$ErrorActionPreference = 'Stop'
$desktop = Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\Docker Desktop.exe'
if (-not (Test-Path $desktop)) { $desktop = 'C:\Program Files\Docker\Docker\Docker Desktop.exe' }

function Test-Engine { try { docker info *> $null; return $LASTEXITCODE -eq 0 } catch { return $false } }

if (-not (Test-Engine)) {
    if (-not (Get-Process 'Docker Desktop' -ErrorAction SilentlyContinue)) {
        Write-Host 'Starting Docker Desktop...'
        Start-Process $desktop
    }
    $deadline = (Get-Date).AddMinutes(4)
    while (-not (Test-Engine)) {
        if ((Get-Date) -gt $deadline) { Write-Error 'Docker Desktop did not start within 4 minutes.'; exit 1 }
        Start-Sleep -Seconds 3
    }
}

# grozia-db-1 has restart: unless-stopped, so it comes back with Docker; start it explicitly if it is not running
$state = docker inspect -f '{{.State.Status}}' grozia-db-1 2>$null
if ($state -ne 'running') { Write-Host 'Starting the GROZIA database container...'; docker start grozia-db-1 | Out-Null }

$deadline = (Get-Date).AddMinutes(2)
while ($true) {
    $health = docker inspect -f '{{.State.Health.Status}}' grozia-db-1 2>$null
    if ($health -eq 'healthy') { break }
    if ((Get-Date) -gt $deadline) { Write-Error "The database container is $health."; exit 1 }
    Start-Sleep -Seconds 2
}
Write-Host 'GROZIA database is ready.'
