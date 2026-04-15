# dashboard.ps1 — Start OVDR Workplace Dashboard (Windows/PowerShell)
# Usage: .\dashboard.ps1 [PORT]

param(
    [int]$Port = 8400
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Definition

# Find Python
$Python = $null
foreach ($PY in @("python3.12", "python3.11", "python3.10", "python3", "python")) {
    if (Get-Command $PY -ErrorAction SilentlyContinue) {
        $Python = $PY
        break
    }
}

if (-not $Python) {
    Write-Error "Python 3.10+ required but not found"
    exit 1
}

# Ensure dashboard dependencies
try {
    & $Python -c "import fastapi, uvicorn" 2>$null
} catch {
    Write-Host "Installing dashboard dependencies..."
    & $Python -m pip install --quiet "fastapi>=0.115" "uvicorn[standard]>=0.34"
}

Write-Host "Starting OVDR Workplace Dashboard at http://localhost:$Port"
& $Python -m uvicorn scripts.dashboard.server:app `
    --host 0.0.0.0 `
    --port $Port `
    --reload `
    --app-dir $ScriptDir
