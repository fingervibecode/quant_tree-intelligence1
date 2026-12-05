# Starts QUANT TREE INTELLIGENCE locally on Windows: API on http://127.0.0.1:8000, dashboard on http://localhost:3000.
# Each server runs in its own PowerShell window; close that window (or press Ctrl+C in it) to stop it.
# First-time setup (backend\.venv, frontend\node_modules) is described in README.md.
param(
    [switch]$Rebuild  # rebuild the dashboard even if a build already exists
)
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$backend = Join-Path $root "backend"
$frontend = Join-Path $root "frontend"

if (-not (Test-Path (Join-Path $backend ".venv\Scripts\python.exe"))) {
    throw "backend\.venv is missing. Run: cd backend; python -m venv .venv; .venv\Scripts\pip install -e "".[dev]"""
}
if (-not (Test-Path (Join-Path $frontend "node_modules"))) {
    throw "frontend\node_modules is missing. Run: cd frontend; npm ci"
}

function Test-Port([int]$Port) {
    $null -ne (Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)
}

if (Test-Port 8000) {
    Write-Host "API already running on port 8000."
} else {
    Write-Host "Starting API on http://127.0.0.1:8000 ..."
    Start-Process powershell -WorkingDirectory $backend -ArgumentList "-NoExit", "-Command",
        "`$Host.UI.RawUI.WindowTitle = 'QTI API (port 8000)'; .venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000"
}

if (Test-Port 3000) {
    Write-Host "Dashboard already running on port 3000."
} else {
    $buildId = Join-Path $frontend ".next\BUILD_ID"
    $cmd = "`$Host.UI.RawUI.WindowTitle = 'QTI dashboard (port 3000)'; `$env:NEXT_TELEMETRY_DISABLED = '1'; "
    if ($Rebuild -or -not (Test-Path $buildId)) { $cmd += "npm run build; if (`$LASTEXITCODE -ne 0) { return }; " }
    $cmd += "npx next start -p 3000"
    Write-Host "Starting dashboard on http://localhost:3000 ..."
    Start-Process powershell -WorkingDirectory $frontend -ArgumentList "-NoExit", "-Command", $cmd
}

Write-Host "Waiting for the dashboard..."
for ($i = 0; $i -lt 180; $i++) {
    try {
        Invoke-WebRequest http://localhost:3000 -UseBasicParsing -TimeoutSec 3 | Out-Null
        Start-Process "http://localhost:3000"
        Write-Host "Ready: http://localhost:3000"
        return
    } catch { Start-Sleep 2 }
}
Write-Warning "The dashboard did not answer within 6 minutes; check the 'QTI dashboard' window for errors."
