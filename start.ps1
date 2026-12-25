param([switch]$NoBrowser)

$ErrorActionPreference = "SilentlyContinue"
Set-Location $PSScriptRoot

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Host "Docker is not installed or not in PATH."
    if (-not $NoBrowser) { Read-Host "Press Enter to close" }
    exit 1
}

docker info *> $null
if ($LASTEXITCODE -ne 0) {
    $desktop = Join-Path $env:LOCALAPPDATA "Programs\DockerDesktop\Docker Desktop.exe"
    if (Test-Path $desktop) {
        Write-Host "Starting Docker Desktop..."
        Start-Process $desktop
    }
    Write-Host "Waiting for Docker..."
    for ($i = 0; $i -lt 90; $i++) {
        Start-Sleep -Seconds 2
        docker info *> $null
        if ($LASTEXITCODE -eq 0) { break }
    }
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Docker did not start. Open Docker Desktop and try again."
        if (-not $NoBrowser) { Read-Host "Press Enter to close" }
        exit 1
    }
}

Write-Host "Starting Study Chatbot..."
docker compose up -d
if ($LASTEXITCODE -ne 0) {
    Write-Host "Could not start the app. Check the Docker output above."
    if (-not $NoBrowser) { Read-Host "Press Enter to close" }
    exit 1
}

Write-Host "Waiting for http://localhost:5173 ..."
$ready = $false
for ($i = 0; $i -lt 60; $i++) {
    try {
        $response = Invoke-WebRequest "http://localhost:5173/api/health" -UseBasicParsing -TimeoutSec 2
        if ($response.StatusCode -eq 200) { $ready = $true; break }
    } catch {}
    Start-Sleep -Seconds 2
}
if (-not $ready) {
    Write-Host "The app did not answer in time. Run: docker compose logs api web"
    if (-not $NoBrowser) { Read-Host "Press Enter to close" }
    exit 1
}

if (-not $NoBrowser) {
    Start-Process "http://localhost:5173"
} else {
    Write-Host "Study Chatbot is ready at http://localhost:5173"
}
