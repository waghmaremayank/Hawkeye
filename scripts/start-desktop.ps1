param([switch]$FrigateDemo)
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path $PSScriptRoot -Parent)
try {
    if (-not (Test-Path -LiteralPath '.venv/Scripts/python.exe')) { throw 'Run .\scripts\setup.ps1 first.' }
    if ($FrigateDemo) { $env:HAWKEYE_FRIGATE_URL = 'http://127.0.0.1:5000' }
    Write-Host 'Starting Hawkeye desktop workspace (PySide6)...'
    & .\.venv\Scripts\python.exe -m hawkeye.desktop
    if ($LASTEXITCODE -ne 0) { throw 'Hawkeye desktop stopped with an error. Review the output above.' }
} finally { Pop-Location }
