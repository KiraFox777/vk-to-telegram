@echo off
cd /d "%~dp0"
title VK Telegram - Avito Worker

if not exist ".venv\Scripts\python.exe" (
    echo ERROR: Python virtual environment not found.
    pause
    exit /b 1
)

if not exist ".env" (
    echo ERROR: .env file not found.
    pause
    exit /b 1
)

echo Starting Avito worker...
".venv\Scripts\python.exe" -u "avito_worker.py"
echo.
echo Avito worker stopped.
pause
