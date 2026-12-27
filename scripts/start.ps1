param([switch]$FrigateDemo)
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path $PSScriptRoot -Parent)
try {
    if (-not (Test-Path -LiteralPath '.venv/Scripts/python.exe')) { throw 'Run .\scripts\setup.ps1 first.' }
    if ($FrigateDemo) { $env:HAWKEYE_FRIGATE_URL = 'http://127.0.0.1:5000' }
    Write-Host 'Hawkeye is starting at http://127.0.0.1:8765'
    & .\.venv\Scripts\python.exe -m uvicorn hawkeye.app:app --host 127.0.0.1 --port 8765
    if ($LASTEXITCODE -ne 0) { throw 'Hawkeye stopped with an error. Review the output above.' }
} finally { Pop-Location }
