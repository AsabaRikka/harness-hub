$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$root = Split-Path -Parent $PSScriptRoot
$pyScript = Join-Path $root 'scripts\clean_antigravity_offline.py'
$logFile = Join-Path $root 'data\ag_offline_clean.log'

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  Antigravity Offline Duplicate Cleaner (No RAM Overwrite)" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ""

& python -u $pyScript --kill --relaunch 2>&1 | Tee-Object -FilePath $logFile

Write-Host ""
Write-Host "Log saved -> $logFile" -ForegroundColor Gray
Write-Host "Done! Press Enter to close this window..." -ForegroundColor Green
Read-Host | Out-Null
