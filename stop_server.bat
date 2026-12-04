@echo off
setlocal
cd /d "%~dp0"
title VK Telegram - Stop Local Server

powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference = 'SilentlyContinue';" ^
  "$procs = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match '(^|[\\/ ])local_server\.py($| )' };" ^
  "if (-not $procs) { Write-Host 'Local server process not found.'; exit 0 };" ^
  "$ids = @($procs | ForEach-Object { $_.ProcessId });" ^
  "foreach ($id in $ids) { Stop-Process -Id $id -Force -ErrorAction SilentlyContinue };" ^
  "Write-Host ('Stopped local server process(es): ' + ($ids -join ', '))"

echo.
pause
