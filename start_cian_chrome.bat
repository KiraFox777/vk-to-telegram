@echo off
setlocal

set "CHROME_EXE=C:\Program Files\Google\Chrome\Application\chrome.exe"

powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
 "$ErrorActionPreference = 'Stop'; try { $chrome = 'C:\Program Files\Google\Chrome\Application\chrome.exe'; $profile = 'D:\' + ([char[]](0x0411,0x041E,0x0422) -join '') + '\CianParserProfile'; if (-not (Test-Path -LiteralPath $chrome)) { throw 'Chrome executable was not found' }; if (-not (Test-Path -LiteralPath $profile)) { New-Item -ItemType Directory -Force -Path $profile | Out-Null }; Start-Process -FilePath $chrome -ArgumentList @('--user-data-dir=' + $profile, '--remote-debugging-address=127.0.0.1', '--remote-debugging-port=9223', '--no-first-run'); exit 0 } catch { Write-Error $_; exit 1 }"

if errorlevel 1 (
    echo ERROR: Could not start Cian Chrome.
    pause
    exit /b 1
)

echo Cian Chrome launch request completed.
echo CDP is restricted to 127.0.0.1 on port 9223.

endlocal
