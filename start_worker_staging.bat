@echo off
setlocal
cd /d "%~dp0"
title KiraF - Staging Avito/Cian Worker

set "WORKER_ENVIRONMENT=staging"
set "WORKER_ENV_FILE=%~dp0.env.staging"

if not exist ".venv\Scripts\python.exe" (
    echo ERROR: Python virtual environment not found.
    pause
    exit /b 1
)

if not exist ".env.staging" (
    echo ERROR: .env.staging not found. Copy .env.staging.example and configure staging-only values.
    pause
    exit /b 1
)

echo Starting isolated staging Worker...
echo Environment file: .env.staging
".venv\Scripts\python.exe" -u "avito_worker.py"
echo.
echo Staging Worker stopped.
pause
