$ErrorActionPreference = 'Stop'
Push-Location (Split-Path $PSScriptRoot -Parent)
try {
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { throw 'Install uv from https://docs.astral.sh/uv/getting-started/installation/ and run setup again.' }
    uv sync --locked --python 3.12
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed. Resolve the error above, then rerun setup.' }
    & .\.venv\Scripts\python.exe -m hawkeye.models --download
    if ($LASTEXITCODE -ne 0) { throw 'Model download failed. Check connectivity and rerun setup.' }
    Write-Host 'Setup complete. Start the workspace with .\scripts\start.ps1'
} finally { Pop-Location }
