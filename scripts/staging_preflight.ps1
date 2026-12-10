[CmdletBinding()]
param(
    [string]$ProjectRoot = (Split-Path -Parent $PSScriptRoot)
)

$ErrorActionPreference = "Stop"
$script:Failures = 0
$script:Warnings = 0

function Pass([string]$Message) { Write-Host "[PASS] $Message" -ForegroundColor Green }
function Fail([string]$Message) { $script:Failures++; Write-Host "[FAIL] $Message" -ForegroundColor Red }
function Warn([string]$Message) { $script:Warnings++; Write-Host "[WARN] $Message" -ForegroundColor Yellow }

function Read-DotEnv([string]$Path) {
    $values = @{}
    foreach ($line in Get-Content -LiteralPath $Path) {
        if ($line -match '^\s*#' -or $line -notmatch '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$') { continue }
        $key = $Matches[1]
        $value = $Matches[2].Trim()
        if ($value.Length -ge 2 -and (($value.StartsWith('"') -and $value.EndsWith('"')) -or ($value.StartsWith("'") -and $value.EndsWith("'")))) {
            $value = $value.Substring(1, $value.Length - 2)
        }
        $values[$key] = $value
    }
    return $values
}

$ProjectRoot = (Resolve-Path -LiteralPath $ProjectRoot).Path
$envFile = Join-Path $ProjectRoot ".env.staging"
$python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

Write-Host ([Environment]::NewLine + "KiraF staging preflight (read-only; no Worker/Chrome start, no queue claims, no Telegram/VK sends)") -ForegroundColor Cyan
Write-Host "Project: $ProjectRoot"

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    Fail "Project virtualenv Python is missing: .venv\Scripts\python.exe"
} else { Pass "Project virtualenv Python exists" }

$envValues = @{}
if (-not (Test-Path -LiteralPath $envFile -PathType Leaf)) {
    Fail ".env.staging is missing; no fallback to .env is allowed"
} else {
    $envValues = Read-DotEnv $envFile
    Pass ".env.staging exists (values are not displayed)"
}

if ($envValues.Count -gt 0) {
    $expected = @{
        WORKER_ENVIRONMENT = "staging"
        RENDER_SERVICE_URL = "https://vk-to-telegram-test-fra.onrender.com"
        TEAM_BOT_QUEUE_ENABLED = "true"
        ALLOW_PRODUCTION_WORKER = "false"
        CIAN_CDP_URL = "http://127.0.0.1:9224"
        AVITO_CHROME_USER_DATA_DIR = "D:\KiraF-Staging\AvitoChromeProfile"
        CIAN_CHROME_USER_DATA_DIR = "D:\KiraF-Staging\CianChromeProfile"
    }
    foreach ($key in $expected.Keys) {
        if (-not $envValues.ContainsKey($key)) { Fail "Missing required setting: $key"; continue }
        if ($envValues[$key].Trim('"') -ne $expected[$key]) { Fail "Unexpected value for $key (value hidden)" }
        else { Pass "$key is set to the approved staging value" }
    }

    foreach ($key in @("LOCAL_SERVER_SECRET", "TEAM_BOT_WORKER_ID", "DATABASE_URL")) {
        if (-not $envValues.ContainsKey($key) -or [string]::IsNullOrWhiteSpace($envValues[$key])) {
            Fail "Missing required setting: $key"
        } elseif ($key -eq "LOCAL_SERVER_SECRET" -and $envValues[$key] -match '^(?i)(replace_with_|changeme|your_)') {
            Fail "LOCAL_SERVER_SECRET is still a placeholder"
        } elseif ($key -eq "TEAM_BOT_WORKER_ID" -and $envValues[$key] -notmatch '^[A-Za-z0-9_.-]{1,128}$') {
            Fail "TEAM_BOT_WORKER_ID has an invalid format"
        } else { Pass "$key is present (value hidden)" }
    }

    if ($envValues.ContainsKey("DATABASE_URL")) {
        try {
            $db = [Uri]$envValues["DATABASE_URL"]
            $query = $db.Query.TrimStart('?')
            if ($db.Scheme -notin @("postgres", "postgresql") -or $db.Host -ne "proba-postgres-test-proba-project.g.aivencloud.com" -or $db.Port -ne 27922 -or $db.AbsolutePath -ne "/defaultdb" -or $query -ne "sslmode=require") {
                Fail "DATABASE_URL does not match the approved staging Aiven target (credentials hidden)"
            } else { Pass "DATABASE_URL matches the approved staging Aiven endpoint (credentials hidden)" }
        } catch { Fail "DATABASE_URL is malformed (credentials hidden)" }
    }
}

foreach ($profile in @("D:\KiraF-Staging\AvitoChromeProfile", "D:\KiraF-Staging\CianChromeProfile")) {
    if (Test-Path -LiteralPath $profile -PathType Container) { Pass "Isolated profile directory exists: $profile" }
    else { Warn "Isolated profile directory is not present yet: $profile" }
}

try {
    $version = Invoke-RestMethod -Uri "http://127.0.0.1:9224/json/version" -TimeoutSec 3
    if ($version.Browser) { Pass "Staging Cian CDP responds on 127.0.0.1:9224" }
    else { Warn "Port 9224 responded but did not identify a browser" }
} catch { Warn "Staging Cian CDP is not listening on 127.0.0.1:9224; this script did not start Chrome" }

try {
    $health = Invoke-WebRequest -Uri "https://vk-to-telegram-test-fra.onrender.com/health" -TimeoutSec 20 -UseBasicParsing
    if ($health.StatusCode -eq 200) { Pass "Frankfurt staging /health returned HTTP 200" }
    else { Fail "Frankfurt staging /health returned HTTP $($health.StatusCode)" }
} catch {
    Fail "Frankfurt staging /health request failed: $($_.Exception.GetType().Name)"
}

try {
    $workerProcesses = @(Get-CimInstance Win32_Process -ErrorAction Stop | Where-Object { $_.Name -match '^python(w)?\.exe$' -and $_.CommandLine -match 'avito_worker\.py' })
    if ($workerProcesses.Count -gt 0) {
        Warn "Found $($workerProcesses.Count) avito_worker.py process(es). This script cannot safely infer their environment; do not start another Worker until checked."
    } else { Pass "No avito_worker.py process is currently visible" }
} catch { Warn "Could not inspect Python process command lines (permissions/platform)" }

if (Test-Path -LiteralPath $python -PathType Leaf) {
    Push-Location $ProjectRoot
    try {
        & $python -m pytest -q tests/test_cian_page_ready.py tests/test_worker_config.py tests/test_start_worker_staging_launcher.py
        if ($LASTEXITCODE -eq 0) { Pass "Focused CIAN/staging configuration tests passed" }
        else { Fail "Focused pytest suite failed with exit code $LASTEXITCODE" }

        $dbCheck = @'
import json, os, sys
from dotenv import load_dotenv

load_dotenv(".env.staging", override=True)
os.environ["WORKER_ENVIRONMENT"] = "staging"
os.environ["WORKER_ENV_FILE"] = os.path.abspath(".env.staging")

try:
    from worker_config import validate_worker_environment
    validate_worker_environment()
    from database import connect

    with connect() as connection:
        with connection.transaction():
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
                cursor.execute(
                    "SELECT status, COUNT(*) FROM jobs GROUP BY status ORDER BY status"
                )
                counts = {str(status): int(count) for status, count in cursor.fetchall()}
                cursor.execute(
                    """
                    SELECT id::text, source, source_platform, destination_platform,
                           attempts, lease_owner, lease_until, created_at, updated_at,
                           (lease_until > NOW()) AS lease_active,
                           FLOOR(EXTRACT(EPOCH FROM (lease_until - NOW())))::bigint
                               AS lease_remaining_seconds
                    FROM jobs
                    WHERE status = 'processing'
                    ORDER BY updated_at DESC, id
                    LIMIT 10
                    """
                )
                rows = cursor.fetchall()

    worker_id = os.getenv("TEAM_BOT_WORKER_ID", "").strip()
    processing = []
    for row in rows:
        job_id, source, source_platform, destination_platform, attempts, lease_owner, lease_until, created_at, updated_at, lease_active, lease_remaining = row
        owner = str(lease_owner or "")
        processing.append({
            "job_id": str(job_id),
            "source": source,
            "source_platform": source_platform,
            "destination_platform": destination_platform,
            "attempts": int(attempts),
            "lease_owner": owner or None,
            "lease_until": lease_until,
            "created_at": created_at,
            "updated_at": updated_at,
            "lease_active": lease_active,
            "lease_remaining_seconds": lease_remaining,
            "owner_matches_staging_worker_id": bool(
                worker_id and owner and
                (owner == worker_id or owner.startswith(worker_id + "-"))
            ),
        })

    print("STAGING_CONFIG_VALIDATED")
    print("QUEUE_STATUS " + json.dumps(counts, sort_keys=True))
    print("PROCESSING_JOBS " + json.dumps(processing, sort_keys=True, default=str))
    busy = sum(counts.get(key, 0) for key in ("pending", "processing", "sending"))
    if busy:
        print("QUEUE_NOT_EMPTY: do not start staging Worker; reconcile existing jobs first")
        sys.exit(2)
    print("QUEUE_EMPTY: no pending/processing/sending jobs")
except Exception as exc:
    print("QUEUE_CHECK_FAILED: " + type(exc).__name__ + " (details hidden)")
    sys.exit(1)
'@
        $dbCheckPath = Join-Path $env:TEMP ("KiraF-staging-db-check-" + [guid]::NewGuid().ToString("N") + ".py")
        $dbExit = 1
        try {
            Set-Content -LiteralPath $dbCheckPath -Value $dbCheck -Encoding UTF8
            & $python $dbCheckPath
            $dbExit = $LASTEXITCODE
        } finally {
            if (Test-Path -LiteralPath $dbCheckPath) {
                Remove-Item -LiteralPath $dbCheckPath -Force -ErrorAction SilentlyContinue
            }
        }
        if ($dbExit -eq 0) { Pass "Staging Aiven database is reachable and queue is empty (read-only query)" }
        elseif ($dbExit -eq 2) { Fail "Staging queue contains pending/processing/sending jobs; Worker start is blocked" }
        else { Fail "Could not safely verify staging queue state; Worker start is blocked" }
    } catch { Fail "Could not run local tests/database preflight: $($_.Exception.GetType().Name)" }
    finally { Pop-Location }
}

Write-Host ([Environment]::NewLine + "Summary: $($script:Failures) failure(s), $($script:Warnings) warning(s).") -ForegroundColor Cyan
if ($script:Failures -gt 0) { exit 1 }
exit 0
