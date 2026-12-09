$ErrorActionPreference = 'Stop'
$health = 'http://127.0.0.1:5688/health'
try {
    if ((Invoke-RestMethod $health -TimeoutSec 2).ready) {
        Write-Output 'n8n video worker is already running.'
        return
    }
} catch { }
$python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) { $python = (Get-Command python.exe).Source }
$worker = Join-Path $PSScriptRoot 'studio.py'
Start-Process -FilePath $python -ArgumentList ('"' + $worker + '"') -WorkingDirectory $PSScriptRoot -WindowStyle Hidden
Start-Sleep -Seconds 2
if ((Invoke-RestMethod $health -TimeoutSec 5).ready) { Write-Output 'n8n video worker is ready.' }
