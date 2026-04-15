# setup.ps1 — ovdr-workplace one-command setup entry point (Windows)
# All real logic is in Python scripts. This file is a thin dispatcher.

param(
    [switch]$All,
    [switch]$Status,
    [switch]$Help,
    [string]$Only = "",
    [string]$Update = "__unset__",
    [string]$AddProject = ""
)

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Definition

# ─── Colors ──────────────────────────────────────────────────────────────────
function Info    { param($msg) Write-Host "[+] $msg" -ForegroundColor Green }
function Warn    { param($msg) Write-Host "[!] $msg" -ForegroundColor Yellow }
function Err     { param($msg) Write-Host "[x] $msg" -ForegroundColor Red }
function Section { param($msg) Write-Host "`n=== $msg ===" -ForegroundColor Green }

# ─── Usage ───────────────────────────────────────────────────────────────────
function Show-Usage {
    @"
Usage: pwsh setup.ps1 [OPTIONS]

Options:
  (no args)                   Install core tools + check env
  -All                        Install core + optional tools + check env
  -Only NAME                  Install specific tool by name
  -Update [NAME]              Update tool(s). Omit NAME to update all
  -Status                     Show tool status
  -AddProject "NAME PATH"     Register a project (Step 4, not yet implemented)
  -Help                       Show this message
"@
}

if ($Help) {
    Show-Usage
    exit 0
}

# ─── Step 1: Find Python 3.10+ ───────────────────────────────────────────────
Section "Checking Python"

function Find-Python {
    foreach ($candidate in @("python3", "python")) {
        $exe = Get-Command $candidate -ErrorAction SilentlyContinue
        if ($null -ne $exe) {
            $versionStr = & $candidate --version 2>&1
            if ($versionStr -match "(\d+)\.(\d+)") {
                $major = [int]$Matches[1]
                $minor = [int]$Matches[2]
                if ($major -gt 3 -or ($major -eq 3 -and $minor -ge 10)) {
                    return $candidate
                }
            }
        }
    }
    return $null
}

$PYTHON = Find-Python
if ($null -eq $PYTHON) {
    Err "Python 3.10+ not found."
    Write-Host ""
    Write-Host "Install guide:"
    Write-Host "  Windows: https://www.python.org/downloads/"
    Write-Host "  Or via winget: winget install Python.Python.3.12"
    exit 1
}
$pyVersion = & $PYTHON --version 2>&1
Info "Using Python: $PYTHON ($pyVersion)"

# ─── Step 2: Ensure pip dependencies ─────────────────────────────────────────
Section "Checking dependencies"

$depCheck = & $PYTHON -c "import yaml, click" 2>&1
if ($LASTEXITCODE -ne 0) {
    Warn "pyyaml / click not found — installing quietly..."
    & $PYTHON -m pip install --quiet pyyaml click
    Info "Dependencies installed."
} else {
    Info "Dependencies OK (pyyaml, click)."
}

# ─── Step 3: Parse args and dispatch ─────────────────────────────────────────
Section "Running command"

if ($Status) {
    & $PYTHON "$ScriptDir\scripts\install_tools.py" status
    exit $LASTEXITCODE
}

if ($All) {
    & $PYTHON "$ScriptDir\scripts\install_tools.py" install --all
    & $PYTHON "$ScriptDir\scripts\check_env.py"
}
elseif ($Only -ne "") {
    & $PYTHON "$ScriptDir\scripts\install_tools.py" install $Only
    exit $LASTEXITCODE
}
elseif ($Update -ne "__unset__") {
    if ($Update -eq "") {
        & $PYTHON "$ScriptDir\scripts\install_tools.py" update --all
    } else {
        & $PYTHON "$ScriptDir\scripts\install_tools.py" update $Update
    }
    exit $LASTEXITCODE
}
elseif ($AddProject -ne "") {
    Warn "Not yet implemented (Step 4)."
    exit 0
}
else {
    # Default: install core + check env
    & $PYTHON "$ScriptDir\scripts\install_tools.py" install --core
    & $PYTHON "$ScriptDir\scripts\check_env.py"
}

# ─── Step 4: Summary ─────────────────────────────────────────────────────────
Section "Done"
Info "Setup complete. Run 'pwsh setup.ps1 -Status' to see tool status."
