@echo off
cd /d "%~dp0"
title VK Telegram - Local Server

if not exist ".venv\Scripts\python.exe" (
    echo ERROR: Python virtual environment not found.
    pause
    exit /b 1
)

echo Starting local server...
".venv\Scripts\python.exe" -u "local_server.py"
echo.
echo Local server stopped.
pause
