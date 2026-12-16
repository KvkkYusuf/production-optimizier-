# Local-only Stage A demo launcher (127.0.0.1, synthetic demo data only)
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$FrontendDir = Join-Path $RepoRoot "frontend"
$NodeModules = Join-Path $FrontendDir "node_modules"

if (-not (Test-Path $VenvPython)) {
    Write-Error "Python venv not found at $VenvPython. Run 'uv venv .venv --python 3.12' first."
    exit 1
}

if (-not (Test-Path $NodeModules)) {
    Write-Error "Frontend dependencies not found at $NodeModules. Run 'npm install' in frontend/ first."
    exit 1
}

Write-Host "Starting Carpet Production Optimizer Demo (127.0.0.1 only, synthetic demo data)..." -ForegroundColor Cyan

$BackendProc = Start-Process -FilePath $VenvPython `
    -ArgumentList "-m", "uvicorn", "carpet_planner.api.main:app", "--host", "127.0.0.1", "--port", "8000" `
    -WorkingDirectory $RepoRoot `
    -PassThru

$FrontendProc = Start-Process -FilePath "npm.cmd" `
    -ArgumentList "run", "dev", "--", "--host", "127.0.0.1", "--port", "5173" `
    -WorkingDirectory $FrontendDir `
    -PassThru

Write-Host ""
Write-Host "Demo services started (local machine only, ADR-003):" -ForegroundColor Green
Write-Host "  Backend API : http://127.0.0.1:8000/health (PID $($BackendProc.Id))"
Write-Host "  Frontend UI : http://127.0.0.1:5173        (PID $($FrontendProc.Id))"
Write-Host ""
Write-Host "To stop after the demo, run:" -ForegroundColor Yellow
Write-Host "  Stop-Process -Id $($BackendProc.Id),$($FrontendProc.Id)"
