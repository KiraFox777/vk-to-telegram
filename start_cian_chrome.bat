@echo off
setlocal

set "CHROME_EXE=C:\Program Files\Google\Chrome\Application\chrome.exe"
set "CIAN_PROFILE=D:\БОТ\CianParserProfile"

if not exist "%CHROME_EXE%" (
    echo ERROR: Chrome was not found at:
    echo %CHROME_EXE%
    pause
    exit /b 1
)

if not exist "%CIAN_PROFILE%" (
    mkdir "%CIAN_PROFILE%"
    if errorlevel 1 (
        echo ERROR: Could not create the Cian profile directory:
        echo %CIAN_PROFILE%
        pause
        exit /b 1
    )
)

echo Starting visible Cian Chrome with the dedicated profile.
echo Close any Chrome window already using this profile before continuing.
echo CDP is restricted to 127.0.0.1 on port 9223.
start "Cian Chrome (CDP)" "%CHROME_EXE%" ^
    "--user-data-dir=%CIAN_PROFILE%" ^
    --remote-debugging-address=127.0.0.1 ^
    --remote-debugging-port=9223 ^
    --no-first-run

endlocal
