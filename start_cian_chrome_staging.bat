@echo off
setlocal

powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
 "$ErrorActionPreference = 'Stop'; try { $chrome = 'C:\Program Files\Google\Chrome\Application\chrome.exe'; $profile = 'D:\KiraF-Staging\CianChromeProfile'; $port = 9224; if (-not (Test-Path -LiteralPath $chrome)) { throw 'Chrome executable was not found' }; $listener = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue; if ($listener) { throw 'Staging CDP port 9224 is already listening; do not start a second Chrome instance' }; if (-not (Test-Path -LiteralPath $profile)) { New-Item -ItemType Directory -Force -Path $profile | Out-Null }; Start-Process -FilePath $chrome -ArgumentList @('--user-data-dir=' + $profile, '--remote-debugging-address=127.0.0.1', '--remote-debugging-port=9224', '--no-first-run'); exit 0 } catch { Write-Error $_; exit 1 }"

if errorlevel 1 (
    echo ERROR: Could not start staging Cian Chrome.
    pause
    exit /b 1
)

echo Staging Cian Chrome launch request completed.
echo Dedicated profile: D:\KiraF-Staging\CianChromeProfile
echo CDP is restricted to 127.0.0.1 on port 9224.

endlocal
